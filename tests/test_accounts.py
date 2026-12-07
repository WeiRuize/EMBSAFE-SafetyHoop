import sqlite3
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from safetyhoop.accounts import Accounts, SESSION_SECONDS


class AccountTests(unittest.TestCase):
    def test_profile_and_session_survive_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "users.sqlite3"
            db = sqlite3.connect(path)
            db.row_factory = sqlite3.Row
            store = Accounts(db, "original password")
            self.assertIsNone(store.verify("viewer", "wrong"))
            self.assertIsNotNone(store.verify("viewer", "original password"))
            user = store.update("viewer", dict(display_name="测试用户", email="lab@example.test", organization="实验室"))
            self.assertEqual(user["display_name"], "测试用户")
            token = store.login("viewer")
            self.assertIsNone(store.session(token + "x"))
            self.assertNotIn("password_hash", store.session(token))
            db.close()
            db = sqlite3.connect(path)
            db.row_factory = sqlite3.Row
            store = Accounts(db, "ignored bootstrap password")
            self.assertEqual(store.session(token)["display_name"], "测试用户")
            with patch("safetyhoop.accounts.time.time", return_value=time.time() + SESSION_SECONDS + 1):
                self.assertIsNone(store.session(token))
            other = store.login("viewer")
            store.logout(other)
            self.assertIsNone(store.session(other))
            with self.assertRaises(ValueError):
                store.change_password("viewer", "incorrect", "new password is valid")
            store.change_password("viewer", "original password", "new password is valid")
            self.assertIsNone(store.session(token))
            self.assertIsNone(store.verify("viewer", "original password"))
            self.assertIsNotNone(store.verify("viewer", "new password is valid"))
            self.assertNotIn("new password", db.execute("SELECT password_hash FROM console_users").fetchone()[0])
            db.close()

    def test_failed_login_throttle(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        store = Accounts(db, "initial password")
        for _ in range(5):
            self.assertIsNone(store.verify("viewer", "wrong"))
        self.assertIsNone(store.verify("viewer", "initial password"))
        with patch("safetyhoop.accounts.time.time", return_value=time.time() + 31):
            self.assertIsNotNone(store.verify("viewer", "initial password"))
        db.close()

    def test_registration_duplicates_and_account_isolation(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        store = Accounts(db, "original password")
        a = store.register("researcher", "研究员", "secure password 123", "secure password 123")
        self.assertEqual(a["display_name"], "研究员")
        with self.assertRaises(ValueError):
            store.register("researcher", "覆盖旧账号", "replacement pass", "replacement pass")
        with self.assertRaises(ValueError):
            store.register("invalid-name", "name", "secure password 123", "secure password 123")
        with self.assertRaises(ValueError):
            store.register("new_user", "name", "secure password 123", "different")
        self.assertIsNotNone(store.verify("researcher", "secure password 123"))
        other = store.login("viewer")
        own = store.login("researcher")
        store.change_password("researcher", "secure password 123", "changed password 456")
        self.assertIsNone(store.session(own))
        self.assertEqual(store.session(other)["username"], "viewer")
        self.assertEqual(store.user("viewer")["display_name"], "viewer")
        db.close()
