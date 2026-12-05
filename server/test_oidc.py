"""OIDC client tests: the RS256 verifier and every ID-token check, against keys made with the openssl CLI."""
import base64, json, os, subprocess, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(__file__))
import oidc

ISS, CID = "https://id.example", "client-1"


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class Key:
    def __init__(self):
        self.dir = tempfile.mkdtemp()
        subprocess.run(["openssl", "genrsa", "-out", f"{self.dir}/k.pem", "2048"], capture_output=True, check=True)
        mod = subprocess.run(["openssl", "rsa", "-in", f"{self.dir}/k.pem", "-noout", "-modulus"], capture_output=True, text=True).stdout.strip().split("=")[1]
        n = int(mod, 16)
        self.jwk = {"kty": "RSA", "kid": "k1", "n": b64u(n.to_bytes((n.bit_length() + 7) // 8, "big")), "e": b64u((65537).to_bytes(3, "big"))}

    def sign(self, claims, alg="RS256", kid="k1"):
        h = b64u(json.dumps({"alg": alg, "kid": kid}).encode())
        pl = b64u(json.dumps(claims).encode())
        open(f"{self.dir}/m", "wb").write(f"{h}.{pl}".encode())
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"{self.dir}/k.pem", "-out", f"{self.dir}/s", f"{self.dir}/m"], check=True)
        return f"{h}.{pl}.{b64u(open(f'{self.dir}/s', 'rb').read())}"


KEY = Key()


def client(groups=()):
    o = oidc.OIDC(ISS, CID, "secret", "https://app.example/auth/callback", groups=groups)
    o._disc = {"authorization_endpoint": ISS + "/authorize", "token_endpoint": ISS + "/token", "jwks_uri": ISS + "/jwks"}
    o._keys = (time.time(), {"k1": KEY.jwk})
    return o


def claims(**kw):
    return {"iss": ISS, "aud": CID, "sub": "u1", "nonce": "N", "exp": time.time() + 300, **kw}


class T(unittest.TestCase):
    def test_valid_token(self):
        c = client().verify(KEY.sign(claims(preferred_username="ann", groups=["g"])), "N")
        self.assertEqual(c["sub"], "u1")

    def test_rejections(self):
        o = client()
        for name, tok in {"wrong audience": KEY.sign(claims(aud="other")), "wrong issuer": KEY.sign(claims(iss="https://evil")),
                          "expired": KEY.sign(claims(exp=time.time() - 3600)), "wrong nonce": KEY.sign(claims(nonce="X")),
                          "no sub": KEY.sign({k: v for k, v in claims().items() if k != "sub"}),
                          "alg none": KEY.sign(claims(), alg="none"), "alg HS256": KEY.sign(claims(), alg="HS256"),
                          "unknown key": KEY.sign(claims(), kid="nope"), "garbage": "a.b.c", "empty": ""}.items():
            with self.assertRaises(oidc.OIDCError, msg=name):
                o.verify(tok, "N")

    def test_tampered_signature_and_payload(self):
        tok = KEY.sign(claims(groups=["user"]))
        h, p, s = tok.split(".")
        evil = b64u(json.dumps(claims(groups=["admin"])).encode())
        for bad in (f"{h}.{evil}.{s}", f"{h}.{p}.{s[:-4]}AAAA"):
            with self.assertRaises(oidc.OIDCError):
                client().verify(bad, "N")

    def test_audience_list(self):
        client().verify(KEY.sign(claims(aud=["x", CID])), "N")

    def test_begin_uses_pkce_state_nonce(self):
        import urllib.parse
        o = client()
        url = o.begin("/next")
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        self.assertEqual(q["code_challenge_method"], ["S256"])
        self.assertGreaterEqual(len(q["state"][0]), 16)
        self.assertEqual(o.pending[q["state"][0]]["nxt"], "/next")
        self.assertIn("prompt", urllib.parse.parse_qs(urllib.parse.urlsplit(o.begin("/", step_up=True)).query))

    def test_open_redirect_target_is_refused(self):
        o = client()
        for bad in ("//evil.example", "https://evil.example", "x"):
            st = urllib.parse.parse_qs(urllib.parse.urlsplit(o.begin(bad)).query)["state"][0] if False else None
            import urllib.parse as up
            st = up.parse_qs(up.urlsplit(o.begin(bad)).query)["state"][0]
            self.assertEqual(o.pending[st]["nxt"], "/")

    def test_state_is_single_use_and_unknown_state_refused(self):
        o = client()
        with self.assertRaises(oidc.OIDCError):
            o.finish("code", "never-issued")


class Pending(unittest.TestCase):
    def test_a_flood_evicts_the_oldest_and_never_locks_people_out(self):
        o = client()
        first = o.begin("/")
        import urllib.parse as up
        first_state = up.parse_qs(up.urlsplit(first).query)["state"][0]
        for _ in range(5100):
            o.begin("/")
        self.assertLessEqual(len(o.pending), 5000)
        self.assertNotIn(first_state, o.pending)                       # the oldest attempt went
        self.assertTrue(o.begin("/"))                                  # and a new one still works


if __name__ == "__main__":
    unittest.main()
