import { armView } from "./arm.js";
import { makeBench } from "./bench.js";
const client = crypto.randomUUID();
const $ = (s) => document.querySelector(s);
const main = $("#main"),
  nav = document.querySelector("nav"),
  notice = $("#notice");
const pages = [
  ["overview", "系统总览", "◈"],
  ["devices", "设备连接", "⇄"],
  ["arm", "机械臂控制", "⌁"],
  ["calibration", "关节标定", "⊙"],
  ["model", "三维预览", "◇"],
  ["vision", "视觉检测", "◎"],
  ["sequence", "动作编排", "≋"],
  ["auto", "自动运行", "▷"],
  ["config", "参数配置", "⊞"],
  ["logs", "运行日志", "≡"],
];
const phases = {
  IDENTIFY: "识别零件",
  PLAN: "生成抓取计划",
  GRASP: "抓取",
  INSPECT_POSE: "移动至检测位",
  HELD_INSPECT: "持件检测",
  DECIDE: "判断朝向",
  CORRECT: "翻面纠正",
  PLACE: "放置退让",
  RECHECK: "重新采集并复检",
  COMPLETE: "完成",
  HOLD: "留件",
};
const cases = {
  normal: "反面纠正",
  front: "正面直放",
  wrong_part: "错件",
  occluded: "遮挡",
  uncertain: "识别分歧",
  stale: "旧帧复检",
  expired: "图像过期",
  outside: "目标越界",
  timeout: "通信超时",
  action_failure: "抓取失败",
  stuck: "纠正无效",
};
const profiles = {
  station: "工位模型",
  a1_cpu: "轴承 / 齿轮 A1",
  screw_cv: "螺丝有向轴",
  a1_rknn: "A1 · RKNN",
};
const esc = (v) =>
  String(v ?? "—").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const btn = (label, op, attr = "", cls = "") =>
  `<button class="${cls}" data-op="${op}" ${attr}>${esc(label)}</button>`;
const chips = (obj, k, op) =>
  Object.entries(obj)
    .map(([id, label]) =>
      btn(label, op, `data-key="${esc(id)}" aria-pressed="${id === k}"`),
    )
    .join("");
const metric = (k, v) =>
  `<div class="metric"><span>${esc(k)}</span><b>${esc(v)}</b></div>`;
let state,
  page = "",
  modelView = null,
  notifyTimer,
  caseId = "normal",
  profile = "station",
  logType = "all",
  lastPose = null,
  steps = [],
  visionResult = null,
  sequenceName = "",
  jobId = "",
  visionBusy = false;
let jog = null,
  jogInFlight = null,
  jogTimer,
  navSerial = 0,
  refreshing = false,
  activeFile = null;
