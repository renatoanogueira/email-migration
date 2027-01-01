"""Builds and runs imapsync for one account, and verifies the result."""

import collections
import os
import re
import shutil
import subprocess
import tempfile
import threading

from . import folders, imap


class MigrationError(Exception):
    pass


STOP = threading.Event()
_children = set()
_guard = threading.RLock()  # re-entrant: request_stop runs inside a signal handler


def request_stop():
    """Stop every running imapsync; the ones still queued will not start."""
    STOP.set()
    with _guard:
        running = list(_children)
    for child in running:
        child.terminate()
        timer = threading.Timer(20, child.kill)
        timer.daemon = True
        timer.start()


def _execute(args):
    with _guard:
        if STOP.is_set():
            raise MigrationError("interrupted")
        # own session: Ctrl-C must reach only this program (imapsync would take SIGINT as "reconnect")
        child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        _children.add(child)
    try:
        output = child.communicate()[0]
    finally:
        with _guard:
            _children.discard(child)
    if STOP.is_set():
        raise MigrationError("interrupted")
    return child.returncode, output.decode("utf-8", "replace")


def slug(text):
    return re.sub(r"[^A-Za-z0-9@._-]+", "_", text)[:180]


def inspect(config, account):
    """Log in on both sides and compute the folder mapping."""
    clients = []
    try:
        listings = []
        for label, server, user, password in (
                ("source", config.source, account.source_user, account.source_password),
                ("destination", config.destination, account.destination_user, account.destination_password)):
            if not password:
                raise MigrationError("%s password is empty for %s" % (label, user))
            try:
                client = imap.connect(server, user, password)
                clients.append(client)
                listings.append(imap.listing(client))
            except Exception as exc:
                raise MigrationError("%s login/list failed for %s: %s" % (label, user, exc))
        mapping = folders.map_folders(
            listings[0], listings[1], config.destination.profile, account.destination_folder)
        return clients[0], clients[1], mapping
    except Exception:
        close(clients)
        raise


def close(clients):
    for client in clients:
        try:
            client.logout()
        except Exception:
            pass


def _side(number, server, user, passfile):
    args = [
        "--host%d" % number, server.host, "--port%d" % number, str(server.port),
        "--ssl%d" % number if server.security == "ssl" else "--tls%d" % number,
        "--user%d" % number, user, "--passfile%d" % number, passfile,
        "--sslargs%d" % number, "SSL_verify_mode=%d" % (1 if server.verify_tls else 0),
    ]
    if server.verify_tls:
        args += ["--sslargs%d" % number, "SSL_verifycn_scheme=imap",
                 "--sslargs%d" % number, "SSL_verifycn_name=%s" % server.host]
    if server.profile == "smartermail":
        args += ["--authmech%d" % number, "LOGIN"]  # AUTHENTICATE PLAIN is refused
    return args


def command(config, account, mapping, workdir, logfile, dry=False):
    args = [config.imapsync]
    args += _side(1, config.source, account.source_user, os.path.join(workdir, "pass1"))
    args += _side(2, config.destination, account.destination_user, os.path.join(workdir, "pass2"))
    args += ["--nofoldersizes", "--noreleasecheck", "--tmpdir", workdir,
             "--pidfile", os.path.join(workdir, "pid"), "--log",
             "--logdir", os.path.dirname(logfile), "--logfile", os.path.basename(logfile)]
    # Some servers rewrite size and subject when saving; Message-Id plus Date stays stable across runs.
    # Nothing here ever deletes a message on either side.
    args += ["--addheader", "--skipsize", "--useheader", "Message-Id", "--useheader", "Date"]
    for source, destination in sorted(mapping.items()):
        if "=" in source or "=" in destination:
            raise MigrationError("folder names with '=' are not supported: %r" % source)
        args += ["--f1f2", "%s=%s" % (source, destination)]
    if dry:
        args.append("--dry")
    return args


def copy(config, account, log_dir, dry=False):
    """Run imapsync once. Returns (exit code, summary dict, log file)."""
    if not shutil.which(config.imapsync):
        raise MigrationError("imapsync not found: install it or use the Docker image")
    source, destination, mapping = inspect(config, account)
    close((source, destination))
    os.makedirs(log_dir, mode=0o700, exist_ok=True)
    name = slug(account.key) + (".dry" if dry else "")
    logfile = os.path.join(log_dir, name + ".log")
    workdir = tempfile.mkdtemp(prefix="emig-")  # mode 700
    try:
        for file_name, password in (("pass1", account.source_password), ("pass2", account.destination_password)):
            fd = os.open(os.path.join(workdir, file_name), os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(password + "\n")
        args = command(config, account, mapping, workdir, logfile, dry)
        code, output = _execute(args)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if not os.path.exists(logfile):
        with open(logfile, "w", encoding="utf-8") as handle:
            handle.write(output)
    summary = {}
    for label, pattern in (("transferred", r"Messages transferred\s*:\s*(\d+)"),
                           ("would_transfer", r"could be (\d+)"),
                           ("errors", r"Detected (\d+) errors")):
        found = re.search(pattern, output)
        if found:
            summary[label] = int(found.group(1))
    return code, summary, logfile


def verify(config, account):
    """Compare message counts by (Message-Id, Date). Missing is an error, extra is only reported."""
    source, destination, mapping = inspect(config, account)
    try:
        groups = collections.OrderedDict()
        for origin, target in mapping.items():
            groups.setdefault(target, []).append(origin)
        result = {"source": 0, "destination": 0, "missing": 0, "extra": 0, "folders": []}
        for target, origins in groups.items():
            expected = collections.Counter()
            for origin in origins:
                found = imap.messages(source, origin)
                if found is None:
                    raise MigrationError("cannot open source folder %s" % origin)
                expected += found
            actual = imap.messages(destination, target) or collections.Counter()
            missing = sum((expected - actual).values())
            extra = sum((actual - expected).values())
            result["source"] += sum(expected.values())
            result["destination"] += sum(actual.values())
            result["missing"] += missing
            result["extra"] += extra
            if missing or extra:
                result["folders"].append(
                    {"source": origins, "destination": target, "missing": missing, "extra": extra})
        return result
    finally:
        close((source, destination))


def repair(config, account, dry=False):
    """Append to the destination what verify reports as missing, such as identical second copies of a message,
    which imapsync treats as one. Messages without Message-Id are left to imapsync (run --all), which adds one:
    appended as they are, a later run would copy them again. Returns (copied or to be copied, skipped)."""
    source, destination, mapping = inspect(config, account)
    try:
        groups = collections.OrderedDict()
        for origin, target in mapping.items():
            groups.setdefault(target, []).append(origin)
        copied = skipped = 0
        for target, origins in groups.items():
            present = imap.messages(destination, target) or collections.Counter()
            for origin in origins:
                found = imap.index(source, origin)
                if found is None:
                    raise MigrationError("cannot open source folder %s" % origin)
                for number, key in found:
                    if present[key] > 0:
                        present[key] -= 1
                        continue
                    if not key[0]:
                        skipped += 1
                        continue
                    if not dry:
                        imap.append_copy(source, destination, number, target)
                    copied += 1
        return copied, skipped
    finally:
        close((source, destination))
