"""Sign up / log in backed by SQLite, with salted scrypt hashes and lockout."""
import hashlib, hmac, os, re, secrets, sqlite3, time
from contextlib import closing

DB = os.environ.get("MATCHLENS_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "users.db"))
MAX_FAILS, LOCK_SECONDS, IDLE_SECONDS = 5, 15 * 60, 30 * 60
BAD_LOGIN = "Wrong username or password. Five failed tries lock an account for 15 minutes."


def can_use_ai(username):
    """Only usernames listed in MATCHLENS_AI_USERS may spend the API key."""
    allowed = os.environ.get("MATCHLENS_AI_USERS", "")
    return username in {u.strip().lower() for u in allowed.split(",") if u.strip()}


def _db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, "
                "salt BLOB NOT NULL, hash BLOB NOT NULL, fails INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0)")
    return con


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def password_problems(password):
    rules = [(10 <= len(password) <= 128, "10 to 128 characters"),
             (re.search(r"[a-z]", password), "a lowercase letter"),
             (re.search(r"[A-Z]", password), "an uppercase letter"),
             (re.search(r"\d", password), "a number"),
             (re.search(r"[^A-Za-z0-9]", password), "a symbol")]
    return [text for ok, text in rules if not ok]


def sign_up(username, email, password, confirm):
    """Return (ok, message)."""
    username, email = username.strip().lower(), email.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{3,20}", username):
        return False, "Username must be 3 to 20 letters, numbers or underscores."
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email):
        return False, "Enter a valid email address."
    missing = password_problems(password)
    if missing:
        return False, "Password needs: " + ", ".join(missing) + "."
    if password != confirm:
        return False, "The two passwords don't match."
    salt = secrets.token_bytes(16)
    try:
        with closing(_db()) as con, con:
            con.execute("INSERT INTO users (username, email, salt, hash) VALUES (?,?,?,?)",
                        (username, email, salt, _hash(password, salt)))
    except sqlite3.IntegrityError:
        return False, "That username or email can't be used. Try another."
    return True, username


def log_in(username, password, now=None):
    """Return (ok, username or error message)."""
    now = time.time() if now is None else now
    username = username.strip().lower()
    if not username or not password or len(password) > 128:
        return False, BAD_LOGIN
    with closing(_db()) as con, con:
        row = con.execute("SELECT salt, hash, fails, locked_until FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            _hash(password, b"0" * 16)  # same work as a real check
            return False, BAD_LOGIN
        salt, stored, fails, locked = row
        if locked > now:
            _hash(password, salt)
            return False, BAD_LOGIN
        if hmac.compare_digest(_hash(password, salt), stored):
            con.execute("UPDATE users SET fails=0, locked_until=0 WHERE username=?", (username,))
            return True, username
        fails += 1
        locked = now + LOCK_SECONDS if fails >= MAX_FAILS else 0
        con.execute("UPDATE users SET fails=?, locked_until=? WHERE username=?",
                    (0 if locked else fails, locked, username))
    return False, BAD_LOGIN
