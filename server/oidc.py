"""OpenID Connect sign-in for speechUI (standard library only): authorization code + PKCE, with the ID token's RS256
signature, issuer, audience, expiry and nonce all checked. Built for an identity provider such as Pocket ID, Authelia or Keycloak.

Back-channel calls (discovery, token, keys) go to `internal`, which may differ from the public `issuer` when both run on
one machine; the browser only ever talks to the public one."""
import base64, hashlib, hmac, json, secrets, threading, time, urllib.parse, urllib.request

_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")     # DigestInfo for SHA-256


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def rs256_verify(signing_input: bytes, signature: bytes, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256 (RFC 8017 §8.2.2), using Python's big integers: no library needed."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k or int.from_bytes(signature, "big") >= n:
        return False
    em = pow(int.from_bytes(signature, "big"), e, n).to_bytes(k, "big")
    digest = hashlib.sha256(signing_input).digest()
    t = _SHA256_PREFIX + digest
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


class OIDCError(Exception):
    pass


class OIDC:
    def __init__(self, issuer, client_id, client_secret, redirect_uri, internal=None, groups=(), timeout=15):
        self.issuer, self.internal = issuer.rstrip("/"), (internal or issuer).rstrip("/")
        self.client_id, self.secret, self.redirect_uri, self.groups, self.timeout = client_id, client_secret, redirect_uri, set(groups), timeout
        self.pending, self.lock, self._disc, self._keys = {}, threading.Lock(), None, (0.0, {})

    # -- plumbing
    def _get(self, url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=self.timeout) as r:
            return json.loads(r.read())

    def discovery(self):
        if self._disc is None:
            self._disc = self._get(self.internal + "/.well-known/openid-configuration")
        return self._disc

    def jwk(self, kid):
        ts, keys = self._keys
        if kid not in keys or time.time() - ts > 3600:
            try:
                keys = {k["kid"]: k for k in self._get(self.discovery()["jwks_uri"])["keys"] if k.get("kty") == "RSA"}
            except Exception as e:
                raise OIDCError(f"could not fetch the signing keys ({type(e).__name__})")
            self._keys = (time.time(), keys)
        if kid not in keys:
            raise OIDCError("unknown signing key")
        return keys[kid]

    # -- the two legs
    def begin(self, nxt="/", step_up=False):
        """Returns the URL to send the browser to."""
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        now = time.time()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if now - v["t"] < 600}
            while len(self.pending) >= 5000:                        # a flood can only push out the oldest attempts, never lock people out
                self.pending.pop(next(iter(self.pending)))
            self.pending[state] = dict(nonce=nonce, verifier=verifier, nxt=nxt if nxt.startswith("/") and not nxt.startswith("//") else "/", t=now)
        q = dict(response_type="code", client_id=self.client_id, redirect_uri=self.redirect_uri, scope="openid profile email groups", state=state,
                 nonce=nonce, code_challenge=b64u(hashlib.sha256(verifier.encode()).digest()), code_challenge_method="S256")
        if step_up:
            q.update(prompt="login", max_age="0")
        return self.discovery()["authorization_endpoint"] + "?" + urllib.parse.urlencode(q)

    def finish(self, code, state):
        """Exchanges the code and returns (claims, next_path). Raises OIDCError on anything wrong."""
        with self.lock:
            p = self.pending.pop(state or "", None)
        if not p or time.time() - p["t"] > 600:
            raise OIDCError("the sign-in expired or was already used")
        body = urllib.parse.urlencode(dict(grant_type="authorization_code", code=code, redirect_uri=self.redirect_uri, code_verifier=p["verifier"])).encode()
        basic = base64.b64encode(f"{urllib.parse.quote(self.client_id)}:{urllib.parse.quote(self.secret)}".encode()).decode()
        req = urllib.request.Request(self.discovery()["token_endpoint"], data=body, headers={"Content-Type": "application/x-www-form-urlencoded",
                                     "Authorization": "Basic " + basic, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                tok = json.loads(r.read())
        except Exception as e:
            raise OIDCError(f"the identity provider refused the code ({type(e).__name__})")
        claims = self.verify(tok.get("id_token") or "", p["nonce"])
        if self.groups and not self.groups & set(claims.get("groups") or []):
            raise OIDCError("this account is not allowed to use this app")
        return claims, p["nxt"]

    def verify(self, jwt, nonce):
        try:
            h, pl, sig = jwt.split(".")
            head, claims = json.loads(unb64u(h)), json.loads(unb64u(pl))
        except Exception:
            raise OIDCError("malformed ID token")
        if head.get("alg") != "RS256":                         # never accept "none" or a symmetric algorithm
            raise OIDCError("unsupported ID token algorithm")
        k = self.jwk(head.get("kid"))
        if not rs256_verify(f"{h}.{pl}".encode(), unb64u(sig), int.from_bytes(unb64u(k["n"]), "big"), int.from_bytes(unb64u(k["e"]), "big")):
            raise OIDCError("bad ID token signature")
        aud = claims.get("aud")
        now = time.time()
        if claims.get("iss") != self.issuer or self.client_id not in ([aud] if isinstance(aud, str) else aud or []):
            raise OIDCError("ID token is for someone else")
        if float(claims.get("exp", 0)) < now - 30 or not hmac.compare_digest(str(claims.get("nonce", "")), nonce) or not claims.get("sub"):
            raise OIDCError("ID token is expired or replayed")
        return claims
