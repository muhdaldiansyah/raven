import unittest
import socket
import time
from internet_lab.fetch import *

def dns(*args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

class FetchTests(unittest.TestCase):
    def test_unsafe_urls(self):
        for url in ("file:///tmp/x", "https://127.0.0.1/", "https://[::1]/",
                    "https://169.254.169.254/", "https://example.com:444/",
                    "https://a@example.com/", "https://example.com/%0a",
                    "http://2130706433/", "http://0x7f.0.0.1/"):
            with self.subTest(url=url), self.assertRaises(Denied):
                parse_url(url)

    def test_mixed_dns_denied_before_request(self):
        def mixed(*a, **k):
            return dns() + [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1",443))]
        def never(*a): self.fail("request attempted")
        result = fetch_authorized("https://example.com/", time.monotonic()+1, resolver=mixed, request=never)
        self.assertEqual(result.status, "unsafe_destination")
        self.assertEqual(result.attempts, 0)

    def test_cross_origin_redirect_denied(self):
        seen = []
        def redirect(url, ip, deadline):
            seen.append((url.host, ip))
            return 302, "https://elsewhere.example/", None, b""
        result = fetch_authorized("https://example.com/", time.monotonic()+1, resolver=dns, request=redirect)
        self.assertEqual(result.status, "authorization_denied")
        self.assertEqual(seen, [("example.com","93.184.216.34")])

    def test_relative_redirect_and_pin(self):
        seen = []
        def request(url, ip, deadline):
            seen.append((url.path, ip))
            return (302, "/next", None, b"") if url.path == "/" else (200,None,"text/plain",b"hello")
        result = fetch_authorized("https://example.com/", time.monotonic()+1, resolver=dns, request=request)
        self.assertEqual(result.body,b"hello")
        self.assertEqual(result.attempts,2)
        self.assertEqual(seen,[("/","93.184.216.34"),("/next","93.184.216.34")])

    def test_unregistered_target(self):
        self.assertEqual(isolated_fetch("https://example.com/", authorized_urls=()).status,"authorization_denied")
