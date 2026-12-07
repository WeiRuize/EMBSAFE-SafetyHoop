"""Persistent console profiles and revocable seven-day login sessions."""
import re
import sqlite3
import hashlib
import secrets
import time

SESSION_SECONDS = 7 * 24 * 60 * 60


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return salt + ":" + digest


def matches(password, stored):
    return secrets.compare_digest(password_hash(password, stored.split(":")[0]), stored)


class Accounts:
    def __init__(self, db, initial_password):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS console_users (
                username TEXT PRIMARY KEY, display_name TEXT NOT NULL,
                email TEXT NOT NULL DEFAULT '', organization TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL, created_at INTEGER NOT NULL,
                last_login INTEGER, failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS console_sessions (
                digest TEXT PRIMARY KEY, username TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            );
        """)
        if not self.user("viewer"):
            with db:
                db.execute("INSERT INTO console_users(username,display_name,password_hash,created_at) VALUES(?,?,?,?)",
                           ("viewer", "viewer", password_hash(initial_password), int(time.time())))

    def register(self, username, display_name, password, confirmation):
        if not isinstance(username, str) or not re.fullmatch(r"[a-z][a-z0-9_]{2,31}", username):
            raise ValueError("账号须为 3 至 32 位小写字母、数字或下划线，以字母开头")
        if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 60 or any(ord(c) < 32 for c in display_name):
            raise ValueError("显示名称须为 1 至 60 个字符")
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            raise ValueError("密码须为 12 至 128 个字符")
        if password != confirmation:
            raise ValueError("两次输入的密码不一致")
        encoded = password_hash(password)
        try:
            with self.db:
                self.db.execute("INSERT INTO console_users(username,display_name,password_hash,created_at) VALUES(?,?,?,?)",
                                (username, display_name.strip(), encoded, int(time.time())))
        except sqlite3.IntegrityError as exc:
            raise ValueError("该账号已被使用，请选择其他账号") from exc
        return self.user(username)

    def user(self, username):
        row = self.db.execute("""SELECT username,display_name,email,organization,created_at,last_login
                                 FROM console_users WHERE username=?""", (username,)).fetchone()
        return dict(row) if row else None

    def verify(self, username, password):
        row = self.db.execute("SELECT * FROM console_users WHERE username=?", (username,)).fetchone()
        now = int(time.time())
        if not row or row["locked_until"] > now:
            return None
        if not matches(password, row["password_hash"]):
            attempts = row["failed_attempts"] + 1
            with self.db:
                self.db.execute("UPDATE console_users SET failed_attempts=?,locked_until=? WHERE username=?",
                                (attempts % 5, now + 30 if attempts >= 5 else 0, username))
            return None
        with self.db:
            self.db.execute("UPDATE console_users SET failed_attempts=0,locked_until=0 WHERE username=?", (username,))
        return self.user(username)

    def session(self, token):
        if not token or len(token) > 128:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        row = self.db.execute("SELECT username FROM console_sessions WHERE digest=? AND expires_at>?",
                              (digest, int(time.time()))).fetchone()
        return self.user(row["username"]) if row else None

    def login(self, username):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.db:
            self.db.execute("DELETE FROM console_sessions WHERE expires_at<=?", (now,))
            self.db.execute("INSERT INTO console_sessions VALUES(?,?,?)",
                            (hashlib.sha256(token.encode()).hexdigest(), username, now + SESSION_SECONDS))
            self.db.execute("UPDATE console_users SET last_login=? WHERE username=?", (now, username))
        return token

    def logout(self, token):
        with self.db:
            self.db.execute("DELETE FROM console_sessions WHERE digest=?", (hashlib.sha256(token.encode()).hexdigest(),))

    def update(self, username, data):
        fields = {}
        for name, limit in (("display_name", 60), ("email", 160), ("organization", 100)):
            value = data.get(name)
            if not isinstance(value, str) or len(value.strip()) > limit or any(ord(c) < 32 for c in value):
                raise ValueError("个人资料格式无效")
            fields[name] = value.strip()
        if not fields["display_name"]:
            raise ValueError("请填写显示名称")
        if fields["email"] and ("@" not in fields["email"] or " " in fields["email"]):
            raise ValueError("邮箱格式无效")
        with self.db:
            self.db.execute("UPDATE console_users SET display_name=?,email=?,organization=? WHERE username=?",
                            (*fields.values(), username))
        return self.user(username)

    def change_password(self, username, current, new):
        if not isinstance(current, str) or not isinstance(new, str) or not 12 <= len(new) <= 128:
            raise ValueError("新密码须为 12 至 128 个字符")
        if not self.verify(username, current):
            raise ValueError("当前密码不正确或暂时无法验证")
        encoded = password_hash(new)
        with self.db:
            self.db.execute("UPDATE console_users SET password_hash=? WHERE username=?", (encoded, username))
            self.db.execute("DELETE FROM console_sessions WHERE username=?", (username,))
