#!/usr/bin/env python3
"""Exercise the release HTTPS reader on loopback with an ephemeral certificate.

This test requires the OpenSSL command-line tool to create a disposable key and
certificate. The key is created in an owner-only temporary directory.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import rmb_release as release


class Handler(BaseHTTPRequestHandler):
    """Return controlled release transport outcomes."""
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path in ('/redirect', '/insecure'):
            self.send_response(302)
            location = (f'https://localhost:{self.server.server_port}/asset' if self.path == '/redirect'
                        else 'http://127.0.0.1:1/no')
            self.send_header('Location', location)
            self.end_headers()
            return
        if self.path == '/missing':
            self.send_error(404)
            return
        if self.path == '/truncated':
            self.send_response(200)
            self.send_header('Content-Length', '20')
            self.end_headers()
            self.wfile.write(b'short')
            self.close_connection = True
            return
        if self.path == '/timeout':
            self.server.timeout_release.wait(2)
            return
        body = b'local-verified-asset'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='rmb-local-tls-')
        root = Path(cls.temp.name)
        key, cert = root / 'key.pem', root / 'cert.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=localhost', '-keyout', str(key), '-out', str(cert)],
                       capture_output=True, check=True)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.server.requests = []
        cls.server.timeout_release = threading.Event()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.opener = release.urllib.request.build_opener(
            release.urllib.request.ProxyHandler({}), release.SecureRedirect(),
            release.urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(cert))))

    @classmethod
    def tearDownClass(cls):
        cls.server.timeout_release.set()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def fetch(self, route, timeout=1):
        server, opener = self.server, self.opener

        class LocalTransport:
            def open(self, request, timeout):
                url = f'https://localhost:{server.server_port}{route}'
                return opener.open(release.urllib.request.Request(url, headers=dict(request.header_items())), timeout=timeout)

        with patch.object(release.urllib.request, 'build_opener', return_value=LocalTransport()), \
             patch.object(release, 'TIMEOUT', timeout):
            return release._fetch('https://github.com/jmcvetta/daily-driver/releases/download/v1.2.3/rmb-x86_64-unknown-linux-musl', 1024)

    def test_https_success_and_redirect(self):
        self.assertEqual(self.fetch('/redirect'), b'local-verified-asset')
        self.assertEqual(self.server.requests[-2:], ['/redirect', '/asset'])

    def test_insecure_redirect_missing_truncation_and_timeout_fail(self):
        for route in ('/insecure', '/missing', '/truncated', '/timeout'):
            with self.subTest(route=route), self.assertRaises(release.ReleaseError):
                self.fetch(route, timeout=0.2)
        self.server.timeout_release.set()


if __name__ == '__main__':
    unittest.main()
