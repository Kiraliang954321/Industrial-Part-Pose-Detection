"""Plain offline player: recorded PNGs and report events, never motion artwork."""

from html import escape
import json
from pathlib import Path


COMPLETION_LABELS = {
    "NOT_REQUESTED": "未请求动作",
    "COMPLETED_PARKED": "收到匹配的模拟完成/停放回执（不等于视觉翻面成功）",
    "UNKNOWN": "完成未知；未确认翻面或退让，禁止自动重发",
}
FACES = {"front": "正面", "back": "反面", None: "无可靠面别"}


def replay_stages(row: dict) -> list[dict]:
    """Presentation seconds are separate from the recorded acquisition clock.

    ACK has no recorded arrival timestamp. Old packets retain their OLD times;
    neither stage ordering nor a playback timer can promote them to fresh frames.
    """
    result, simulation = row["result"], row["simulation"]
    stages = []

    def add(kind, title, text, *, image=None, rejected=False):
        stages.append(dict(kind=kind, title=title, text=text, image_file=image,
                           rejected=rejected, at_s=float(len(stages))))

    def window_stages(window):
        initial = window["phase"] == "inspect"
        rejected = not window["fresh"] or not window["eligible"]
        label = "初检源帧" if initial else ("被拒绝复检样本" if rejected else "退让后新鲜复检")
        for index, frame in enumerate(window["frames"]):
            source, reading = frame["source"], frame["reading"]
            text = (f'源采集 {source["captured_at_s"]:.3f} 秒 · {source["source_id"]} / '
                    f'frame {source["frame_number"]}\n'
                    f'视频 {frame["video_file"]} · 解码 #{frame["decoded_frame_index"]} · '
                    f'媒体 {frame["media_time_s"]:.3f} 秒\n'
                    f'像素判读：{FACES.get(reading.get("face"), "无可靠面别")} / {reading["reason"]}')
            if rejected:
                text += f'\n已拒绝：{window["reason"]}；不是有效动作后视图，不能用于放行。'
            add("frame", f'{label} {index + 1}/{len(window["frames"])}', text,
                image=frame["image_file"], rejected=rejected)
        add("inspection", "初检判读" if initial else "复检证据判定",
            f'{window["reason"]} · {FACES.get(window["face"], "无可靠面别")}\n'
            f'新鲜度：{"有效" if window["fresh"] else "拒绝"} · '
            f'视图证据：{"可用" if window["eligible"] else "不可用"}', rejected=rejected)

    initial = [w for w in result["observations"] if w["phase"] == "inspect"]
    for window in initial:
        window_stages(window)
    for command in result["commands"]:
        boundary = command["observed"]["captured_at_s"]
        add("request", "请求一次翻面（不是完成）",
            f'动作依据源采集 {boundary:.3f} 秒 · 期限 {command["timeout_s"]:.3f} 秒\n'
            f'{command["command_id"]}\n仅记录请求/提交，不表示已完成；没有机械臂动作图像。')
        for ack in simulation["acknowledgements"]:
            if ack["command_id"] == command["command_id"]:
                add("ack", "模拟提交回执：" + ack["status"],
                    f'关联请求边界 {boundary:.3f} 秒；ACK 无独立到达时间记录。\n'
                    '仅已接收，不是完成，也不是确认翻面。')
        for receipt in result["receipts"]:
            at, mark = receipt["completed_at_s"], receipt["retreat"]
            time = f'回执完成时间 {at:.3f} 秒' if at is not None else "回执没有完成时间"
            if mark:
                time += (f' · 退让水印 frame {mark["frame_number"]} / '
                         f'{mark["captured_at_s"]:.3f} 秒')
            matched = simulation["completion_status"] == "COMPLETED_PARKED"
            add("receipt", "匹配的完成/停放回执" if matched else "回执不满足完成/停放要求",
                f'{time}\nstatus={receipt["status"]} · parked={receipt["parked"]}\n'
                '回执不证明轴承已翻成正面，仍须新鲜图像复检。', rejected=not matched)
        if not result["receipts"]:
            deadline = boundary + command["timeout_s"]
            timeout = result["reason"] == "motion_timeout"
            add("timeout" if timeout else "unknown", "等待超时：完成未知" if timeout else "动作结局未知",
                f'虚拟截止 {deadline:.3f} 秒（动作依据时间 + 请求期限）\n'
                f'{result["error"] or result["reason"]}\n'
                '未取得完成/退让回执，不确认翻面；不采动作后图像、不自动重发。', rejected=True)
    for window in result["observations"]:
        if window["phase"] != "inspect":
            window_stages(window)
    final = result["final_view"]
    if final:
        view = (f'最终视图：{"初检" if final["phase"] == "inspect" else "新鲜复检"} · '
                f'{FACES.get(final["face"], "无可靠面别")}')
    else:
        view = "最终视图：无有效最终视图；旧包或初检图不冒充动作后证据。"
    if not result["commands"]:
        view += "\n初检直接通过，没有请求动作，也没有动作后图像。"
    add("final", f'最终决定：{result["decision"]}',
        f'{result["reason"]}\n{view}\n'
        f'请求 {result["action_count"]} 次 · 模拟提交 {simulation["submission_count"]} 次\n'
        f'{COMPLETION_LABELS[simulation["completion_status"]]}\n'
        f'事件已锁存：{result["latched"]} · 未知动作锁定：{result["motion_locked"]}',
        rejected=result["decision"] != "PASS")
    return stages


