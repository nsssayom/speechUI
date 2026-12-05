"""Accounts and sessions for speechUI (standard library only).

Off until the first account exists; after that every route except the static app and /health needs a session.
Accounts are created from the command line (`server.py --db FILE user add NAME`), never by visitors.

Passwords: scrypt (n=2**15, r=8, p=1). Sessions: 32 random bytes in an HttpOnly cookie; only their SHA-256 is stored,
with an idle and an absolute expiry. Login failures back off exponentially per account and per client address.
"""
import base64, getpass, hashlib, hmac, os, secrets, sqlite3, sys, threading, time

SCRYPT = dict(n=2**15, r=8, p=1, maxmem=64 * 2**20, dklen=32)
MIN_PASSWORD = 12
IDLE = 12 * 3600
ABSOLUTE = 7 * 86400
FREE_FAILS = 5                      # failures before backoff starts
MAX_BACKOFF = 900
ROLES = ("admin", "user")
_NAME = set("abcdefghijklmnopqrstuvwxyz0123456789._-@")


def hash_password(password, salt=None):
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return "scrypt$%d$%d$%d$%s$%s" % (SCRYPT["n"], SCRYPT["r"], SCRYPT["p"], base64.b64encode(salt).decode(), base64.b64encode(h).decode())


def verify_password(password, stored):
    try:
        _, n, r, p, salt, want = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=64 * 2**20, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(want))
    except Exception:
        return False


DUMMY = hash_password("not-a-real-account")        # unknown names cost the same as wrong passwords


def _sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def check_name(name):
    name = (name or "").strip().lower()
    if not 1 <= len(name) <= 64 or not set(name) <= _NAME:
        raise ValueError("a name is 1-64 characters: letters, digits and . _ - @")
    return name


def check_password(password):
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"the password needs at least {MIN_PASSWORD} characters")
    return password


OWNED = ("voices", "takes", "transcripts")      # tables whose rows belong to a person (user_id; 0 = made before accounts)


