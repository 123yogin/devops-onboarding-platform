"""Tiny sample app for the deploy portal: standard library only."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>hello-web</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F7F6F2;color:#16181D;
font-family:system-ui,sans-serif}main{padding:32px;max-width:36rem}h1{font-size:2.6rem;margin:0 0 .5rem}
p{color:#5B616B;font-size:1.1rem;line-height:1.5}</style></head><body><main>
<h1>It is live.</h1><p>This page was built, scanned and deployed by the deploy portal,
straight from a Git repository. Host: %s</p></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            body, ctype = b"ok\n", "text/plain"
        elif self.path == "/":
            body, ctype = (PAGE % os.uname().nodename).encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
