"""Command line. Exit codes: 0 ok, 1 at least one account failed, 2 usage or configuration error."""

import argparse
import concurrent.futures
import json
import os
import signal
import sys

from . import __version__, engine, imap, passwords
from .config import ConfigError, load_accounts, load_config, save_accounts
from .state import COPIED, ERROR, RUNNING, VERIFIED, State


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default="config.ini", help="default: config.ini")
    common.add_argument("-a", "--accounts", default="accounts.csv", help="default: accounts.csv")
    common.add_argument("--only", action="append", default=[], metavar="USER",
                        help="limit to this source or destination mailbox (repeatable)")
    common.add_argument("--json", action="store_true", help="machine readable output")

    root = argparse.ArgumentParser(prog="email-migration", description="Migrate mailboxes between IMAP servers.")
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="command", required=True)

    def add(name, text):
        return commands.add_parser(name, help=text, description=text, parents=[common])

    add("check", "test both logins, quota and passwords; changes nothing")
    add("plan", "show where each source folder goes; changes nothing")
    for name, text in (("dry-run", "simulate the copy with imapsync"), ("run", "copy the mailboxes")):
        sub = add(name, text)
        sub.add_argument("--jobs", type=int, help="mailboxes in parallel")
        sub.add_argument("--all", action="store_true", help="include accounts already copied (incremental pass)")
    add("verify", "compare source and destination message by message")
    sub = add("repair", "append what verify reports as missing (identical second copies of a message)")
    sub.add_argument("--dry", action="store_true", help="only count, write nothing")
    add("status", "show what is done, pending and failed")
    sub = add("passwords", "generate destination passwords or change the source ones")
    sub.add_argument("action", choices=["generate-destination", "change-source"])
    sub.add_argument("--yes", action="store_true", help="confirm that users lose access with the old password")
    sub = add("clean", "erase the passwords of verified accounts from the account list")
    sub.add_argument("--yes", action="store_true", help="confirm")
    return root


def emit(args, rows, text):
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(text(row))


