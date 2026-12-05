"""A tiny local OpenAI-compatible server for tests (no real model, no internet)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeLLMServer:
    """Serves POST /chat/completions.

    `script` is a list of (status, body, headers) used in order for the first
    requests; after that `default(request_json)` builds a 200 answer.
    Every request body and its headers are recorded in `requests`.
    """

    def __init__(self, default=None):
        self.script: list[tuple[int, object, dict]] = []
        self.requests: list[dict] = []
        self.default = default or (lambda request: {"tags": [], "summary": "ok", "needs_review": False})
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output quiet
                pass

            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                server.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if server.script:
                    status, payload, headers = server.script.pop(0)
                else:
                    status, headers = 200, {}
                    content = server.default(body)
                    payload = {"choices": [{"message": {"role": "assistant",
                               "content": content if isinstance(content, str) else json.dumps(content)}}]}
                data = (payload if isinstance(payload, str) else json.dumps(payload)).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._httpd.server_address[1]}/v1"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> "FakeLLMServer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def user_payload(request_json: dict) -> dict:
    """The JSON document the pipeline put in the user message."""
    return json.loads(request_json["messages"][-1]["content"])
