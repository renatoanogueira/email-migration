"""Persistent state per account and append-only audit trail. Neither ever receives a password."""

import contextlib
import datetime
import json
import os
import threading

PENDING, RUNNING, ERROR, COPIED, VERIFIED = "pending", "running", "error", "copied", "verified"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class State:
    def __init__(self, directory):
        self.directory = directory
        os.makedirs(directory, mode=0o700, exist_ok=True)
        self.path = os.path.join(directory, "state.json")
        self.audit_path = os.path.join(directory, "audit.jsonl")
        self._mutex = threading.Lock()
        self.data = {}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as handle:
                self.data = json.load(handle)

    def get(self, key):
        return self.data.get(key, {"status": PENDING})

    def update(self, key, event, **values):
        with self._mutex:
            entry = self.data.setdefault(key, {"status": PENDING})
            entry.update(values, updated=now())
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, indent=2, sort_keys=True)
            os.replace(temp, self.path)
            with open(self.audit_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(dict(values, time=now(), account=key, event=event)) + "\n")

    @contextlib.contextmanager
    def lock(self):
        """Only one command that writes may run on a state directory at a time."""
        handle = open(os.path.join(self.directory, "lock"), "w")
        try:
            try:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except ImportError:
                pass
            except OSError:
                raise RuntimeError("another migration is running on %s" % self.directory)
            # what another process saved before we got the lock
            if os.path.exists(self.path):
                with open(self.path, encoding="utf-8") as saved:
                    self.data = json.load(saved)
            yield
        finally:
            handle.close()
