#!/usr/bin/env python3
"""Order API for diagnostic EC2 network laboratories."""
import os
import socket
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKEND_HOST=os.environ.get('BACKEND_HOST','127.0.0.1')
BACKEND_PORT=int(os.environ.get('BACKEND_PORT','9090'))
REQUIRE_DNS=os.environ.get('CHECK_UPSTREAM_DNS','0')=='1'

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=='/health':
            self.reply(200,b'healthy\n'); return
        if self.path!='/orders':
            self.reply(404,b'not found\n'); return
        try:
            if REQUIRE_DNS:
                socket.getaddrinfo('example.com',443,type=socket.SOCK_STREAM)
            with urllib.request.urlopen(f'http://{BACKEND_HOST}:{BACKEND_PORT}/fulfill',timeout=3) as response:
                data=response.read()
                if response.status!=200: raise RuntimeError(f'backend HTTP {response.status}')
            self.reply(200,b'order accepted: '+data)
        except (OSError,ValueError,RuntimeError,urllib.error.URLError) as exc:
            self.reply(502,(f'upstream unavailable: {type(exc).__name__}\n').encode())
    def reply(self,status,data):
        self.send_response(status)
        self.send_header('Content-Type','text/plain; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
ThreadingHTTPServer(('127.0.0.1',8080),Handler).serve_forever()
