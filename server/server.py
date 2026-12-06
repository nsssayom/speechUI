#!/usr/bin/env python3
"""speechUI server: serves the web app and proxies OpenAI-style audio requests to configured endpoints.

    python3 server.py [--host 127.0.0.1] [--port 8891] --endpoint NAME=URL [--key NAME=KEY|@FILE] ...

Standard library only. The browser never sees an endpoint's API key, and only the endpoints given here are reached
(no open relay). Every proxied request is checked and trimmed to the fields of the speech API before it leaves.

  GET  /                                   the app
  GET  /health                             liveness
  GET  /api/config                         endpoints, limits, whether history is on, the public API base for code snippets
  GET  /proxy/<name>/v1/models             the endpoint's models
  GET  /proxy/<name>/v1/audio/voices?model=   its built-in voices
  POST /proxy/<name>/v1/audio/speech       text to speech; the audio streams through and is kept in the history.
                                           "voice": "voice_…" or {"id": "voice_…"} means a saved voice (see below)
  POST /proxy/<name>/v1/audio/transcriptions   multipart, as OpenAI's; the result is kept in the history
                                           (both: unless the request says X-Keep: 0, as the app's try-outs do)
  GET/POST /api/voices, GET/PATCH/DELETE /api/voices/<id>, GET /api/voices/<id>/sample
                                           saved voices: a cloned voice is a short clip plus what it says; a designed one
                                           is a description. A request naming one gets ref_audio/ref_text or instructions.
  GET/DELETE /api/takes[/<id>], GET /api/takes/<id>/audio          speech made here, newest first
  GET/DELETE /api/transcripts[/<id>]                               transcriptions made here
  /api/auth/*, /auth/*                     accounts (built in, or OpenID Connect with --oidc-issuer), as in decisionUI

--db FILE   accounts, saved voices and history (default ~/.local/share/speechui/speechui.db; '' keeps nothing and turns accounts off)
"""
import argparse, base64, html, http.cookies, ipaddress, json, mimetypes, os, re, secrets, sqlite3, struct, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parent))      # python -I (isolated) does not add the script's folder
import auth as accounts
import oidc as oidc_mod

WEB = Path(os.environ.get("SPEECHUI_DIST") or Path(__file__).resolve().parent.parent / "dist")
MB = 2**20
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
SPEECH_FIELDS = {"model", "input", "voice", "instructions", "response_format", "speed", "stream_format", "language", "ref_audio",
                 "ref_text", "temperature", "top_k", "top_p", "repetition_penalty", "max_tokens", "stream", "streaming_interval",
                 "cfg_scale", "ddpm_steps"}
AUDIO_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "opus": "audio/ogg", "aac": "audio/aac", "flac": "audio/flac", "pcm": "audio/pcm"}
VOICE_ID = re.compile(r"voice_[0-9a-f]{16}")
ENDPOINTS = {}                           # name -> {"url": str, "key": str|None}
CFG = dict(db=None, max_chars=4096, max_upload=25 * MB, max_sample=10 * MB, min_secs=3.0, max_secs=60.0, max_voices=50,
           keep=200, keep_bytes=500 * MB, api=None, timeout=900)
BUSY, BUSY_LOCK = set(), threading.Lock()