def check_one(config, account):
    row = {"account": account.key, "ok": False, "needs_mb": 0, "free_mb": None}
    if not account.source_password or not account.destination_password:
        missing = "source" if not account.source_password else "destination"
        row["problem"] = ("no %s password: fill it in the account list, or use 'passwords %s'"
                          % (missing, "change-source (cPanel)" if missing == "source" else "generate-destination"))
        return row
    try:
        source, destination, mapping = engine.inspect(config, account)
    except engine.MigrationError as exc:
        row["problem"] = str(exc)
        return row
    try:
        used, room = imap.quota_kb(source), imap.quota_kb(destination)
        row.update(ok=True, folders=len(mapping))
        if used and room:
            row.update(needs_mb=used[0] // 1024, free_mb=(room[1] - room[0]) // 1024)
    finally:
        engine.close((source, destination))
    return row


def no_password(account):
    return not account.source_password or not account.destination_password


def check_quota(rows, accounts, state):
    """Several sources may share one destination mailbox: compare their sum with its free space."""
    needs, free = {}, {}
    for row, account in zip(rows, accounts):
        if row["free_mb"] is not None and state.get(account.key)["status"] not in (COPIED, VERIFIED):
            needs[account.destination_user] = needs.get(account.destination_user, 0) + row["needs_mb"]
            free[account.destination_user] = row["free_mb"]
    for row, account in zip(rows, accounts):
        user = account.destination_user
        if row["ok"] and user in needs and needs[user] > free[user]:
            row.update(ok=False, problem="not enough quota: sources use %d MB, %s has %d MB free"
                       % (needs[user], user, free[user]))


def copy_one(config, account, state, dry):
    if engine.STOP.is_set():
        return {"account": account.key, "ok": False, "error": "interrupted"}
    if no_password(account):  # e.g. after clean: the recorded status stays as it is
        return {"account": account.key, "ok": False, "error": "no password in the account list"}
    log_dir = os.path.join(state.directory, "logs")
    if not dry:
        state.update(account.key, "copy started", status=RUNNING, error="")
    try:
        code, summary, log = engine.copy(config, account, log_dir, dry=dry)
        error = "" if code == 0 else "imapsync exit code %d, see the log" % code
    except Exception as exc:
        summary, log, error = {}, "", str(exc)
    row = dict(summary, account=account.key, ok=not error, log=log, error=error)
    if not dry:
        state.update(account.key, "copy finished", status=ERROR if error else COPIED,
                     error=error, log=log, **summary)
    print("%s: %s" % (account.key, error or "ok"), file=sys.stderr)
    return row


def run(args, config, accounts, selected, state):
    dry = args.command == "dry-run"
    if not dry and not args.all:
        done = [a for a in selected if state.get(a.key)["status"] in (COPIED, VERIFIED)]
        if done:
            print("%d account(s) already copied, skipped (use --all)" % len(done), file=sys.stderr)
        selected = [a for a in selected if a not in done]
    jobs = max(1, args.jobs or config.jobs)
    # Accounts that share a destination mailbox run one after the other: in parallel they race to create
    # the same folders. Different mailboxes run side by side.
    groups = {}
    for account in selected:
        groups.setdefault(account.destination_user, []).append(account)
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        done = pool.map(lambda group: [copy_one(config, a, state, dry) for a in group], list(groups.values()))
        rows = [row for group in done for row in group]
    emit(args, rows, lambda r: "%-50s %s  transferred=%s%s" % (
        r["account"], "ok " if r["ok"] else "ERR", r.get("transferred", "-"),
        "  (would transfer %d)" % r["would_transfer"] if dry and "would_transfer" in r else ""))
    return 0 if all(r["ok"] for r in rows) else 1


def verify(args, config, selected, state):
    rows = []
    for account in selected:
        if no_password(account):
            rows.append({"account": account.key, "ok": False, "error": "no password in the account list"})
            continue
        try:
            result = engine.verify(config, account)
            ok = result["missing"] == 0
            state.update(account.key, "verified", status=VERIFIED if ok else ERROR,
                         error="" if ok else "%d message(s) missing" % result["missing"],
                         missing=result["missing"], extra=result["extra"])
            rows.append(dict(result, account=account.key, ok=ok))
        except Exception as exc:
            state.update(account.key, "verification failed", status=ERROR, error=str(exc))
            rows.append({"account": account.key, "ok": False, "error": str(exc)})

    def text(row):
        if "source" not in row:
            return "%-50s ERR %s" % (row["account"], row["error"])
        lines = ["%-50s %s source=%d destination=%d missing=%d extra=%d" % (
            row["account"], "ok " if row["ok"] else "ERR", row["source"], row["destination"],
            row["missing"], row["extra"])]
        lines += ["    %s: missing %d, extra %d" % (f["destination"], f["missing"], f["extra"])
                  for f in row["folders"]]
        return "\n".join(lines)

    emit(args, rows, text)
    return 0 if all(r["ok"] for r in rows) else 1


def repair(args, config, selected, state):
    rows = []
    for account in selected:
        try:
            count, skipped = engine.repair(config, account, dry=args.dry)
            if not args.dry:
                changes = {"repaired": count}
                # only an account already copied (or failed at verification) that is now complete becomes "copied"
                if count and not skipped and state.get(account.key)["status"] == ERROR:
                    changes.update(status=COPIED, error="")
                state.update(account.key, "repaired", **changes)
            rows.append({"account": account.key, "ok": True, "messages": count, "without_message_id": skipped})
        except Exception as exc:
            rows.append({"account": account.key, "ok": False, "error": str(exc)})
    def text(r):
        if not r["ok"]:
            return "%-50s ERR %s" % (r["account"], r["error"])
        note = ""
        if r["without_message_id"]:
            note = "; %d without Message-Id skipped, use 'run --all'" % r["without_message_id"]
        return "%-50s %s %d message(s)%s" % (
            r["account"], "would copy" if args.dry else "copied", r["messages"], note)

    emit(args, rows, text)
    return 0 if all(r["ok"] for r in rows) else 1


def dispatch(args):
    config = load_config(args.config)
    accounts = load_accounts(args.accounts)
    selected = [a for a in accounts
                if not args.only or a.source_user in args.only or a.destination_user in args.only]
    if not selected:
        raise ConfigError("no account matches --only")
    state = State(config.state_dir)

    if args.command == "status":
        rows = [dict(state.get(a.key), account=a.key) for a in selected]
        emit(args, rows, lambda r: "%-50s %-9s %s %s" % (
            r["account"], r["status"], r.get("updated", ""), r.get("error", "")))
        if not args.json:
            counts = {}
            for row in rows:
                counts[row["status"]] = counts.get(row["status"], 0) + 1
            print("total %d: %s" % (len(rows), ", ".join("%s %d" % i for i in sorted(counts.items()))))
        return 1 if any(r["status"] == ERROR for r in rows) else 0

    if args.command == "check":
        rows = [check_one(config, a) for a in selected]
        check_quota(rows, selected, state)
        emit(args, rows, lambda r: "%-50s %s" % (
            r["account"], "ok  %d folders" % r["folders"] if r["ok"] else "ERR " + r["problem"]))
        return 0 if all(r["ok"] for r in rows) else 1

    if args.command == "plan":
        rows = []
        for account in selected:
            try:
                source, destination, mapping = engine.inspect(config, account)
                engine.close((source, destination))
                rows.append({"account": account.key, "ok": True, "folders": mapping})
            except engine.MigrationError as exc:
                rows.append({"account": account.key, "ok": False, "problem": str(exc)})
        emit(args, rows, lambda r: r["account"] + "".join(
            "\n    %s -> %s" % i for i in sorted(r.get("folders", {}).items()))
            + ("" if r["ok"] else "\n    ERR " + r["problem"]))
        return 0 if all(r["ok"] for r in rows) else 1

    if args.command == "dry-run":
        return run(args, config, accounts, selected, state)

    with state.lock():
        if args.command == "run":
            return run(args, config, accounts, selected, state)
        if args.command == "verify":
            return verify(args, config, selected, state)
        if args.command == "repair":
            return repair(args, config, selected, state)
        if args.command == "passwords":
            if args.action == "generate-destination":
                created = passwords.fill_destination(args.accounts, accounts, selected)
                for account in accounts:
                    if account.destination_user in created:
                        state.update(account.key, "destination password generated")
                print("%d password(s) generated and saved in %s. Create the destination mailboxes with them."
                      % (len(created), args.accounts))
                return 0
            if config.source.profile != "cpanel":
                raise ConfigError("change-source only works with a cpanel source; change the others by hand "
                                  "and write the new passwords in the account list")
            if not args.yes:
                raise ConfigError("users lose access with their old password: repeat with --yes")
            api = passwords.CPanel(config.source)
            return 1 if passwords.rotate_source(config, args.accounts, accounts, state, api, selected) else 0
        if args.command == "clean":
            ready = [a for a in selected if state.get(a.key)["status"] == VERIFIED]
            if not args.yes:
                raise ConfigError("this erases the passwords of %d verified account(s), including the ones "
                                  "this tool created: save them first, then repeat with --yes" % len(ready))
            for account in ready:
                account.source_password = account.destination_password = ""
                state.update(account.key, "passwords erased")
            save_accounts(args.accounts, accounts)
            print("passwords erased from %d account(s); %d not verified were kept"
                  % (len(ready), len(selected) - len(ready)))
            return 0
    return 2


def interrupt(signum, frame):
    engine.request_stop()
    raise KeyboardInterrupt


def main(argv=None):
    args = parser().parse_args(argv)
    engine.STOP.clear()
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            number = getattr(signal, name)
            if signal.getsignal(number) != signal.SIG_IGN:  # keep what nohup set
                signal.signal(number, interrupt)
    try:
        return dispatch(args)
    except (ConfigError, passwords.PasswordError, RuntimeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted; run again to resume", file=sys.stderr)
        return 1
