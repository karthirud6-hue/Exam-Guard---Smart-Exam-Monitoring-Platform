"""
Serve the ExamGuard frontend on http://127.0.0.1:5500.

Like `python -m http.server`, but it tells the browser to check for a newer
version of every file on each load, so an updated page is never replaced by
an old copy from the browser's cache.

Run from this folder:
    ..\\backend\\venv\\Scripts\\python serve.py
"""
import functools
import http.server
from pathlib import Path

HOST = "127.0.0.1"
PORT = 5500


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()


if __name__ == "__main__":
    handler = functools.partial(NoCacheHandler, directory=str(Path(__file__).resolve().parent))
    with http.server.ThreadingHTTPServer((HOST, PORT), handler) as server:
        print(f"ExamGuard frontend: http://{HOST}:{PORT}/index.html")
        server.serve_forever()
