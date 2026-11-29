import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from workload.server import Handler


class ProbeBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def test_healthy_release_returns_identity_and_label(self):
        with patch.dict(
            os.environ, {"RELEASE_ID": "test-v2", "FAIL_READINESS": "false"}
        ):
            with urllib.request.urlopen(self.url + "/ready") as response:
                body = json.load(response)
                self.assertEqual(response.status, 200)
                self.assertEqual(body["release"], "test-v2")
                self.assertEqual(body["traffic"], "generated-local-test")

    def test_failure_is_readiness_only(self):
        with patch.dict(os.environ, {"FAIL_READINESS": "true"}):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                urllib.request.urlopen(self.url + "/ready")
            self.assertEqual(failed.exception.code, 503)
            with urllib.request.urlopen(self.url + "/health") as response:
                self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()
