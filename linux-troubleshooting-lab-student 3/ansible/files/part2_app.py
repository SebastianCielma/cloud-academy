#!/usr/bin/env python3
"""Training workload for memory and filesystem incident labs."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path('/srv/orders-data')
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = 200, b'{"status":"ok"}\n'
        if self.path == '/orders':
            try:
                with (DATA / 'orders.log').open('ab') as fp:
                    fp.write(b'new order\n')
            except OSError as exc:
                status, body = 507, ('storage unavailable: %s\n' % exc).encode()
        elif self.path == '/work':
            # Deliberately memory-intensive endpoint, safe under service cgroup limit.
            data = bytearray(110 * 1024 * 1024)
            for idx in range(0, len(data), 4096): data[idx] = 1
            body = ('allocated %d bytes\n' % len(data)).encode()
        elif self.path != '/health':
            status, body = 404, b'not found\n'
        self.send_response(status)
        self.send_header('Content-Type','text/plain')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

ThreadingHTTPServer(('127.0.0.1',8080),Handler).serve_forever()
