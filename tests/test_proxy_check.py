# SPDX-License-Identifier: BSD-3-Clause
"""
``tools/proxy_check.py``: the checks a reader's browser depends on.

A small HTTP server on 127.0.0.1 plays the proxy, so nothing leaves the
machine and no proxy install is needed.
"""

from __future__ import annotations

import dataclasses
import http.server
import json
import threading
from pathlib import Path

import learn_site
import proxy_check
import pytest

CATALOG = {
    "status": "ok",
    "capabilities": {
        "generation_catalog": {
            "contract": proxy_check.CATALOG_CONTRACT,
            "modalities": [
                {
                    "modality": "text",
                    "state": "live",
                    "preferred": "acme/*",
                    "backends": [
                        {"id": "acme/*", "execution": "live"},
                        {"id": "org/exact-model", "execution": "live"},
                        {"id": "stub/echo", "execution": "test"},
                    ],
                },
                {
                    "modality": "image",
                    "state": "test",
                    "preferred": "stub/png",
                    "backends": [{"id": "stub/png"}],
                },
                {
                    "modality": "video",
                    "state": "unavailable",
                    "reason": "disabled-by-operator",
                    "backends": [],
                },
            ],
        }
    },
}


class _Proxy(http.server.BaseHTTPRequestHandler):
    health: tuple[int, dict, bytes] = (200, {}, json.dumps(CATALOG).encode())
    origins: tuple[str, ...] = ("https://site.example.org",)

    def log_message(self, *args):  # silence the test output
        pass

    def do_GET(self):
        status, headers, body = self.health
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        if origin in self.origins:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
        else:
            self.send_response(403)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def proxy():
    handler = type("Handler", (_Proxy,), {})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", handler
    finally:
        server.shutdown()
        server.server_close()


def _site(tmp_path: Path, *, runtime="endpoint", models=(), stub_models=True, base=""):
    """The template's own ``site.toml`` with the public endpoint values replaced."""
    site = learn_site.load_site_config(proxy_check.REPO / "site.toml", {})
    endpoint = dataclasses.replace(
        site.endpoint, models=tuple(models), stub_models=stub_models, base=base
    )
    return dataclasses.replace(site, runtime=runtime, endpoint=endpoint)


def _status(rows, check):
    return {r.check: r.status for r in rows}[check]


def test_a_routed_site_passes_every_check(proxy, tmp_path):
    base, _ = proxy
    rows = proxy_check.run(
        _site(tmp_path, models=("acme/model-a", "org/exact-model")),
        base=base,
        origin="https://site.example.org",
    )
    by = {r.check: r for r in rows}
    assert [r.check for r in rows] == [
        "base",
        "health",
        "catalog:text",
        "catalog:image",
        "catalog:video",
        "models",
        "cors",
    ]
    assert by["models"].status == "pass"
    assert by["cors"].status == "pass"
    assert by["catalog:text"].status == "pass"
    assert by["catalog:image"].status == "warn"  # test backends only
    assert "test backends only" in by["catalog:image"].detail
    assert by["catalog:video"].status == "warn"
    assert "disabled-by-operator" in by["catalog:video"].detail


def test_a_model_the_proxy_does_not_route_fails(proxy, tmp_path):
    base, _ = proxy
    rows = proxy_check.run(_site(tmp_path, models=("other/model", "acme/x")), base=base)
    row = next(r for r in rows if r.check == "models")
    assert row.status == "fail"
    assert "other/model" in row.detail and "acme/x" not in row.detail


def test_a_namespace_does_not_match_a_longer_owner(proxy, tmp_path):
    base, _ = proxy
    rows = proxy_check.run(_site(tmp_path, models=("acme-labs/model",)), base=base)
    assert _status(rows, "models") == "fail"


def test_stub_models_need_stub_backends(proxy, tmp_path):
    base, handler = proxy
    packet = json.loads(json.dumps(CATALOG))
    packet["capabilities"]["generation_catalog"]["modalities"][0]["backends"] = [{"id": "acme/*"}]
    handler.health = (200, {}, json.dumps(packet).encode())
    assert _status(proxy_check.run(_site(tmp_path), base=base), "models") == "fail"


