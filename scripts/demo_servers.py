"""Two minimal LOCAL demo servers; old returns 4 items, new silently drops 1.

Usage: python scripts/demo_servers.py
Then run `breaklab local-workflow-run` with ports 8101/8102.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit
import json


def server(port: int, *, regression: bool) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path != "/products":
                self.send_error(404)
                return
            cursor = parse_qs(url.query).get("cursor", [None])[0]
            if cursor is None:
                items, next_cursor = ["A", "B"], "page2"
            elif cursor == "page2":
                items, next_cursor = (["C"] if regression else ["C", "D"]), None
            else:
                self.send_error(404)
                return
            body = json.dumps({"items": [{"id": x} for x in items], "next_cursor": next_cursor}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    old, new = server(8101, regression=False), server(8102, regression=True)
    threads = [Thread(target=s.serve_forever, daemon=True) for s in (old, new)]
    for t in threads:
        t.start()
    print("Demo services available at http://127.0.0.1:8101 (old) and :8102 (new)", flush=True)
    print("Press Ctrl+C to quit", flush=True)
    try:
        while True:
            threads[0].join(timeout=1)
    except KeyboardInterrupt:
        pass
    finally:
        for s in (old, new):
            s.shutdown()
            s.server_close()


if __name__ == "__main__":
    main()