class Refused(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def load_key(spec):
    if spec and spec.startswith("@"):
        return Path(spec[1:]).expanduser().read_text().strip()
    return spec


# -- audio facts read from the bytes themselves

def wav_info(b):
    """(seconds, data offset) of a PCM WAV, or None. Streamed WAVs carry placeholder sizes: the real length is what follows."""
    if len(b) < 44 or b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        return None
    i, rate, block = 12, 0, 0
    while i + 8 <= len(b):
        cid, size = b[i:i + 4], struct.unpack("<I", b[i + 4:i + 8])[0]
        if cid == b"fmt " and i + 24 <= len(b):
            _, ch, rate, _, block = struct.unpack("<HHIIH", b[i + 8:i + 22])
        elif cid == b"data":
            data = min(size, len(b) - i - 8)
            return (data / (rate * block) if rate and block else 0.0), i + 8
        i += 8 + size + (size & 1)
    return None


def fix_wav(b):
    """A streamed WAV says 'unknown length' in its header; once it is complete, write the real sizes so every player seeks."""
    info = wav_info(b)
    if not info:
        return b
    off = info[1]
    out = bytearray(b)
    out[4:8] = struct.pack("<I", len(b) - 8)
    out[off - 4:off] = struct.pack("<I", len(b) - off)
    return bytes(out)


def sniff_audio(b):
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "audio/wav"
    if b[:4] == b"OggS":
        return "audio/ogg"
    if b[:4] == b"fLaC":
        return "audio/flac"
    if b[:3] == b"ID3" or (len(b) > 1 and b[0] == 0xFF and b[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    return None


# -- storage

def db():
    """One short-lived connection per call: the server is threaded and SQLite connections are not shared."""
    path = Path(CFG["db"])
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    for f in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        if f.exists() and f.stat().st_mode & 0o077:
            f.chmod(0o600)              # made by an older version, or with a looser umask
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS voices (id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, t INTEGER NOT NULL, name TEXT NOT NULL,
            type TEXT NOT NULL, prompt TEXT NOT NULL DEFAULT '', transcript TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
            secs REAL NOT NULL DEFAULT 0, sample BLOB);
        CREATE INDEX IF NOT EXISTS voices_user ON voices (user_id, t);
        CREATE TABLE IF NOT EXISTS takes (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, t INTEGER NOT NULL,
            endpoint TEXT, model TEXT, voice TEXT, text TEXT NOT NULL, params TEXT NOT NULL, format TEXT, mime TEXT, ms INTEGER,
            secs REAL, bytes INTEGER NOT NULL, audio BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS takes_user ON takes (user_id, t);
        CREATE TABLE IF NOT EXISTS transcripts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, t INTEGER NOT NULL,
            endpoint TEXT, model TEXT, name TEXT, secs REAL, ms INTEGER, params TEXT NOT NULL, text TEXT NOT NULL, result TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS transcripts_user ON transcripts (user_id, t);
    """)
    return con


def query(sql, args=(), one=False):
    con = db()
    try:
        with con:
            cur = con.execute(sql, args)
            rows = cur.fetchall()
            return (rows[0] if rows else None) if one else rows
    finally:
        con.close()


def voice_out(r):
    return {"id": r["id"], "object": "audio.voice", "name": r["name"], "type": r["type"], "created_at": r["t"] // 1000,
            "prompt": r["prompt"], "transcript": r["transcript"], "language": r["language"], "secs": round(r["secs"], 2)}


def clean_text(v, field, limit, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise Refused(400, f"{field} must be text")
    v = v.strip()
    if required and not v:
        raise Refused(400, f"{field} is required")
    if len(v) > limit:
        raise Refused(400, f"{field} is longer than {limit} characters")
    return v


def clean_sample(raw):
    """A clone's clip from base64 WAV, checked: the sample and its length in seconds."""
    try:
        sample = base64.b64decode(str(raw or ""), validate=True)
    except ValueError:
        raise Refused(400, "sample must be base64 audio")
    if len(sample) > CFG["max_sample"]:
        raise Refused(413, f"the sample is over {CFG['max_sample'] // MB} MB")
    info = wav_info(sample)
    if not info:
        raise Refused(400, "the sample must be a WAV file (the app converts recordings and uploads for you)")
    secs = info[0]
    if not CFG["min_secs"] <= secs <= CFG["max_secs"]:
        raise Refused(400, f"the sample is {secs:.1f} s; use {CFG['min_secs']:.0f} to {CFG['max_secs']:.0f} seconds of one person speaking")
    return fix_wav(sample), secs


def voice_create(uid, body):
    kind = body.get("type")
    if kind not in ("clone", "design"):
        raise Refused(400, "type must be 'clone' (a clip of the voice) or 'design' (a description)")
    name = clean_text(body.get("name"), "name", 60, required=True)
    lang = clean_text(body.get("language"), "language", 16)
    if lang and not re.fullmatch(r"[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})?", lang):
        raise Refused(400, "language must be a code such as 'en' or 'fr'")
    sample, secs, transcript = None, 0.0, ""
    if kind == "clone":
        if body.get("consent") is not True:
            raise Refused(400, "confirm that the speaker agreed to having their voice cloned (consent: true)")
        transcript = clean_text(body.get("transcript"), "transcript", 2000, required=True)
        sample, secs = clean_sample(body.get("sample"))
        prompt = clean_text(body.get("prompt"), "style", 1000)
    else:
        prompt = clean_text(body.get("prompt"), "description", 1000, required=True)
    if query("SELECT COUNT(*) n FROM voices WHERE user_id=?", (uid,), one=True)["n"] >= CFG["max_voices"]:
        raise Refused(409, f"you have {CFG['max_voices']} saved voices, the most allowed; delete one first")
    vid = "voice_" + secrets.token_hex(8)
    query("INSERT INTO voices (id, user_id, t, name, type, prompt, transcript, language, secs, sample) VALUES (?,?,?,?,?,?,?,?,?,?)",
          (vid, uid, int(time.time() * 1000), name, kind, prompt, transcript, lang, secs, sample))
    return voice_out(query("SELECT * FROM voices WHERE id=?", (vid,), one=True))


def voice_update(uid, vid, body):
    r = query("SELECT * FROM voices WHERE id=? AND user_id=?", (vid, uid), one=True)
    if not r:
        raise Refused(404, "no such voice")
    name = clean_text(body["name"], "name", 60, required=True) if "name" in body else r["name"]
    prompt = clean_text(body["prompt"], "description" if r["type"] == "design" else "style", 1000,
                        required=r["type"] == "design") if "prompt" in body else r["prompt"]
    transcript, sample, secs = r["transcript"], r["sample"], r["secs"]
    if "transcript" in body and r["type"] == "clone":
        transcript = clean_text(body["transcript"], "transcript", 2000, required=True)
    if "sample" in body:                               # a new clip, e.g. the old one shortened: its words must come with it
        if r["type"] != "clone":
            raise Refused(400, "only a cloned voice has a sample")
        if "transcript" not in body:
            raise Refused(400, "send the transcript of the new sample with it")
        sample, secs = clean_sample(body["sample"])
    query("UPDATE voices SET name=?, prompt=?, transcript=?, sample=?, secs=? WHERE id=?", (name, prompt, transcript, sample, secs, vid))
    return voice_out(query("SELECT * FROM voices WHERE id=?", (vid,), one=True))


def speech_body(uid, raw):
    """The request to send upstream and a label for the history. A saved voice becomes the fields the model understands."""
    try:
        body = json.loads(raw)
    except ValueError:
        raise Refused(400, "the body must be JSON")
    if not isinstance(body, dict):
        raise Refused(400, "the body must be a JSON object")
    body = {k: v for k, v in body.items() if k in SPEECH_FIELDS}
    text = body.get("input")
    if not isinstance(text, str) or not text.strip():
        raise Refused(400, "input is required: the text to speak")
    if len(text) > CFG["max_chars"]:
        raise Refused(413, f"input is {len(text)} characters; the limit is {CFG['max_chars']}")
    if not isinstance(body.get("model"), str) or not body["model"]:
        raise Refused(400, "model is required")
    v = body.get("voice")
    vid = v.get("id") if isinstance(v, dict) else v if isinstance(v, str) and VOICE_ID.fullmatch(v) else None
    if isinstance(v, dict) and not isinstance(vid, str):
        raise Refused(400, "voice must be a name or {\"id\": \"voice_…\"}")
    label = v if isinstance(v, str) and not vid else ""
    if vid:
        if not CFG["db"]:
            raise Refused(400, "saved voices need a database (--db)")
        r = query("SELECT * FROM voices WHERE id=? AND user_id=?", (vid, uid), one=True)
        if not r:
            raise Refused(400, f"no saved voice {vid}")
        body.pop("voice")
        extra = (body.get("instructions") or "").strip() if isinstance(body.get("instructions"), str) else ""
        if r["type"] == "clone":
            body["ref_audio"] = base64.b64encode(r["sample"]).decode()
            body["ref_text"] = r["transcript"]
        style = " ".join(x for x in (r["prompt"], extra) if x)        # a clone's optional style, or a design's description
        if style:
            body["instructions"] = style
        else:
            body.pop("instructions", None)
        if r["language"] and not body.get("language"):
            body["language"] = r["language"]
        label = r["name"]
    elif body.get("ref_audio"):
        label = "Cloned voice"
    elif body.get("instructions") and not v:
        label = "Designed voice"
    shown = {k: v for k, v in body.items() if k not in ("ref_audio", "input")}
    if vid:
        shown["voice"] = {"id": vid}
    return body, label or "Default voice", shown


def keep_take(uid, endpoint, body, label, shown, mime, audio, ms):
    fmt = body.get("response_format") or "mp3"
    if fmt == "wav" or mime == "audio/wav":
        audio = fix_wav(audio)
    info = wav_info(audio)
    query("INSERT INTO takes (user_id, t, endpoint, model, voice, text, params, format, mime, ms, secs, bytes, audio) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (uid, int(time.time() * 1000), endpoint, body.get("model"), label, body["input"], json.dumps(shown), fmt, mime, ms,
           info[0] if info else None, len(audio), audio))
    con = db()
    try:
        with con:
            con.execute("DELETE FROM takes WHERE user_id=? AND id NOT IN (SELECT id FROM takes WHERE user_id=? ORDER BY t DESC, id DESC LIMIT ?)",
                        (uid, uid, CFG["keep"]))
            total = 0
            for r in con.execute("SELECT id, bytes FROM takes WHERE user_id=? ORDER BY t DESC, id DESC", (uid,)).fetchall():
                total += r["bytes"]
                if total > CFG["keep_bytes"]:
                    con.execute("DELETE FROM takes WHERE id=?", (r["id"],))
    finally:
        con.close()


TAKE_COLS = "id, t, endpoint, model, voice, substr(text, 1, 300) text, length(text) chars, format, mime, ms, secs, bytes"


def take_out(r, full=False):
    d = {k: r[k] for k in r.keys() if k not in ("audio", "params", "user_id")}
    if full:
        d["params"] = json.loads(r["params"])
    return d


# -- multipart, only to read what the history needs (the body itself goes upstream unchanged)

def form_fields(raw, ctype):
    m = re.search(r'boundary="?([^";]+)"?', ctype or "")
    if not m:
        raise Refused(400, "the body must be multipart/form-data")
    fields, name = {}, None
    for part in raw.split(b"--" + m.group(1).encode())[1:]:
        head, _, data = part.partition(b"\r\n\r\n")
        disp = re.search(rb'name="([^"]*)"(?:; filename="([^"]*)")?', head)
        if not disp:
            continue
        key = disp.group(1).decode(errors="replace")
        if disp.group(2) is not None:
            name = disp.group(2).decode(errors="replace")[:200]
            continue
        if len(data) <= 4096:
            fields[key] = data[:-2].decode(errors="replace") if data.endswith(b"\r\n") else data.decode(errors="replace")
    return fields, name


class Handler(BaseHTTPRequestHandler):
    server_version = "speechui"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # -- helpers
    def _headers(self, code, ctype, extra=None, length=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, code, body=b"", ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else body.encode()
        self._headers(code, ctype, extra, len(data))
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _err(self, code, msg, extra=None):
        self.close_connection = True            # the request body may be unread
        self._send(code, json.dumps({"error": {"message": msg}}), extra=extra)

    def _body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise Refused(400, "the request has no body")
        if n > limit:
            raise Refused(413, f"the body is over {limit // MB} MB")
        return self.rfile.read(n)

    def _json_body(self, limit=64 * 1024):
        try:
            body = json.loads(self._body(limit))
        except ValueError:
            raise Refused(400, "the body must be JSON")
        if not isinstance(body, dict):
            raise Refused(400, "the body must be a JSON object")
        return body

    def _same_site(self):
        """Known host and no foreign Origin: blocks DNS rebinding and cross-site requests against the proxied keys."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        origin = self.headers.get("Origin")
        po = getattr(self.server, "public_origin", None)
        if po and host == urlsplit(po).hostname:
            return origin is None or origin == po
        ok_host = host in ("127.0.0.1", "localhost", "::1") or self.server.allow_any_host
        return ok_host and (origin is None or urlsplit(origin).hostname == host)

    # -- accounts (as decisionUI's)
    def _cookie_name(self):
        return "__Host-sui" if (getattr(self.server, "public_origin", None) or "").startswith("https://") else "sui"

    def _token(self):
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie") or "")
        except http.cookies.CookieError:
            return None
        m = jar.get(self._cookie_name())
        return m.value if m else None

    def _ip(self):
        ip = self.client_address[0]
        hdr = getattr(self.server, "client_ip_header", None)
        if hdr and ip in ("127.0.0.1", "::1"):                  # only a proxy on this machine may say who the client is
            try:
                return str(ipaddress.ip_address((self.headers.get(hdr) or "").strip()))
            except ValueError:
                pass
        return ip

    def _set_cookie(self, token, max_age):
        secure = "; Secure" if self._cookie_name().startswith("__Host-") else ""
        same = "Lax" if getattr(self.server, "oidc", None) else "Strict"      # Lax: the return from the identity provider is a cross-site navigation
        return {"Set-Cookie": f"{self._cookie_name()}={token}; Path=/; HttpOnly; SameSite={same}; Max-Age={max_age}{secure}"}

    def _who(self):
        """The signed-in user, {'id': 0} when accounts are off, or None (a 401 has been sent)."""
        a = getattr(self.server, "auth", None)
        if not a or not a.enabled():
            return {"id": 0, "name": "", "role": "admin", "token": None}
        if self.command not in ("GET", "HEAD") and self.headers.get("X-SUI") != "1":    # a cross-site page can't add this header
            self._err(403, "forbidden")
            return None
        u = a.session(self._token())
        if not u:
            self._err(401, "sign in required")
        return u

    def _sso_routes(self, path):
        o, a = self.server.oidc, self.server.auth
        q = urllib.parse.parse_qs(urlsplit(self.path).query)
        try:
            if path == "/auth/login":
                return self._send(302, b"", extra={"Location": o.begin((q.get("next") or ["/"])[0], (q.get("step_up") or [""])[0] == "1")})
            if path == "/auth/callback":
                if q.get("error") or not q.get("code"):
                    raise oidc_mod.OIDCError("sign-in was cancelled")
                claims, nxt = o.finish(q["code"][0], (q.get("state") or [""])[0])
                admin = self.server.oidc_admin_group in (claims.get("groups") or []) if self.server.oidc_admin_group else False
                u = a.upsert_sso(claims["sub"], claims.get("preferred_username") or claims.get("name"), claims.get("name"), admin)
                return self._send(302, b"", extra={"Location": nxt, **self._set_cookie(a.create_session(u["id"]), a.absolute)})
        except oidc_mod.OIDCError as e:
            return self._send(403, f"<!doctype html><meta charset=utf-8><title>Sign-in</title><p>{html.escape(str(e))}. <a href='/'>Back</a>", "text/html; charset=utf-8")
        except Exception as e:
            return self._err(502, f"the identity provider could not be reached ({type(e).__name__})")
        return self._err(404, "not found")

    def _auth_routes(self, method, path):
        a = getattr(self.server, "auth", None)
        if not a:
            return self._err(404, "not found")
        on = a.enabled()
        if path == "/api/auth/me" and method == "GET":
            u = a.session(self._token()) if on else None
            return self._json({"auth": on, "sso": bool(getattr(self.server, "oidc", None)), "user": {"name": u["name"], "role": u["role"]} if u else None})
        if self.headers.get("X-SUI") != "1":
            return self._err(403, "forbidden")
        n = int(self.headers.get("Content-Length") or 0)
        if method != "POST" or not 0 < n <= 4096:
            return self._err(400, "bad request")
        try:
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._err(400, "bad request")
        if getattr(self.server, "oidc", None) and path in ("/api/auth/login", "/api/auth/password"):
            return self._err(404, "not found")             # people sign in through the provider; leftover built-in accounts must not
        if path == "/api/auth/login":
            try:
                token, u = a.login(body.get("name"), body.get("password"), self._ip())
            except PermissionError as e:
                return self._err(401, str(e))
            except RuntimeError as e:
                return self._err(429, f"too many attempts; try again in {e} s", extra={"Retry-After": str(e)})
            return self._send(200, json.dumps({"user": {"name": u["name"], "role": u["role"]}}), extra=self._set_cookie(token, accounts.ABSOLUTE))
        u = a.session(self._token())
        if not u:
            return self._err(401, "sign in required")
        if path == "/api/auth/logout":
            a.logout(self._token())
            return self._send(200, '{"ok":true}', extra=self._set_cookie("", 0))
        if path == "/api/auth/password":
            try:
                a.change_password(u, str(body.get("old") or ""), str(body.get("new") or ""))
            except PermissionError as e:
                return self._err(403, str(e))
            except ValueError as e:
                return self._err(400, str(e))
            return self._send(200, '{"ok":true}')
        return self._err(404, "not found")

    # -- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PATCH(self):
        self._route("PATCH")

    def do_DELETE(self):
        self._route("DELETE")

    def _route(self, method):
        path = urlsplit(self.path).path
        if path == "/health" and method == "GET":
            return self._send(200, '{"ok":true}')
        if not self._same_site():
            return self._err(403, "forbidden")
        if path.startswith("/auth/") and getattr(self.server, "oidc", None) and method == "GET":
            return self._sso_routes(path)
        if path.startswith("/api/auth/"):
            return self._auth_routes(method, path)
        if path.startswith(("/api/", "/proxy/")):
            user = self._who()
            if not user:
                return
            try:
                return self._api(method, path, user)
            except Refused as e:
                return self._err(e.code, str(e))
        if method != "GET":
            return self._err(404, "not found")
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self._err(404, "not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".js":
            ctype = "text/javascript"
        self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("+xml") else ""))

    def _api(self, method, path, user):
        uid = user["id"]
        parts = path.strip("/").split("/")
        if path == "/api/config" and method == "GET":
            return self._json({"endpoints": [{"name": n, "url": e["url"], "key": bool(e["key"])} for n, e in ENDPOINTS.items()],
                               "history": bool(CFG["db"]), "api": CFG["api"],
                               "limits": {k: CFG[k] for k in ("max_chars", "max_upload", "max_sample", "min_secs", "max_secs", "max_voices")}})
        if parts[0] == "proxy":
            return self._proxy(method, parts, user)
        if not CFG["db"]:
            raise Refused(404, "saved voices and history need a database (--db)")
        if parts[1] == "voices":
            return self._voices(method, parts[2:], uid)
        if parts[1] in ("takes", "transcripts"):
            return self._history(method, parts[1], parts[2:], uid)
        raise Refused(404, "not found")

    def _voices(self, method, rest, uid):
        if not rest:
            if method == "GET":
                rows = query("SELECT * FROM voices WHERE user_id=? ORDER BY t DESC", (uid,))
                return self._json({"object": "list", "data": [voice_out(r) for r in rows]})
            if method == "POST":
                return self._json(voice_create(uid, self._json_body(CFG["max_sample"] * 4 // 3 + 64 * 1024)), 201)
            raise Refused(405, "method not allowed")
        vid = rest[0]
        if not VOICE_ID.fullmatch(vid):
            raise Refused(404, "no such voice")
        if rest[1:] == ["sample"] and method == "GET":
            r = query("SELECT name, sample FROM voices WHERE id=? AND user_id=? AND sample IS NOT NULL", (vid, uid), one=True)
            if not r:
                raise Refused(404, "no sample")
            return self._media(r["sample"], "audio/wav", re.sub(r"[^\w.-]+", "-", r["name"]) + ".wav")
        if rest[1:]:
            raise Refused(404, "not found")
        if method == "GET":
            r = query("SELECT * FROM voices WHERE id=? AND user_id=?", (vid, uid), one=True)
            if not r:
                raise Refused(404, "no such voice")
            return self._json(voice_out(r))
        if method == "PATCH":
            return self._json(voice_update(uid, vid, self._json_body(CFG["max_sample"] * 4 // 3 + 64 * 1024)))
        if method == "DELETE":
            if not query("SELECT 1 FROM voices WHERE id=? AND user_id=?", (vid, uid), one=True):
                raise Refused(404, "no such voice")
            query("DELETE FROM voices WHERE id=? AND user_id=?", (vid, uid))
            return self._json({"id": vid, "object": "audio.voice.deleted", "deleted": True})
        raise Refused(405, "method not allowed")

    def _history(self, method, table, rest, uid):
        cols = TAKE_COLS if table == "takes" else "id, t, endpoint, model, name, secs, ms, substr(text, 1, 300) text, length(text) chars"
        if not rest:
            if method == "GET":
                q = urllib.parse.parse_qs(urlsplit(self.path).query).get("q", [""])[0].replace("%", "").replace("_", "")[:200]
                rows = query(f"SELECT {cols} FROM {table} WHERE user_id=? AND (?='' OR text LIKE ?) ORDER BY t DESC, id DESC LIMIT 200",
                             (uid, q, f"%{q}%"))
                return self._json([dict(r) for r in rows])
            if method == "DELETE":
                query(f"DELETE FROM {table} WHERE user_id=?", (uid,))
                con = db()
                con.execute("VACUUM")                          # give the space of a cleared history back
                con.close()
                return self._json({"ok": True})
            raise Refused(405, "method not allowed")
        if not rest[0].isdigit():
            raise Refused(404, "not found")
        rid = int(rest[0])
        if table == "takes" and rest[1:] == ["audio"] and method == "GET":
            r = query("SELECT id, format, mime, audio FROM takes WHERE id=? AND user_id=?", (rid, uid), one=True)
            if not r:
                raise Refused(404, "no such take")
            ext = {"opus": "ogg"}.get(r["format"], r["format"] or "bin")
            return self._media(r["audio"], r["mime"] or "application/octet-stream", f"speech-{rid}.{ext}")
        if rest[1:]:
            raise Refused(404, "not found")
        if method == "GET":
            r = query(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (rid, uid), one=True)
            if not r:
                raise Refused(404, "not found")
            if table == "takes":
                return self._json(take_out(r, full=True))
            d = {k: r[k] for k in r.keys() if k != "user_id"}
            d["params"], d["result"] = json.loads(d["params"]), json.loads(d["result"])
            return self._json(d)
        if method == "DELETE":
            query(f"DELETE FROM {table} WHERE id=? AND user_id=?", (rid, uid))
            return self._json({"ok": True})
        raise Refused(405, "method not allowed")

    def _media(self, data, ctype, filename):
        """Audio with byte ranges: Safari will not play an <audio> source that ignores Range."""
        q = urllib.parse.parse_qs(urlsplit(self.path).query)
        extra = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
        if q.get("download"):
            extra["Content-Disposition"] = f'attachment; filename="{filename}"'
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        size = len(data)
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
            else:
                start, end = max(0, size - int(m.group(2))), size - 1
            if start > end or start >= size:
                return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            return self._send_media(206, data[start:end + 1], ctype, extra)
        return self._send_media(200, data, ctype, extra)

    def _send_media(self, code, data, ctype, extra):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    # -- the proxy
    def _proxy(self, method, parts, user):
        name, sub = (parts[1] if len(parts) > 1 else ""), "/".join(parts[2:])
        ep = ENDPOINTS.get(name)
        if not ep:
            raise Refused(404, f"unknown endpoint '{name}'")
        allowed = {("GET", "v1/models"), ("GET", "v1/audio/voices"), ("POST", "v1/audio/speech"), ("POST", "v1/audio/transcriptions")}
        if (method, sub) not in allowed:
            raise Refused(404, "path not proxied")
        qs = urlsplit(self.path).query
        headers = {"Accept": "*/*"}
        if ep["key"]:
            headers["Authorization"] = f"Bearer {ep['key']}"
        if method == "GET":
            req = urllib.request.Request(f"{ep['url']}/{sub}" + (f"?{qs}" if qs else ""), headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return self._send(r.status, r.read(), r.headers.get("Content-Type") or "application/json")
            except urllib.error.HTTPError as e:
                return self._send(e.code, e.read() or b"{}", e.headers.get("Content-Type") or "application/json")
            except Exception as e:
                raise Refused(502, f"endpoint '{name}' unreachable ({type(e).__name__})")
        uid = user["id"]
        with BUSY_LOCK:                                         # one request at a time per person (0: accounts are off)
            if uid in BUSY:
                raise Refused(429, "one request at a time: wait for the one running to finish")
            BUSY.add(uid)
        try:
            if sub == "v1/audio/speech":
                return self._speech(name, ep, headers, uid)
            return self._transcribe(name, ep, headers, uid)
        finally:
            with BUSY_LOCK:
                BUSY.discard(uid)

    def _speech(self, name, ep, headers, uid):
        raw = self._body(CFG["max_sample"] * 4 // 3 + CFG["max_chars"] * 4 + 64 * 1024)
        body, label, shown = speech_body(uid, raw)
        t0 = time.time()
        req = urllib.request.Request(f"{ep['url']}/v1/audio/speech", data=json.dumps(body).encode(),
                                     headers={**headers, "Content-Type": "application/json"}, method="POST")
        try:
            r = urllib.request.urlopen(req, timeout=CFG["timeout"])
        except urllib.error.HTTPError as e:
            return self._send(e.code, e.read() or b"{}", e.headers.get("Content-Type") or "application/json")
        except Exception as e:
            raise Refused(502, f"endpoint '{name}' unreachable ({type(e).__name__})")
        mime = (r.headers.get("Content-Type") or "").split(";")[0].strip() or AUDIO_TYPES.get(body.get("response_format") or "mp3", "application/octet-stream")
        kept, keep_ok = bytearray(), bool(CFG["db"]) and self.headers.get("X-Keep") != "0"     # X-Keep: 0 = a try-out, not history
        with r:
            self._headers(200, mime, {"Transfer-Encoding": "chunked", "X-Accel-Buffering": "no"})
            try:
                while True:
                    chunk = r.read1(64 * 1024) if hasattr(r, "read1") else r.read(64 * 1024)
                    if not chunk:
                        break
                    if keep_ok:
                        kept += chunk
                        if len(kept) > 200 * MB:
                            keep_ok, kept = False, bytearray()
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                if keep_ok and kept:                           # kept and free again before the client hears the end
                    try:
                        keep_take(uid, name, body, label, shown, mime, bytes(kept), int((time.time() - t0) * 1000))
                    except Exception as e:
                        print(f"speechUI: could not keep a take ({type(e).__name__}: {e})", file=sys.stderr, flush=True)
                with BUSY_LOCK:
                    BUSY.discard(uid)
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True                   # the person stopped it: closing upstream cancels the work there
                return
            except Exception:
                self.close_connection = True                   # the endpoint broke off: the client sees a truncated stream
                return

    def _transcribe(self, name, ep, headers, uid):
        ctype = self.headers.get("Content-Type") or ""
        raw = self._body(CFG["max_upload"] + 256 * 1024)
        fields, fname = form_fields(raw, ctype)
        if not fields.get("model"):
            raise Refused(400, "model is required")
        if fname is None:
            raise Refused(400, "file is required: the audio to transcribe")
        t0 = time.time()
        req = urllib.request.Request(f"{ep['url']}/v1/audio/transcriptions", data=raw,
                                     headers={**headers, "Content-Type": ctype}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=CFG["timeout"]) as r:
                out, rtype = r.read(), r.headers.get("Content-Type") or "application/json"
        except urllib.error.HTTPError as e:
            return self._send(e.code, e.read() or b"{}", e.headers.get("Content-Type") or "application/json")
        except Exception as e:
            raise Refused(502, f"endpoint '{name}' unreachable ({type(e).__name__})")
        if CFG["db"] and self.headers.get("X-Keep") != "0":
            try:
                try:
                    result = json.loads(out)
                except ValueError:
                    result = out.decode(errors="replace")
                text = result.get("text", "") if isinstance(result, dict) else str(result)
                secs = result.get("duration") if isinstance(result, dict) and isinstance(result.get("duration"), (int, float)) else None
                if text or result:
                    query("INSERT INTO transcripts (user_id, t, endpoint, model, name, secs, ms, params, text, result) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (uid, int(time.time() * 1000), name, fields.get("model"), (fname or "audio")[:200], secs,
                           int((time.time() - t0) * 1000), json.dumps(fields), text, json.dumps(result)))
                    query("DELETE FROM transcripts WHERE user_id=? AND id NOT IN (SELECT id FROM transcripts WHERE user_id=? ORDER BY t DESC, id DESC LIMIT ?)",
                          (uid, uid, CFG["keep"]))
            except Exception as e:
                print(f"speechUI: could not keep a transcript ({type(e).__name__}: {e})", file=sys.stderr, flush=True)
        with BUSY_LOCK:
            BUSY.discard(uid)
        return self._send(200, out, rtype)


class Server(ThreadingHTTPServer):
    allow_any_host = False
    daemon_threads = True
    auth = None                 # accounts.Auth once a database is configured
    oidc = None                 # oidc.OIDC when an identity provider signs people in
    oidc_admin_group = None
    public_origin = None        # https://host the browser uses, when behind a proxy
    client_ip_header = None


def main(argv=None):
    os.umask(0o077)                     # voice samples, takes and accounts are the owner's alone
    ap = argparse.ArgumentParser(description="speechUI: a web UI for OpenAI-style speech and transcription endpoints")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8891)
    ap.add_argument("--endpoint", action="append", default=[], metavar="NAME=URL", help="endpoint to proxy, its base without /v1 (repeatable)")
    ap.add_argument("--key", action="append", default=[], metavar="NAME=KEY|@FILE", help="API key for an endpoint")
    ap.add_argument("--db", default=os.environ.get("SPEECHUI_DB", str(Path.home() / ".local/share/speechui/speechui.db")),
                    metavar="FILE", help="accounts, saved voices and history ('' keeps nothing)")
    ap.add_argument("--max-chars", type=int, default=4096, help="longest text one request may speak (default 4096, as OpenAI)")
    ap.add_argument("--max-upload-mb", type=int, default=25, help="largest file to transcribe (default 25 MB, as OpenAI)")
    ap.add_argument("--keep", type=int, default=200, help="takes and transcripts kept per person (default 200)")
    ap.add_argument("--keep-mb", type=int, default=500, help="audio kept per person, newest first (default 500 MB)")
    ap.add_argument("--api-url", metavar="URL", help="public base of the same API (…/v1), shown in code snippets")
    ap.add_argument("--allow-any-host", action="store_true", help="accept non-loopback Host headers (when you bind a LAN address)")
    ap.add_argument("--public-origin", metavar="URL", help="the https://host users reach this at behind a proxy: its Origin is trusted, session cookies become Secure")
    ap.add_argument("--client-ip-header", metavar="NAME", help="header a proxy on this machine sets to the real client address (used for login throttling)")
    ap.add_argument("--oidc-issuer", metavar="URL", help="sign in through this OpenID Connect provider (needs --public-origin and --db)")
    ap.add_argument("--oidc-internal", metavar="URL", help="where this server reaches the provider, when different from the issuer (same machine)")
    ap.add_argument("--oidc-client-id", metavar="ID")
    ap.add_argument("--oidc-client-secret", metavar="SECRET|@FILE")
    ap.add_argument("--oidc-groups", metavar="A,B", help="groups allowed in (default: any signed-in user)")
    ap.add_argument("--oidc-admin-group", metavar="NAME", help="members get the admin role")
    ap.add_argument("user", nargs="*", help="account management: user add NAME [--admin] | passwd NAME | rm NAME | disable NAME | enable NAME | list | logout-all")
    a, rest = ap.parse_known_args(argv)
    CFG.update(db=a.db or None, max_chars=a.max_chars, max_upload=a.max_upload_mb * MB, keep=a.keep, keep_bytes=a.keep_mb * MB,
               api=a.api_url.rstrip("/") if a.api_url else None)
    if a.user and a.user[0] == "user":
        if not CFG["db"]:
            sys.exit("accounts need a database (--db FILE)")
        db().close()
        return accounts.cli(accounts.Auth(CFG["db"]), a.user[1:] + rest)
    if a.user or rest:
        ap.error(f"unrecognized arguments: {' '.join(a.user + rest)}")
    keys = dict(k.split("=", 1) for k in a.key)
    for e in a.endpoint:
        name, url = e.split("=", 1)
        if not re.fullmatch(r"[\w.-]{1,40}", name):
            sys.exit(f"endpoint name '{name}': letters, digits, '.', '_' and '-' only")
        ENDPOINTS[name] = {"url": url.rstrip("/").removesuffix("/v1"), "key": load_key(keys.get(name))}
    srv = Server((a.host, a.port), Handler)
    srv.allow_any_host = a.allow_any_host
    srv.public_origin = a.public_origin.rstrip("/") if a.public_origin else None
    srv.client_ip_header = a.client_ip_header
    if CFG["db"]:
        db().close()
        srv.auth = accounts.Auth(CFG["db"])
    if a.oidc_issuer:
        if not (srv.auth and srv.public_origin and a.oidc_client_id and a.oidc_client_secret):
            sys.exit("--oidc-issuer needs --db, --public-origin, --oidc-client-id and --oidc-client-secret")
        srv.auth.sso = True
        srv.auth.idle, srv.auth.absolute = 3600, 2 * 3600
        srv.oidc_admin_group = a.oidc_admin_group
        srv.oidc = oidc_mod.OIDC(a.oidc_issuer, a.oidc_client_id, load_key(a.oidc_client_secret), srv.public_origin + "/auth/callback",
                                 internal=a.oidc_internal, groups=[g for g in (a.oidc_groups or "").split(",") if g])
    print(f"speechUI on http://{a.host}:{a.port}  endpoints: {', '.join(ENDPOINTS) or 'none'}"
          f" · history and voices: {CFG['db'] or 'off'} · accounts: {'on' if srv.auth and srv.auth.enabled() else 'off'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
