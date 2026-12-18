#!/usr/bin/env python3
"""
Check that the AI proxy this site points at can serve it, before you publish.

The build only validates the proxy URL; it never calls it. This tool does the
calls a reader's browser will make, from your machine, and reports one row per
check:

``base``
    A proxy URL is configured (``--base``, ``AI_PROXY_BASE`` or ``site.toml``)
    and passes the same rules as the build.
``health``
    ``GET <base>/health`` answers 200 with JSON.
``catalog``
    The reply carries the ``scikitplot-generation-catalog-v1`` catalog; each
    modality is listed with its state and preferred backend.
``models``
    Every id in ``[endpoint] models`` is routed by the proxy (an exact id, or
    a namespace such as ``owner/*``). With ``stub_models = true``, the proxy
    must list ``stub/...`` models.
``access``
    The proxy's billed-access policy, when it publishes one: ``warn`` while
    real models are in standby (the owner opens a window), with the daily cap
    and whether scripted calls are refused.
``cors``
    With ``--origin``, a browser preflight from that origin is allowed. Use
    the published origin (``https://<project>.readthedocs.io``) or, for local
    work, ``http://127.0.0.1:8000``.

Usage
-----
.. code-block:: bash

   python tools/proxy_check.py                         # site.toml / AI_PROXY_BASE
   python tools/proxy_check.py --origin https://<project>.readthedocs.io
   python tools/proxy_check.py --base http://127.0.0.1:7860 --json

Exit status: 0 when no check fails (warnings allowed), 1 when one fails, 2 for
a configuration error. With ``runtime = "none"`` and no ``--base`` there is
nothing to check and the exit status is 0.

Notes
-----
**User notes.** Run it on a machine that can reach the proxy the way readers
will: on the intranet for an intranet proxy, anywhere for a public one. It
sends no credentials and needs none: provider keys stay on the proxy.

**Developer notes.** Standard library only, so it runs before any install.
Redirects are not followed (a proxy that redirects ``/health`` is reported,
not chased), replies are read up to 2 MiB, and every request has a timeout.
Messages never repeat a configured URL's query or credentials; the base URL
itself is public.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "docs" / "_ext"))

import learn_site  # noqa: E402  -- template helper, path set above

CATALOG_CONTRACT = "scikitplot-generation-catalog-v1"
MAX_REPLY_BYTES = 2 * 1024 * 1024
PREFLIGHT_ROUTE = learn_site.CHAT_ROUTE


@dataclasses.dataclass(frozen=True)
class Row:
    """One check result: ``status`` is ``pass``, ``warn`` or ``fail``."""

    check: str
    status: str
    detail: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: a proxy must answer at the URL the site names."""

    def redirect_request(self, *args, **kwargs):
        return None


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect())


