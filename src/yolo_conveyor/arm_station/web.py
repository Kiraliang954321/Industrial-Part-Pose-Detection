"""Loopback-only V3 console with explicit per-client physical control ownership."""

import argparse
import hashlib
import json
import socket
import tempfile
import webbrowser
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .service import Service
from .transport import ROOT

ASSETS = ROOT / "desktop_arm/offline/web"
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/arm.js": ("arm.js", "text/javascript"),
    "/bench.js": ("bench.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


def identity(folder):
    return {
        "app": "industrial-v3-web",
        "version": 1,
        "instance": hashlib.sha256(str(Path(folder).resolve()).encode()).hexdigest()[
            :16
        ],
    }


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def reopen(port, folder):
    connection = HTTPConnection("127.0.0.1", port, timeout=0.8)
    try:
        connection.request("GET", "/api/about")
        response = connection.getresponse()
        if response.status != 200 or json.loads(response.read(4096)) != identity(
            folder
        ):
            return False
    except (OSError, ValueError, HTTPException):
        return False
    finally:
        connection.close()
    webbrowser.open(f"http://127.0.0.1:{port}/#devices")
    return True


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def send(self, status, value, mime="application/json"):
        body = (
            value
            if isinstance(value, bytes)
            else json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        return self.headers.get("Host") in {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        }

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "loopback host required"})
        if self.path in STATIC:
            name, mime = STATIC[self.path]
            return self.send(200, (ASSETS / name).read_bytes(), mime)
        if self.path == "/api/state":
            return self.send(
                200, self.server.station.state(self.headers.get("X-Arm-Control"))
            )
        if self.path == "/api/about":
            return self.send(200, identity(self.server.station.folder))
        if self.path == "/api/ports":
            try:
                bench = self.server.station.bench
                snapshot = bench.snapshot()
                return self.send(
                    200,
                    {
                        "ports": [
                            {
                                **row,
                                "connected": snapshot["mode"] == "HARDWARE"
                                and snapshot["status_known"]
                                and row["port"] == snapshot["port"],
                            }
                            for row in bench.ports()
                        ]
                    },
                )
            except (ImportError, OSError) as exc:
                return self.send(400, {"error": str(exc)})
        return self.send(404, {"error": "unknown route"})

    def do_POST(self):
        if not self.local() or self.headers.get("Origin") not in (
            None,
            "http://" + self.headers["Host"],
        ):
            return self.send(403, {"error": "same-origin loopback request required"})
        path = urlsplit(self.path)
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if path.path in ("/api/command", "/api/bench"):
                limit = 2 * 1024 * 1024 + 4096 if path.path == "/api/bench" else 65536
                if (
                    not 0 < size <= limit
                    or self.headers.get_content_type() != "application/json"
                ):
                    raise ValueError("invalid JSON request length or type")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                if size > 65536 and body.get("op") != "import":
                    raise ValueError(
                        "large requests are only supported for calibration import"
                    )
                out = (
                    self.server.station.bench_command(
                        body, self.headers.get("X-Arm-Control")
                    )
                    if path.path == "/api/bench"
                    else self.server.station.command(body)
                )
            elif path.path == "/api/inspect":
                if (
                    not 0 < size <= 64 * 1024 * 1024
                    or self.headers.get_content_type() != "application/octet-stream"
                ):
                    raise ValueError("local image/video up to 64 MiB required")
                query = parse_qs(path.query)
                with tempfile.TemporaryDirectory() as tmp:
                    media = Path(tmp) / "input"
                    with media.open("wb") as f:
                        while size:
                            part = self.rfile.read(min(size, 65536))
                            if not part:
                                raise ValueError("incomplete upload")
                            f.write(part)
                            size -= len(part)
                    out = self.server.station.inspect(
                        media,
                        query.get("profile", ["station"])[0],
                        int(query.get("limit", ["24"])[0]),
                    )
            else:
                return self.send(404, {"error": "unknown route"})
        except (
            ValueError,
            OSError,
            RuntimeError,
            KeyError,
            TypeError,
            ImportError,
        ) as exc:
            return self.send(400, {"error": str(exc)})
        self.send(200, out)

    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8786)
    p.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="open the loopback URL in the default browser once ready",
    )
    p.add_argument(
        "--default-model",
        choices=("bearing_gallery_cpu", "bearing_gallery_onnx", "bearing_gallery_rknn"),
        default="bearing_gallery_cpu",
        help="model for new profiles only",
    )
    p.add_argument("--data", type=Path, default=ROOT / "runs/arm-station/console")
    args = p.parse_args()
    if args.open and args.port and reopen(args.port, args.data):
        return
    try:
        server = LocalServer(("127.0.0.1", args.port), Handler)
    except OSError:
        if args.open and reopen(args.port, args.data):
            return
        raise
    with server as http:
        http.station = Service(args.data, args.default_model)
        try:
            print(
                f"V3 arm console: http://127.0.0.1:{http.server_port}/  |  Unattended physical motion CLOSED",
                flush=True,
            )
            if args.open:
                webbrowser.open(f"http://127.0.0.1:{http.server_port}/#devices")
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            http.station.close()


if __name__ == "__main__":
    main()
