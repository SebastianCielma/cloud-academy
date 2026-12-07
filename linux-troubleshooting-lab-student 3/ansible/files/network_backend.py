#!/usr/bin/env python3
"""Local payments backend used as a safe network dependency."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PORT=int(os.environ.get('BACKEND_PORT','9090'))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status=200 if self.path=='/fulfill' else 404
        payload=b'payment ok\n' if status==200 else b'not found\n'
        self.send_response(status)
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
ThreadingHTTPServer(('0.0.0.0',PORT),Handler).serve_forever()
