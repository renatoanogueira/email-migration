"""Small IMAP helpers on top of imaplib (read only)."""

import collections
import imaplib
import re
import ssl

imaplib._MAXLINE = 20_000_000  # large mailboxes return very long SEARCH lines


class Listing:
    def __init__(self, folders, separator, prefix):
        self.folders = folders  # [(name, [lowercase flags])]
        self.separator = separator
        self.prefix = prefix

    def join(self, parts):
        if len(parts) == 1 and parts[0].upper() == "INBOX":
            return "INBOX"
        return self.prefix + self.separator.join(parts)


def connect(server, user, password):
    context = ssl.create_default_context()
    if not server.verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if server.security == "ssl":
        client = imaplib.IMAP4_SSL(server.host, server.port, ssl_context=context, timeout=60)
    else:
        client = imaplib.IMAP4(server.host, server.port, timeout=60)
        client.starttls(context)
    client.sock.settimeout(180)
    try:
        client.login(user, password)
    except UnicodeEncodeError:
        client.shutdown()
        raise imaplib.IMAP4.error("password or user has non-ASCII characters, which IMAP LOGIN does not accept")
    except Exception:
        client.shutdown()
        raise
    return client


def quote(name):
    return '"%s"' % name.replace("\\", "\\\\").replace('"', '\\"')


def _unquote(text):
    if len(text) > 1 and text[0] == '"' and text[-1] == '"':
        return re.sub(r"\\(.)", r"\1", text[1:-1])
    return text


def listing(client):
    status, lines = client.list()
    if status != "OK":
        raise imaplib.IMAP4.error("LIST failed")
    folders, separator = [], "/"
    for line in lines:
        literal = None
        if isinstance(line, tuple):  # folder name sent as a literal
            line, literal = line[0], line[1]
        if not line:
            continue
        match = re.match(r'\((.*?)\) ("(?:\\.|.)"|NIL) ?(.*)$', line.decode("ascii", "replace"))
        if not match:
            continue
        name = literal.decode("ascii", "replace") if literal is not None else _unquote(match.group(3))
        if match.group(2) != "NIL":
            separator = _unquote(match.group(2))
        folders.append((name, match.group(1).lower().split()))
    prefix = ""
    try:
        status, data = client.namespace()
        found = re.match(r'\(\("((?:\\.|[^"])*)" ', data[0].decode()) if status == "OK" else None
        if found:
            prefix = found.group(1)
    except (imaplib.IMAP4.error, AttributeError, IndexError):
        pass
    return Listing(folders, separator, prefix)


def messages(client, folder):
    """Counter of (Message-Id, Date) of a folder; None when the folder does not exist."""
    found = index(client, folder)
    return None if found is None else collections.Counter(key for _, key in found)


def index(client, folder):
    """[(sequence number, (Message-Id, Date))] of a folder; None when the folder does not exist."""
    status, data = client.select(quote(folder), readonly=True)
    if status != "OK":
        return None
    result = []
    total = int(data[0])
    for start in range(1, total + 1, 500):
        status, parts = client.fetch(
            "%d:%d" % (start, min(start + 499, total)), "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID DATE)])")
        if status != "OK":
            raise imaplib.IMAP4.error("FETCH failed in %s" % folder)
        for part in parts:
            if not isinstance(part, tuple):
                continue
            text = re.sub(r"\r?\n[ \t]+", " ", part[1].decode("utf-8", "replace"))
            fields = {}
            for line in text.splitlines():
                name, found, value = line.partition(":")
                if found:
                    fields.setdefault(name.strip().lower(), " ".join(value.split()).lower())
            message_id = fields.get("message-id", "")
            if message_id.endswith("@imapsync>"):  # added by --addheader
                message_id = ""
            result.append((int(part[0].split()[0]), (message_id, fields.get("date", ""))))
    return result


def append_copy(source, destination, number, target):
    """Copy one message of the selected source folder into target, keeping flags and internal date."""
    status, parts = source.fetch(str(number), "(FLAGS INTERNALDATE BODY.PEEK[])")
    body = next((p for p in parts if isinstance(p, tuple)), None)
    if status != "OK" or body is None:
        raise imaplib.IMAP4.error("cannot read message %d" % number)
    meta = b" ".join(p[0] if isinstance(p, tuple) else p for p in parts).decode("ascii", "replace")
    flags = re.search(r"FLAGS \((.*?)\)", meta)
    flags = " ".join(f for f in flags.group(1).split() if f.lower() != "\\recent") if flags else ""
    date = re.search(r'INTERNALDATE "([^"]+)"', meta)
    status, data = destination.append(
        quote(target), "(%s)" % flags, '"%s"' % date.group(1) if date else None, body[1])
    if status != "OK":
        raise imaplib.IMAP4.error("APPEND to %s refused: %s" % (target, data))


def quota_kb(client):
    """(used, limit) in KB, or None when the server does not report it."""
    try:
        status, data = client.getquotaroot("INBOX")
        found = re.search(r"STORAGE (\d+) (\d+)", str(data))
        return (int(found.group(1)), int(found.group(2))) if found else None
    except (imaplib.IMAP4.error, OSError, ValueError):
        return None