def _request(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    timeout: float,
) -> tuple[int, Mapping[str, str], bytes]:
    """Return ``(status, headers, body)``; HTTP errors are returned, not raised."""
    if not url.startswith(("https://", "http://")):
        raise ValueError("only http(s) URLs are requested")
    # Scheme checked above; the base itself passed learn_site._proxy_base.
    req = urllib.request.Request(url, method=method, headers=dict(headers or {}))  # noqa: S310
    try:
        with _opener().open(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read(MAX_REPLY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read(MAX_REPLY_BYTES + 1)


def _served(model: str, backend_ids: Sequence[str]) -> bool:
    """Whether *model* is an exact backend id or inside a ``namespace/*`` one."""
    for backend in backend_ids:
        if backend == model:
            return True
        if backend.endswith("/*") and model.startswith(backend[:-1]):
            return True
    return False


def check_catalog(packet: object, endpoint: learn_site.Endpoint) -> list[Row]:
    """
    Check a ``/health`` reply against the site's ``[endpoint]`` settings.

    Parameters
    ----------
    packet : object
        The decoded ``/health`` JSON.
    endpoint : learn_site.Endpoint
        The site's validated endpoint settings.

    Returns
    -------
    list of Row
        The ``catalog`` rows (one per modality) and the ``models`` row.
    """
    caps = packet.get("capabilities") if isinstance(packet, Mapping) else None
    catalog = caps.get("generation_catalog") if isinstance(caps, Mapping) else None
    if not (isinstance(catalog, Mapping) and catalog.get("contract") == CATALOG_CONTRACT):
        return [Row("catalog", "fail", f"no {CATALOG_CONTRACT} in /health: upgrade the proxy")]
    rows: list[Row] = []
    text_ids: list[str] = []
    for entry in catalog.get("modalities") or []:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("modality"), str):
            continue
        name = entry["modality"]
        state = str(entry.get("state") or "unavailable")
        backends = [
            str(b.get("id"))
            for b in entry.get("backends") or []
            if isinstance(b, Mapping) and isinstance(b.get("id"), str) and b.get("id")
        ]
        if name == "text":
            text_ids = backends
        detail = f"{state}; preferred {entry.get('preferred') or '-'}"
        if state == "unavailable":
            detail = f"unavailable ({entry.get('reason') or 'no reason given'})"
        elif state == "test":
            detail += " (test backends only: results show the workflow, not a model)"
        # A studio without a real backend still renders and says why: a
        # warning for the site, not a broken proxy.
        rows.append(Row(f"catalog:{name}", "pass" if state == "live" else "warn", detail))
    missing = [m for m in endpoint.models if not _served(m, text_ids)]
    stubs = any(i.startswith("stub/") for i in text_ids)
    if missing:
        rows.append(Row("models", "fail", "not routed by the proxy: " + ", ".join(missing)))
    elif endpoint.stub_models and not stubs and not endpoint.models:
        rows.append(Row("models", "fail", "stub_models = true but the proxy lists no stub/ models"))
    else:
        offered = len(endpoint.models) + (
            sum(i.startswith("stub/") for i in text_ids) if endpoint.stub_models else 0
        )
        rows.append(Row("models", "pass", f"{offered} model(s) the site offers are routed"))
    return rows


def check_access(packet: object) -> Row | None:
    """
    Report the proxy's billed-access policy (its spend guard), when it has one.

    Returns
    -------
    Row or None
        ``access``: ``pass`` when real models are reachable, ``warn`` in
        standby (the owner has not opened a window), ``None`` for a proxy that
        publishes no spend guard.
    """
    caps = packet.get("capabilities") if isinstance(packet, Mapping) else None
    guard = caps.get("spend_guard") if isinstance(caps, Mapping) else None
    if not isinstance(guard, Mapping):
        return None
    access = guard.get("access") if isinstance(guard.get("access"), Mapping) else {}
    state = str(access.get("state") or "open")
    cap = guard.get("daily_cap")
    origin = "Origin required" if guard.get("require_origin") else "scripts allowed"
    detail = f"{state}; daily cap {cap if cap else 'none'}; {origin}"
    if state == "standby":
        return Row(
            "access",
            "warn",
            detail + " (real models paused until the owner opens a window; stub models work)",
        )
    return Row("access", "pass", detail)


def check_cors(base: str, origin: str, *, timeout: float) -> Row:
    """Send the browser's preflight for a chat request from *origin*."""
    try:
        status, headers, _ = _request(
            base + PREFLIGHT_ROUTE,
            method="OPTIONS",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
            timeout=timeout,
        )
    except (OSError, ValueError) as exc:
        return Row("cors", "fail", f"preflight failed: {type(exc).__name__}")
    allowed = headers.get("Access-Control-Allow-Origin", "")
    if status < 400 and allowed in (origin, "*"):
        return Row("cors", "pass", f"{origin} may call the proxy")
    return Row(
        "cors",
        "fail",
        f"{origin} is not allowed (HTTP {status}): add it to the proxy's ALLOWED_ORIGINS"
        " (or LOCAL_DEV_ORIGINS for a loopback origin)",
    )


def fetch_health(base: str, *, timeout: float) -> tuple[Row, object]:
    """
    Read ``<base>/health``.

    Returns
    -------
    tuple
        ``(row, packet)``: the ``health`` row and the decoded JSON, or
        ``None`` when the row is a failure.
    """
    try:
        status, _, body = _request(base + "/health", timeout=timeout)
    except (OSError, ValueError) as exc:
        return Row("health", "fail", f"cannot reach the proxy: {type(exc).__name__}"), None
    if status != 200:
        return Row("health", "fail", f"/health answered HTTP {status}"), None
    if len(body) > MAX_REPLY_BYTES:
        return Row("health", "fail", "/health reply is larger than 2 MiB"), None
    try:
        packet = json.loads(body)
    except ValueError:
        return Row("health", "fail", "/health did not answer JSON"), None
    status_text = packet.get("status", "?") if isinstance(packet, Mapping) else "?"
    return Row("health", "pass", f"status {status_text}"), packet


def run(
    site: learn_site.SiteConfig,
    *,
    base: str = "",
    origin: str = "",
    timeout: float = 10.0,
) -> list[Row]:
    """
    Run every check for *site* and return the rows in order.

    Parameters
    ----------
    site : learn_site.SiteConfig
        The validated ``site.toml``.
    base : str, default=""
        A proxy URL that overrides the site's; validated like the build.
    origin : str, default=""
        Browser origin for the CORS check; ``""`` skips it.
    timeout : float, default=10.0
        Seconds per request.

    Returns
    -------
    list of Row
    """
    rows: list[Row] = []
    if site.runtime == "none":
        if not base:
            return [Row("base", "pass", 'runtime = "none": the pages make no AI requests')]
        # An explicit --base is checked anyway: a site often tries the proxy
        # before switching the runtime on.
        rows.append(Row("runtime", "warn", 'runtime = "none": the pages will not use this proxy'))
    endpoint = site.endpoint
    if base:
        try:
            base = learn_site._proxy_base(base, "--base")
        except learn_site.SiteConfigError as exc:
            return [*rows, Row("base", "fail", str(exc))]
        endpoint = dataclasses.replace(endpoint, base=base, source="--base")
    if not endpoint.base:
        return [
            *rows,
            Row("base", "fail", "no proxy configured: set [endpoint] base or AI_PROXY_BASE"),
        ]
    rows.append(Row("base", "pass", f"{endpoint.base} (from {endpoint.source})"))
    health, packet = fetch_health(endpoint.base, timeout=timeout)
    rows.append(health)
    if health.status == "fail":
        return rows
    catalog = check_catalog(packet, endpoint)
    rows.extend(catalog)
    if catalog[0].check == "catalog" and catalog[0].status == "fail":
        return rows  # an old proxy: fix that before checking anything else
    access = check_access(packet)
    if access is not None:
        rows.append(access)
    if origin:
        rows.append(check_cors(endpoint.base, origin, timeout=timeout))
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point; see the module docstring."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--site", type=Path, default=REPO / "site.toml", help="site.toml to read")
    parser.add_argument(
        "--base", default="", help="proxy URL (overrides site.toml and AI_PROXY_BASE)"
    )
    parser.add_argument("--origin", default="", help="browser origin for the CORS check")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds per request")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    args = parser.parse_args(argv)
    try:
        site = learn_site.load_site_config(args.site, os.environ)
    except learn_site.SiteConfigError as exc:
        print(f"site.toml: {exc}", file=sys.stderr)
        return 2
    rows = run(site, base=args.base, origin=args.origin, timeout=max(1.0, min(args.timeout, 120.0)))
    if args.json:
        print(json.dumps([dataclasses.asdict(r) for r in rows], indent=2))
    else:
        for r in rows:
            print(f"{r.status.upper():4}  {r.check:<18} {r.detail}")
    return 1 if any(r.status == "fail" for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
