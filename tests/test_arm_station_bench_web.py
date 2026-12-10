"""Real headless browser, mock enumerated USB device, real same-sketch protocol."""

import os
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from test_arm_station_bench import bench, fixture_cal, full_ranges
from test_arm_station_web import console

from yolo_conveyor.arm_station.web import Handler


def test_browser_debug_ranges_apply_jog_and_restore(tmp_path):
    with console(tmp_path) as (url, service), sync_playwright() as pw:
        def forbid_serial(*args, **kwargs):
            raise AssertionError("Rehearsal must not enumerate or open serial ports")

        service.bench.ports = service.bench.transport = forbid_serial
        options = {"channel": "msedge"} if os.name == "nt" else {}
        browser = pw.chromium.launch(headless=True, **options)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url + "/#devices")

        def button(op):
            return page.locator(f'[data-b="{op}"]').first

        def click(op):
            button(op).click()
            expect(page.locator("main")).not_to_have_attribute("aria-busy", "true")

        def connect_rehearsal():
            click("selectSim")
            for key in ("supported", "unpowered", "supervised"):
                page.locator("#" + key).check()
            click("connect")
            page.locator('nav [data-key="arm"]').click()
            expect(button("ready")).to_be_enabled()

        def ready_and_confirm():
            page.locator("#powerChecked").check()
            click("ready")
            page.locator("#mechanicalChecked").check()
            page.locator("#releasedChecked").check()

        def check_bounds(rows):
            for i, (lo, hi, _ref) in enumerate(rows):
                for prefix in ("bn", "br"):
                    control = page.locator(f"#{prefix}{i}")
                    expect(control).to_have_attribute("min", str(lo))
                    expect(control).to_have_attribute("max", str(hi))

        connect_rehearsal()
        click("fullRanges")
        rows = full_ranges()
        for i, (lo, hi, _ref) in enumerate(rows):
            expect(page.locator(f"#debug-{i}-lo")).to_have_value(str(lo))
            expect(page.locator(f"#debug-{i}-hi")).to_have_value(str(hi))
        page.locator("#debug-0-ref").fill("805")
        page.locator("#debug-5-lo").fill("715")
        rows[0][2], rows[5][0] = 805, 715
        click("saveRanges")
        page.locator("#debug-0-ref").fill("900")
        click("loadRanges")
        expect(page.locator("#debug-0-ref")).to_have_value("805")
        expect(page.locator("#bn0")).to_have_attribute("max", "740")
        expect(button("applyRanges")).to_be_disabled()
        ready_and_confirm()
        page.locator("#debug-0-ref").fill("806")
        expect(button("applyRanges")).to_be_disabled()
        rows[0][2] = 806
        page.locator("#mechanicalChecked").check()
        page.locator("#releasedChecked").check()
        click("applyRanges")
        check_bounds(rows)
        expect(page.locator("#bn0")).to_have_value("806")
        expect(page.locator("#pulse0")).to_contain_text("POS 0 / GOAL 0")
        expect(page.locator("#confirmedRange0")).to_have_text("544–1200 / 806")
        expect(button("pose")).to_be_disabled()
        page.locator("#speed").fill("5")
        click("speed")
        click("enable")
        expect(page.locator("#pulse0")).to_contain_text("POS 806")
        expect(button("restoreRanges")).to_be_disabled()
        page.locator("#br0").press("End")
        expect(page.locator("#bn0")).to_have_value("1200")
        page.locator("#bn0").fill("1140")
        expect(page.locator("#br0")).to_have_value("1140")
        click("move")
        expect(page.locator("#pulse0")).to_contain_text("POS 1140 / GOAL 1140", timeout=8000)
        page.locator("#jogStep").fill("25")
        plus = page.locator('[data-b="jog"][data-axis="0"][data-direction="1"]')
        plus.hover()
        page.mouse.down()
        try:
            expect(page.locator("#pulse0")).to_contain_text("POS 1200 / GOAL 1200")
        finally:
            page.mouse.up()
        page.locator("#stop").click()
        expect(page.locator("#bn0")).to_have_attribute("max", "740")
        expect(page.locator("#bn0")).to_have_value("625")
        for reconnect in (False, True):
            if reconnect:
                page.locator('nav [data-key="devices"]').click()
                click("disconnect")
                connect_rehearsal()
            expect(button("restoreRanges")).to_be_disabled()
            ready_and_confirm()
            click("restoreRanges")
            check_bounds(rows)
            expect(page.locator("#pulse0")).to_contain_text("POS 0 / GOAL 0")
            assert service.bench.snapshot()["applied"] == []
        assert not errors
        browser.close()


