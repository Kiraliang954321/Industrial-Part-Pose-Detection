import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from yolo_conveyor.arm_station.service import Service
from yolo_conveyor.arm_station.web import Handler


@contextmanager
def console(folder):
    service = Service(folder)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        http.station = service
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}", service
        finally:
            http.shutdown()
            thread.join()
            service.close()


def test_api_idempotence_isolation_and_persistence(tmp_path):
    with console(tmp_path) as (url, service):

        def post(body, **headers):
            req = Request(
                url + "/api/command",
                json.dumps(body).encode(),
                {"Content-Type": "application/json", **headers},
            )
            with urlopen(req, timeout=5) as reply:
                return json.load(reply)

        with urlopen(url + "/api/state") as r:
            assert json.load(r)["status"]["mask"] == 0
        enable = {"op": "enable", "request_id": "id", "axis": 0}
        with pytest.raises(HTTPError) as denied:
            post(enable, Origin="http://elsewhere.invalid")
        assert denied.value.code == 403
        assert post(enable)["duplicate"] is False and post(enable)["duplicate"] is True
        assert service.state()["status"]["mask"] == 1
        with pytest.raises(HTTPError):
            post(dict(enable, axis=1))
        post({"op": "stop", "request_id": "stop"})
        p = list(service.model.ref)
        post({"op": "pose_save", "request_id": "save", "name": "home", "pose": p})
        post(
            {"op": "sequence_save", "request_id": "seq", "name": "check", "steps": [p]}
        )
        with pytest.raises(HTTPError):
            post({"op": "physical_enable", "request_id": "physical"})
        with pytest.raises(HTTPError):
            post(
                {
                    "op": "profile",
                    "request_id": "bad",
                    "profile": dict(service.model.config, domain="REAL"),
                }
            )
    with console(tmp_path) as (_, new):
        assert new.state()["library"]["sequences"]["check"] == [p]
        assert new.command(enable)["duplicate"] is True and not new.sdk.status().mask


def test_browser_routes_controls_and_media(tmp_path):
    import os
    from pathlib import Path

    import cv2
    from playwright.sync_api import sync_playwright

    from yolo_conveyor.bearing_replay.render import draw_bearing

    with (
        console(tmp_path / "runtime") as (url, service),
        sync_playwright() as playwright,
    ):
        from playwright.sync_api import expect

        options = {}
        if os.name == "nt":
            edge = (
                Path(os.environ.get("ProgramFiles(x86)", ""))
                / "Microsoft/Edge/Application/msedge.exe"
            )
            if edge.exists():
                options["executable_path"] = str(edge)
        browser = playwright.chromium.launch(headless=True, **options)
        page = browser.new_page(viewport={"width": 1280, "height": 860})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)

        def visit(name):
            page.locator("nav").get_by_role("button", name=name).click()
            page.locator("h1").get_by_text(
                "工位总览" if name == "系统总览" else name, exact=True
            ).wait_for()

        page.get_by_role("heading", name="工位总览").wait_for()
        visit("机械臂控制")
        page.get_by_role("button", name="启用", exact=True).first.click()
        page.locator("#sent0").get_by_text("输出 625 / 目标 625").wait_for()
        page.get_by_role("button", name="全部停止").click()
        visit("三维预览")
        page.locator("canvas").focus()
        page.keyboard.press("ArrowRight")
        visit("视觉检测")
        img = tmp_path / "bearing.png"
        cv2.imwrite(str(img), draw_bearing("front", 0, 13001))
        page.locator("#file").set_input_files(str(img))
        page.get_by_role("button", name="开始检测").click()
        page.get_by_text("bearing / front", exact=True).wait_for(timeout=120000)
        visit("动作编排")
        page.get_by_role("button", name="添加当前姿态").click()
        page.locator("#seqName").fill("smoke")
        page.get_by_role("button", name="保存", exact=True).click()
        page.get_by_role("button", name="smoke", exact=True).wait_for()
        visit("自动运行")
        with service.vision_lock:
            run = page.get_by_role("button", name="运行模拟", exact=True)
            run.click()
            expect(run).to_be_disabled()
            visit("机械臂控制")
            expect(
                page.get_by_role("button", name="启用", exact=True).first
            ).to_be_disabled()
            expect(page.get_by_role("button", name="全部停止")).to_be_enabled()
            visit("动作编排")
            expect(page.get_by_role("button", name="执行模拟序列")).to_be_disabled()
        visit("自动运行")
        page.locator("#taskInfo").get_by_text("fresh_front_after_place").wait_for(
            timeout=120000
        )
        visit("参数配置")
        page.get_by_role("button", name="校验并保存").wait_for()
        visit("运行日志")
        page.get_by_role("button", name="任务", exact=True).click()
        visit("系统总览")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.emulate_media(reduced_motion="reduce")
        visit("三维预览")
        assert not errors
        browser.close()
