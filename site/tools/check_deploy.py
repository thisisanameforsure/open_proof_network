"""F04-T5 / AC13: check the deployed site from a laptop.

    uv run python site/tools/check_deploy.py <hostname> [--graph PATH]

Fetches Home over HTTPS, checks the Content-Security-Policy header F04 §7 requires, that the
page names the graph's current main commit (or the commit ``rendered-from.txt`` reports), that
a problem and a statement page load with the same commit, and that a vendored font is served
(T16: the policy once blocked the site's own fonts, and nothing here looked). Exit 0 only when
all of that holds. Standard library only (C5).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

CSP = (
    "default-src 'none'; connect-src {connect}; media-src 'self'; style-src 'self'; "
    "script-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'"
)


def csp(api_url: str | None) -> str:
    """The policy the template serves (F04 §7): ``connect-src`` names the site's own origin (the
    explanation manifest, F38-R8) and the service's origin, the scheme and host of the site's
    configured service address (F22-T19), when there is one; ``media-src`` the site's own."""
    if not api_url:
        return CSP.format(connect="'self'")
    parts = urllib.parse.urlsplit(api_url)
    return CSP.format(connect=f"'self' {parts.scheme}://{parts.netloc}")


FONT = "/vendor/katex/fonts/KaTeX_Main-Regular.woff2"
ROOT = Path(__file__).resolve().parents[2]


def footer_commit(page: str) -> str | None:
    """The twelve hex digits the page's footer names (``base.html``), or None."""
    m = re.search(r"graph commit <a href=\"[^\"]*\"><code>([0-9a-f]{12})</code>", page)
    return m.group(1) if m else None


def head(url: str) -> tuple[int, dict[str, str]]:
    if not url.startswith("https://"):
        msg = f"only https is fetched: {url}"
        raise ValueError(msg)
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "opn-check-deploy"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}


def fetch(url: str) -> tuple[int, dict[str, str], str]:
    if not url.startswith("https://"):
        msg = f"only https is fetched: {url}"
        raise ValueError(msg)
    req = urllib.request.Request(url, headers={"User-Agent": "opn-check-deploy"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("hostname")
    parser.add_argument("--graph", type=Path, default=ROOT.parent / "open_proof_network_graph")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("OPN_SITE_API_URL", "").strip() or None,
        help="the service address the site was rendered with (default: OPN_SITE_API_URL)",
    )
    args = parser.parse_args(argv)
    base = f"https://{args.hostname}"
    problems: list[str] = []

    status, headers, home = fetch(f"{base}/")
    print(f"GET / -> {status}")
    if headers.get("content-security-policy") != csp(args.api_url):
        problems.append(f"CSP header is {headers.get('content-security-policy')!r}")
    _s, _h, live = fetch(f"{base}/rendered-from.txt")
    live = live.strip()
    print(f"rendered-from.txt: {live}")
    named = footer_commit(home)
    if named is None or not live.startswith(named):
        problems.append("Home does not name the deployed commit")
    s, font_headers = head(f"{base}{FONT}")
    print(f"HEAD {FONT} -> {s} {font_headers.get('content-type')}")
    if s != 200 or "font-src 'self'" not in headers.get("content-security-policy", ""):
        problems.append("the vendored fonts are not loadable under the served policy")
    try:
        subprocess.run(["git", "-C", str(args.graph), "fetch", "-q", "origin", "main"], check=True)
        main_sha = subprocess.run(
            ["git", "-C", str(args.graph), "rev-parse", "origin/main"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        print(f"graph origin/main: {main_sha}")
        if main_sha != live:
            problems.append(f"site renders {live[:12]}, graph main is {main_sha[:12]}")
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"could not compare with the graph checkout: {exc}")
    for path in ("/problems/", "/docs/"):
        s, _h, body = fetch(f"{base}{path}")
        print(f"GET {path} -> {s}")
        if live[:12] not in body:
            problems.append(f"{path} does not name the deployed commit")
    target = re.search(r'href="(/problems/[^"/?]+/)"', home + fetch(f"{base}/problems/")[2])
    if target:
        s, _h, body = fetch(f"{base}{target.group(1)}")
        print(f"GET {target.group(1)} -> {s}")
        node = re.search(r'href="(/nodes/[^"]+/)"', body)
        if node:
            s, _h, body = fetch(f"{base}{node.group(1)}")
            print(f"GET {node.group(1)} -> {s}")
            if "Attestation" not in body:
                problems.append("node page lacks the attestation section")
    for p in problems:
        print(f"PROBLEM: {p}")
    print(json.dumps({"hostname": args.hostname, "commit": live, "ok": not problems}))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
