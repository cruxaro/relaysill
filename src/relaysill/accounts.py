import hashlib
import hmac
import secrets
import time

from .model import ROLES, identifier

SESSION_SECONDS = 8 * 3600
COOKIE = "relaysill_session"


def _derive(password: str, salt: bytes):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def add_user(db, name, role, password):
    identifier(name)
    if role not in ROLES or not 12 <= len(password) <= 256:
        raise ValueError("use an allowed role and a password of 12 to 256 characters")
    salt = secrets.token_bytes(24)
    value = _derive(password, salt)
    with db.connect(write=True) as conn:
        conn.execute(
            "INSERT INTO users(name,role,salt,password) VALUES (?,?,?,?)", (name, role, salt, value)
        )


def disable_user(db, name):
    with db.connect(write=True) as conn:
        if not conn.execute(
            "UPDATE users SET active=0 WHERE name=? AND active=1", (name,)
        ).rowcount:
            raise ValueError("active user not found")
        conn.execute("DELETE FROM sessions WHERE user=?", (name,))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(db, name, password):
    if len(name) > 80 or not 1 <= len(password) <= 256:
        return None
    with db.connect() as conn:
        user = conn.execute("SELECT * FROM users WHERE name=? AND active=1", (name,)).fetchone()
    candidate = _derive(password, user["salt"] if user else b"\x00" * 24)
    if not hmac.compare_digest(candidate, user["password"] if user else b"\x00" * 64) or not user:
        return None
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with db.connect(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        if not conn.execute(
            """INSERT INTO sessions
            SELECT ?, name, ?, ? FROM users WHERE name=? AND active=1""",
            (token_hash(token), secrets.token_urlsafe(32), now + SESSION_SECONDS, name),
        ).rowcount:
            return None
    return token


def principal(conn, token):
    if len(token) != 43 or not token.isascii():
        return None
    return conn.execute(
        """SELECT u.name,u.role,s.csrf FROM sessions s
        JOIN users u ON u.name=s.user WHERE s.digest=? AND s.expires > ? AND u.active=1""",
        (token_hash(token), int(time.time())),
    ).fetchone()
