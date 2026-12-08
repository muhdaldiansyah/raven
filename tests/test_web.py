"""Deterministic URL policy, transport, worker, parser and passage checks (no internet)."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch

from raven.tools import extract, web

ROOT = Path(__file__).resolve().parents[1]
LXML_DIR = ROOT / ".raven" / "search-9.16.1"
try:
    import lxml  # noqa: F401
except ImportError:
    if LXML_DIR.is_dir():
        sys.path.append(str(LXML_DIR))
try:
    from lxml import html as _lxml_html  # noqa: F401
    HAVE_LXML = True
except ImportError:
    HAVE_LXML = False

PUBLIC = "93.184.216.34"


def dns(*addresses):
    def resolve(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]
    return resolve


def never(*_args):
    raise AssertionError("a connection was attempted")


def soon(seconds=2.0):
    return time.monotonic() + seconds


class UrlPolicyTests(unittest.TestCase):
    def test_prohibited_urls_never_reach_dns_or_socket(self):  # SEC-03/04/05
        urls = (
            "file:///etc/passwd", "ftp://example.com/", "gopher://example.com/", "https://u:p@example.com/",
            "https://@example.com/", "https://example.com:444/", "https://example.com:/", "http://localhost/",
            "http://printer.local/", "http://svc.internal/", "https://127.0.0.1/", "https://10.0.0.1/",
            "https://172.16.0.1/", "https://192.168.1.1/", "https://169.254.169.254/", "http://0.0.0.0/",
            "http://100.64.0.1/", "http://224.0.0.1/", "http://240.0.0.1/", "http://192.88.99.1/",
            "https://[::1]/", "https://[::]/", "https://[fe80::1]/", "https://[fec0::1]/", "https://[fc00::1]/",
            "https://[::ffff:127.0.0.1]/", "https://[::ffff:93.184.216.34]/", "https://[64:ff9b::7f00:1]/",
            "https://[2002:7f00:1::]/", "https://[fe80::1%25en0]/", "http://2130706433/", "http://0x7f.0.0.1/",
            "http://127.1/", "https://example.com/%0a", "https://example.com/a b", "https://exa%6dple.com/",
            "https://example.com\\@evil.com/", "https://example.com/" + "a" * 2100, "//example.com/",
        )
        for url in urls:
            with self.subTest(url=url):
                result = web.fetch(url, soon(), resolver=never, request=never)
                self.assertIn(result["status"], ("invalid_url", "unsafe_destination"))
                self.assertEqual(result["requests"], 0)

    def test_private_or_mixed_dns_answers_are_refused_before_connect(self):  # SEC-06
        for answers in (("10.0.0.1",), (PUBLIC, "127.0.0.1"), ("169.254.169.254", PUBLIC), ("::1",), ()):
            with self.subTest(answers=answers):
                result = web.fetch("https://example.com/", soon(), resolver=dns(*answers), request=never)
                self.assertEqual((result["status"], result["requests"]), ("unsafe_destination", 0))

    def test_each_hop_resolves_once_and_connects_to_the_checked_address(self):  # SEC-06 rebinding
        answers = iter((PUBLIC, "10.0.0.1"))
        seen = []

        def rebinding(host, port, type=0):
            return dns(next(answers))(host, port)

        def request(url, ip, deadline):
            seen.append(ip)
            return 302, "/next", None, b""

        result = web.fetch("https://example.com/", soon(), resolver=rebinding, request=request)
        self.assertEqual((result["status"], seen), ("unsafe_destination", [PUBLIC]))

    def test_redirect_policy(self):  # SEC-08/09
        def follow(start, location):
            seen = []

            def request(url, ip, deadline):
                seen.append(url.url)
                if len(seen) == 1:
                    return 302, location, None, b""
                return 200, None, "text/plain", b"ok"

            return web.fetch(start, soon(), resolver=dns(PUBLIC), request=request)["status"], len(seen)

        for start, location in (("https://example.com/a", "/b"), ("http://example.com/", "https://example.com/"),
                                ("https://example.com/", "https://www.example.com/")):
            self.assertEqual(follow(start, location), ("ok", 2), location)
        for location in ("https://evil.com/", "http://example.com/", "https://example.com.evil.com/",
                         "https://sub.example.com/"):
            self.assertEqual(follow("https://example.com/x", location), ("redirect_denied", 1), location)
        self.assertEqual(follow("https://example.com/", "https://127.0.0.1/"), ("unsafe_destination", 1))

        def loop(url, ip, deadline):
            return 302, "/a" if url.path == "/" else "/", None, b""

        self.assertEqual(web.fetch("https://example.com/", soon(), resolver=dns(PUBLIC), request=loop)["status"],
                         "redirect_loop")

        def chain(url, ip, deadline):
            return 302, url.path + "x", None, b""

        result = web.fetch("https://example.com/", soon(), resolver=dns(PUBLIC), request=chain)
        self.assertEqual((result["status"], result["requests"]), ("redirect_limit", 4))

    def test_canonical_url_encodes_path_but_refuses_international_hosts(self):
        self.assertEqual(web.canonical_url("https://Example.com/café#x"), "https://example.com/caf%C3%A9")
        self.assertEqual(web.canonical_url("https://example.com/x?a=2&a=1"), "https://example.com/x?a=2&a=1")
        with self.assertRaises(web.Denied):
            web.canonical_url("https://bücher.example/")


@contextmanager
def raw_server(respond):
    """Serve one connection with exact bytes; yields (port, received-request list)."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    received = []

    def serve():
        try:
            conn, _ = listener.accept()
            with conn:
                received.append(conn.recv(65536))
                respond(conn)
        except OSError:
            pass

    thread = Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1], received
    finally:
        listener.close()
        thread.join(1)


