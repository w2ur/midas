"""The defects an independent review reproduced on 28 December 2026: brains.

Regression: 876d980f4 (the first version of season 2). See each test.
"""

import http.server
import json
import threading

import pytest

from v2.duel import brains

# --- 5 and 13. what outside services can send back -------------------------------------

KEY = "aB3" * 11  # no real key: 33 letters and digits in a row


def served(body, status=502):
    """Ask a real local server, through the real curl, for this exact body."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        config = {**brains.CONFIG, "services": {"mistral": {"url": url, "models": ["m"]}}}
        return brains.ask("frenchie", "x", lambda d: True, sleep=lambda s: None, config=config)
    finally:
        server.shutdown()
        server.server_close()


def test_bytes_that_are_not_text_are_a_failed_answer_not_a_crash():
    assert served(b"caf\xe9 bad gateway").absent


def test_an_endless_nesting_is_a_failed_answer_not_a_crash():
    deep = {"choices": [{"message": {"content": '{"a":' * 50_000 + "}"}}]}
    assert served(json.dumps(deep).encode(), 200).absent


@pytest.mark.parametrize("text", [
    f"bad key {KEY}", f"api_key={KEY}", "api_key=short1", '{"api-key": "short1"}', "token: short1",
    "x " * 90 + KEY,  # a key cut by the length limit is still a key
])
def test_no_shape_of_key_is_recorded(text):
    notes = json.dumps(served(text.encode()).attempts)
    assert KEY[:12] not in notes and "short1" not in notes