class Auth:
    def __init__(self, path):
        self.path = path
        self.sso = False                # True when an identity provider signs people in (see oidc.py)
        self.idle, self.absolute = IDLE, ABSOLUTE     # shorter with SSO: a suspended person is cut off at the next sign-in
        self.fails = {}                 # key -> [count, blocked_until]
        self.lock = threading.Lock()
        with self.con() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, pw TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user', created INTEGER NOT NULL, disabled INTEGER NOT NULL DEFAULT 0)""")
            if "sub" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:       # accounts that come from an identity provider
                c.execute("ALTER TABLE users ADD COLUMN sub TEXT")
                c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_sub ON users (sub) WHERE sub IS NOT NULL")
            c.execute("""CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created INTEGER NOT NULL, seen INTEGER NOT NULL)""")

    def con(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c

    def enabled(self):
        if self.sso:
            return True
        c = self.con()
        try:
            return c.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
        finally:
            c.close()

    # -- accounts (command line)
    def add(self, name, password, role="user"):
        name, role = check_name(name), role if role in ROLES else "user"
        pw = hash_password(check_password(password))
        c = self.con()
        try:
            with c:
                c.execute("INSERT INTO users (name, pw, role, created) VALUES (?,?,?,?)", (name, pw, role, int(time.time())))
                uid = c.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()["id"]
                if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1:          # first account: adopt what was made without accounts
                    self._adopt(c, uid)
        except sqlite3.IntegrityError:
            raise ValueError(f"{name} already exists")
        finally:
            c.close()

    @staticmethod
    def _adopt(c, uid):
        n = 0
        for t in OWNED:
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
                n += c.execute(f"UPDATE {t} SET user_id=? WHERE user_id=0", (uid,)).rowcount
        return n

    def set_password(self, name, password, keep=None):
        pw = hash_password(check_password(password))
        c = self.con()
        try:
            with c:
                row = c.execute("SELECT id FROM users WHERE name=?", (check_name(name),)).fetchone()
                if not row:
                    raise ValueError("no such user")
                c.execute("UPDATE users SET pw=? WHERE id=?", (pw, row["id"]))
                c.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (row["id"], keep or ""))
        finally:
            c.close()

    def remove(self, name):
        c = self.con()
        try:
            with c:
                n = c.execute("DELETE FROM users WHERE name=?", (check_name(name),)).rowcount
            if not n:
                raise ValueError("no such user")
        finally:
            c.close()

    def set_disabled(self, name, disabled):
        c = self.con()
        try:
            with c:
                n = c.execute("UPDATE users SET disabled=? WHERE name=?", (int(disabled), check_name(name))).rowcount
                c.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE name=?)", (check_name(name),)) if disabled else None
            if not n:
                raise ValueError("no such user")
        finally:
            c.close()

    def adopt_legacy(self, name):
        """Voices and history saved before accounts existed (user 0) go to one named person, on purpose."""
        c = self.con()
        try:
            with c:
                row = c.execute("SELECT id FROM users WHERE name=?", (check_name(name),)).fetchone()
                if not row:
                    raise ValueError("no such user")
                return self._adopt(c, row["id"])
        finally:
            c.close()

    def users(self):
        c = self.con()
        try:
            return [dict(r) for r in c.execute("SELECT name, role, created, disabled FROM users ORDER BY id")]
        finally:
            c.close()

    def revoke_all(self):
        c = self.con()
        try:
            with c:
                c.execute("DELETE FROM sessions")
        finally:
            c.close()

    # -- single sign-on
    def upsert_sso(self, sub, username, name, admin):
        """The local account behind an identity-provider user (created on first sign-in; its level follows the provider)."""
        uname = (username or sub)[:64].lower()
        role = "admin" if admin else "user"
        c = self.con()
        try:
            with c:
                row = c.execute("SELECT id FROM users WHERE sub=?", (sub,)).fetchone()
                if row:
                    c.execute("UPDATE users SET role=? WHERE id=?", (role, row["id"]))
                    uid = row["id"]
                else:
                    taken = c.execute("SELECT 1 FROM users WHERE name=?", (uname,)).fetchone()
                    uname = f"{uname}~{sub[:6]}" if taken else uname
                    uid = c.execute("INSERT INTO users (name, pw, role, created, sub) VALUES (?,?,?,?,?)", (uname, "!", role, int(time.time()), sub)).lastrowid
                    # history made before accounts (user 0) is not handed to whoever signs in first; `user adopt NAME` assigns it
            return {"id": uid, "name": uname, "role": role}
        finally:
            c.close()

    def create_session(self, user_id):
        token, now = secrets.token_urlsafe(32), int(time.time())
        c = self.con()
        try:
            with c:
                c.execute("INSERT INTO sessions (token, user_id, created, seen) VALUES (?,?,?,?)", (_sha(token), user_id, now, now))
                c.execute("DELETE FROM sessions WHERE created < ? OR seen < ?", (now - self.absolute, now - self.idle))
        finally:
            c.close()
        return token

    # -- login
    def _delay(self, key):
        with self.lock:
            n, until = self.fails.get(key, (0, 0))
        return max(0, int(until - time.time()) + 1) if until > time.time() else 0

    def _fail(self, key):
        with self.lock:
            n = self.fails.get(key, (0, 0))[0] + 1
            wait = min(MAX_BACKOFF, 2 ** (n - FREE_FAILS)) if n > FREE_FAILS else 0
            self.fails[key] = (n, time.time() + wait)
            if len(self.fails) > 10000:                  # a flood of random names must not grow memory without bound
                self.fails = {k: v for k, v in self.fails.items() if v[1] > time.time()}

    def login(self, name, password, ip):
        """Returns (token, user) or raises PermissionError (wrong credentials) / RuntimeError(retry-after seconds as text)."""
        name = (name or "").strip().lower()[:64]
        keys = ("n:" + name, "i:" + (ip or "?"))
        wait = max(self._delay(k) for k in keys)
        if wait:
            raise RuntimeError(str(wait))
        c = self.con()
        try:
            row = c.execute("SELECT id, name, role, pw, disabled FROM users WHERE name=?", (name,)).fetchone()
            ok = verify_password(password or "", row["pw"] if row else DUMMY)
            if not (row and ok and not row["disabled"]):
                for k in keys:
                    self._fail(k)
                raise PermissionError("wrong name or password")
            with self.lock:
                for k in keys:
                    self.fails.pop(k, None)
            token = secrets.token_urlsafe(32)
            now = int(time.time())
            with c:
                c.execute("INSERT INTO sessions (token, user_id, created, seen) VALUES (?,?,?,?)", (_sha(token), row["id"], now, now))
                c.execute("DELETE FROM sessions WHERE created < ? OR seen < ?", (now - self.absolute, now - self.idle))
            return token, {"id": row["id"], "name": row["name"], "role": row["role"]}
        finally:
            c.close()

    def session(self, token):
        """The user behind a cookie value, or None. Refreshes the idle timer."""
        if not token:
            return None
        h, now = _sha(token), int(time.time())
        c = self.con()
        try:
            row = c.execute("""SELECT u.id, u.name, u.role, u.disabled, s.created, s.seen FROM sessions s
                               JOIN users u ON u.id=s.user_id WHERE s.token=?""", (h,)).fetchone()
            if not row or row["disabled"] or now - row["created"] > self.absolute or now - row["seen"] > self.idle:
                if row:
                    with c:
                        c.execute("DELETE FROM sessions WHERE token=?", (h,))
                return None
            if now - row["seen"] > 60:
                with c:
                    c.execute("UPDATE sessions SET seen=? WHERE token=?", (now, h))
            return {"id": row["id"], "name": row["name"], "role": row["role"], "token": h}
        finally:
            c.close()

    def logout(self, token):
        c = self.con()
        try:
            with c:
                c.execute("DELETE FROM sessions WHERE token=?", (_sha(token or ""),))
        finally:
            c.close()

    def change_password(self, user, old, new):
        c = self.con()
        try:
            row = c.execute("SELECT pw FROM users WHERE id=?", (user["id"],)).fetchone()
        finally:
            c.close()
        if not row or not verify_password(old or "", row["pw"]):
            raise PermissionError("the current password is wrong")
        self.set_password(user["name"], new, keep=user["token"])