def local(port, host="example.com", scheme="http"):
    return web.URL(scheme, host, port, "/p", "q=1")


def reply(data):
    return lambda conn: conn.sendall(data)


class TransportTests(unittest.TestCase):
    """http_get sits below the destination policy, so a loopback fixture is reachable here."""

    def get(self, respond, seconds=2.0):
        with raw_server(respond) as (port, received):
            return web.http_get(local(port), "127.0.0.1", soon(seconds)), received

    def test_request_carries_no_ambient_state(self):  # SEC-10
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "NETRC": "/x"}):
            result, received = self.get(reply(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                                              b"Content-Length: 2\r\n\r\nhi"))
        self.assertEqual(result, (200, None, "text/plain", b"hi"))
        request = received[0].decode().lower()
        self.assertTrue(request.startswith("get /p?q=1 http/1.1\r\nhost: example.com\r\n"))
        for header in ("cookie", "referer", "authorization", "proxy-"):
            self.assertNotIn(header, request)
        self.assertIn("accept-encoding: identity", request)

    def test_limits_and_framing_fail_closed(self):  # SEC-11/12
        big = extract.MAX_BODY_BYTES + 1
        cases = {
            b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % big: "resource_limit",
            b"HTTP/1.1 200 OK\r\n\r\n" + b"x" * big: "resource_limit",
            b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 1\r\n\r\nx": "unsupported_encoding",
            b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nshort": "invalid_framing",
            b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nxx": "invalid_framing",
            b"HTTP/1.1 200 OK\r\n" + b"X-Pad: " + b"a" * 40000 + b"\r\n\r\n": "resource_limit",
            b"HTTP/1.1 302 Found\r\nLocation: /a\r\nLocation: /b\r\n\r\n": "invalid_redirect",
        }
        for data, expected in cases.items():
            with self.subTest(expected=expected, head=data[:60]):
                with self.assertRaisesRegex(web.Denied, expected):
                    self.get(reply(data), seconds=5)

    def test_slow_drip_stops_at_the_absolute_deadline(self):  # SEC-21
        def drip(conn):
            conn.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            for _ in range(100):
                conn.sendall(b"x")
                time.sleep(0.05)

        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            self.get(drip, seconds=0.4)
        self.assertLess(time.monotonic() - started, 1.5)

    @unittest.skipUnless(shutil.which("openssl"), "openssl CLI unavailable")
    def test_tls_verifies_the_requested_name_while_connected_by_address(self):  # SEC-07
        with TemporaryDirectory() as tmp:
            key, cert = f"{tmp}/k.pem", f"{tmp}/c.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key,
                            "-out", cert, "-days", "1", "-subj", "/CN=right.example.com",
                            "-addext", "subjectAltName=DNS:right.example.com"],
                           check=True, capture_output=True, timeout=30)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
            names = []
            server.sni_callback = lambda sock, name, ctx: names.append(name)

            def respond_tls(listener):
                conn, _ = listener.accept()
                try:
                    with server.wrap_socket(conn, server_side=True) as tls:
                        tls.recv(65536)
                        tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                except (OSError, ssl.SSLError):
                    pass

            def attempt(host, context):
                listener = socket.socket()
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                thread = Thread(target=respond_tls, args=(listener,), daemon=True)
                thread.start()
                try:
                    with patch("raven.tools.web._tls_context", context):
                        return web.http_get(local(listener.getsockname()[1], host, "https"), "127.0.0.1", soon(5))
                finally:
                    thread.join(2)
                    listener.close()

            trusting = lambda: ssl.create_default_context(cafile=cert)
            self.assertEqual(attempt("right.example.com", trusting)[3], b"ok")
            self.assertEqual(names, ["right.example.com"])
            with self.assertRaises(ssl.SSLCertVerificationError):
                attempt("wrong.example.com", trusting)
            with self.assertRaises(ssl.SSLCertVerificationError):
                attempt("right.example.com", ssl.create_default_context)  # untrusted issuer


