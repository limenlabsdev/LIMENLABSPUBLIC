"""Redirect policy and short-body handling of the stdlib Yak opener, against throwaway HTTP servers on 127.0.0.1.

Two servers on different ports stand for two hosts. No other network is used.
"""

from __future__ import annotations

import http.server
import threading

import pytest

from ghxdeps import yak
from ghxdeps.yak import YakClient, YakLookupError, urllib_opener


class _Server:
    def __init__(self, routes):
        self.hits: list[str] = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.hits.append(self.path)
                status, headers, body = routes.get(self.path, (404, {}, b"{}"))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                if "Content-Length" not in headers:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def servers(monkeypatch):
    monkeypatch.setattr(yak.time, "sleep", lambda s: None)
    made = []

    def make(routes):
        s = _Server(routes)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def test_same_host_redirect_is_followed(servers):
    a = servers({"/old": (301, {"Location": "/new"}, b""), "/new": (200, {}, b"[]")})
    status, body = urllib_opener(a.url + "/old", {"User-Agent": "t"}, 5)
    assert (status, body) == (200, b"[]") and a.hits == ["/old", "/new"]


def test_cross_host_redirect_is_refused(servers):
    b = servers({"/versions/x": (200, {}, b"[]")})
    a = servers({"/versions/x": (302, {"Location": b.url + "/versions/x"}, b"")})
    with pytest.raises(YakLookupError, match="redirected to another host .*127.0.0.1.*not followed"):
        urllib_opener(a.url + "/versions/x", {"User-Agent": "t"}, 5)
    assert b.hits == []
    client = YakClient(source=a.url)
    with pytest.raises(YakLookupError):
        client.versions("x")
    assert b.hits == [] and client.requests == 1  # refused once, not retried


def test_body_shorter_than_content_length_is_retried_as_network_error(servers):
    a = servers({"/versions/x": (200, {"Content-Length": "1000"}, b'[{"na')})
    client = YakClient(source=a.url)
    with pytest.raises(YakLookupError, match="network error .*IncompleteRead.* after 3 tries"):
        client.versions("x")
    assert len(a.hits) == 3
