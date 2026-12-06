"""Server tests: static files, the proxy and its checks, saved voices, history, byte ranges, accounts.
Run: python3 -m unittest discover -s server"""
import base64, io, json, os, struct, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__))
import auth as accounts
import server


def wav(secs=4.0, rate=16000, streamed=False):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(secs * rate))
    b = buf.getvalue()
    if streamed:                                   # what a streaming server sends: sizes it cannot know yet
        b = b[:4] + b"\xff\xff\xff\xff" + b[8:40] + b"\xff\xff\xff\xff" + b[44:]
    return b


class Upstream(BaseHTTPRequestHandler):
    """A speech server: records what it was sent, answers like oMLX."""
    protocol_version = "HTTP/1.1"
    seen = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer sekret":
            return self._send(401, b'{"error":{"message":"bad key"}}')
        if self.path == "/v1/models":
            return self._send(200, json.dumps({"data": [{"id": "tts", "model_type": "audio_tts"}, {"id": "asr", "model_type": "audio_stt"}]}).encode())
        if self.path.startswith("/v1/audio/voices"):
            return self._send(200, json.dumps({"model": "tts", "voices": ["A", "B"]}).encode())
        self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        Upstream.seen.append((self.path, self.headers.get("Content-Type"), raw))
        if self.path == "/v1/audio/speech":
            body = json.loads(raw)
            if body.get("voice") == "bad":
                return self._send(400, b'{"detail":"unknown voice"}')
            if body.get("stream"):
                data = wav(1.0, 24000, streamed=True)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for i in range(0, len(data), 7000):
                    c = data[i:i + 7000]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(c), c))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                return
            if body.get("response_format") == "wav":
                return self._send(200, wav(1.0, 24000), "audio/wav")
            return self._send(200, b"ID3fake-mp3", "audio/mpeg")
        if self.path == "/v1/audio/transcriptions":
            return self._send(200, json.dumps({"text": "hello world", "language": "English", "duration": 1.5,
                                               "segments": [{"start": 0, "end": 1.5, "text": "hello world"}]}).encode())
        self._send(404, b"{}")