function notify(msg) {
  clearTimeout(notifyTimer);
  notice.textContent = msg;
  notice.classList.add("show");
  notifyTimer = setTimeout(() => notice.classList.remove("show"), 3800);
}
async function api(url, opts) {
  const res = await fetch(url, opts),
    v = await res.json();
  if (!res.ok) throw Error(v.error || res.statusText);
  return v;
}
async function command(op, payload = {}) {
  await api("/api/command", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ op, request_id: crypto.randomUUID(), ...payload }),
  });
  await refresh();
}
function head(name, desc, action = "") {
  return `<div class="page-head"><div><h1>${name}</h1><p>${desc}</p></div>${action}</div>`;
}
function panel(name, body) {
  return `<section class="panel"><div class="panel-head"><h2>${name}</h2></div>${body}</section>`;
}
function view(large = false) {
  return `<section class="view ${large ? "large" : ""}"><div class="viewhead"><strong>运动学视图</strong><em>SIM / XYZ</em></div><canvas tabindex="0" aria-label="五轴机械臂模型，拖动或左右方向键旋转"></canvas><div class="viewfoot"><span>拖动旋转 · 滚轮缩放</span><b class="mono" id="tcp"></b></div></section>`;
}
function logRows(list) {
  return (
    [...list]
      .reverse()
      .map(
        (e) =>
          `<div class="event ${esc(e.kind)}"><time>${esc(e.time)}</time><b>${esc(e.kind)}</b><span>${esc(e.message)}</span></div>`,
      )
      .join("") || `<p class="empty">暂无记录</p>`
  );
}
function poseValues() {
  return state.status.sent_us.map((v, i) => v || state.profile.ref_us[i]);
}
function presetButtons(op) {
  return Object.keys(state.library.poses)
    .map((k) => btn(k, op, `data-key="${esc(k)}"`))
    .join("");
}
function axisControls() {
  return state.profile.axis_names
    .map(
      (n, i) =>
        `<article class="axis"><header><h3>${esc(n)}</h3><strong><output id="draft${i}">${poseValues()[i]}</output> µs</strong></header><input aria-label="${esc(n)}目标脉宽" id="slider${i}" data-axis="${i}" type="range" min="${state.profile.low_us[i]}" max="${state.profile.high_us[i]}" value="${poseValues()[i]}"><div class="range"><span>${state.profile.low_us[i]}</span><span id="sent${i}"></span><span>${state.profile.high_us[i]}</span></div><div class="actions">${btn("启用", "enable", `data-i="${i}"`)}${btn("应用", "move", `data-i="${i}"`)}${[-1, 1].map((d) => btn(d < 0 ? "−" : "+", "jog", `aria-label="${esc(n)}${d < 0 ? "递减" : "递增"}" data-i="${i}" data-d="${d}"`)).join("")}</div></article>`,
    )
    .join("");
}
function drawSteps() {
  const box = $("#steps");
  if (!box) return;
  box.innerHTML =
    steps
      .map(
        (v, i) =>
          `<div class="step"><b>${i + 1}</b><input aria-label="第 ${i + 1} 步六路目标脉宽" data-step="${i}" value="${esc(v.join(", "))}">${btn("↑", "up", `aria-label="上移" data-i="${i}"`)}${btn("↓", "down", `aria-label="下移" data-i="${i}"`)}${btn("移除", "removeStep", `data-i="${i}"`)}</div>`,
      )
      .join("") || `<p class="empty">选择预设姿态以添加第一步。</p>`;
}
function visionRows() {
  if (!visionResult) return `<p class="empty">等待图像或视频输入</p>`;
  const r = visionResult.frames[0].reading;
  return `<img class="preview-img" alt="实际推理首帧与候选中心" src="data:image/jpeg;base64,${visionResult.first_frame_jpeg}">${metric("候选位置 · px", r.center_px?.map((v) => v.toFixed(1)).join(", "))}${metric("平面候选 · mm", r.candidate_mm?.map((v) => v.toFixed(1)).join(", "))}${metric("纠正目标", r.correction)}<div class="table-wrap"><table><thead><tr><th>帧</th><th>类别 / 方向</th><th>分数</th><th>结果</th></tr></thead><tbody>${visionResult.frames.map((f) => `<tr><td>${f.index}</td><td>${esc(f.reading.part)} / ${esc(f.reading.observable)}</td><td>${esc(f.reading.confidence?.toFixed(4))}</td><td>${esc(f.reading.reason)}</td></tr>`).join("")}</tbody></table></div>`;
}
function taskInfo() {
  const j = state.job;
  if (!j) return `<p class="empty">工位等待任务</p>`;
  return `${metric("任务 ID", j.job_id)}${metric("当前阶段", phases[j.phase] || j.phase)}${metric("结果", j.status)}${metric("原因", j.reason)}<div class="flow">${j.states.map((p) => `<span class="done">${esc(phases[p] || p)}</span>`).join("")}</div>${j.actions.map((a) => metric(a.id, a.status)).join("")}`;
}
function render() {
  modelView?.destroy();
  modelView = null;
  lastPose = null;
  if (benchUI.render(page)) return;
  const p = state.profile;
  if (page === "overview")
    main.innerHTML =
      head(
        "工位总览",
        "桌面机械臂 · 工业零件姿态检测与纠正",
        btn("运行离线任务 ↗", "nav", `data-key="auto"`, "primary"),
      ) +
      `<div class="dash">${view()}<div class="stack">${panel("设备连接", `<div id="devices"></div>`)}${panel("当前任务", `<div id="summaryJob"></div>`)}</div></div><div class="cardstrip">${panel("最近活动", `<div id="recent"></div>`)}</div>`;
  if (page === "arm")
    main.innerHTML =
      head(
        "机械臂控制",
        "模拟器手动调轴 · 滑块编辑目标，应用后开始斜坡",
        btn("停止移动 · 保持", "halt"),
      ) +
      `<div class="axes">${axisControls()}</div>` +
      panel(
        "预设姿态",
        `<div class="chips">${presetButtons("applyPose")}</div><div class="actions"><input id="poseName" aria-label="姿态名称" placeholder="姿态名称">${btn("保存六轴草稿", "savePose")}</div><p>预设按钮将六轴脉宽载入滑块。真实机械角度尚无反馈。</p>`,
      );
  if (page === "model")
    main.innerHTML =
      head(
        "三维预览",
        "五个位置或方向关节，夹爪单独建模。释放轴以模拟参考值显示。",
      ) +
      view(true) +
      `<div class="cardstrip">${panel("运动学参数", `<div id="angles"></div>${metric("基座高度 / 连杆长度 · mm", [p.base_height_mm, ...p.links_mm].join(" / "))}`)}</div>`;
  if (page === "vision")
    main.innerHTML =
      head("视觉检测", "本地文件像素推理 · 文件输入只用于观察") +
      `<div class="split"><div>${panel("检测结果", `<div id="visionRows">${visionRows()}</div>`)}</div>${panel("输入与模型", `<label class="upload">图片或视频<input id="file" type="file" accept="image/png,image/jpeg,image/bmp,video/mp4,video/x-msvideo"></label><p id="fileLabel">${esc(activeFile?.name || "PNG、JPEG、BMP、AVI、MP4")}</p><div class="chips">${chips(profiles, profile, "profilePick")}</div><div class="actions">${btn(visionBusy ? "推理中…" : "开始检测", "inspect", visionBusy ? "disabled" : "", "primary")}</div><p>视频展示前 24 帧。轴承模板的分数为余弦相似度。</p>`)}</div>`;
  if (page === "sequence")
    main.innerHTML =
      head("动作编排", "依次编辑六轴目标脉宽，固件每次只对一个关节执行斜坡。") +
      `<div class="split">${panel("动作序列", `<label class="field">序列名称<input id="seqName" value="${esc(sequenceName)}" placeholder="例如：检测位往返"></label><div id="steps"></div><div class="chips">${presetButtons("addStep")}${btn("添加当前姿态", "addCurrent")}</div><div class="actions">${btn("保存", "saveSeq")}${btn("执行模拟序列", "play", "", "primary")}${btn("暂停", "halt")}${btn("继续", "resume")}${btn("中止", "stop")}</div>`)}<div class="stack">${panel(
        "已存序列",
        `<div class="chips">${
          Object.keys(state.library.sequences)
            .map((k) => btn(k, "loadSeq", `data-key="${esc(k)}"`))
            .join("") || "<p>尚无已存序列</p>"
        }</div>`,
      )}${panel("执行状态", `<div id="sequenceState"></div>`)}</div></div>`;
  if (page === "auto")
    main.innerHTML =
      head("自动运行", "轴承抓取、持件复核、姿态纠正与放置后复检") +
      `<div class="split">${panel("工位进度", `<div id="taskInfo"></div>`)}${panel("创建离线任务", `<label class="field">任务 ID<input id="jobId" maxlength="80" value="${esc(jobId)}"></label><div class="chips">${chips(cases, caseId, "case")}</div><div class="actions">${btn("运行模拟", "run", "", "primary")}${btn("新任务 ID", "newId")}</div><div class="cardstrip">${btn("重建模拟会话", "reset")}</div>`)}</div>`;
  if (page === "config")
    main.innerHTML =
      head("参数配置", "设置仅应用于当前离线工位。所有输出释放后可保存。") +
      `<div class="split">${panel("仿真配置", `<label class="field">关节窗口、尺寸、相机平面标定与模型<textarea id="config" rows="23" spellcheck="false">${esc(JSON.stringify(p, null, 2))}</textarea></label>${btn("校验并保存", "saveProfile", "", "primary")}`)}${panel("运行边界", `${metric("参数域", "SIMULATION_ONLY")}${metric("自动实体运动", "CLOSED")}${metric("串口 / 摄像头", "未连接")}${metric("协议", "Nano V3 / 115200")}${metric("心跳租约 / 授权", "4 s / 2 s")}${metric("斜坡", p.speed_us_per_tick + " µs / 20 ms")}`)}</div>`;
  if (page === "logs")
    main.innerHTML =
      head("运行日志", "按时间倒序查看通信、视觉、动作和异常记录。") +
      panel(
        "工位记录",
        `<div class="chips">${chips({ all: "全部", wire: "协议", job: "任务", vision: "视觉", command: "操作", error: "异常" }, logType, "logFilter")}</div><div class="cardstrip" id="logRows"></div>`,
      );
  if ($("canvas")) modelView = armView($("canvas"), state.preview);
  drawSteps();
  update();
}
function put(id, html) {
  const el = document.getElementById(id);
  if (el && el.innerHTML !== html) el.innerHTML = html;
}
function update() {
  if (benchUI.update()) return;
  const s = state.status,
    j = state.job,
    tcp = state.preview?.tcp_mm.map((v) => v.toFixed(1));
  const owners = {
    idle: "空闲",
    manual: "手动运动 / 授权",
    sequence: "动作序列",
    automatic: "自动任务",
  };
  const live = state.simulator_connected && !state.motion_fault;
  const stable = state.motion_owner === "idle" && s.moving === -1 && !s.armed;
  const available = live && stable && !state.busy && !state.locked;
  const safeHeight = state.preview?.tcp_mm[2] >= state.tcp_floor_mm;
  for (const button of main.querySelectorAll("button[data-op]")) {
    switch (button.dataset.op) {
      case "run":
      case "play":
        button.disabled = !available || !safeHeight;
        break;
      case "enable":
        button.disabled = !available || !!s.sent_us[Number(button.dataset.i)];
        break;
      case "move":
      case "jog":
        button.disabled = !available || !s.sent_us[Number(button.dataset.i)];
        break;
      case "resume":
        button.disabled =
          !live ||
          state.sequence !== "PAUSED" ||
          state.motion_owner !== "sequence";
        break;
      case "saveProfile":
        button.disabled = !available || !!s.mask;
        break;
      case "reset":
        button.disabled = state.busy || (live && !stable);
        break;
    }
  }
  const key = JSON.stringify(state.preview);
  if (modelView && lastPose !== key) {
    modelView.update(state.preview);
    lastPose = key;
  }
  put("tcp", tcp ? `${tcp.join(" / ")} mm` : "TCP 无有效模型读数");
  put(
    "angles",
    metric(
      "模型角度 · °",
      state.preview?.model_deg.map((v) => v.toFixed(1)).join(" / ") ?? "未知",
    ),
  );
  put(
    "devices",
    metric("V3 同源模拟器", state.simulator_connected ? "在线" : "连接关闭") +
      metric("实体控制器 / 相机", "未连接") +
      metric("视觉引擎", state.vision) +
      metric(
        "已启用输出",
        s.mask.toString(2).replaceAll("0", "").length + " / 6",
      ),
  );
  put(
    "summaryJob",
    metric("任务", j?.job_id || "等待任务") +
      metric("阶段", phases[j?.phase] || "空闲") +
      metric(
        "动作所有权",
        state.motion_fault || (!state.busy && state.locked)
          ? "异常锁定"
          : owners[state.motion_owner],
      ),
  );
  put("recent", logRows(state.logs.slice(-4)));
  put(
    "logRows",
    logRows(state.logs.filter((v) => logType === "all" || v.kind === logType)),
  );
  put("taskInfo", taskInfo());
  put(
    "sequenceState",
    metric("序列状态", state.sequence) +
      metric("已完成姿态", `${state.step} / ${state.steps}`),
  );
  for (let i = 0; i < 6; i++) {
    put(
      "sent" + i,
      s.sent_us[i]
        ? `输出 ${s.sent_us[i]} / 目标 ${s.goal_us[i]}`
        : "输出已释放",
    );
  }
}
async function refresh() {
  if (refreshing) await refreshing;
  refreshing = api("/api/state", { headers: { "X-Arm-Control": client } }).then(
    (next) => {
      const changed =
        state &&
        (state.mode !== next.mode ||
          state.bench.session !== next.bench.session);
      state = next;
      if (page) {
        if (changed) render();
        else update();
      }
    },
  );
  try {
    await refreshing;
  } finally {
    refreshing = false;
  }
}
function go(dest) {
  if (!pages.some((p) => p[0] === dest)) dest = "overview";
  if (location.hash !== "#" + dest) {
    location.hash = dest;
    return;
  }
  if (!state || dest === page) return;
  endJog();
  benchUI.endJog();
  const before = pages.findIndex((p) => p[0] === page),
    after = pages.findIndex((p) => p[0] === dest),
    serial = ++navSerial;
  const change = () => {
    if (serial !== navSerial) return;
    page = dest;
    render();
    nav
      .querySelectorAll("button")
      .forEach((b) =>
        b.setAttribute(
          "aria-current",
          b.dataset.key === page ? "page" : "false",
        ),
      );
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  };
  main.getAnimations().forEach((a) => a.cancel());
  if (before < 0 || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    change();
    return;
  }
  const d = after > before ? 1 : -1;
  const out = main.animate(
    [
      { opacity: 1, transform: "translateX(0)" },
      { opacity: 0, transform: `translateX(${-8 * d}px)` },
    ],
    { duration: 90, fill: "forwards" },
  );
  out.onfinish = () => {
    out.cancel();
    change();
    if (serial === navSerial)
      main.animate(
        [
          { opacity: 0.2, transform: `translateX(${14 * d}px)` },
          { opacity: 1, transform: "translateX(0)" },
        ],
        { duration: 270, easing: "cubic-bezier(.2,.85,.23,1)" },
      );
  };
}
async function endJog() {
  if (!jog) return;
  jog = null;
  clearTimeout(jogTimer);
  try {
    await jogInFlight;
    await command("halt");
  } catch (e) {
    notify(e.message);
  }
}
async function startJog(b) {
  if (jog || jogInFlight) return;
  const token = { axis: Number(b.dataset.i), delta: Number(b.dataset.d) * 4 };
  jog = token;
  async function tick() {
    if (jog !== token) return;
    try {
      jogInFlight = command("jog", token);
      await jogInFlight;
    } catch (e) {
      notify(e.message);
      jog = null;
    } finally {
      jogInFlight = null;
    }
    if (jog === token) jogTimer = setTimeout(tick, 130);
  }
  tick();
}
document.addEventListener("pointerdown", (e) => {
  const b = e.target.closest("[data-op=jog]");
  if (b) {
    b.setPointerCapture(e.pointerId);
    startJog(b);
  }
});
for (const event of ["pointerup", "pointercancel", "lostpointercapture"])
  document.addEventListener(event, endJog);