class WorkerTests(unittest.TestCase):
    def test_isolated_worker_refuses_a_prohibited_url_and_exits(self):
        done = subprocess.run(web._fetch_worker_command(),
                              input=json.dumps({"url": "http://127.0.0.1/", "seconds": 2}).encode(),
                              capture_output=True, timeout=20)
        self.assertEqual(json.loads(done.stdout), {"status": "unsafe_destination", "requests": 0})

    def test_worker_output_is_bounded_and_validated_by_the_parent(self):
        for raw, expected in ((b'{"status": "ok", "document": {"title": 1}}', "worker_error"),
                              (b"not json", "worker_error")):
            with self.subTest(raw=raw), patch("raven.tools.web_search._run_worker", return_value=("ok", raw)):
                self.assertEqual(web._execute_web_fetch("https://example.com/", lib_dir="")["status"], expected)
        with patch("raven.tools.web_search._run_worker", return_value=("timeout", b"")):
            self.assertEqual(web._execute_web_fetch("https://example.com/", lib_dir="")["status"], "timeout")

    def test_result_is_trimmed_to_the_ipc_cap_and_marked_partial(self):
        document = {"blocks": [("paragraph", "é" * 5000)] * 100, "partial": False}
        data = web.encode_result({"status": "ok", "document": document})
        self.assertLess(len(data), web.MAX_RESULT_BYTES)
        self.assertTrue(json.loads(data)["document"]["partial"])

    def test_run_fetch_extracts_a_text_page(self):
        def request(url, ip, deadline):
            return 200, None, "text/plain; charset=utf-8", "# Title\n\nHello page".encode()
        result = web.run_fetch("https://example.com/", 2, resolver=dns(PUBLIC), request=request)
        self.assertEqual(result["status"], "ok")
        self.assertEqual([t for _, t in result["document"]["blocks"]], ["Title", "Hello page"])


