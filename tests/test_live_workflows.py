"""Loopback server integration tests; no network outside the test process."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
import unittest
from urllib.parse import urlsplit, parse_qs

from breaklab.live import compare_local_servers, _base_url, _url


@contextmanager
def serve(pages):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlsplit(self.path)
            if u.path != "/products":
                self.send_response(404)
                self.end_headers()
                return
            cursor = parse_qs(u.query).get("cursor", [None])[0]
            payload = pages.get(cursor)
            if payload is None:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def config():
    return {"scenarios": [{"id": "catalog", "path": "/products", "settings": {"max_pages": 10}}]}


class LiveWorkflowTests(unittest.TestCase):
    def test_detects_missing_item_at_end_of_cursor_chain(self):
        old = {None: {"items": [{"id": "a"}, {"id": "b"}], "next_cursor": "next"},
               "next": {"items": [{"id": "c"}, {"id": "d"}], "next_cursor": None}}
        new = {None: {"items": [{"id": "a"}, {"id": "b"}], "next_cursor": "next"},
               "next": {"items": [{"id": "c"}], "next_cursor": None}}
        with serve(old) as oldurl, serve(new) as newurl:
            report = compare_local_servers(oldurl, newurl, config())
        self.assertEqual(report["breaking_count"], 1)
        self.assertEqual(report["findings"][0]["code"], "workflow.items_missing")

    def test_same_dataset_different_page_sizes_pass(self):
        old = {None: {"items": [{"id": "a"}], "next_cursor": "n"},
               "n": {"items": [{"id": "b"}], "next_cursor": None}}
        new = {None: {"items": [{"id": "a"}, {"id": "b"}], "next_cursor": None}}
        with serve(old) as oldurl, serve(new) as newurl:
            report = compare_local_servers(oldurl, newurl, config())
        self.assertEqual(report["breaking_count"], 0)
        self.assertEqual(report["findings"], [])

    def test_rejects_remote_domain_without_issuing_request(self):
        for name in ["http://example.com:80", "http://127.0.0.1:80@evil.com:80", "https://127.0.0.1:443", "http://localhost:8000"]:
            with self.subTest(base=name), self.assertRaises(ValueError):
                _base_url(name)

    def test_rejects_absolute_path_traversal(self):
        for path in ["//evil", "/../secret", "/a?b=c", "http://example.com"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                _url("http://127.0.0.1:8000", path, {})


if __name__ == "__main__":
    unittest.main()
