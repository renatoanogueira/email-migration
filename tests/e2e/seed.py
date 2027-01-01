"""Fills the throwaway test mailboxes. Runs inside the tool container."""
import imaplib
import ssl
import sys

sys.path.insert(0, "/opt/app")
from email_migration.folders import encode_utf7  # noqa: E402
from email_migration.imap import quote  # noqa: E402

PASSWORDS = {"ana": "pw 1 \"q\" $x;=|,'\\z", "bob": "Bob-pass-1", "sup": "Sup-pass-1", "multi": "Multi-pass-1",
             "big": "Big-pass-1"}


def message(mid, date, subject):
    head = "Message-Id: <%s@a.test>\r\n" % mid if mid else ""
    return ("%sDate: Mon, %s 2026 10:00:00 +0000\r\nSubject: %s\r\nFrom: x@a.test\r\nTo: y@a.test\r\n"
            "Received: from a by b; Mon, %s 2026 10:00:00 +0000\r\n\r\nbody of %s\r\n"
            % (head, date, subject, date, subject)).encode()


def box(user, folders):
    client = imaplib.IMAP4_SSL("srv-a", 31993, ssl_context=ssl.create_default_context())
    client.login(user + "@a.test", PASSWORDS[user])
    for folder, items in folders.items():
        name = encode_utf7(folder)
        if name != "INBOX":
            client.create(quote(name))
        for item in items:
            status, data = client.append(quote(name), None, None, item)
            assert status == "OK", (folder, data)
    client.logout()


box("ana", {
    "INBOX": [message("1", "5 Jan", "one"), message(None, "6 Jan", "no id"),
              message("dup", "7 Jan", "same id A"), message("dup", "8 Jan", "same id B"),
              message("twin", "9 Jan", "twin"), message("twin", "9 Jan", "twin")],
    "INBOX.Sent": [message("s1", "5 Jan", "sent")],
    "INBOX.Sent Items": [message("s1", "5 Jan", "sent"), message("s2", "6 Jan", "outlook sent")],
    "INBOX.Trash": [message("t1", "5 Jan", "trash")],
    "INBOX.spam": [message("j1", "5 Jan", "junk")],
    "INBOX.Orçamento & Cia": [message("o1", "5 Jan", "accent")],
    "INBOX.a.b c": [message("n1", "5 Jan", "nested")],
    "INBOX.Empty": [],
})
for name in ("bob", "sup", "multi"):
    box(name, {"INBOX": [message(name + "1", "5 Jan", name)], "INBOX.Sent": [message(name + "2", "6 Jan", name)]})
box("big", {"INBOX": [message("big%d" % i, "5 Jan", "n%d" % i) for i in range(6000)]})
print("seeded")