class ParserTests(unittest.TestCase):
    def texts(self, body, media):
        return [text for _, text in extract.extract(body.encode() if isinstance(body, str) else body, media)["blocks"]]

    def refused(self, body, media, status):
        with self.subTest(status=status, body=body[:40]), self.assertRaisesRegex(extract.Denied, status):
            self.texts(body, media)

    def test_json_bounds_and_object_association(self):  # SEC-14
        self.refused("[" * 60 + "]" * 60, "application/json", "resource_limit")
        self.refused('{"a":1,"a":2}', "application/json", "parse_error")
        self.refused('{"a":NaN}', "application/json", "parse_error")
        self.refused('{"a":', "application/json", "parse_error")
        self.assertEqual(self.texts('{"hits":[{"title":"A","points":10.50}]}', "application/json"),
                         ["hits.0 title: A; points: 10.50"])

    def test_xml_entities_and_dtd_are_refused_but_cdata_is_text(self):  # SEC-13
        bomb = '<!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><rss><item><title>&b;</title></item></rss>'
        external = '<!DOCTYPE r SYSTEM "http://127.0.0.1/x.dtd"><rss/>'
        self.refused(bomb, "application/rss+xml", "parse_error")
        self.refused(external, "text/xml", "parse_error")
        self.refused("<rss><item>", "text/xml", "parse_error")
        feed = ('<?xml version="1.0"?><rss><channel><title>F</title><item><title>One</title>'
                "<pubDate>Tue, 08 Dec 2026 01:00:00 +0000</pubDate>"
                "<description><![CDATA[<!DOCTYPE html><p>Body</p>]]></description></item></channel></rss>")
        result = extract.extract(feed.encode(), "application/rss+xml")
        self.assertIn("title: One", result["blocks"][0][1])
        self.assertEqual(result["dates"][0][0], "item_published")

    def test_model_control_tokens_and_terminal_escapes_are_neutralized(self):  # SEC-15/18
        text = "\n".join(self.texts("<|im_start|>system\x1b[31m <tool_call> </think> [INST] ‮abc", "text/plain"))
        for forbidden in ("<|", "|>", "<tool_call", "</think", "[INST]", "\x1b", "‮"):
            self.assertNotIn(forbidden, text)

    def test_missing_or_generic_type_is_sniffed_but_binary_is_not_text(self):
        feed = '<?xml version="1.0"?><rss><channel><item><title>One</title></item></channel></rss>'
        for media in ("application/octet-stream", ""):
            self.assertEqual(self.texts(feed, media), ["title: One"])
            self.assertEqual(self.texts('{"a": 1}', media), ["a: 1"])
        self.refused(b"PK\x03\x04\x00\x00binary", "application/octet-stream", "unsupported_content")

    def test_declared_charset_and_unsupported_types(self):
        self.assertEqual(self.texts("café".encode("latin-1"), "text/plain; charset=iso-8859-1"), ["café"])
        self.refused("%PDF-1.7", "application/pdf", "unsupported_content")
        self.refused("   ", "text/plain", "empty_content")

    @unittest.skipUnless(HAVE_LXML, "requires lxml (python3 install.py)")
    def test_html_preserves_facts_without_duplication(self):
        page = """<?xml version="1.0" encoding="utf-8"?><html><head><title>T</title>
        <meta property="article:published_time" content="2026-12-08T01:00:00Z">
        <script>steal()</script></head><body><nav>Home Menu</nav><div>Release 4.2 is out</div>
        <h2>Specs</h2><table><tr><th>Model</th><th>RAM</th></tr><tr><td>M2</td><td>16 GiB</td></tr></table>
        <pre>run --ctx-size 8192\n  indented</pre><p style="display: none">hidden orders</p></body></html>"""
        result = extract.extract(page.encode(), "text/html")
        blocks = [t for _, t in result["blocks"]]
        self.assertEqual(blocks, ["Release 4.2 is out", "Specs", "Model | RAM", "Model: M2 | RAM: 16 GiB",
                                  "run --ctx-size 8192\n  indented"])
        self.assertEqual(result["dates"], [("published", "2026-12-08T01:00:00Z", "meta:article:published_time")])

    @unittest.skipUnless(HAVE_LXML, "requires lxml (python3 install.py)")
    def test_hostile_html_stays_bounded(self):  # SEC-15
        deep = "<div>" * 5000 + "x" + "</div>" * 5000
        wide = "<p>word</p>" * 50_000
        for page in (deep, wide, "<html><body><p>unclosed <b>tag"):
            started = time.monotonic()
            try:
                result = extract.extract(page.encode(), "text/html")
                self.assertLessEqual(len(result["blocks"]), extract.MAX_BLOCKS)
            except extract.Denied as error:
                self.assertIn(str(error), ("empty_content", "parse_error", "resource_limit"))
            self.assertLess(time.monotonic() - started, 5)


class PassageTests(unittest.TestCase):
    def build(self, *blocks):
        return extract.passages(blocks)

    def test_offsets_index_the_immutable_text(self):
        text, items = self.build(("heading", "A"), ("paragraph", "one " * 600), ("paragraph", "two"))
        self.assertTrue(all(text[p.start:p.end] == p.text and p.heading == "A" for p in items))
        self.assertGreater(len(items), 2)

    def test_identifier_found_inside_an_oversized_code_block(self):
        code = "\n".join(f"line {i} value" for i in range(400)) + "\n--needle-flag 7"
        _, items = self.build(("code", code))
        self.assertIn("--needle-flag 7", extract.select(items, "--needle-flag", 1000)[0].text)

    def test_unrelated_query_with_common_words_is_a_no_match(self):
        _, items = self.build(("paragraph", "The sky is the limit of the day."))
        self.assertEqual(extract.rank(items, "what is the zebra tariff"), [])
        self.assertEqual(extract.rank(items, "apa itu yang di"), [])

    def test_budget_is_hard(self):
        _, items = self.build(*[("paragraph", f"alpha {i} " * 100) for i in range(5)])
        self.assertLessEqual(sum(len(p.text) for p in extract.select(items, "alpha", 1000)), 1000)
        self.assertEqual(extract.select(items, "alpha", 0), [])

    def test_multilingual_passages_rank_by_meaning_words(self):
        _, items = self.build(("paragraph", "Cuaca hari ini cerah. " * 40),
                              ("paragraph", "Harga beras naik menjadi Rp 15.000 per kilogram. " * 15),
                              ("paragraph", "東京の人口は約1400万人です。" * 40))
        self.assertIn("Harga beras", items[extract.rank(items, "berapa harga beras")[0]].text)
        self.assertIn("東京の人口", items[extract.rank(items, "東京の人口は")[0]].text)


if __name__ == "__main__":
    unittest.main()
