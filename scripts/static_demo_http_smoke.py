#!/usr/bin/env python3
"""Serve and request the static demo exactly as a static host would.

This intentionally uses only the standard library. It catches broken root-relative
asset paths and accidental external dependencies without pretending to be a browser
interaction test.
"""

from functools import partial
from html.parser import HTMLParser
from pathlib import Path
import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import urlopen


ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
STATIC_ROOT = os.path.join(ROOT, "static_demo")


class LocalAssetParser(HTMLParser):
    """Collect local resources, not fragments for the in-page router."""
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        key = {"link": "href", "img": "src", "script": "src"}.get(tag)
        if key and dict(attrs).get(key):
            self.assets.append(dict(attrs)[key])


class QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *_args):
        return


def fetch(base_url, path, expected_status=200):
    try:
        with urlopen(base_url + path, timeout=5) as response:
            status = response.status
            body = response.read()
            content_type = response.headers.get_content_type()
    except HTTPError as exc:
        status = exc.code
        body = exc.read()
        content_type = exc.headers.get_content_type()
    if status != expected_status:
        raise AssertionError(f"{path}: expected HTTP {expected_status}, got {status}")
    return content_type, body


def check_public_demo():
    """The hosted public page must not offer private writes or read an old local archive."""
    # Only invoked by this script in its own process, after the static server has closed.
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for folder in (root, root / "practice"):
            folder.mkdir(exist_ok=True)
            (folder / "interviews.json").write_text("private-sentinel", encoding="utf-8")
        os.environ.update(APP_DATA_DIR=temp, APP_DEMO_MODE="1", APP_PRACTICE_WORKSPACE="1", APP_ACCESS_TOKEN="")
        sys.path.insert(0, ROOT)
        from app import web_app
        web_app.seed_demo_data()
        if not all(Path(p).parent == root.resolve() / "public-demo" for p in web_app._store_paths().values()):
            raise AssertionError("A store escaped the public archive")
        server = ThreadingHTTPServer(("127.0.0.1", 0), web_app.AssistantHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(url + "/", timeout=5) as response:
                if response.geturl() != url + "/demo/" or response.read() != (Path(STATIC_ROOT) / "index.html").read_bytes():
                    raise AssertionError("Public demo must open the non-writing static view")
            _, body = fetch(url, "/api/interviews")
            snapshot = json.loads(body)
            if (snapshot["practice_workspace"] or len(snapshot["applications"]) != 3
                    or len(snapshot["interviews"]) != 5 or b"private-sentinel" in body):
                raise AssertionError("Unexpected data in the public archive")
            for path in ("/demo/interviews.json", "/demo/README.md", "/demo/unknown", "/demo/%2e%2e%2f.env"):
                fetch(url, path, expected_status=404)
            for folder in (root, root / "practice"):
                if (folder / "interviews.json").read_text() != "private-sentinel":
                    raise AssertionError("Public initialization modified an existing archive")
            print("Public demo isolation, landing page and asset allowlist passed.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def main():
    handler = partial(QuietStaticHandler, directory=STATIC_ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        _, index = fetch(base_url, "/")
        parser = LocalAssetParser()
        parser.feed(index.decode("utf-8"))
        checks = {}
        queue = list(parser.assets)
        while queue:
            name = queue.pop(0)
            if name in checks:
                continue
            if not re.fullmatch(r"\./[\w-]+\.(js|css|svg)", name):
                raise AssertionError(f"{name}: must be a demo-relative asset")
            content_type, body = fetch(base_url, name[1:])
            if not body or body != (Path(STATIC_ROOT) / name).read_bytes():
                raise AssertionError(f"{name}: missing or incorrect response")
            checks[name] = {"content_type": content_type, "bytes": len(body)}
            if name.endswith(".css"):
                queue.extend(re.findall(r"""url\(['"]?([^'")]+)""", body.decode("utf-8")))
        expected = {"./" + f.name for f in Path(STATIC_ROOT).iterdir() if f.suffix in (".js", ".css", ".svg")}
        if expected != checks.keys():
            raise AssertionError("Missing or unused assets: " + str(expected ^ checks.keys()))
        for name in ("casebook", "sample_review", "demo_data", "compare"):
            if parser.assets.index("./" + name + ".js") > parser.assets.index("./app.js"):
                raise AssertionError(name + " must be loaded before the demo entry point")
        _, missing = fetch(base_url, "/does-not-exist", expected_status=404)
        if not missing:
            raise AssertionError("missing asset response should contain an HTTP error page")
        print(json.dumps({"ok": True, "base": base_url, "checks": checks}, ensure_ascii=False))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
    check_public_demo()
