"""Configuration file (INI) and account list (CSV)."""

import configparser
import csv
import os
import stat
from dataclasses import dataclass

FIELDS = ["source_user", "source_password", "destination_user", "destination_password", "destination_folder"]
PROFILES = ("generic", "cpanel", "smartermail")


class ConfigError(Exception):
    pass


@dataclass
class Server:
    host: str
    port: int
    security: str  # "ssl" or "starttls"
    profile: str
    verify_tls: bool
    cpanel_user: str = ""


@dataclass
class Config:
    source: Server
    destination: Server
    jobs: int
    state_dir: str
    imapsync: str


@dataclass
class Account:
    source_user: str
    source_password: str
    destination_user: str
    destination_password: str
    destination_folder: str = ""

    @property
    def key(self):
        suffix = ":" + self.destination_folder if self.destination_folder else ""
        return "%s>%s%s" % (self.source_user, self.destination_user, suffix)


def _server(parser, section):
    if not parser.has_section(section):
        raise ConfigError("missing section [%s]" % section)
    s = parser[section]
    host = s.get("host", "").strip()
    if not host:
        raise ConfigError("[%s] host is required" % section)
    try:
        port = s.getint("port", 993)
        verify = s.getboolean("verify_tls", True)
    except ValueError as exc:
        raise ConfigError("[%s] %s" % (section, exc))
    security = s.get("security", "starttls" if port == 143 else "ssl").strip().lower()
    if security not in ("ssl", "starttls"):
        raise ConfigError("[%s] security must be ssl or starttls" % section)
    profile = s.get("profile", "generic").strip().lower()
    if profile not in PROFILES:
        raise ConfigError("[%s] profile must be one of: %s" % (section, ", ".join(PROFILES)))
    return Server(host, port, security, profile, verify, s.get("cpanel_user", "").strip())


def load_config(path):
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    try:
        with open(path, encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, configparser.Error) as exc:
        raise ConfigError("cannot read %s: %s" % (path, exc))
    options = parser["options"] if parser.has_section("options") else {}
    base = os.path.dirname(os.path.abspath(path))
    state_dir = os.path.expanduser(options.get("state_dir", "state"))
    try:
        jobs = max(1, int(options.get("jobs", 4)))
    except ValueError:
        raise ConfigError("[options] jobs must be a number")
    return Config(
        source=_server(parser, "source"),
        destination=_server(parser, "destination"),
        jobs=jobs,
        state_dir=os.path.join(base, state_dir),
        imapsync=options.get("imapsync", "imapsync"),
    )


def load_accounts(path):
    """Read the CSV. Refuses a file that other users of the machine can read."""
    try:
        if os.name == "posix" and stat.S_IMODE(os.stat(path).st_mode) & 0o077:
            raise ConfigError("%s holds passwords: run 'chmod 600 %s'" % (path, path))
        with open(path, newline="", encoding="utf-8-sig") as handle:
            lines = [line for line in handle if line.strip() and not line.lstrip().startswith("#")]
    except OSError as exc:
        raise ConfigError("cannot read %s: %s" % (path, exc))
    reader = csv.DictReader(lines)
    missing = [f for f in FIELDS[:4] if f not in (reader.fieldnames or [])]
    if missing:
        raise ConfigError("%s: missing columns: %s" % (path, ", ".join(missing)))
    accounts, seen = [], set()
    for number, row in enumerate(reader, 1):
        values = {f: (row.get(f) or "") for f in FIELDS}
        for name in ("source_user", "destination_user", "destination_folder"):
            values[name] = values[name].strip()
        if not values["source_user"] or not values["destination_user"]:
            raise ConfigError("%s, row %d: source_user and destination_user are required" % (path, number))
        account = Account(**values)
        if account.key in seen:
            raise ConfigError("%s, row %d: duplicated account %s" % (path, number, account.key))
        seen.add(account.key)
        accounts.append(account)
    if not accounts:
        raise ConfigError("%s has no accounts" % path)
    return accounts


def save_accounts(path, accounts):
    """Rewrite the CSV atomically, mode 600."""
    temp = path + ".tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        for account in accounts:
            writer.writerow([getattr(account, f) for f in FIELDS])
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)