def cli(auth, argv):
    """server.py --db FILE user add|passwd|rm|disable|enable|adopt|list|logout-all"""
    cmd = argv[0] if argv else "list"
    arg = argv[1] if len(argv) > 1 else None

    def ask():
        pw = os.environ.get("SPEECHUI_NEW_PASSWORD") or getpass.getpass("Password: ")
        if not os.environ.get("SPEECHUI_NEW_PASSWORD") and getpass.getpass("Again: ") != pw:
            raise ValueError("the passwords differ")
        return pw

    try:
        if cmd == "add" and arg:
            role = "admin" if "--admin" in argv[2:] else "user"
            auth.add(arg, ask(), role)
            print(f"added {check_name(arg)} ({role})")
        elif cmd == "passwd" and arg:
            auth.set_password(arg, ask())
            print("password changed; that user's other sessions are signed out")
        elif cmd == "rm" and arg:
            auth.remove(arg); print("removed")
        elif cmd in ("disable", "enable") and arg:
            auth.set_disabled(arg, cmd == "disable"); print(cmd + "d")
        elif cmd == "adopt" and arg:
            n = auth.adopt_legacy(arg); print(f"{n} earlier item(s) now belong to {check_name(arg)}")
        elif cmd == "logout-all":
            auth.revoke_all(); print("every session is signed out")
        elif cmd == "list":
            for u in auth.users():
                print(f"{u['name']:<30} {u['role']:<6} {'disabled' if u['disabled'] else ''}")
        else:
            print(cli.__doc__, file=sys.stderr)
            return 2
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0
