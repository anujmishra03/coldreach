import csv
import json
import os
import smtplib

# Import module under test
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import send_emails as se

SENDER_ARGS = ["--sender", "sender@example.com"]


class PasswordTests(unittest.TestCase):
    def test_15_char_password_passes_local_validation(self):
        pw = "abcde12345fghij"  # 15 chars
        self.assertEqual(len(pw), 15)
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": pw}, clear=False):
            # Ensure MIN_PASSWORD_LENGTH doesn't interfere
            os.environ.pop("MIN_PASSWORD_LENGTH", None)
            loaded = se.load_password("GMAIL_APP_PASSWORD")
        self.assertEqual(loaded, pw)
        self.assertEqual(len(loaded), 15)

    def test_16_char_password_passes_local_validation(self):
        pw = "abcdefghijklmnop"  # 16 chars
        self.assertEqual(len(pw), 16)
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": pw}, clear=False):
            os.environ.pop("MIN_PASSWORD_LENGTH", None)
            loaded = se.load_password("GMAIL_APP_PASSWORD")
        self.assertEqual(loaded, pw)

    def test_missing_password_fails_safely(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GMAIL_APP_PASSWORD", None)
            with self.assertRaises(se.ConfigError) as ctx:
                se.load_password("GMAIL_APP_PASSWORD")
        self.assertIn("missing", str(ctx.exception).lower())
        # Must not leak any secret
        self.assertNotIn("abc", str(ctx.exception))

    def test_password_not_truncated(self):
        # 15 chars with spaces that should be removed but no chars truncated
        raw = "abcd efgh ijkl mno"  # spaces between groups, 15 letters
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": raw}, clear=False):
            os.environ.pop("MIN_PASSWORD_LENGTH", None)
            loaded = se.load_password("GMAIL_APP_PASSWORD")
        self.assertEqual(loaded, "abcdefghijklmno")
        self.assertEqual(len(loaded), 15)
        # Ensure no truncation/padding
        self.assertFalse(loaded.endswith("x"))
        self.assertFalse(len(loaded) == 16)

    def test_password_spaces_stripped_but_not_truncated(self):
        # A 20-char password should remain 20 chars after space removal
        raw = "abcd efgh ijkl mnop qrst"  # 20 letters
        expected = "abcdefghijklmnopqrst"
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": raw}, clear=False):
            loaded = se.load_password("GMAIL_APP_PASSWORD")
        self.assertEqual(loaded, expected)
        self.assertEqual(len(loaded), 20)

    def test_short_password_rejected(self):
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "short14chars!!"}, clear=False):
            os.environ.pop("MIN_PASSWORD_LENGTH", None)
            # 14 chars
            with self.assertRaises(se.ConfigError) as ctx:
                se.load_password("GMAIL_APP_PASSWORD")
        self.assertIn("too short", str(ctx.exception).lower())

    def test_min_password_length_configurable(self):
        # Allow 10-char minimum via env
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "1234567890", "MIN_PASSWORD_LENGTH": "10"}, clear=False):
            loaded = se.load_password("GMAIL_APP_PASSWORD")
        self.assertEqual(loaded, "1234567890")

    def test_empty_password_rejected(self):
        with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "   "}, clear=False):
            with self.assertRaises(se.ConfigError):
                se.load_password("GMAIL_APP_PASSWORD")

    def test_password_metadata_does_not_leak(self):
        meta = se.password_metadata("supersecret15ch")
        self.assertNotIn("supersecret15ch", meta)
        self.assertIn("15", meta)