window.addEventListener("blur", endJog);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) endJog();
});
main.addEventListener("input", (e) => {
  const a = e.target;
  if (a.dataset.axis != null) $("#draft" + a.dataset.axis).value = a.value;
  if (a.id === "seqName") sequenceName = a.value;
  if (a.id === "jobId") jobId = a.value;
  if (a.dataset.step != null)
    steps[Number(a.dataset.step)] = a.value
      .split(",")
      .map((v) => (v.trim() ? Number(v) : NaN));
});
let mediaRevision = 0;
main.addEventListener("change", (e) => {
  if (e.target.id === "file") {
    activeFile = e.target.files[0];
    mediaRevision++;
    visionResult = null;
    $("#visionRows").innerHTML = visionRows();
    $("#fileLabel").textContent = activeFile?.name || "请选择文件";
  }
});
async function handle(b, e) {
  const { op, key } = b.dataset,
    i = Number(b.dataset.i);
  if (op === "nav") return go(key);
  if (await benchUI.click(b, e)) return;
  if (op === "jog") {
    if (e.detail === 0)
      await command("jog", { axis: i, delta: Number(b.dataset.d) * 4 });
    return;
  }
  if (op === "enable") return command("enable", { axis: i });
  if (op === "move")
    return command("move", { axis: i, target: Number($("#slider" + i).value) });
  if (["halt", "stop", "resume"].includes(op)) return command(op);
  if (op === "applyPose") {
    state.library.poses[key].forEach((v, n) => {
      $("#slider" + n).value = v;
      $("#draft" + n).value = v;
    });
    return;
  }
  if (op === "savePose") {
    await command("pose_save", {
      name: $("#poseName").value,
      pose: Array.from({ length: 6 }, (_, n) => Number($("#slider" + n).value)),
    });
    render();
  }
  if (op === "addStep" || op === "addCurrent") {
    steps.push([
      ...(op === "addStep" ? state.library.poses[key] : poseValues()),
    ]);
    drawSteps();
    return;
  }
  if (op === "removeStep") steps.splice(i, 1);
  if (op === "up" && i > 0) [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]];
  if (op === "down" && i + 1 < steps.length)
    [steps[i + 1], steps[i]] = [steps[i], steps[i + 1]];
  if (["removeStep", "up", "down"].includes(op)) {
    drawSteps();
    return;
  }
  if (op === "loadSeq") {
    steps = state.library.sequences[key].map((v) => [...v]);
    sequenceName = key;
    render();
    return;
  }
  if (op === "saveSeq") {
    await command("sequence_save", { name: sequenceName, steps });
    render();
  }
  if (op === "play") await command("play", { steps });
  if (op === "case") {
    caseId = key;
    render();
    return;
  }
  if (op === "newId") {
    jobId = "job-" + crypto.randomUUID().slice(0, 8);
    render();
    return;
  }
  if (op === "run") await command("job", { case: caseId, job_id: jobId });
  if (op === "reset") {
    if (!window.confirm("重建本地模拟器并保留历史任务及未知动作记录？")) return;
    await command("reset_sim");
  }
  if (op === "saveProfile") {
    await command("profile", { profile: JSON.parse($("#config").value) });
    render();
  }
  if (op === "profilePick") {
    profile = key;
    mediaRevision++;
    visionResult = null;
    render();
    return;
  }
  if (op === "inspect") {
    if (!activeFile) throw Error("请先选择本地图片或视频");
    const revision = ++mediaRevision;
    visionBusy = true;
    visionResult = null;
    render();
    try {
      const result = await api("/api/inspect?limit=24&profile=" + profile, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: activeFile,
      });
      if (mediaRevision === revision) visionResult = result;
    } finally {
      visionBusy = false;
      if (page === "vision") render();
    }
  }
  if (op === "logFilter") {
    logType = key;
    render();
    return;
  }
  notify("操作已处理");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.id === "stop" || b.id === "hold") {
    const op = b.id === "stop" ? "stop" : "halt";
    (state?.bench?.mode ? benchUI.send(op) : command(op))
      .then(() =>
        notify(
          op === "stop"
            ? "STOP · 输出已释放，注意重力下落"
            : "HALT · 停止渐变并保持",
        ),
      )
      .catch((e) => notify(e.message));
    return;
  }
  handle(b, e).catch((e) => notify(e.message));
});
nav.innerHTML = pages
  .map(
    ([id, name, icon]) =>
      `<button data-op="nav" data-key="${id}"><span aria-hidden="true">${icon}</span>${name}</button>`,
  )
  .join("");
const benchUI = makeBench({
  main,
  api,
  client,
  state: () => state,
  refresh,
  redraw: render,
  notify,
  go,
  esc,
  panel,
  head,
  metric,
  logRows,
  armView,
});
jobId = "job-" + crypto.randomUUID().slice(0, 8);
window.addEventListener("hashchange", () => go(location.hash.slice(1)));
async function poll() {
  try {
    await refresh();
    if (!page) go(location.hash.slice(1) || "overview");
  } catch (e) {
    notify("工位连接失败 · " + e.message);
  } finally {
    setTimeout(poll, state?.bench?.status_known ? 200 : 750);
  }
}
poll();