def serve(handler, **attrs):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    for k, v in attrs.items():
        setattr(s, k, v)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def call(url, data=None, headers=None, method=None):
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
        headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def multipart(fields, filename, data):
    b = "----t" + "x" * 8
    out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + data + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return out, f"multipart/form-data; boundary={b}"


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dist = Path(tempfile.mkdtemp())
        (dist / "assets").mkdir()
        (dist / "index.html").write_text("<!doctype html><title>speechUI</title>")
        (dist / "assets" / "app.js").write_text("console.log(1)")
        server.WEB = dist.resolve()
        server.CFG["db"] = str(Path(tempfile.mkdtemp()) / "s.db")
        server.db().close()
        cls.up = serve(Upstream)
        server.ENDPOINTS.clear()
        server.ENDPOINTS["m"] = {"url": f"http://127.0.0.1:{cls.up.server_port}", "key": "sekret"}
        cls.srv = serve(server.Handler, allow_any_host=False)
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    def setUp(self):
        Upstream.seen.clear()
        server.query("DELETE FROM voices"); server.query("DELETE FROM takes"); server.query("DELETE FROM transcripts")

    def clone(self, name="Me", **kw):
        body = {"type": "clone", "name": name, "sample": base64.b64encode(wav(4.0)).decode(), "transcript": "what I said", "consent": True, **kw}
        return call(self.base + "/api/voices", body)

    def test_static_and_headers(self):
        st, body, h = call(self.base + "/")
        self.assertEqual(st, 200); self.assertIn(b"speechUI", body)
        self.assertIn("media-src 'self' blob:", h["Content-Security-Policy"])
        self.assertIn("microphone=(self)", h["Permissions-Policy"])
        self.assertEqual(call(self.base + "/assets/app.js")[0], 200)
        self.assertEqual(call(self.base + "/../server/server.py")[0], 404)
        self.assertEqual(call(self.base + "/%2e%2e/server/server.py")[0], 404)

    def test_config_hides_keys(self):
        st, body, _ = call(self.base + "/api/config")
        self.assertEqual(st, 200)
        self.assertNotIn(b"sekret", body)
        c = json.loads(body)
        self.assertEqual(c["endpoints"][0]["name"], "m"); self.assertTrue(c["endpoints"][0]["key"]); self.assertTrue(c["history"])
        self.assertEqual(c["limits"]["max_chars"], 4096)

    def test_proxy_reads(self):
        st, body, _ = call(self.base + "/proxy/m/v1/models")
        self.assertEqual(st, 200); self.assertIn(b"audio_tts", body)
        st, body, _ = call(self.base + "/proxy/m/v1/audio/voices?model=tts")
        self.assertEqual(json.loads(body)["voices"], ["A", "B"])

    def test_proxy_is_not_an_open_relay(self):
        self.assertEqual(call(self.base + "/proxy/nope/v1/models")[0], 404)
        self.assertEqual(call(self.base + "/proxy/m/v1/chat/completions", {"model": "x"})[0], 404)
        self.assertEqual(call(self.base + "/proxy/m/admin/api/models")[0], 404)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech")[0], 404)       # GET is not proxied there

    def test_origin_checks(self):
        self.assertEqual(call(self.base + "/api/config", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(call(self.base + "/api/config", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "x"}, {"Origin": "http://evil.example"})[0], 403)

    def test_speech_trims_fields_checks_input_and_keeps_the_take(self):
        st, body, h = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hello", "voice": "A", "evil": 1, "response_format": "mp3"})
        self.assertEqual(st, 200); self.assertEqual(body, b"ID3fake-mp3"); self.assertEqual(h["Content-Type"], "audio/mpeg")
        sent = json.loads(Upstream.seen[-1][2])
        self.assertNotIn("evil", sent); self.assertEqual(sent["voice"], "A")
        takes = json.loads(call(self.base + "/api/takes")[1])
        self.assertEqual(len(takes), 1); self.assertEqual(takes[0]["voice"], "A"); self.assertEqual(takes[0]["text"], "Hello")
        st, audio, h = call(self.base + f"/api/takes/{takes[0]['id']}/audio")
        self.assertEqual(audio, b"ID3fake-mp3"); self.assertEqual(h["Accept-Ranges"], "bytes")
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "  "})[0], 400)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "x" * 4097})[0], 413)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"input": "x"})[0], 400)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", b"[1]", {"Content-Type": "application/json"})[0], 400)

    def test_try_outs_are_not_kept(self):
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi"}, {"X-Keep": "0"})[0], 200)
        body, ctype = multipart({"model": "asr"}, "clip.wav", wav(1.0))
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/transcriptions", body, {"Content-Type": ctype, "X-Keep": "0"})[0], 200)
        self.assertEqual(json.loads(call(self.base + "/api/takes")[1]), [])
        self.assertEqual(json.loads(call(self.base + "/api/transcripts")[1]), [])

    def test_upstream_errors_pass_through_and_keep_nothing(self):
        st, body, _ = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "voice": "bad"})
        self.assertEqual(st, 400); self.assertIn(b"unknown voice", body)
        self.assertEqual(json.loads(call(self.base + "/api/takes")[1]), [])

    def test_streamed_wav_is_passed_through_and_kept_with_real_sizes(self):
        st, body, _ = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "stream": True, "response_format": "wav"})
        self.assertEqual(st, 200); self.assertEqual(body[4:8], b"\xff\xff\xff\xff")      # as it came, so it plays while made
        t = json.loads(call(self.base + "/api/takes")[1])[0]
        self.assertAlmostEqual(t["secs"], 1.0, places=2)
        kept = call(self.base + f"/api/takes/{t['id']}/audio")[1]
        self.assertEqual(struct.unpack("<I", kept[4:8])[0], len(kept) - 8)
        with wave.open(io.BytesIO(kept)) as w:
            self.assertEqual(w.getnframes(), 24000)

    def test_byte_ranges(self):
        call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "response_format": "wav"})
        tid = json.loads(call(self.base + "/api/takes")[1])[0]["id"]
        full = call(self.base + f"/api/takes/{tid}/audio")[1]
        st, part, h = call(self.base + f"/api/takes/{tid}/audio", headers={"Range": "bytes=0-1"})
        self.assertEqual(st, 206); self.assertEqual(part, b"RI"); self.assertEqual(h["Content-Range"], f"bytes 0-1/{len(full)}")
        st, part, _ = call(self.base + f"/api/takes/{tid}/audio", headers={"Range": "bytes=-4"})
        self.assertEqual(part, full[-4:])
        self.assertEqual(call(self.base + f"/api/takes/{tid}/audio", headers={"Range": f"bytes={len(full)}-"})[0], 416)
        h = call(self.base + f"/api/takes/{tid}/audio?download=1")[2]
        self.assertIn(f'filename="speech-{tid}.wav"', h["Content-Disposition"])

    def test_saved_clone_voice_becomes_ref_audio(self):
        st, body, _ = self.clone("Grandpa", prompt="Slow and warm", language="en")
        self.assertEqual(st, 201)
        v = json.loads(body)
        self.assertRegex(v["id"], r"^voice_[0-9a-f]{16}$"); self.assertEqual(v["object"], "audio.voice"); self.assertAlmostEqual(v["secs"], 4.0)
        for ref in ({"id": v["id"]}, v["id"]):                         # OpenAI's object form, and the bare id
            st, _, _ = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "voice": ref, "instructions": "Happy"})
            self.assertEqual(st, 200)
            sent = json.loads(Upstream.seen[-1][2])
            self.assertNotIn("voice", sent)
            self.assertEqual(base64.b64decode(sent["ref_audio"])[:4], b"RIFF"); self.assertEqual(sent["ref_text"], "what I said")
            self.assertEqual(sent["instructions"], "Slow and warm Happy"); self.assertEqual(sent["language"], "en")
        take = json.loads(call(self.base + "/api/takes")[1])[0]
        self.assertEqual(take["voice"], "Grandpa")
        full = json.loads(call(self.base + f"/api/takes/{take['id']}")[1])
        self.assertEqual(full["params"]["voice"], {"id": v["id"]}); self.assertNotIn("ref_audio", full["params"])   # the clip is not copied into history
        st, sample, h = call(self.base + f"/api/voices/{v['id']}/sample")
        self.assertEqual(sample[:4], b"RIFF"); self.assertEqual(h["Content-Type"], "audio/wav")

    def test_design_voice_becomes_instructions(self):
        st, body, _ = call(self.base + "/api/voices", {"type": "design", "name": "Narrator", "prompt": "A deep calm male narrator"})
        self.assertEqual(st, 201)
        vid = json.loads(body)["id"]
        call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "voice": {"id": vid}})
        sent = json.loads(Upstream.seen[-1][2])
        self.assertEqual(sent["instructions"], "A deep calm male narrator"); self.assertNotIn("ref_audio", sent); self.assertNotIn("voice", sent)

    def test_voice_rules(self):
        self.assertEqual(self.clone(consent=False)[0], 400)
        self.assertEqual(self.clone(transcript="")[0], 400)
        self.assertEqual(self.clone(sample=base64.b64encode(b"ID3notwav").decode())[0], 400)
        self.assertEqual(self.clone(sample=base64.b64encode(wav(1.0)).decode())[0], 400)       # too short to clone from
        self.assertEqual(self.clone(sample=base64.b64encode(wav(61.0)).decode())[0], 400)
        self.assertEqual(self.clone(sample="%%%")[0], 400)
        self.assertEqual(call(self.base + "/api/voices", {"type": "design", "name": "x"})[0], 400)
        self.assertEqual(call(self.base + "/api/voices", {"type": "other", "name": "x"})[0], 400)
        self.assertEqual(self.clone(name="")[0], 400)
        self.assertEqual(self.clone(language="english; drop")[0], 400)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "voice": {"id": "voice_0000000000000000"}})[0], 400)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi", "voice": {"name": 1}})[0], 400)

    def test_voice_edit_list_delete(self):
        vid = json.loads(self.clone("One")[1])["id"]
        st, body, _ = call(self.base + f"/api/voices/{vid}", {"name": "Renamed", "transcript": "new words"}, method="PATCH")
        self.assertEqual(st, 200); self.assertEqual(json.loads(body)["name"], "Renamed")
        lst = json.loads(call(self.base + "/api/voices")[1])
        self.assertEqual(lst["object"], "list"); self.assertEqual([v["name"] for v in lst["data"]], ["Renamed"])
        self.assertEqual(lst["data"][0]["transcript"], "new words")
        st, body, _ = call(self.base + f"/api/voices/{vid}", method="DELETE")
        self.assertTrue(json.loads(body)["deleted"])
        self.assertEqual(call(self.base + f"/api/voices/{vid}", method="DELETE")[0], 404)
        self.assertEqual(call(self.base + "/api/voices/../../etc")[0], 404)

    def test_clone_sample_can_be_replaced_with_its_words(self):
        vid = json.loads(self.clone("Long", sample=base64.b64encode(wav(30.0)).decode())[1])["id"]
        short = base64.b64encode(wav(12.0)).decode()
        self.assertEqual(call(self.base + f"/api/voices/{vid}", {"sample": short}, method="PATCH")[0], 400)     # a clip without its words
        st, body, _ = call(self.base + f"/api/voices/{vid}", {"sample": short, "transcript": "fewer words"}, method="PATCH")
        self.assertEqual(st, 200)
        v = json.loads(body)
        self.assertEqual(v["id"], vid); self.assertAlmostEqual(v["secs"], 12.0); self.assertEqual(v["transcript"], "fewer words")
        with wave.open(io.BytesIO(call(self.base + f"/api/voices/{vid}/sample")[1])) as w:
            self.assertEqual(w.getnframes(), 12 * 16000)
        self.assertEqual(call(self.base + f"/api/voices/{vid}", {"sample": base64.b64encode(wav(1.0)).decode(), "transcript": "x"}, method="PATCH")[0], 400)
        did = json.loads(call(self.base + "/api/voices", {"type": "design", "name": "D", "prompt": "Deep"})[1])["id"]
        self.assertEqual(call(self.base + f"/api/voices/{did}", {"sample": short, "transcript": "x"}, method="PATCH")[0], 400)

    def test_transcription_passes_the_form_through_and_keeps_the_result(self):
        body, ctype = multipart({"model": "asr", "language": "en", "response_format": "json"}, "clip.wav", wav(1.5))
        st, out, _ = call(self.base + "/proxy/m/v1/audio/transcriptions", body, {"Content-Type": ctype})
        self.assertEqual(st, 200); self.assertEqual(json.loads(out)["text"], "hello world")
        self.assertEqual(Upstream.seen[-1][2], body)                     # unchanged
        lst = json.loads(call(self.base + "/api/transcripts")[1])
        self.assertEqual(lst[0]["name"], "clip.wav"); self.assertEqual(lst[0]["text"], "hello world"); self.assertEqual(lst[0]["secs"], 1.5)
        full = json.loads(call(self.base + f"/api/transcripts/{lst[0]['id']}")[1])
        self.assertEqual(full["result"]["segments"][0]["end"], 1.5); self.assertEqual(full["params"]["language"], "en")
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/transcriptions", b"x", {"Content-Type": "text/plain"})[0], 400)
        nofile, ctype = multipart({"model": "asr"}, "a.wav", b"")
        nofile = nofile.replace(b'; filename="a.wav"', b"")
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/transcriptions", nofile, {"Content-Type": ctype})[0], 400)

    def test_search_and_clear_history(self):
        for t in ("apples and pears", "bananas"):
            call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": t})
        self.assertEqual([x["text"] for x in json.loads(call(self.base + "/api/takes?q=pear")[1])], ["apples and pears"])
        tid = json.loads(call(self.base + "/api/takes")[1])[0]["id"]
        call(self.base + f"/api/takes/{tid}", method="DELETE")
        self.assertEqual(len(json.loads(call(self.base + "/api/takes")[1])), 1)
        call(self.base + "/api/takes", method="DELETE")
        self.assertEqual(json.loads(call(self.base + "/api/takes")[1]), [])

    def test_history_is_trimmed_to_the_limits(self):
        keep, kb = server.CFG["keep"], server.CFG["keep_bytes"]
        server.CFG["keep"] = 3
        try:
            for i in range(5):
                call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": f"take {i}"})
            self.assertEqual([x["text"] for x in json.loads(call(self.base + "/api/takes")[1])], ["take 4", "take 3", "take 2"])
            server.CFG["keep_bytes"] = 25
            call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "big"})
            self.assertEqual([x["text"] for x in json.loads(call(self.base + "/api/takes")[1])], ["big", "take 4"])
        finally:
            server.CFG["keep"], server.CFG["keep_bytes"] = keep, kb

    def test_one_request_at_a_time_per_person(self):
        server.BUSY.add(0)
        try:
            st, body, _ = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi"})
            self.assertEqual(st, 429); self.assertIn(b"one request at a time", body)
        finally:
            server.BUSY.discard(0)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi"})[0], 200)