PLAYER_SCRIPT = r"""
(() => {
  "use strict";
  const cases = JSON.parse(document.getElementById("replay-data").textContent);
  const get = id => document.getElementById(id);
  const selector = get("case-select"), start = get("start"), step = get("step");
  const image = get("stage-image"), title = get("stage-title"), text = get("stage-text");
  let selected = 0, cursor = -1, timer = null, playing = false;
  const current = () => cases[selected];
  function pause() {
    playing = false;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    start.textContent = cursor < 0 ? "开始" : (cursor === current().stages.length - 1 ? "开始（重播）" : "继续");
  }
  function render() {
    const item = current(), stage = item.stages[cursor];
    image.hidden = true;
    image.removeAttribute("src");
    image.alt = "";
    get("player").className = stage && stage.rejected ? "rejected" : "";
    title.textContent = stage ? stage.title : "已选场景，点击开始或下一步";
    text.textContent = stage ? stage.text : "播放仅重现已记录证据，不会发送动作或重新推理。";
    get("clock").textContent = stage ? `播放 ${stage.at_s.toFixed(1)} 秒 · 阶段 ${cursor + 1}/${item.stages.length}` : `播放 0.0 秒 · 阶段 0/${item.stages.length}`;
    get("progress").max = item.stages.length;
    get("progress").value = cursor + 1;
    get("final-result").textContent = stage && stage.kind === "final" ? `${item.decision} · ${item.reason}` : "最终结果：待播放至最后阶段（完整报告可在下方展开）";
    if (stage && stage.image_file) {
      image.src = stage.image_file;
      image.alt = stage.title + (stage.rejected ? "；已拒绝，不是有效动作后证据" : "；实际解码源帧");
      image.hidden = false;
    }
    step.disabled = cursor === item.stages.length - 1;
  }
  function advance() {
    if (cursor < current().stages.length - 1) cursor += 1;
    render();
    if (cursor === current().stages.length - 1) pause();
  }
  function schedule() {
    if (playing) timer = setTimeout(() => { timer = null; advance(); schedule(); }, 1000);
  }
  function play() {
    if (cursor === current().stages.length - 1) cursor = -1;
    playing = true;
    start.textContent = "暂停";
    advance();
    schedule();
  }
  function selectCase() {
    pause();
    selected = Number(selector.value);
    cursor = -1;
    pause();
    get("timeline").textContent = current().stages.map((s, i) => `${i + 1}. 播放 ${s.at_s.toFixed(1)} 秒 · ${s.title}`).join("\n");
    render();
  }
  selector.addEventListener("change", selectCase);
  start.addEventListener("click", () => playing ? pause() : play());
  step.addEventListener("click", () => { pause(); advance(); });
  get("replay").addEventListener("click", () => { pause(); cursor = -1; play(); });
  selector.value = "0";
  selectCase();
})();
"""


