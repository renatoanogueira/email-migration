#!/usr/bin/env bash
# End-to-end test: two throwaway Dovecot servers and the tool's own Docker image. Needs docker and openssl.
#   srv-a: cPanel layout (separator ".", everything under "INBOX.")   srv-b: separator "/", no prefix
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
IMAGE=email-migration:e2e
NET=emig-e2e
WORK=$(mktemp -d "$HOME/.emig-e2e.XXXXXX")
cleanup() {
  docker rm -f emig-a emig-b emig-run >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

docker build -q -t "$IMAGE" "$ROOT" >/dev/null

# certificates signed by a private test CA
cd "$WORK"
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -days 2 -subj "/CN=test CA" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign" 2>/dev/null
for h in srv-a srv-b; do
  openssl req -newkey rsa:2048 -nodes -keyout "$h.key" -out "$h.csr" -subj "/CN=$h" 2>/dev/null
  printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$h" > "$h.ext"
  openssl x509 -req -in "$h.csr" -CA ca.crt -CAkey ca.key -CAcreateserial -out "$h.crt" -days 2 -extfile "$h.ext" 2>/dev/null
done

python3 - "$WORK" <<'PY'
import sys
work = sys.argv[1]
def conf(separator, prefix):
    boxes = "".join('  mailbox %s {\n    special_use = \\%s\n    auto = subscribe\n  }\n' % (n, f) for n, f in SPECIAL)
    return """dovecot_config_version = 2.4.1
dovecot_storage_version = 2.4.0
protocols = imap
base_dir = /run/dovecot
state_dir = /run/dovecot
log_path = /dev/stdout
mail_driver = maildir
mail_home = /srv/vmail/%%{user | lower}
mail_path = ~/mail
mail_uid = vmail
mail_gid = vmail
auth_mechanisms = plain login
!include_try vendor.d/*.conf
namespace inbox {
  inbox = yes
  separator = %s
  prefix = %s
%s}
passdb passwd-file {
  passwd_file_path = /etc/dovecot/users
}
userdb static {
}
ssl_server {
  cert_file = /etc/dovecot/tls.crt
  key_file = /etc/dovecot/tls.key
}
""" % (separator, prefix, boxes)
SPECIAL = [("Sent", "Sent")]
open(work + "/a.conf", "w").write(conf(".", "INBOX."))
open(work + "/b.conf", "w").write(conf("/", ""))
sys.path.insert(0, "")
passwords = {"ana": "pw 1 \"q\" $x;=|,'\\z", "bob": "Bob-pass-1", "sup": "Sup-pass-1", "multi": "Multi-pass-1",
             "big": "Big-pass-1", "zed": "Zed-pass-1"}
open(work + "/a.users", "w").write("".join("%s@a.test:{PLAIN}%s\n" % (u, p.replace(":", "")) for u, p in passwords.items()))
dst = ["ana", "arq", "m1", "m2", "big", "sm", "back"]
open(work + "/b.users", "w").write("".join("%s@b.test:{PLAIN}Dst-pass-%s\n" % (u, u) for u in dst))

import csv
def accounts(name, rows):
    with open(work + "/" + name, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source_user", "source_password", "destination_user", "destination_password", "destination_folder"])
        w.writerows(rows)
def row(src, dst, folder=""):
    return [src + "@a.test", passwords[src], dst + "@b.test", "Dst-pass-" + dst, folder]
accounts("accounts.csv", [row("ana", "ana"), row("bob", "arq", "old/bob"), row("sup", "arq", "old/sup"),
                          row("multi", "m1"), row("multi", "m2")])
accounts("smarter.csv", [row("ana", "sm")])
accounts("big.csv", [row("big", "big")])
accounts("wrong.csv", [["bob@a.test", "nope", "arq@b.test", "Dst-pass-arq", ""]])
accounts("back.csv", [["sm@b.test", "Dst-pass-sm", "zed@a.test", passwords["zed"], "from-b"]])

def ini(name, src, dst, dprofile, sprofile="cpanel", extra=""):
    open(work + "/" + name, "w").write(
        "[source]\nhost=%s\nport=31993\nsecurity=ssl\nprofile=%s\n%s"
        "[destination]\nhost=%s\nport=31993\nsecurity=ssl\nprofile=%s\n%s"
        "[options]\njobs=4\nstate_dir=state-%s\n" % (src, sprofile, extra, dst, dprofile, extra, name.split(".")[0]))
ini("config.ini", "srv-a", "srv-b", "generic")
ini("smarter.ini", "srv-a", "srv-b", "smartermail")
ini("big.ini", "srv-a", "srv-b", "generic")
ini("back.ini", "srv-b", "srv-a", "cpanel", "generic")
ini("badname.ini", "alias-a", "srv-b", "generic")
PY
chmod 600 ./*.csv
printf '[source]\nhost=srv-a\nport=31143\nsecurity=starttls\n[destination]\nhost=srv-b\nport=31143\nsecurity=starttls\n[options]\nstate_dir=state-starttls\n' > starttls.ini
chmod 777 "$WORK"; chmod 644 ./*.crt ./*.key ./*.users ./*.conf

docker network create "$NET" >/dev/null
for s in a b; do
  alias=""; [ "$s" = a ] && alias="--network-alias alias-a"
  # shellcheck disable=SC2086
  docker create --name "emig-$s" --network "$NET" --network-alias "srv-$s" $alias dovecot/dovecot:2.4.1 >/dev/null
  docker cp "$s.conf" "emig-$s:/etc/dovecot/dovecot.conf"
  docker cp "$s.users" "emig-$s:/etc/dovecot/users"
  docker cp "srv-$s.crt" "emig-$s:/etc/dovecot/tls.crt"
  docker cp "srv-$s.key" "emig-$s:/etc/dovecot/tls.key"
  docker start "emig-$s" >/dev/null
done
sleep 6
for s in a b; do
  [ "$(docker inspect -f '{{.State.Running}}' "emig-$s")" = true ] || { docker logs "emig-$s" | tail -15; fail "test server $s did not start"; }
done

RUN=(docker run --rm --network "$NET" --user "$(id -u):$(id -g)" -e SSL_CERT_FILE=/data/ca.crt -v "$WORK:/data")
tool() { "${RUN[@]}" "$IMAGE" "$@"; }
expect() { local want=$1 rc=0; shift; tool "$@" > out.txt 2>&1 || rc=$?; cat out.txt; [ "$rc" = "$want" ] || fail "exit $rc, expected $want: $*"; }

docker cp "$HERE/seed.py" emig-a:/tmp/ >/dev/null
"${RUN[@]}" -v "$HERE:/e2e:ro" --entrypoint python3 "$IMAGE" /e2e/seed.py

echo "== TLS: certificate checks"
rc=0; docker run --rm --network "$NET" -v "$WORK:/data" "$IMAGE" check >out.txt 2>&1 || rc=$?
[ "$rc" = 1 ] && grep -qi certificate out.txt || fail "unknown CA was accepted"
expect 1 check -c badname.ini; grep -qi certificate out.txt || fail "wrong host name was accepted"
for ca in /etc/ssl/certs/ca-certificates.crt /data/ca.crt; do
  host=srv-a; [ "$ca" = /data/ca.crt ] && host=alias-a
  rc=0; docker run --rm --network "$NET" -v "$WORK:/data" -e SSL_CERT_FILE=$ca --entrypoint imapsync "$IMAGE" \
    --host1 $host --port1 31993 --ssl1 --user1 bob@a.test --password1 Bob-pass-1 --host2 srv-b --port2 31993 --ssl2 \
    --user2 arq@b.test --password2 Dst-pass-arq --justlogin --nolog --noreleasecheck --sslargs1 SSL_verify_mode=1 \
    --sslargs1 SSL_verifycn_scheme=imap --sslargs1 SSL_verifycn_name=$host >out.txt 2>&1 || rc=$?
  [ "$rc" != 0 ] || fail "imapsync accepted a bad certificate ($ca, $host)"
  echo "imapsync refused ($host): exit $rc"
done

echo "== flows"
expect 1 check -a wrong.csv
expect 0 check
expect 0 plan
expect 0 dry-run
expect 0 status
expect 0 run
expect 1 verify
grep -q "ana@a.test>ana@b.test *ERR .*missing=1 " out.txt || fail "expected only the identical twin to be missing"
[ "$(grep -c ' ok ' out.txt)" = 4 ] || fail "the other four accounts must verify"
expect 0 repair --only ana@a.test --dry; grep -q "would copy 1 " out.txt || fail "repair dry count"
expect 0 repair --only ana@a.test
expect 0 verify
grep -q "ana@a.test>ana@b.test *ok .*missing=0 extra=0" out.txt || fail "repair did not complete ana"
echo "== second run copies nothing"
expect 0 run --all
[ "$(grep -c 'transferred=0' out.txt)" = 5 ] || fail "second run copied something"
expect 0 status --json

echo "== STARTTLS"
expect 0 run -c starttls.ini --only bob@a.test
echo "== smartermail profile"
expect 0 plan -c smarter.ini -a smarter.csv
grep -q "INBOX.Sent -> Sent Items" out.txt || fail "no Sent mapping"
grep -q "INBOX.spam -> Junk E-Mail" out.txt || fail "no spam mapping"
expect 0 run -c smarter.ini -a smarter.csv
expect 1 verify -c smarter.ini -a smarter.csv
grep -q "missing=2 " out.txt || fail "smartermail profile: expected only the two identical copies"
expect 0 repair -c smarter.ini -a smarter.csv
expect 0 verify -c smarter.ini -a smarter.csv
expect 0 run --all -c smarter.ini -a smarter.csv
grep -q 'transferred=0' out.txt || fail "merged folders were copied again"
expect 0 verify -c smarter.ini -a smarter.csv
echo "== back to a cPanel layout, into a subfolder"
expect 0 run -c back.ini -a back.csv
expect 1 verify -c back.ini -a back.csv; grep -q "missing=2 extra=0" out.txt || fail "expected only the two identical copies"
expect 0 repair -c back.ini -a back.csv
expect 0 verify -c back.ini -a back.csv

echo "== interrupted and resumed"
"${RUN[@]}" --name emig-run "$IMAGE" run -c big.ini -a big.csv >/dev/null 2>&1 &
# kill as soon as the first messages arrive on the destination
for _ in $(seq 1 300); do
  n=$(docker exec emig-b /dovecot/bin/doveadm mailbox status -u big@b.test messages INBOX 2>/dev/null | sed 's/.*messages=//') || n=0
  [ "${n:-0}" -gt 0 ] && break
  sleep 0.1
done
echo "killing with ${n:-0} messages copied"
docker kill emig-run >/dev/null 2>&1 || true; wait || true
expect 0 status -c big.ini -a big.csv; grep -q " running " out.txt || fail "the run was not interrupted"
expect 0 run -c big.ini -a big.csv
expect 0 verify -c big.ini -a big.csv
grep -q "source=6000 destination=6000 missing=0 extra=0" out.txt || fail "resume lost or duplicated messages"

echo "== docker stop, SIGINT and SIGTERM leave no imapsync and no password file"
for how in stop INT TERM; do
  docker exec emig-b /dovecot/bin/doveadm expunge -u big@b.test mailbox INBOX all
  docker rm -f emig-run >/dev/null 2>&1 || true
  # a shell is PID 1 so the signal can be sent to the tool alone and the container inspected afterwards
  docker run -d --name emig-run --network "$NET" --user "$(id -u):$(id -g)" -e SSL_CERT_FILE=/data/ca.crt \
    -v "$WORK:/data" --entrypoint sh "$IMAGE" -c 'sleep 600' >/dev/null
  docker exec -d emig-run sh -c 'python3 -m email_migration run --all -c big.ini -a big.csv > sig.txt 2>&1; echo $? > /tmp/rc'
  sleep 2
  docker exec emig-run pgrep -f "[i]map[s]ync --host1" >/dev/null || fail "$how: copy did not start"
  if [ "$how" = stop ]; then
    docker rm -f emig-run >/dev/null
    docker run -d --name emig-run --network "$NET" --user "$(id -u):$(id -g)" -e SSL_CERT_FILE=/data/ca.crt \
      -v "$WORK:/data" "$IMAGE" run --all -c big.ini -a big.csv >/dev/null
    sleep 3
    start=$(date +%s); docker stop -t 60 emig-run >/dev/null; took=$(( $(date +%s) - start ))
    [ "$took" -lt 45 ] || fail "docker stop took ${took}s"
    docker logs emig-run 2>&1 | grep -q interrupted || fail "docker stop was not handled"
  else
    docker exec emig-run pkill -"$how" -f "^python3 -m email_migration" || fail "$how: signal not sent"
    for _ in $(seq 1 60); do docker exec emig-run test -f /tmp/rc && break; sleep 1; done
    docker exec emig-run test -f /tmp/rc || { docker exec emig-run ps -ef; cat sig.txt; fail "$how: the tool did not exit"; }
    ! docker exec emig-run pgrep -f "[i]map[s]ync" >/dev/null || fail "$how: imapsync left running"
    [ -z "$(docker exec emig-run sh -c 'ls -d /tmp/emig-* 2>/dev/null')" ] || fail "$how: password files left"
  fi
  expect 1 status -c big.ini -a big.csv; grep -q "error .*interrupted" out.txt || fail "$how: state not recorded"
  echo "$how: ok"
done
expect 0 run -c big.ini -a big.csv
expect 0 verify -c big.ini -a big.csv

echo "== clean and secrets"
for p in 'pw 1' 'Bob-pass-1' 'Dst-pass-' 'Sup-pass-1'; do
  if grep -rIl -e "$p" state-* >/dev/null 2>&1; then fail "password found in state or logs: $p"; fi
done
echo "no password in state, audit trail or logs"
expect 0 verify
expect 2 clean
expect 0 clean --yes
grep -q 'Bob-pass-1' accounts.csv && fail "clean kept passwords"
echo "ALL END-TO-END TESTS PASSED"