class Accounts(unittest.TestCase):
    """With accounts on, everything is per person and writes need the X-SUI header."""

    @classmethod
    def setUpClass(cls):
        server.CFG["db"] = str(Path(tempfile.mkdtemp()) / "a.db")
        server.db().close()
        cls.up = serve(Upstream)
        server.ENDPOINTS.clear()
        server.ENDPOINTS["m"] = {"url": f"http://127.0.0.1:{cls.up.server_port}", "key": "sekret"}
        a = accounts.Auth(server.CFG["db"])
        a.add("ann", "correct horse battery"); a.add("bob", "correct horse battery 2")
        cls.srv = serve(server.Handler, allow_any_host=False, auth=a)
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    def login(self, name, pw):
        st, body, h = call(self.base + "/api/auth/login", {"name": name, "password": pw}, {"X-SUI": "1"})
        self.assertEqual(st, 200)
        return {"Cookie": h["Set-Cookie"].split(";")[0], "X-SUI": "1"}

    def test_signed_out_is_refused(self):
        self.assertEqual(call(self.base + "/api/config")[0], 401)
        self.assertEqual(call(self.base + "/proxy/m/v1/models")[0], 401)
        self.assertEqual(json.loads(call(self.base + "/api/auth/me")[1])["auth"], True)

    def test_writes_need_the_header(self):
        ann = self.login("ann", "correct horse battery")
        st, _, _ = call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "Hi"}, {"Cookie": ann["Cookie"]})
        self.assertEqual(st, 403)

    def test_voices_and_history_are_per_person(self):
        ann, bob = self.login("ann", "correct horse battery"), self.login("bob", "correct horse battery 2")
        st, body, _ = call(self.base + "/api/voices", {"type": "design", "name": "Mine", "prompt": "Bright"}, ann)
        vid = json.loads(body)["id"]
        call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "ann's words"}, ann)
        self.assertEqual(json.loads(call(self.base + "/api/voices", headers=bob)[1])["data"], [])
        self.assertEqual(json.loads(call(self.base + "/api/takes", headers=bob)[1]), [])
        self.assertEqual(call(self.base + f"/api/voices/{vid}", headers=bob)[0], 404)
        self.assertEqual(call(self.base + "/proxy/m/v1/audio/speech", {"model": "tts", "input": "x", "voice": {"id": vid}}, bob)[0], 400)
        tid = json.loads(call(self.base + "/api/takes", headers=ann)[1])[0]["id"]
        self.assertEqual(call(self.base + f"/api/takes/{tid}/audio", headers=bob)[0], 404)
        call(self.base + f"/api/takes/{tid}", headers=bob, method="DELETE")
        self.assertEqual(len(json.loads(call(self.base + "/api/takes", headers=ann)[1])), 1)


class Wav(unittest.TestCase):
    def test_info_and_fix(self):
        self.assertAlmostEqual(server.wav_info(wav(2.0))[0], 2.0)
        s = wav(1.0, 24000, streamed=True)
        self.assertAlmostEqual(server.wav_info(s)[0], 1.0)
        fixed = server.fix_wav(s)
        with wave.open(io.BytesIO(fixed)) as w:
            self.assertEqual(w.getnframes(), 24000)
        self.assertIsNone(server.wav_info(b"ID3xxxx"))
        self.assertEqual(server.fix_wav(b"ID3xxxx"), b"ID3xxxx")
        self.assertEqual(server.sniff_audio(b"OggS...."), "audio/ogg")


if __name__ == "__main__":
    unittest.main()
