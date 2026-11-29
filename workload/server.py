"""A local release probe: no customer data, credentials or external dependencies."""

import json
import os
import signal
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        failed = self.path == "/ready" and os.environ.get("FAIL_READINESS") == "true"
        status = 503 if failed else 200
        body = json.dumps(
            {
                "release": os.environ.get("RELEASE_ID", "unknown"),
                "pod": socket.gethostname(),
                "ready": not failed,
                "traffic": "generated-local-test",
            }
        ).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, pattern, *args):
        # Logs contain only controlled probe paths and local response codes.
        print(pattern % args, flush=True)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    signal.signal(
        signal.SIGTERM,
        lambda *_: threading.Thread(target=server.shutdown, daemon=True).start(),
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
