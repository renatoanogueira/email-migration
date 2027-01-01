"""Mailbox passwords: generate the destination ones, and change the source ones on cPanel."""

import csv
import json
import os
import secrets
import string
import urllib.parse
import urllib.request

from . import imap
from .config import save_accounts


class PasswordError(Exception):
    pass


def generate(length=24):
    alphabet = string.ascii_letters + string.digits
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.islower() for c in value) and any(c.isupper() for c in value) and any(c.isdigit() for c in value):
            return value + "!7"


def fill_destination(path, accounts, selected=None):
    """Create a password for every destination mailbox that has none. Rows of the same mailbox share it."""
    known = {a.destination_user: a.destination_password for a in accounts if a.destination_password}
    created = []
    wanted = {a.destination_user for a in (accounts if selected is None else selected)}
    for account in accounts:
        if not account.destination_password and account.destination_user in wanted:
            if account.destination_user not in known:
                known[account.destination_user] = generate()
                created.append(account.destination_user)
            account.destination_password = known[account.destination_user]
    save_accounts(path, accounts)
    return created


class CPanel:
    """passwd_pop through a cPanel API token, or through WHM (reseller) acting on a cPanel account.

    Environment: CPANEL_URL (https://host:2083) + CPANEL_USER + CPANEL_TOKEN, or
    WHM_URL (https://host:2087) + WHM_USER + WHM_TOKEN with cpanel_user in the [source] section.
    """

    def __init__(self, server, environ=os.environ):
        if environ.get("WHM_TOKEN"):
            self.mode, prefix = "whm", "WHM"
            self.account = server.cpanel_user
            if not self.account:
                raise PasswordError("set cpanel_user in the [source] section to use WHM")
        elif environ.get("CPANEL_TOKEN"):
            self.mode, prefix = "cpanel", "CPANEL"
        else:
            raise PasswordError("set CPANEL_URL, CPANEL_USER and CPANEL_TOKEN (or the WHM_ equivalents)")
        self.url = environ.get(prefix + "_URL", "").rstrip("/")
        self.user = environ.get(prefix + "_USER", "")
        self.token = environ.get(prefix + "_TOKEN", "")
        if not self.url.startswith("https://") or not self.user:
            raise PasswordError("%s_URL (https://...) and %s_USER are required" % (prefix, prefix))

    def set_password(self, address, password):
        local, _, domain = address.partition("@")
        if not domain:
            raise PasswordError("%s is not a full e-mail address" % address)
        data = {"email": local, "domain": domain, "password": password}
        if self.mode == "whm":
            path = "/json-api/uapi_cpanel"
            data.update({"api.version": "1", "cpanel.user": self.account,
                         "cpanel.module": "Email", "cpanel.function": "passwd_pop"})
            authorization = "whm %s:%s" % (self.user, self.token)
        else:
            path = "/execute/Email/passwd_pop"
            authorization = "cpanel %s:%s" % (self.user, self.token)
        request = urllib.request.Request(  # POST: the password never goes in the URL
            self.url + path, data=urllib.parse.urlencode(data).encode(), headers={"Authorization": authorization})
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.load(response)
        result = body.get("data", {}).get("uapi", {}) if self.mode == "whm" else body
        if result.get("status") != 1:
            raise PasswordError("cPanel refused: %s" % (result.get("errors") or body.get("metadata", {}).get("reason")))


def can_login(server, user, password):
    try:
        imap.connect(server, user, password).logout()
        return True
    except Exception:
        return False


def keep_previous(path, user, password):
    fd = os.open(path + ".previous", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerow([user, password])


def record(state, rows, event):
    for account in rows:
        state.update(account.key, event)


def rotate_source(config, path, accounts, state, api, selected, echo=print):
    """Set a new password on each source mailbox, only after its destination login works.

    The new password is saved in the CSV before the call, so it can never be lost.
    Returns the number of failures.
    """
    failures = 0
    users = []
    for account in selected:
        if account.source_user not in users:
            users.append(account.source_user)
    for user in users:
        rows = [a for a in accounts if a.source_user == user]
        if any(state.get(a.key).get("source_password_changed") and a.source_password for a in rows):
            echo("%s: already changed, skipped" % user)
            continue
        if not all(can_login(config.destination, a.destination_user, a.destination_password) for a in rows):
            record(state, rows, "source password not changed: destination login fails")
            echo("%s: destination login fails, source password NOT changed" % user)
            failures += 1
            continue
        previous = [a.source_password for a in rows]
        old = next((p for p in previous if p), "")
        if old:
            keep_previous(path, user, old)  # survives an interruption in the middle of the change
        new = generate()
        for account in rows:
            account.source_password = new
        save_accounts(path, accounts)
        record(state, rows, "source password change requested")
        error = None
        try:
            api.set_password(user, new)
        except Exception as exc:
            error = str(exc)
        if can_login(config.source, user, new):
            for account in rows:
                state.update(account.key, "source password changed", source_password_changed=True)
            echo("%s: source password changed" % user)
            continue
        failures += 1
        # restore only when the API call failed AND the old password is proven to still work: after an accepted
        # change the old one may keep logging in for a while (authentication cache)
        if error and old and can_login(config.source, user, old):
            for account, value in zip(rows, previous):
                account.source_password = value
            save_accounts(path, accounts)
            record(state, rows, "source password not changed")
            echo("%s: not changed: %s" % (user, error))
        else:
            record(state, rows, "source password change uncertain")
            echo("%s: UNCERTAIN, the new password does not log in yet; it is kept in %s%s%s"
                 % (user, path, ", the old one in %s.previous" % path if old else "",
                    " (%s)" % error if error else ""))
    return failures
