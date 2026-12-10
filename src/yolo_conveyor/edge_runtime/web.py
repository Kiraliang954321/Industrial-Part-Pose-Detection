"""Manual, loopback-only Web monitor for the A1 development detector."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .device_stats import DeviceStats
from .live import DEFAULT_CAMERA, DEFAULT_MODEL
from .monitor import Monitor

_HEADERS = {"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff"}
_END = object()


def _read_preview(monitor, token, seq):
    try:
        return monitor.next_jpeg(token, seq)
    except StopIteration:
        return _END


class PreviewResponse(StreamingResponse):
    def __init__(self, monitor, token):
        self.monitor, self.token = monitor, token
        super().__init__(self.parts(), media_type="multipart/x-mixed-replace; boundary=frame",
                         headers=_HEADERS)

    async def parts(self):
        seq = 0
        while True:
            frame = await asyncio.to_thread(_read_preview, self.monitor, self.token, seq)
            if frame is _END:
                yield b"--frame--\r\n"
                return
            if frame is None:
                continue
            seq, jpeg = frame
            yield (f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n"
                   f"X-Frame-Seq: {seq}\r\n\r\n").encode("ascii") + jpeg + b"\r\n"

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.monitor.unsubscribe(self.token)


def create_app(monitor=None):
    monitor = Monitor() if monitor is None else monitor
    device = DeviceStats()
    dashboard = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await asyncio.to_thread(monitor.close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return HTMLResponse(dashboard, headers={**_HEADERS, "X-Frame-Options": "DENY",
                            "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; "
                            "style-src 'unsafe-inline'; img-src 'self' blob:; "
                            "frame-ancestors 'none'; base-uri 'none'"})

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.get("/api/status")
    async def status():
        return {**monitor.status(), "device": device.snapshot()}

    def require_control(request):
        origin = request.headers.get("origin")
        if (request.headers.get("x-monitor-control") != "1"
                or (origin is not None and origin != str(request.base_url).rstrip("/"))):
            raise HTTPException(403, "Control requires a same-origin monitor request")

    @app.post("/api/start")
    async def start(request: Request):
        require_control(request)
        result = monitor.start()
        if not result["restartable"]:
            raise HTTPException(409, result["error"] or "Monitor is shutting down")
        return result

    @app.post("/api/stop")
    async def stop(request: Request):
        require_control(request)
        return monitor.stop()

    @app.get("/stream.mjpg")
    async def stream():
        try:
            token = monitor.subscribe()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return PreviewResponse(monitor, token)

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--camera", default=DEFAULT_CAMERA)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    cv2.setNumThreads(2)
    uvicorn.run(create_app(Monitor(args.model, args.camera)), host="127.0.0.1", port=args.port,
                workers=1, proxy_headers=False, access_log=False, timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