def test_launcher_reopens_only_matching_instance(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import pytest

    from yolo_conveyor.arm_station import web

    urls = []
    monkeypatch.setattr(web.webbrowser, "open", urls.append)
    with web.LocalServer(("127.0.0.1", 0), Handler) as first:
        first.station = SimpleNamespace(folder=tmp_path)
        thread = threading.Thread(target=first.serve_forever, daemon=True)
        thread.start()
        try:
            assert not web.reopen(first.server_port, tmp_path / "different")
            assert web.reopen(first.server_port, tmp_path)
            assert urls == [f"http://127.0.0.1:{first.server_port}/#devices"]
            with (
                pytest.raises(OSError),
                web.LocalServer(("127.0.0.1", first.server_port), Handler),
            ):
                pass
        finally:
            first.shutdown()
            thread.join()


def test_web_physical_path_and_client_isolation(tmp_path, monkeypatch):
    with (
        bench(tmp_path / "runtime", monkeypatch) as (service, wires),
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        server.station = service
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with sync_playwright() as pw:
                options = {"channel": "msedge"} if os.name == "nt" else {}
                browser = pw.chromium.launch(headless=True, **options)
                page = browser.new_page(
                    viewport={"width": 1440, "height": 960}, accept_downloads=True
                )
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url + "/#devices")

                def click(op):
                    page.locator(f'[data-b="{op}"]').first.click()
                    expect(page.locator("main")).not_to_have_attribute(
                        "aria-busy", "true"
                    )

                def visit(key):
                    page.locator(f'nav [data-key="{key}"]').click()

                def screenshot(name):
                    path = os.environ.get("ARM_BENCH_EVIDENCE")
                    if path:
                        page.screenshot(path=str(Path(path) / name), animations="disabled")

                click("scan")
                page.locator("#port").select_option("TEST9")
                for k in ("supported", "unpowered", "supervised"):
                    page.locator("#" + k).check()
                click("connect")
                expect(page.locator(".mode")).to_contain_text("实体")
                expect(page.locator("#benchDevice")).to_contain_text(
                    "NANO_ARM_CONTROL V3"
                )
                assert not any(
                    c.startswith("ARM ") or c == "GO" for c in wires[0].traffic
                )
                screenshot("browser-device-test-adapter.png")
                observer = browser.new_page()
                observer.goto(url + "/#arm")
                expect(observer.locator('[data-b="ready"]')).to_be_disabled()
                observer.close()
                page.bring_to_front()
                visit("arm")
                expect(page.locator('[data-b="pose"]')).to_be_disabled()
                page.locator("#powerChecked").check()
                click("ready")
                click("enable")
                expect(page.locator("#pulse0")).to_contain_text("POS 625")
                page.locator("#br0").focus()
                page.keyboard.press("ArrowRight")
                expect(page.locator("#bn0")).to_have_value("626")
                page.locator("#bn0").fill("631")
                click("move")
                expect(page.locator("#pulse0")).to_contain_text("POS 631")
                plus = page.locator('[data-b="jog"][data-axis="0"][data-direction="1"]')
                plus.hover()
                page.mouse.down()
                expect(page.locator("#pulse0")).to_contain_text(
                    re.compile(r"POS (?:6[4-9]\d|7\d\d) ")
                )
                page.mouse.up()
                expect(page.locator('[data-b="release"]').first).to_be_enabled()
                click("release")
                visit("calibration")
                expect(page.locator("#calLive")).to_contain_text("当前窗口")
                page.locator("#note").fill("浏览器模拟串口校验")
                click("saveCal")
                expect(page.locator("#note")).to_have_value("浏览器模拟串口校验")
                import json

                data = fixture_cal(service.bench.snapshot())
                page.locator("#calFile").set_input_files(
                    {
                        "name": "cal.json",
                        "mimeType": "application/json",
                        "buffer": json.dumps(data).encode(),
                    }
                )
                click("import")
                expect(page.locator("#base")).to_have_value("60")
                assert (
                    service.bench.settings.cal["axes"][0]["points"]
                    == data["axes"][0]["points"]
                )
                for i in range(6):
                    page.locator(f'[data-b="axis"][data-axis="{i}"]').click()
                    page.locator("#observed").check()
                    click("applyCal")
                    expect(page.locator("#calProgress")).to_contain_text(f"{i + 1} / 6")
                screenshot("browser-calibration-test-adapter.png")
                with page.expect_download() as download:
                    click("export")
                assert download.value.suggested_filename.endswith(".json")
                visit("arm")
                page.locator("#cap").fill("6")
                page.locator("#loadChecked").check()
                click("capacity")
                for i in range(6):
                    page.locator(f'[data-b="enable"][data-axis="{i}"]').click()
                    expect(page.locator("#liveAxis" + str(i))).to_have_text("保持")
                page.locator("#poseName").fill("六轴参考")
                click("capture")
                expect(page.locator('[data-b="loadPose"]')).to_have_text("六轴参考")
                visit("sequence")
                click("addPose")
                page.locator("[data-bstep]").fill("650,1191,983,1129,1045,896")
                click("addPose")
                page.locator('[data-b="up"][data-i="1"]').click()
                expect(page.locator('[data-bstep="0"]')).to_have_value(
                    "625, 1191, 983, 1129, 1045, 896"
                )
                page.locator("#seqTitle").fill("台架展示")
                click("saveSeq")
                click("loadSeq")
                expect(page.locator('[data-bstep="1"]')).to_have_value(
                    "650, 1191, 983, 1129, 1045, 896"
                )
                page.locator("#pathOK").check()
                page.locator('[data-b="permit"][data-key="sequence"]').click()
                click("sequence")
                expect(page.locator("#benchProgress")).to_contain_text("OUTPUT_SETTLED")
                screenshot("browser-sequence-test-adapter.png")
                visit("model")
                expect(page.locator("#benchTCP")).to_contain_text("估计 TCP")
                screenshot("browser-model-test-adapter.png")
                page.locator("#stop").click()
                visit("devices")
                click("disconnect")
                expect(page.locator("#benchDevice")).to_contain_text("DISCONNECTED")
                click("leave")
                expect(page.locator(".mode")).to_contain_text("离线模拟")
                assert not errors
                browser.close()
        finally:
            server.shutdown()
            t.join()
