"""Read-only HTTP checks for the local static preview; does not test future backend."""

import argparse
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


class AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = set()
        self.image_count = 0
        self.heading_count = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "img":
            self.image_count += 1
        if tag == "h1":
            self.heading_count += 1
        if tag in {"img", "script", "link"}:
            path = values.get("src") or values.get("href")
            if path:
                self.assets.add(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    opener = build_opener(ProxyHandler({}))
    results = []

    def read(path, method="GET", host=None):
        headers = {"Host": host} if host else {}
        req = Request(base + path, method=method, headers=headers)
        try:
            response = opener.open(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def check(name, passed):
        results.append(bool(passed))
        print(f"{'PASS' if passed else 'FAIL'}: {name}")

    status, headers, body = read("/")
    html = body.decode("utf-8")
    check("SSG landing responds 200", status == 200 and "Супер пышки" in html)
    check("CSP disallows connections and form submission", "connect-src 'none'" in headers.get("Content-Security-Policy", "") and "form-action 'none'" in headers.get("Content-Security-Policy", ""))
    check("Clickjacking and MIME headers", headers.get("X-Frame-Options") == "DENY" and headers.get("X-Content-Type-Options") == "nosniff")
    check("No cookies, indexing or referrer leakage", not headers.get("Set-Cookie") and headers.get("X-Robots-Tag") == "noindex, nofollow" and headers.get("Referrer-Policy") == "no-referrer")
    check("No inline script or event attributes", "<script>" not in html and "onclick=" not in html and "onsubmit=" not in html)
    assets = AssetParser()
    assets.feed(html)
    check("Exactly two photos and one main heading", assets.image_count == 2 and assets.heading_count == 1)
    for path in sorted(assets.assets):
        check(f"Local asset available: {path}", path.startswith("assets/") and read("/" + path)[0] == 200)
    for path in ("/.env", "/AGENTS.md", "/frontend/content/site.json", "/assets/", "/%2e%2e/README.md", "/scripts/serve.py"):
        check(f"Private/listing/traversal rejected: {path}", read(path)[0] == 404)
    check("Foreign Host rejected", read("/", host="untrusted.example")[0] == 400)
    check("POST not supported; no message persistence", read("/", method="POST")[0] == 501)
    check("HEAD available", read("/", method="HEAD")[0] == 200)
    print(f"CHECKS: {len(results)}; PASS: {sum(results)}; FAIL: {len(results) - sum(results)}")
    if not all(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
