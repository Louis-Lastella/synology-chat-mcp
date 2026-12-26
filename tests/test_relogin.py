"""Run: uv run python tests/test_relogin.py

Runs the real synology_api client against a fake DSM whose session can be killed.
"""
import base64
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from synology_api.exceptions import LoginError, UndefinedError

import synology_chat_mcp as server

MODULUS = rsa.generate_private_key(65537, 4096).public_key().public_numbers().n
SSID = base64.urlsafe_b64encode(X25519PrivateKey.generate().public_key().public_bytes_raw()).decode().rstrip("=")
INFO = {n: {"path": "entry.cgi", "maxVersion": 5} for n in ("SYNO.Chat.Channel", "SYNO.Chat.Post")}

logins = 0
valid_sid = None  # the one session the fake NAS accepts
login_ok = True
error_code = 119
posted = []  # accepted SYNO.Chat.Post calls: "file" or the message text


class FakeDSM(BaseHTTPRequestHandler):
    def _handle(self):
        global logins, valid_sid
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        query = parse_qs(urlsplit(self.path).query)
        if b"multipart" not in self.headers.get("Content-Type", "").encode():
            query |= parse_qs(body.decode())
        api = query["api"][0]
        if api == "SYNO.API.Auth.UIConfig":
            return self._reply({"success": True})
        if api == "SYNO.API.Encryption":
            return self._ok({"public_key": f"{MODULUS:x}", "cipherkey": "c", "ciphertoken": "t", "server_time": 1})
        if api == "SYNO.API.Info":
            return self._ok(INFO)
        if api == "SYNO.API.Auth":
            logins += 1
            if not login_ok:
                return self._reply({"success": False, "error": {"code": 400}})
            valid_sid = f"sid{logins}"
            return self._ok({"sid": valid_sid, "synotoken": "token"})
        # Chat calls send the session as _sid, the file upload as cookie
        if valid_sid not in (query.get("_sid", [None])[0], self.headers.get("Cookie", "").removeprefix("id=")):
            return self._reply({"success": False, "error": {"code": error_code}})
        if api == "SYNO.Chat.Post":
            posted.append(query["message"][0] if "message" in query else "file")
        self._ok({"channels": []})

    do_GET = do_POST = _handle

    def _ok(self, data):
        self._reply({"success": True, "data": data})

    def _reply(self, payload):
        self.send_response(200)
        self.send_header("Set-Cookie", f"_SSID={SSID}")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *args):
        pass


nas = HTTPServer(("127.0.0.1", 0), FakeDSM)
threading.Thread(target=nas.serve_forever, daemon=True).start()
os.environ |= {
    "SYNOLOGY_CHAT_URL": f"http://127.0.0.1:{nas.server_port}",
    "SYNOLOGY_CHAT_USER": "user",
    "SYNOLOGY_CHAT_PASS": "pass",
}

server.send_message(1, "first")
server.send_message(1, "second")
assert (logins, posted) == (1, ["first", "second"]), "a live session is reused"

for error_code in (106, 107, 119):
    valid_sid = None
    posted.clear()
    before = logins
    server.send_message(1, "again")
    assert (logins, posted) == (before + 1, ["again"]), f"{error_code}: one new login, sent once"

with tempfile.NamedTemporaryFile() as f:
    valid_sid = None
    posted.clear()
    assert server.send_file(1, f.name, "caption")["success"]
    assert posted == ["file", "caption"], "the upload reports 119 as a result, not as an exception"

# Other errors are passed on without a new login
valid_sid, error_code, before = None, 117, logins
try:
    server.list_channels()
    raise AssertionError("117 must be raised")
except UndefinedError as e:
    assert (e.error_code, logins) == (117, before)

# A rejected login surfaces after one attempt, and the next call can recover
error_code, login_ok = 119, False
try:
    server.list_channels()
    raise AssertionError("LoginError expected")
except LoginError:
    assert logins == before + 1
login_ok = True
assert server.list_channels() == []
print("ok")
