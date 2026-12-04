"""Who Studio answers: its own page and programs on the computer, never another website's page."""
import http.client
import json
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from studio import server as S


class Names(unittest.TestCase):
    def test_host_names_this_computer_can_be_asked_by(self):
        for h in ("127.0.0.1:8099", "localhost:8099", "LOCALHOST", "[::1]:8099", "192.0.2.10:8099", "studio.local:8099", "studio:8099"):
            self.assertTrue(S.known_host(h), h)

    def test_other_names_are_not_this_computer(self):
        for h in ("", None, "example.com", "example.com:8099", "127.0.0.1.example.com:8099", "localhost.example.com"):
            self.assertFalse(S.known_host(h), h)

    def test_names_listed_in_the_setting_are_known(self):
        with mock.patch.object(S, "HOSTNAMES", {"studio.example.net"}):
            self.assertTrue(S.known_host("Studio.Example.net:8099"))


class Requests(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.port = self.httpd.server_address[1]
        self.me = "127.0.0.1:%d" % self.port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.let_go = []
        curtain = types.SimpleNamespace(kind="curtain", ip="192.0.2.136", let_go=lambda: self.let_go.append(1))
        for name, value in (("DEVICES", types.SimpleNamespace(all={"c": curtain})), ("IN_HA", False)):
            p = mock.patch.object(S, name, value)
            p.start()
            self.addCleanup(p.stop)

    def ask(self, method="POST", path="/api/yield", headers=None, host=None):
        """One request with exactly these headers (http.client adds none of a browser's)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        body = json.dumps({"ip": "192.0.2.136"}).encode() if method == "POST" else None
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        c.putheader("Host", host or self.me)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        if body:
            c.putheader("Content-Length", str(len(body)))
        c.endheaders(body)
        r = c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw.startswith(b"{") else {}), r

    def assertChanged(self, headers, host=None, changed=True):
        self.let_go.clear()
        status, body, _ = self.ask(headers=headers, host=host)
        self.assertEqual((status, len(self.let_go)), (200, 1) if changed else (403, 0), (headers, body))

    # ---- programs: no browser headers
    def test_a_program_on_the_computer_is_answered(self):
        self.assertChanged({})                              # the Lights app passes requests on like this

    def test_the_lights_app_way_of_asking_still_works(self):
        import urllib.request
        req = urllib.request.Request("http://%s/api/yield" % self.me, data=json.dumps({"ip": "192.0.2.136"}).encode())
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertEqual(json.loads(r.read()), {"ok": True})
        self.assertEqual(len(self.let_go), 1)

    # ---- Studio's own page
    def test_the_page_is_answered(self):
        self.assertChanged({"Origin": "http://" + self.me, "Sec-Fetch-Site": "same-origin", "X-Twinkly-Studio": "1"})
        self.assertChanged({"Origin": "http://" + self.me, "X-Twinkly-Studio": "1"})   # plain http on a network: no Sec-Fetch-Site
        self.assertChanged({"Origin": "http://" + self.me})
        self.assertChanged({"Sec-Fetch-Site": "same-origin"})

    def test_the_page_behind_home_assistant_is_answered(self):
        with mock.patch.object(S, "IN_HA", True):
            # the proxy asks by its own address and says which one the browser asked for
            self.assertChanged({"Origin": "https://home.example.net", "X-Forwarded-Host": "home.example.net"}, host="172.30.32.1:8099")
            self.assertChanged({"Origin": "http://192.0.2.183:8123", "Sec-Fetch-Site": "same-origin"}, host="192.0.2.183:8123")
            # even if a proxy in between renames everything, the page's own header is enough
            self.assertChanged({"Origin": "https://home.example.net", "X-Twinkly-Studio": "1"}, host="172.30.32.1:8099")
            self.assertChanged({})                          # the Lights app, on the same host

    # ---- other websites' pages
    def test_another_sites_page_is_refused(self):
        for h in ({"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"},
                  {"Origin": "https://example.com"},
                  {"Origin": "http://127.0.0.1:1"},        # another program's page on this computer
                  {"Origin": "http://localhost:%d" % self.port, "Sec-Fetch-Site": "same-site"},
                  {"Origin": "null"},                       # a sandboxed frame, a file
                  {"Origin": ""},
                  {"Sec-Fetch-Site": "cross-site"},
                  {"Sec-Fetch-Site": "none"},
                  {"Origin": "http://" + self.me, "Sec-Fetch-Site": "cross-site"}):
            self.assertChanged(h, changed=False)

    def test_another_sites_page_is_refused_behind_home_assistant(self):
        with mock.patch.object(S, "IN_HA", True):
            self.assertChanged({"Origin": "https://example.com", "X-Forwarded-Host": "home.example.net"}, host="172.30.32.1:8099", changed=False)
            self.assertChanged({"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"}, host="home.example.net", changed=False)

    def test_other_sites_cant_get_permission_to_send_the_pages_header(self):
        status, _, r = self.ask("OPTIONS", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "POST",
                                                    "Access-Control-Request-Headers": "x-twinkly-studio"})
        self.assertGreaterEqual(status, 400)
        self.assertEqual([k for k in r.headers if k.lower().startswith("access-control-")], [])
        status, _, r = self.ask("GET", "/api/patterns", headers={"Origin": "https://example.com"})
        self.assertEqual([k for k in r.headers if k.lower().startswith("access-control-")], [])   # readable, but not by their script

    # ---- the address asked for
    def test_a_site_whose_name_points_here_is_refused(self):
        self.assertChanged({"Origin": "http://example.com:%d" % self.port, "Sec-Fetch-Site": "same-origin", "X-Twinkly-Studio": "1"},
                           host="example.com:%d" % self.port, changed=False)
        self.assertEqual(self.ask("GET", "/api/patterns", host="example.com")[0], 403)
        self.assertEqual(self.ask("GET", "/api/patterns")[0], 200)

    def test_in_home_assistant_only_the_sidebar_and_the_host_are_answered(self):
        with mock.patch.object(S, "IN_HA", True):
            self.assertEqual(self.ask("GET", "/api/patterns", host="home.example.net")[0], 200)   # any name: Home Assistant checked the login
            with mock.patch.object(S, "TRUSTED", ("192.0.2.1",)):
                status, body, _ = self.ask("GET", "/api/patterns")
                self.assertEqual((status, body["error"]), (403, "open Twinkly Studio from the Home Assistant sidebar"))
                self.assertChanged({}, changed=False)


if __name__ == "__main__":
    unittest.main()
