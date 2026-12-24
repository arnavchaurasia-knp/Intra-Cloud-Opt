"""Local report viewer: python -m adapters.aws.serve NAME=BILL [NAME=BILL ...] --db SNAPSHOT.duckdb [--port 8000]

Binds 127.0.0.1 only (bills are customer data). Each bill is analysed once at start-up and rendered as static HTML.
"""
from __future__ import annotations

import argparse
import http.server
import sys
from html import escape
from pathlib import Path

from adapters.aws import pipeline
from adapters.aws.catalog import loader
from core.anchors import load_anchors
from core.paths import safe_path
from core.report.report import render_html


def build_pages(bills: dict[str, Path], db: Path) -> dict[str, str]:
    cat = loader.load_catalog(db)
    anchors = load_anchors(pipeline.ANCHORS)
    pages = {f"/{name}": render_html(pipeline.run(path, cat, anchors), name) for name, path in bills.items()}
    links = "".join(f'<li><a href="/{escape(n)}">{escape(n)}</a></li>' for n in bills)
    pages["/"] = f"<!doctype html><meta charset=utf-8><title>Intra-Cloud-Opt</title><h1>Reports</h1><ul>{links}</ul>"
    return pages


def make_handler(pages: dict[str, str]):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = pages.get(self.path.split("?")[0].rstrip("/") or "/")
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((body or "not found").encode())

        def log_message(self, *a):
            pass
    return H


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bills", nargs="+", help="NAME=PATH")
    ap.add_argument("--db", required=True)
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    bills = {n: Path(safe_path(p)) for n, p in (b.split("=", 1) for b in a.bills)}
    try:
        pages = build_pages(bills, Path(safe_path(a.db)))
    except pipeline.InputError as e:
        print(f"STOP: {e}", file=sys.stderr)
        return 2
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(pages))
    print(f"serving http://127.0.0.1:{a.port}/", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
