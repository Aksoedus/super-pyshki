"""Loopback-only static preview. Not an application backend or production server."""

import argparse
import importlib.util
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend/dist"
CSP = "; ".join((
    "default-src 'none'", "script-src 'self'", "style-src 'self'",
    "img-src 'self'", "font-src 'self'", "connect-src 'none'",
    "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'",
    "form-action 'none'",
))


def build_site():
    spec = importlib.util.spec_from_file_location("site_builder", ROOT / "frontend/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build()


class PreviewHandler(SimpleHTTPRequestHandler):
    server_version = "LocalPreview"
    sys_version = ""

    def end_headers(self):
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        super().end_headers()

    def _allowed(self):
        port = self.server.server_address[1]
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            self.send_error(400, "Invalid host")
            return False
        path = unquote(urlsplit(self.path).path).replace("\\", "/")
        parts = path.split("/")
        if any(part.startswith(".") or ":" in part for part in parts if part):
            self.send_error(404)
            return False
        candidate = Path(self.translate_path(self.path)).resolve()
        if not candidate.is_relative_to(PUBLIC.resolve()):
            self.send_error(404)
            return False
        return True

    def do_GET(self):
        if self._allowed():
            super().do_GET()

    def do_HEAD(self):
        if self._allowed():
            super().do_HEAD()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, format, *args):
        # Intentionally do not log URLs, query strings, headers or form contents.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535")
    build_site()
    if args.build_only:
        return
    handler = partial(PreviewHandler, directory=str(PUBLIC))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        server.daemon_threads = True
        print(f"Local preview: http://127.0.0.1:{args.port}", flush=True)
        print("Loopback only. No orders, messages or payments are sent. Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Preview stopped.", flush=True)


if __name__ == "__main__":
    main()