def write_viewer(path: Path, report: dict):
    cases, options, details = [], [], []
    for index, row in enumerate(report["rows"]):
        result = row["result"]
        cases.append(dict(case=row["case"], title=row["title"], decision=result["decision"],
                          reason=result["reason"], stages=replay_stages(row)))
        options.append(f'<option value="{index}">{escape(row["title"])} · {escape(row["case"])}</option>')
        details.append(f'<details><summary>{escape(row["title"])} · {escape(result["decision"])} / '
                       f'{escape(result["reason"])}</summary><pre>' +
                       escape(json.dumps(row, ensure_ascii=False, indent=2)) + '</pre></details>')
    # JSON lives inside this HTML, not a fetch from a file URL. Escape script delimiters.
    data = json.dumps(cases, ensure_ascii=False, allow_nan=False).replace("&", "\\u0026").replace(
        "<", "\\u003c").replace(">", "\\u003e")
    html = '''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'">
<title>轴承视频离线回放：纯软件工位</title><style>
body{font:16px system-ui,sans-serif;max-width:1000px;margin:1em auto;padding:0 1em;background:#f4f6f8;color:#18212b}
h1{font-size:24px;margin-bottom:.4em}.hint{font-size:14px;color:#435160}button,select{font:inherit;padding:.5em;margin:.2em}
#player{background:white;border:1px solid #bdcbd6;border-radius:8px;padding:1em;margin-top:.8em}
#player.rejected{border:2px solid #b34b16;background:#fff8ed}#stage-title{font-size:20px;margin:.3em 0}
#stage-image{width:300px;max-width:100%;display:block;margin:.5em auto}#stage-image[hidden]{display:none}
#stage-text{white-space:pre-wrap;overflow-wrap:anywhere;margin:.7em 0;line-height:1.5;min-height:5em}
#final-result{font-weight:bold}progress{width:100%}details{margin:1em 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}
</style></head><body><h1>轴承视频回放 · 纯软件、无实体输出</h1>
<p class="hint">合成视频的实际解码帧，不是实拍。动作仅用请求/回执文字呈现，不虚构机械臂运动图像。</p>
<div><label for="case-select">选择场景：</label><select id="case-select">''' + "".join(options) + '''</select>
<button id="start" type="button">开始</button><button id="step" type="button">下一步</button><button id="replay" type="button">重播</button></div>
<main id="player" aria-label="证据播放器"><p id="clock">播放 0.0 秒</p><progress id="progress" value="0" max="1"></progress>
<div aria-live="polite"><h2 id="stage-title">请选择场景并开始</h2><img id="stage-image" hidden alt=""><p id="stage-text"></p><p id="final-result"></p></div></main>
<p class="hint">每阶段展示 1 秒，可暂停/逐步观看。播放秒数仅为展示节奏；源采集、完成/截止秒数另列，不是实际推理耗时。
旧包保留原编号/时间且明确拒绝；超时只表示一次请求，完成未知。</p>
<noscript>播放器需要启用本地内联 JavaScript；无需联网。也可展开下方报告并直接打开 evidence/ 的 PNG。</noscript>
<details><summary>阶段目录</summary><pre id="timeline"></pre></details>
<details><summary>完整报告 / 逐帧证据（可选展开）</summary>
<p><a href="report.json">JSON 报告及哈希</a> · <a href="fixtures.json">独立合成/故障清单</a> · <a href="evidence/">解码 PNG</a> · <a href="fixtures/">源 AVI</a></p>
<p>只在匹配 COMPLETED + parked + 退让水印后，以三张新鲜一致正面图放行。ACK 和完成回执均不能代替图像。
stale 是旧逻辑源身份注入，不证明物理相机冻结。实体门禁 CLOSED。</p>''' + "".join(details) + '''</details>
<script id="replay-data" type="application/json">''' + data + '''</script>
<script id="replay-controller">''' + PLAYER_SCRIPT + '''</script></body></html>
'''
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(html)
