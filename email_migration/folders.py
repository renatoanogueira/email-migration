"""Folder mapping. One function decides where each source folder goes; the copy and the verification both use it."""

import base64

# Special folder names applied by destination profile (top level only)
RENAMES = {"smartermail": {"trash": "Deleted Items", "sent": "Sent Items", "spam": "Junk E-Mail"}}
SPECIAL_FLAGS = ("\\sent", "\\trash", "\\junk", "\\drafts", "\\archive")


def encode_utf7(text):
    """IMAP modified UTF-7 (RFC 3501, section 5.1.3)."""
    out, pending = [], []

    def flush():
        if pending:
            raw = "".join(pending).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode().rstrip("=").replace("/", ",") + "-")
            del pending[:]

    for char in text:
        if 0x20 <= ord(char) <= 0x7E:
            flush()
            out.append("&-" if char == "&" else char)
        else:
            pending.append(char)
    flush()
    return "".join(out)


def map_folders(source, destination, profile, subfolder=""):
    """Return {source folder: destination folder}.

    source and destination are imap.Listing objects (folders with flags, separator and namespace prefix).
    A subfolder consolidates the whole mailbox under it: its INBOX messages go into the subfolder itself.
    Subfolder levels are written with "/" or with the destination separator.
    """
    by_flag = {}
    for name, flags in destination.folders:
        for flag in flags:
            if flag in SPECIAL_FLAGS:
                by_flag.setdefault(flag, name)

    base = []
    if subfolder:
        text = subfolder.replace("/", destination.separator)
        base = [encode_utf7(p.strip()) for p in text.split(destination.separator) if p.strip()]

    mapping = {}
    for name, flags in source.folders:
        if "\\noselect" in flags or "\\nonexistent" in flags:
            continue
        if name.upper() == "INBOX":
            mapping[name] = destination.join(base) if base else "INBOX"
            continue
        relative = name
        if source.prefix and relative.startswith(source.prefix):
            relative = relative[len(source.prefix):]
        parts = [p.rstrip() for p in relative.split(source.separator)]
        if source.separator != destination.separator:
            parts = [p.replace(destination.separator, "_") for p in parts]
        if not base and len(parts) == 1:
            renamed = RENAMES.get(profile, {}).get(parts[0].lower())
            if renamed:
                mapping[name] = destination.join([renamed])
                continue
            special = next((by_flag[f] for f in flags if f in by_flag), None)
            if special:
                mapping[name] = special
                continue
        mapping[name] = destination.join(base + parts)
    return mapping