class SMTPSafetyTests(unittest.TestCase):
    def make_csv(self, tmp: Path, rows):
        p = tmp / "emails.csv"
        with p.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["company", "to_email", "subject", "body", "status"])
            w.writeheader()
            w.writerows(rows)
        return p

    def make_resume(self, tmp: Path):
        p = tmp / "resume.pdf"
        p.write_bytes(b"%PDF-1.4 fake")
        return p

    def base_row(self, i=1, status="pending"):
        return {
            "company": f"Co{i}",
            "to_email": f"user{i}@example.com",
            "subject": f"Subject {i}",
            "body": f"Hello {i}",
            "status": status,
        }

    def test_smtp_auth_error_handled(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row()])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"

            class FakeSMTP:
                def __init__(self, *a, **k):
                    pass
                def ehlo(self):
                    return None
                def starttls(self, context=None):
                    return None
                def login(self, user, pw):
                    raise smtplib.SMTPAuthenticationError(535, b"5.7.8 BadCredentials")
                def quit(self):
                    return None
                def close(self):
                    return None

            with mock.patch("send_emails.smtplib.SMTP", FakeSMTP):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "1",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--smtp-mode", "starttls",
                    ])
            self.assertEqual(rc, 1)
            st = json.loads(state.read_text())
            # Should not be marked sent
            self.assertNotEqual(st.get("user1@example.com", {}).get("status"), "sent")
            # No password in state
            self.assertNotIn("123456789012345", state.read_text())

    def test_smtp_success_with_mocked_credentials(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row(1), self.base_row(2)])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            sent_messages = []

            class FakeSMTP:
                def __init__(self, *a, **k):
                    self.logged_in = False
                def ehlo(self):
                    return None
                def starttls(self, context=None):
                    return None
                def login(self, user, pw):
                    # verify the full password is passed unchanged
                    self.logged_in = True
                    self.pw = pw
                    return (235, b"OK")
                def send_message(self, msg):
                    if not self.logged_in:
                        raise RuntimeError("not logged in")
                    sent_messages.append(msg["To"])
                def quit(self):
                    return None
                def close(self):
                    return None

            fake = FakeSMTP()
            # Patch SMTP to return same instance
            with mock.patch("send_emails.smtplib.SMTP", return_value=fake):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "2",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--delay-min", "0", "--delay-max", "0",
                    ])
            self.assertEqual(rc, 0)
            self.assertEqual(sent_messages, ["user1@example.com", "user2@example.com"])
            # verify full password passed through
            self.assertEqual(fake.pw, "123456789012345")
            st = json.loads(state.read_text())
            self.assertEqual(st["user1@example.com"]["status"], "sent")
            self.assertEqual(st["user2@example.com"]["status"], "sent")

    def test_dry_run_does_not_send(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row()])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"

            class FakeSMTP:
                def __init__(self, *a, **k):
                    raise AssertionError("SMTP should not be constructed in dry-run")
            with mock.patch("send_emails.smtplib.SMTP", FakeSMTP):
                # No password set - dry run should still work
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("GMAIL_APP_PASSWORD", None)
                    rc = se.main(SENDER_ARGS + [
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                    ])
            self.assertEqual(rc, 0)
            # state should not mark as sent
            if state.exists():
                st = json.loads(state.read_text())
                self.assertNotEqual(st.get("user1@example.com", {}).get("status"), "sent")

    def test_duplicate_emails_prevented(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # duplicate recipient in CSV
            rows = [self.base_row(1), self.base_row(1)]  # same email
            rows[1]["company"] = "Co1b"
            csvp = self.make_csv(tmp, rows)
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            sent_messages = []

            class FakeSMTP:
                def __init__(self, *a, **k): pass
                def ehlo(self): return None
                def starttls(self, context=None): return None
                def login(self, user, pw): return (235, b"OK")
                def send_message(self, msg): sent_messages.append(msg["To"])
                def quit(self): return None
                def close(self): return None

            with mock.patch("send_emails.smtplib.SMTP", return_value=FakeSMTP()):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "10",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--delay-min", "0", "--delay-max", "0",
                    ])
            self.assertEqual(rc, 0)
            self.assertEqual(sent_messages, ["user1@example.com"])  # only once

    def test_previously_sent_not_resent(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row(1), self.base_row(2)])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            # Pre-mark user1 as sent
            state.write_text(json.dumps({"user1@example.com": {"status": "sent", "sent_at": "2026-01-01T00:00:00Z"}}))
            sent_messages = []

            class FakeSMTP:
                def __init__(self, *a, **k): pass
                def ehlo(self): return None
                def starttls(self, context=None): return None
                def login(self, user, pw): return (235, b"OK")
                def send_message(self, msg): sent_messages.append(msg["To"])
                def quit(self): return None
                def close(self): return None

            with mock.patch("send_emails.smtplib.SMTP", return_value=FakeSMTP()):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "10",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--delay-min", "0", "--delay-max", "0",
                    ])
            self.assertEqual(rc, 0)
            self.assertEqual(sent_messages, ["user2@example.com"])

    def test_sending_limit_respected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rows = [self.base_row(i) for i in range(1, 6)]
            csvp = self.make_csv(tmp, rows)
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            sent_messages = []

            class FakeSMTP:
                def __init__(self, *a, **k): pass
                def ehlo(self): return None
                def starttls(self, context=None): return None
                def login(self, user, pw): return (235, b"OK")
                def send_message(self, msg): sent_messages.append(msg["To"])
                def quit(self): return None
                def close(self): return None

            with mock.patch("send_emails.smtplib.SMTP", return_value=FakeSMTP()):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "2",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--delay-min", "0", "--delay-max", "0",
                    ])
            self.assertEqual(rc, 0)
            self.assertEqual(len(sent_messages), 2)

    def test_hard_cap_prevents_mass_send(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row()])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            rc = se.main(SENDER_ARGS + [
                "--send", "--limit", "51",
                "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
            ])
            self.assertEqual(rc, 2)

    def test_15_char_password_passed_to_smtp_login_unchanged(self):
        # Critical: 15-char password must be passed through unchanged (no truncation/padding).
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row()])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            captured = {}

            class FakeSMTP:
                def __init__(self, *a, **k): pass
                def ehlo(self): return None
                def starttls(self, context=None): return None
                def login(self, user, pw):
                    captured["pw"] = pw
                    return (235, b"OK")
                def send_message(self, msg): pass
                def quit(self): return None
                def close(self): return None

            pw15 = "ABCDEFGHIJKLMNO"  # exactly 15
            self.assertEqual(len(pw15), 15)
            with mock.patch("send_emails.smtplib.SMTP", return_value=FakeSMTP()):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": pw15}, clear=False):
                    os.environ.pop("MIN_PASSWORD_LENGTH", None)
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "1",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                        "--delay-min", "0", "--delay-max", "0",
                    ])
            self.assertEqual(rc, 0)
            self.assertEqual(captured["pw"], pw15)
            self.assertEqual(len(captured["pw"]), 15)

    def test_auth_failure_stops_immediately_no_retry(self):
        # Even if multiple rows, auth failure at connect should stop before sending.
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            csvp = self.make_csv(tmp, [self.base_row(1), self.base_row(2)])
            resume = self.make_resume(tmp)
            state = tmp / "state.json"
            login_calls = []

            class FakeSMTP:
                def __init__(self, *a, **k): pass
                def ehlo(self): return None
                def starttls(self, context=None): return None
                def login(self, user, pw):
                    login_calls.append(1)
                    raise smtplib.SMTPAuthenticationError(535, b"BadCredentials")
                def send_message(self, msg): raise AssertionError("should not send")
                def quit(self): return None
                def close(self): return None

            with mock.patch("send_emails.smtplib.SMTP", return_value=FakeSMTP()):
                with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "123456789012345"}, clear=False):
                    rc = se.main(SENDER_ARGS + [
                        "--send", "--limit", "2",
                        "--csv", str(csvp), "--state", str(state), "--resume", str(resume),
                    ])
            self.assertEqual(rc, 1)
            self.assertEqual(len(login_calls), 1)  # no retry hammering


class CSVIntegrityTests(unittest.TestCase):
    def test_all_51_emails_preserved(self):
        csv_path = Path(__file__).resolve().parents[1] / "legacy" / "emails.csv"
        with csv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 51)
        # required fields present and non-empty
        for r in rows:
            self.assertTrue(r["company"].strip())
            self.assertTrue(r["to_email"].strip())
            self.assertTrue(r["subject"].strip())
            self.assertTrue(r["body"].strip())
            self.assertIn("@", r["to_email"])
        # no duplicates
        emails = [r["to_email"].strip().lower() for r in rows]
        self.assertEqual(len(emails), len(set(emails)))

    def test_no_placeholder_tokens(self):
        csv_path = Path(__file__).resolve().parents[1] / "legacy" / "emails.csv"
        with csv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            body = r["body"]
            self.assertNotIn("(add link)", body)
            self.assertNotIn("{greet}", body)
            self.assertNotIn("{company}", body)
            self.assertNotIn("{sub}", body)
            self.assertNotIn("TODO", body)


if __name__ == "__main__":
    unittest.main()