def test_an_origin_the_proxy_refuses_fails_with_the_fix(proxy, tmp_path):
    base, _ = proxy
    rows = proxy_check.run(_site(tmp_path), base=base, origin="https://other.example.org")
    row = rows[-1]
    assert (row.check, row.status) == ("cors", "fail")
    assert "ALLOWED_ORIGINS" in row.detail


@pytest.mark.parametrize(
    ("health", "reason"),
    [
        ((503, {}, b"{}"), "HTTP 503"),
        ((302, {"Location": "https://elsewhere.example.org/health"}, b""), "HTTP 302"),
        ((200, {}, b"<html>"), "did not answer JSON"),
        ((200, {}, b'{"status": "ok"}'), "upgrade the proxy"),
    ],
    ids=["down", "redirect-not-followed", "not-json", "old-proxy"],
)
def test_a_broken_proxy_fails_and_stops(proxy, tmp_path, health, reason):
    base, handler = proxy
    handler.health = health
    rows = proxy_check.run(_site(tmp_path), base=base, origin="https://site.example.org")
    assert rows[-1].status == "fail"
    assert reason in rows[-1].detail
    assert "cors" not in {r.check for r in rows}


def test_an_oversized_health_reply_is_refused(proxy, tmp_path):
    base, handler = proxy
    handler.health = (200, {}, b" " * (proxy_check.MAX_REPLY_BYTES + 10))
    rows = proxy_check.run(_site(tmp_path), base=base)
    assert "larger than 2 MiB" in rows[-1].detail


def test_an_unreachable_proxy_fails_without_a_traceback(tmp_path):
    rows = proxy_check.run(_site(tmp_path), base="http://127.0.0.1:9", timeout=2)
    assert rows[-1].check == "health" and rows[-1].status == "fail"


def test_no_base_fails_and_runtime_none_passes(tmp_path):
    assert _status(proxy_check.run(_site(tmp_path)), "base") == "fail"
    assert proxy_check.run(_site(tmp_path, runtime="none"))[0].status == "pass"


def test_runtime_none_with_an_explicit_base_still_checks(proxy, tmp_path):
    base, _ = proxy
    rows = proxy_check.run(_site(tmp_path, runtime="none"), base=base)
    assert rows[0].check == "runtime" and rows[0].status == "warn"
    assert _status(rows, "health") == "pass"


@pytest.mark.parametrize(
    "bad",
    [
        "http://proxy.example.org",
        "https://u:p@proxy.example.org",
        "https://proxy.example.org/v1/chat/completions",
    ],
)
def test_a_bad_base_is_refused_like_the_build(tmp_path, bad):
    rows = proxy_check.run(_site(tmp_path), base=bad)
    assert rows[-1].check == "base" and rows[-1].status == "fail"
    assert "u:p" not in rows[-1].detail


def test_cli_exit_status_and_json(proxy, capsys):
    base, _ = proxy
    assert proxy_check.main(["--base", base, "--origin", "https://site.example.org", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {r["check"] for r in rows} >= {"health", "models", "cors"}
    assert proxy_check.main(["--base", base, "--origin", "https://nope.example.org"]) == 1
    assert proxy_check.main(["--site", "/nonexistent/site.toml"]) == 2


@pytest.mark.parametrize(
    ("guard", "status", "fragment"),
    [
        (None, None, None),
        (
            {
                "daily_cap": None,
                "require_origin": True,
                "access": {"mode": "window", "state": "standby"},
            },
            "warn",
            "standby; daily cap none; Origin required",
        ),
        (
            {
                "daily_cap": 500,
                "require_origin": False,
                "access": {"mode": "window", "state": "active"},
            },
            "pass",
            "active; daily cap 500; scripts allowed",
        ),
        ({"daily_cap": None, "require_origin": True}, "pass", "open; daily cap none"),
    ],
    ids=["old-proxy", "standby", "active", "no-access-block"],
)
def test_access_row_reports_the_spend_guard(proxy, tmp_path, guard, status, fragment):
    base, handler = proxy
    packet = json.loads(json.dumps(CATALOG))
    if guard is not None:
        packet["capabilities"]["spend_guard"] = guard
    handler.health = (200, {}, json.dumps(packet).encode())
    rows = {r.check: r for r in proxy_check.run(_site(tmp_path), base=base)}
    if status is None:
        assert "access" not in rows
    else:
        assert rows["access"].status == status
        assert fragment in rows["access"].detail
