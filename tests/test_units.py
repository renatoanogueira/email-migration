import io
import json
import os
import tempfile
import unittest
from unittest import mock

from email_migration import passwords
from email_migration.config import Account, Config, ConfigError, Server, load_accounts, save_accounts
from email_migration.folders import encode_utf7, map_folders
from email_migration.imap import Listing
from email_migration.state import State

SERVER = Server("host.example", 993, "ssl", "cpanel", True, "acct")


def reply(body):
    return mock.patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode()))


class Folders(unittest.TestCase):
    def test_utf7(self):
        self.assertEqual(encode_utf7("Orçamento & Cia"), "Or&AOc-amento &- Cia")

    def test_smartermail(self):
        source = Listing([("INBOX", []), ("INBOX.Sent", []), ("INBOX.x/y .z", []), ("INBOX.box", ["\\noselect"])],
                         ".", "INBOX.")
        result = map_folders(source, Listing([], "/", ""), "smartermail")
        self.assertEqual(result, {"INBOX": "INBOX", "INBOX.Sent": "Sent Items", "INBOX.x/y .z": "x_y/z"})

    def test_subfolder_into_cpanel(self):
        source = Listing([("INBOX", []), ("Sent", ["\\sent"])], "/", "")
        result = map_folders(source, Listing([], ".", "INBOX."), "cpanel", "old/john")
        self.assertEqual(result, {"INBOX": "INBOX.old.john", "Sent": "INBOX.old.john.Sent"})

    def test_special_use_flag(self):
        source = Listing([("Gesendet", ["\\sent"])], "/", "")
        target = Listing([("Sent", ["\\sent"])], "/", "")
        self.assertEqual(map_folders(source, target, "generic"), {"Gesendet": "Sent"})


class Files(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp.name, "accounts.csv")
        self.addCleanup(self.temp.cleanup)

    def test_round_trip_and_permissions(self):
        account = Account("a@x.example", 'p ",;|$', "a@y.example", "q")
        save_accounts(self.path, [account])
        self.assertEqual(load_accounts(self.path), [account])
        os.chmod(self.path, 0o644)
        self.assertRaises(ConfigError, load_accounts, self.path)

    def test_save_keeps_comments_and_extra_columns(self):
        with open(self.path, "w") as handle:
            handle.write("source_user,source_password,destination_user,destination_password,notes\n"
                         "# later@x,pw,later@y,pw,\n" "a@x,,a@y,,keep me\n" "b@x,,b@y,,\n")
        os.chmod(self.path, 0o600)
        rows = load_accounts(self.path)
        passwords.fill_destination(self.path, rows, [rows[0]])
        with open(self.path) as handle:
            text = handle.read()
        self.assertIn("# later@x,pw,later@y,pw,", text)
        self.assertIn("keep me", text)
        again = load_accounts(self.path)
        self.assertTrue(again[0].destination_password)
        self.assertEqual(again[1].destination_password, "")

    def test_generate_shares_password_per_mailbox(self):
        rows = [Account("a@x", "", "t@y", "", "a"), Account("b@x", "", "t@y", "", "b")]
        self.assertEqual(passwords.fill_destination(self.path, rows), ["t@y"])
        self.assertEqual(rows[0].destination_password, rows[1].destination_password)
        self.assertGreaterEqual(len(rows[0].destination_password), 20)


class CPanelApi(unittest.TestCase):
    ENV = {"WHM_URL": "https://h.example:2087", "WHM_USER": "reseller", "WHM_TOKEN": "t"}

    def test_password_goes_in_the_body(self):
        with reply({"data": {"uapi": {"status": 1}}}) as call:
            passwords.CPanel(SERVER, self.ENV).set_password("john@x.example", "S3cret")
        request = call.call_args[0][0]
        self.assertEqual(request.get_method(), "POST")
        self.assertNotIn("S3cret", request.full_url)
        self.assertIn(b"password=S3cret", request.data)

    def test_refusal_and_plain_http(self):
        env = {"CPANEL_URL": "https://h.example:2083", "CPANEL_USER": "u", "CPANEL_TOKEN": "t"}
        with reply({"status": 0, "errors": ["weak"]}):
            self.assertRaises(passwords.PasswordError,
                              passwords.CPanel(SERVER, env).set_password, "john@x.example", "x")
        env["CPANEL_URL"] = "http://h.example"
        self.assertRaises(passwords.PasswordError, passwords.CPanel, SERVER, env)


class Rotation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "accounts.csv")
        self.state = State(os.path.join(self.temp.name, "state"))
        self.account = Account("a@x.example", "old", "a@y.example", "dst")
        self.config = Config(SERVER, SERVER, 1, "", "imapsync")
        self.api = mock.Mock()

    def rotate(self, *logins):
        with mock.patch.object(passwords, "can_login", side_effect=logins):
            return passwords.rotate_source(self.config, self.path, [self.account], self.state, self.api,
                                           [self.account], echo=lambda _: None)

    def test_not_changed_when_destination_login_fails(self):
        self.assertEqual(self.rotate(False), 1)
        self.api.set_password.assert_not_called()
        self.assertEqual(self.account.source_password, "old")

    def test_saved_before_the_api_call(self):
        seen = []
        self.api.set_password.side_effect = lambda user, new: seen.append(load_accounts(self.path)[0].source_password)
        self.assertEqual(self.rotate(True, True), 0)
        self.assertEqual(seen, [self.account.source_password])
        self.assertTrue(self.state.get(self.account.key)["source_password_changed"])

    def test_restored_only_when_the_old_password_still_works(self):
        self.api.set_password.side_effect = OSError("down")
        self.assertEqual(self.rotate(True, False, True), 1)
        self.assertEqual(load_accounts(self.path)[0].source_password, "old")

    def test_new_password_kept_when_the_outcome_is_unknown(self):
        self.api.set_password.side_effect = OSError("timeout")
        self.assertEqual(self.rotate(True, False, False), 1)
        self.assertNotEqual(load_accounts(self.path)[0].source_password, "old")
        with open(self.state.audit_path) as audit:
            text = audit.read()
        self.assertIn("uncertain", text)
        self.assertNotIn(self.account.source_password, text)

    def test_accepted_change_is_never_reverted(self):
        self.assertEqual(self.rotate(True, False, True), 1)
        self.assertNotEqual(load_accounts(self.path)[0].source_password, "old")
        with open(self.path + ".previous") as backup:
            self.assertIn("old", backup.read())

    def test_changes_again_after_clean(self):
        self.state.update(self.account.key, "x", source_password_changed=True)
        self.account.source_password = ""
        self.assertEqual(self.rotate(True, True), 0)
        self.api.set_password.assert_called_once()


if __name__ == "__main__":
    unittest.main()
