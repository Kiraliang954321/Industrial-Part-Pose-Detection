export function makeBench({
  main,
  api,
  client,
  state,
  refresh,
  redraw,
  notify,
  go,
  esc,
  panel,
  head,
  metric,
  logRows,
  armView,
}) {
  const B = () => state()?.bench;
  const $ = (id) => document.getElementById(id);
  const num = (id) => {
    const v = $(id).value.trim();
    if (!v || !Number.isFinite(Number(v))) throw Error("请填写有效数值");
    return Number(v);
  };
  const checked = (id) => !!$(id)?.checked;
  const taskName = {
    pose: "整臂姿态",
    sequence: "动作序列",
    cartesian: "笛卡尔目标",
  };
  let ports = [],
    port = "COM9",
    chosen = "HARDWARE",
    axis = 0,
    steps = [],
    seqName = "",
    draft = [],
    targetWindows = [],
    rangeBarrier = null,
    lastSession = "",
    view = null,
    lastView = "",
    jog = null,
    presenceBusy = false;
  const button = (op, label, attrs = "") =>
    `<button type="button" data-b="${op}" ${attrs}>${esc(label)}</button>`;
  const box = (id, label) =>
    `<label class="check"><input type="checkbox" id="${id}"> ${esc(label)}</label>`;
  const field = (id, label, value = "", type = "number", attrs = "") =>
    `<label class="field">${esc(label)}<input id="${id}" type="${type}" value="${esc(value ?? "")}" ${attrs}></label>`;
  const valText = (v) => (v == null ? "未知" : Number(v).toFixed(2));
  let order = 0;
  const common = (b, op) => ({
    op,
    session: b.session,
    barrier: b.barrier,
    ticket: b.ticket,
    order: ++order,
    request_id: crypto.randomUUID(),
  });
  async function send(op, data = {}, snapshot = B(), reload = true) {
    const intent = common(snapshot, op);
    if (
      snapshot.owned &&
      !["presence", "inspect", "disconnect", "halt", "stop", "leave"].includes(
        op,
      )
    ) {
      const clicked = performance.now();
      const fresh = (
        await api("/api/state", { headers: { "X-Arm-Control": client } })
      ).bench;
      if (
        !fresh.owned ||
        fresh.session !== intent.session ||
        fresh.barrier !== intent.barrier ||
        performance.now() - clicked > 1500
      ) {
        throw Error("操作条件已变化，请重新核对后操作");
      }
      intent.ticket = fresh.ticket;
    }
    const res = await api("/api/bench", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Arm-Control": client },
      body: JSON.stringify({ ...intent, ...data }),
    });
    if (reload) await refresh();
    return res;
  }
  async function presence() {
    const b = B();
    if (!b?.owned || document.hidden || !document.hasFocus() || presenceBusy)
      return;
    presenceBusy = true;
    try {
      await send("presence", { jog_id: jog?.id ?? null }, b, false);
    } catch (e) {
      if (jog) {
        endJog();
        notify(e.message);
      }
    } finally {
      presenceBusy = false;
    }
  }
  setInterval(presence, 180);
  function endJog() {
    if (!jog) return;
    const old = jog;
    jog = null;
    // This barrier also cancels a start request that reaches the backend after pointer release.
    send("halt", {}, old.session).catch((e) => notify(e.message));
  }
  function loseFocus() {
    if (jog) {
      endJog();
      return;
    }
    if (state()?.bench?.owned) send("halt").catch((e) => notify(e.message));
  }
  window.addEventListener("blur", loseFocus);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) loseFocus();
  });
  window.addEventListener("pagehide", () => {
    const b = state()?.bench;
    if (!b?.owned) return;
    fetch("/api/bench", {
      method: "POST",
      keepalive: true,
      headers: { "Content-Type": "application/json", "X-Arm-Control": client },
      body: JSON.stringify(common(b, "disconnect")),
    }).catch(() => {});
  });
  for (const evt of [
    "pointerup",
    "pointercancel",
    "lostpointercapture",
    "keyup",
  ])
    document.addEventListener(evt, (e) => {
      if (evt !== "keyup" || [" ", "Enter"].includes(e.key)) endJog();
    });
  function startJog(el) {
    if (jog || el.disabled) return;
    const s = B();
    const entry = { id: crypto.randomUUID(), session: s, element: el };
    jog = entry;
    send(
      "jog",
      {
        axis: +el.dataset.axis,
        direction: +el.dataset.direction,
        step: num("jogStep"),
        jog_id: entry.id,
      },
      s,
      false,
    )
      .then(() => refresh())
      .catch((e) => {
        if (jog === entry) jog = null;
        notify(e.message);
      });
  }
  main.addEventListener("pointermove", (e) => {
    if (!jog || !e.buttons) return;
    const r = jog.element.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      endJog();
  });
  main.addEventListener("pointerdown", (e) => {
    const el = e.target.closest('[data-b="jog"]');
    if (el && !el.disabled) {
      el.setPointerCapture(e.pointerId);
      startJog(el);
    }
  });
  main.addEventListener("pointerout", (e) => {
    if (
      jog &&
      e.target.closest('[data-b="jog"]') &&
      !e.target.contains(e.relatedTarget)
    )
      endJog();
  });
  main.addEventListener("keydown", (e) => {
    if ([" ", "Enter"].includes(e.key) && e.target.dataset.b === "jog") {
      e.preventDefault();
      if (!e.repeat) startJog(e.target);
    }
  });
  function reset() {
    const b = B();
    if (lastSession !== b.session) {
      endJog();
      draft = [];
      targetWindows = [];
      rangeBarrier = null;
      steps = [];
      seqName = "";
      lastSession = b.session;
      if (b.mode) chosen = b.mode;
      if (b.mode === "HARDWARE" && b.port) port = b.port;
    }
  }
  function devices(b) {
    const live = b.status_known;
    return (
      head("设备连接", "设备枚举不会打开串口。连接 Nano 可能令控制器复位。") +
      `<div class="split">${panel("选择执行设备", `<div class="chips">${button("selectReal", "实体 Nano", `aria-pressed="${chosen === "HARDWARE"}"`)}${button("selectSim", "V3 台架模拟", `aria-pressed="${chosen === "REHEARSAL"}"`)}</div><label class="field">系统串口<select id="port" ${live || chosen === "REHEARSAL" ? "disabled" : ""}>${ports.length ? ports.map((p) => `<option value="${esc(p.port)}" ${p.port === port ? "selected" : ""}>${esc(p.port + " · " + p.name + (p.connected ? " · 已连接" : ""))}</option>`).join("") : '<option value="">请刷新设备列表</option>'}</select></label>${button("scan", "刷新串口")}${field("deviceLabel", "机械臂标识（与端口共同绑定标定，可留空）", "", "text")}${box("supported", "机械臂已有可靠机械支撑")}${box("unpowered", "外部舵机电源已关闭")}${box("supervised", "我在现场监督，允许打开所选设备")}<div class="actions">${button("connect", live ? "已连接" : b.mode ? "重新连接" : "连接所选设备", 'class="primary"')}${button("disconnect", "断开连接")}${button("leave", "返回离线工位")}</div>`)}
    ${panel("设备状态", `<div id="benchDevice"></div>${button("inspect", "读取 INFO / STATUS")}<p>失焦会请求 HALT；失去控制页续约 6 秒后断开并卸力，务必支撑。HALT 保持当前输出，STOP 全部卸力；独立硬件急停和物理断电由现场负责。</p>`)}</div>`
    );
  }
  function setup(b) {
    return panel(
      "现场准备与保持容量",
      `<div id="benchRuntime"></div>${box("powerChecked", "已核对现场供电、支撑与无人进入运动空间，本人持续监督")}${button("ready", "启用现场操作许可")}<div class="measure-grid">${field("cap", "保持容量（1–6）", b.status?.cap ?? 1, "number", 'min="1" max="6"')}${field("speed", "请求速度（1–5 µs / 20 ms）", b.status?.speed ?? 2, "number", 'min="1" max="5"')}${field("jogStep", "每段点动步长（1–25 µs）", 5, "number", 'min="1" max="25"')}</div>${box("loadChecked", "已核验电源、配电和多轴舵机负载能力")}<div class="actions">${button("capacity", "应用保持容量")}${button("speed", "应用速度")}</div>`,
    );
  }
  function axisCards(b) {
    const s = b.status;
    if (!draft.length) draft = [...s.ref];
    return `<div class="axes">${b.names.map((name, i) => `<article class="axis"><header><h3>${esc(name)} · D${b.pins[i]}</h3><span id="liveAxis${i}"></span></header><label class="field">目标草稿 · µs<input id="bn${i}" data-pulse="${i}" type="number" min="${s.low[i]}" max="${s.high[i]}" value="${draft[i]}"></label><input id="br${i}" type="range" data-pulse="${i}" aria-label="${esc(name)}目标滑块" min="${s.low[i]}" max="${s.high[i]}" value="${draft[i]}"><div id="pulse${i}" class="mono"></div><small>原厂 ${b.factory[i].join("–")} · 当前 <span id="window${i}">${s.low[i]}–${s.high[i]}</span> µs<br>上次已核验 ${b.verified_windows[i]?.slice(0, 2).join("–") ?? "未标定"} µs<br>标定草稿 ${b.calibration.axes[i].lo_us}–${b.calibration.axes[i].hi_us} µs</small><div class="actions">${button("enable", "启用", `data-axis="${i}"`)}${button("release", "释放", `data-axis="${i}"`)}${button("move", "应用目标", `data-axis="${i}"`)}${[-1, 1].map((d) => button("jog", d < 0 ? "按住 −" : "按住 +", `data-axis="${i}" data-direction="${d}"`)).join("")}</div></article>`).join("")}</div>`;
  }
  const rangeKeys = ["lo", "hi", "ref"];
  const rangeTitles = ["下限", "上限", "参考"];
  const rangeId = (i, key) => `debug-${i}-${key}`;
  function clearRangeChecks() {
    for (const id of ["mechanicalChecked", "releasedChecked"])
      if ($(id)) $(id).checked = false;
  }
  function rangeConfirmation() {
    return {
      mechanical_checked: checked("mechanicalChecked"),
      released_checked: checked("releasedChecked"),
      supervised: checked("releasedChecked"),
    };
  }
  function fillRanges(rows) {
    rows.forEach((row, i) =>
      rangeKeys.forEach((key, j) => ($(rangeId(i, key)).value = row[j])),
    );
    clearRangeChecks();
  }
  function rangeEditor(b) {
    const s = b.status;
    const rows = b.debug_ranges.draft ?? b.names.map((_, i) => [s.low[i], s.high[i], s.ref[i]]);
    const body = b.names.map((name, i) => {
      const [min, max] = b.hard[i];
      const inputs = rangeKeys.map((key, j) =>
        `<td><input id="${rangeId(i, key)}" data-debug-range type="number" required step="1" min="${min}" max="${max}" aria-label="${esc(name + rangeTitles[j])}" value="${rows[i][j]}"></td>`,
      ).join("");
      return `<tr><th scope="row">${esc(name)}</th><td>${min}–${max}</td>${inputs}<td id="currentRange${i}"></td><td id="confirmedRange${i}"></td></tr>`;
    }).join("");
    return panel("六轴调试行程", `<p>单位 µs。参考值是下次启用该轴时的首个输出。载入和保存草稿只编辑参数。</p>
      <div class="actions">${button("fullRanges", "载入固件完整范围")}${button("loadRanges", "载入已保存草稿")}</div>
      <div class="debug-ranges"><table><thead><tr><th>关节</th><th>固件硬边界</th>${rangeTitles.map(v => `<th>${v}</th>`).join("")}<th>当前窗口 / 参考</th><th>上次确认 / 参考</th></tr></thead><tbody>${body}</tbody></table></div>
      ${box("mechanicalChecked", "已核对本次六轴机械行程、参考位置及工装间隙。恢复时使用「上次确认」列。")}
      ${box("releasedChecked", "已支撑整臂，确认六轴输出全部释放，现场有人持续监督。")}
      <div class="actions">${button("saveRanges", "仅保存调试草稿")}${button("applyRanges", "保存并应用六轴行程", 'class="primary"')}${button("restoreRanges", "恢复上次确认行程")}</div>
      <p>应用或恢复前，先启用上方的「现场操作许可」。姿态回放与笛卡尔控制仍需正式标定和各自的现场许可。</p>`);
  }
  function gates(b) {
    return `<div id="benchGates"></div>${box("pathOK", "已检查当前工装、负载及完整路径间隙，持续在场监督")}<div class="actions">${Object.entries(
      taskName,
    )
      .map(([k, v]) => button("permit", "授权" + v, `data-key="${k}"`))
      .join("")}</div>`;
  }
  function poses(b) {
    return panel(
      "整臂姿态",
      `<div class="chips">${Object.keys(b.library.poses)
        .map((k) => button("loadPose", k, `data-key="${esc(k)}"`))
        .join(
          "",
        )}</div>${field("poseName", "姿态名称", "", "text")}${field("poseNote", "姿态／观察备注", "", "text")}<div class="actions">${button("savePose", "保存六轴草稿")}${button("capture", "记录当前六轴输出")}${button("pose", "执行当前六轴草稿")}</div>${gates(b)}`,
    );
  }
  function calibration(b) {
    const r = b.calibration.axes[axis],
      s = b.status,
      g = b.calibration.geometry;
    return (
      head("关节标定", "人工测量独立保存。STOP 后正式标定窗口须逐轴应用，调试行程可在机械臂控制页恢复。") +
      `<div class="split"><div class="stack">${panel("轴与行程", `<div class="chips">${b.names.map((n, i) => button("axis", n, `data-axis="${i}" aria-pressed="${axis === i}"`)).join("")}</div>${metric("原厂 / V3 硬边界", `${b.factory[axis].join("–")} / ${b.hard[axis].join("–")} µs`)}${metric("初始窗口 / 参考", b.initial[axis].join(" / ") + " µs")}<div id="calLive"></div><div class="actions">${button("copyWindow", "复制当前窗口/参考")}${button("copyRef", "用当前输出作参考")}${button("factory", "载入原厂草稿")}${button("initial", "载入初始窗口草稿")}</div><div class="measure-grid">${field("lo", "下限 µs", r.lo_us)}${field("hi", "上限 µs", r.hi_us)}${field("ref", "参考 µs", r.ref_us)}</div>${box("reverse", "反转点动方向")}<div class="measure-grid">${field("zeroUs", "机械零位参考脉宽 µs", r.zero_us)}${field("zeroDeg", "该零位对应模型角 °", r.zero_deg)}</div><label class="field">人工测点，每行「脉宽, ${axis === 5 ? "开度 mm" : "角度 °"}」<textarea id="points" rows="4">${esc(r.points.map((p) => p.join(", ")).join("\n"))}</textarea></label>${field("note", "观察备注", r.note, "text")}${box("observed", "已实际观察并核验本次端点、范围或测量")}<div class="actions">${button("saveCal", "保存标定草稿")}${button("applyCal", "将已保存行程应用到固件")}${button("widen", "低端扩展", `data-side="0"`)}${button("widen", "高端扩展", `data-side="1"`)}</div>`)}
    ${panel("现场测量", `${field("measured", axis === 5 ? "实测夹爪开度 mm" : "实测机械角 °")}<div class="actions">${button("measure", "记录当前输出与测量值")}${axis < 5 ? button("zeroHere", "以当前输出设机械零位") : ""}</div><p>请先用机械臂控制页调整并停稳。测点和机械零位可在保持期间记录。</p>`)}</div><div class="stack">${panel("标定文件", `<label class="upload">导入原厂、旧 V3 或本工位标定 JSON<input type="file" id="calFile" accept=".json"></label><div class="actions">${button("import", "导入为草稿")}${button("reload", "重新加载已保存草稿")}${button("exportCal", "导出标定")}${button("export", "导出标定和记录")}${button("defaults", "恢复默认参数")}</div>`)}${panel("实测机构几何", `<p>仅适用于转台、肩肘腕俯仰、腕滚转结构。三段长度均以轴心或 TCP 为端点。</p><div class="measure-grid">${field("base", "基座高度 mm", g?.base_height_mm)}${[0, 1, 2].map((i) => field("link" + i, ["上臂 mm", "前臂 mm", "腕至 TCP mm"][i], g?.links_mm[i])).join("")}${field("floor", "TCP 安全下限 Z mm", g?.floor_mm)}</div>${box("geomOK", "已测量尺寸并核对五个关节的顺序、方向与零位")}${button("geometry", "保存实测机构参数")}`)}${panel("标定完成度", '<div id="calProgress"></div>')}</div></div>`
    );
  }
  function sequence(b) {
    return (
      head("动作编排", "逐行编辑六路目标脉宽，按单轴斜坡有序执行。") +
      `<div class="split">${panel(
        "序列编辑",
        `${field("seqTitle", "序列名称", seqName, "text")}<div id="benchSteps"></div><div class="chips">${Object.keys(
          b.library.poses,
        )
          .map((k) => button("addPose", k, `data-key="${esc(k)}"`))
          .join(
            "",
          )}${button("addStep", "添加当前输出或参考草稿")}</div><div class="actions">${button("saveSeq", "保存序列")}${button("sequence", "执行序列")}${button("halt", "暂停并保持")}${button("resume", "继续")}${button("stop", "中止并卸力")}</div>`,
      )}<div class="stack">${panel(
        "已保存的序列",
        `<div class="chips">${
          Object.keys(b.library.sequences)
            .map((k) => button("loadSeq", k, `data-key="${esc(k)}"`))
            .join("") || "尚无已保存序列"
        }</div>`,
      )}${panel("执行状态", '<div id="benchProgress"></div>' + gates(b))}</div></div>`
    );
  }
  function showSteps() {
    if (!$("benchSteps")) return;
    $("benchSteps").innerHTML =
      steps
        .map(
          (p, i) =>
            `<div class="step"><b>${i + 1}</b><input data-bstep="${i}" aria-label="第 ${i + 1} 步目标" value="${esc(p.join(", "))}">${button("up", "↑", `data-i="${i}"`)}${button("down", "↓", `data-i="${i}"`)}${button("remove", "移除", `data-i="${i}"`)}</div>`,
        )
        .join("") || "<p>选择预设姿态或添加当前目标。</p>";
  }
  function render(page) {
    view?.destroy();
    view = null;
    lastView = "";
    reset();
    const b = B(),
      connected = b.phase === "CONNECTED";
    if (page === "devices") main.innerHTML = devices(b);
    else if (page === "calibration" && !connected)
      main.innerHTML =
        head("关节标定", "请连接实体 Nano 或选择 V3 台架模拟后开始标定。") +
        button("devices", "设备连接");
    else if (!b.mode || page === "vision") return false;
    else if (page === "logs")
      main.innerHTML =
        head("运行日志", "最近通信、控制与异常") +
        panel("工位记录", '<div id="benchLogs"></div>');
    else if (!connected)
      main.innerHTML =
        head("设备未连接", b.error || "连接后可查看当前 V3 状态。") +
        button("devices", "设备连接");
    else if (page === "arm")
      main.innerHTML =
        head(
          "机械臂控制",
          "滑块和数值用于编辑；点击应用才发送目标。首次启用输出该轴参考脉宽。",
        ) +
        setup(b) +
        rangeEditor(b) +
        axisCards(b) +
        poses(b);
    else if (page === "calibration" || page === "config") {
      main.innerHTML = calibration(b);
      $("reverse").checked = b.calibration.axes[axis].reverse_jog;
    } else if (page === "sequence") {
      main.innerHTML = sequence(b);
      showSteps();
    } else if (page === "auto")
      main.innerHTML =
        head("自动运行", "实体视觉驱动抓取、翻面及放置门禁 CLOSED。") +
        button("devices", "切换至离线工位");
    else if (page === "model" || page === "overview") {
      main.innerHTML =
        head(
          page === "model" ? "三维预览" : "工位总览",
          "模型使用实测标定和固件发送脉宽。关节没有角度反馈。",
        ) +
        `<div class="split"><section class="view large"><div class="viewhead">估计的机械臂姿态</div><canvas aria-label="实测标定运动学模型" tabindex="0"></canvas><div class="viewfoot" id="benchTCP"></div></section>${panel("设备状态", '<div id="benchDevice"></div>' + button("devices", "管理设备"))}</div>` +
        panel(
          "笛卡尔控制",
          `<div class="measure-grid">${["X mm", "Y mm", "Z mm", "俯仰 °", "滚转 °"].map((x, i) => field("cart" + i, x)).join("")}</div>${gates(b)}${button("cartesian", "执行经标定的受限逆解")}`,
        );
      view = armView(main.querySelector("canvas"), b.preview);
    }
    update();
    return true;
  }
  function put(id, html) {
    const el = $(id);
    if (el && el.innerHTML !== html) el.innerHTML = html;
  }
  function update() {
    const b = B(),
      s = b.status,
      live = b.status_known && b.owned,
      stable = live && !b.operation && s?.moving === -1 && !s.armed;
    const hw = b.mode === "HARDWARE",
      mode = hw
        ? "实体 Nano"
        : b.mode === "REHEARSAL"
          ? "V3 台架模拟"
          : "离线模拟";
    document.querySelector(".mode").textContent = "● " + mode;
    document.body.classList.toggle("physical", hw);
    document.querySelector(".rail-foot").innerHTML =
      `<i></i>${mode}<small>视觉实体自动运动 · CLOSED</small>`;
    put(
      "benchDevice",
      metric("执行设备", mode) +
        metric("串口", b.port) +
        metric("连接状态", b.phase) +
        metric("固件身份", b.identity) +
        metric(
          "控制权",
          b.owned ? "本页独占" : b.status_known ? "其他页面" : "未取得",
        ) +
        metric("现场操作", b.ready ? "已确认" : "未授权") +
        metric(
          "保持数量 / 容量",
          s && b.status_known
            ? `${s.mask.toString(2).replaceAll("0", "").length} / ${s.cap}`
            : "未知",
        ) +
        metric("最后错误", b.error),
    );
    put(
      "benchProgress",
      metric("状态", b.result) + metric("已完成姿态", `${b.step} / ${b.total}`),
    );
    put("benchLogs", logRows(state().logs || []));
    const unmet = b.requirements || [];
    put(
      "benchGates",
      `<p>${esc(unmet.length ? unmet.join(" · ") : "标定与保持条件已满足")}。已授权：${esc(b.permits.map((k) => taskName[k]).join("、") || "无")}。</p>`,
    );
    put(
      "calProgress",
      metric("本会话已应用", `${b.applied.length} / 6`) +
        `<p>${esc(unmet.join(" · ") || "就绪")}</p>`,
    );
    put(
      "benchTCP",
      b.preview
        ? "估计 TCP · " +
            b.preview.tcp_mm.map((v) => v.toFixed(2)).join(" / ") +
            " mm"
        : "当前姿态未知 · 需完整标定、应用窗口并启用六轴",
    );
    const v = JSON.stringify(b.preview);
    if (view && v !== lastView) {
      view.update(b.preview);
      lastView = v;
    }
    if (s && b.status_known) {
      if (rangeBarrier !== b.barrier || s.mask) clearRangeChecks();
      rangeBarrier = b.barrier;
      put(
        "benchRuntime",
        metric(
          "正在保持 / 固件容量",
          s.mask.toString(2).replaceAll("0", "").length + " / " + s.cap,
        ) +
          metric("当前斜坡速度", s.speed + " µs / 20 ms") +
          metric("执行状态", b.result),
      );
      for (let i = 0; i < 6; i++) {
        const current = `${s.low[i]}–${s.high[i]} / ${s.ref[i]}`;
        const saved = b.debug_ranges.confirmed?.[i];
        put("currentRange" + i, current);
        put("confirmedRange" + i, saved ? `${saved[0]}–${saved[1]} / ${saved[2]}` : "尚无");
        const windowChanged = current !== targetWindows[i];
        if (windowChanged) draft[i] = s.sent_us[i] || s.ref[i];
        targetWindows[i] = current;
        put("window" + i, s.low[i] + "–" + s.high[i]);
        for (const id of ["bn", "br"]) {
          const input = $(id + i);
          if (input) {
            input.min = s.low[i];
            input.max = s.high[i];
            if (windowChanged) input.value = draft[i];
          }
        }
        put(
          "liveAxis" + i,
          s.moving === i ? "渐变中" : s.sent_us[i] ? "保持" : "释放",
        );
        put(
          "pulse" + i,
          `POS ${s.sent_us[i]} / GOAL ${s.goal_us[i]} µs<br>估计${i === 5 ? "开度" : "角"} ${valText(b.estimated[i])} ${i === 5 ? "mm" : "°"}`,
        );
      }
      put(
        "calLive",
        metric(
          "当前窗口 / 参考",
          `${s.low[axis]}–${s.high[axis]} / ${s.ref[axis]} µs`,
        ) + metric("POS / GOAL", `${s.sent_us[axis]} / ${s.goal_us[axis]} µs`),
      );
    }
    main.querySelectorAll("[data-b]").forEach((btn) => {
      const op = btn.dataset.b,
        i = Number(btn.dataset.axis);
      if (["selectReal", "selectSim", "connect"].includes(op))
        btn.disabled = b.status_known;
      if (op === "connect" && chosen === "HARDWARE" && !ports.length)
        btn.disabled = true;
      if (["disconnect", "inspect", "halt", "stop"].includes(op))
        btn.disabled = !live;
      if (op === "leave")
        btn.disabled = !b.mode || (b.status_known && !b.owned);
      if (op === "ready") btn.disabled = !stable || !!s?.mask || b.ready;
      if (op === "loadRanges") btn.disabled = !b.debug_ranges?.draft;
      if (op === "saveRanges") btn.disabled = !stable;
      if (op === "applyRanges" || op === "restoreRanges")
        btn.disabled = !stable || !b.ready || !!s?.mask ||
          !checked("mechanicalChecked") || !checked("releasedChecked") ||
          (op === "restoreRanges" && !b.debug_ranges?.confirmed);
      if (
        [
          "capacity",
          "speed",
          "enable",
          "release",
          "move",
          "widen",
          "applyCal",
          "jog",
        ].includes(op)
      ) {
        if (op === "jog" && jog?.element === btn && b.owned) return;
        btn.disabled = !stable || !b.ready;
        if (op === "enable")
          btn.disabled ||=
            !!s?.sent_us[i] ||
            s?.mask.toString(2).replaceAll("0", "").length >= s?.cap;
        if (["release", "move", "jog"].includes(op))
          btn.disabled ||= !s?.sent_us[i];

        if (["applyCal", "capacity"].includes(op)) btn.disabled ||= !!s?.mask;
      }
      if (
        [
          "saveCal",
          "geometry",
          "defaults",
          "import",
          "export",
          "exportCal",
        ].includes(op)
      )
        btn.disabled = !stable || !!s?.mask;
      if (["measure", "zeroHere"].includes(op))
        btn.disabled = !stable || !s?.sent_us[axis];
      if (op === "capture") btn.disabled = !stable || s?.mask !== 63;
      if (["savePose", "saveSeq"].includes(op)) btn.disabled = !stable;
      if (op === "permit") btn.disabled = !stable || !!unmet.length;
      if (["pose", "sequence", "cartesian"].includes(op))
        btn.disabled = !stable || !!unmet.length || !b.permits.includes(op);
      if (op === "resume") btn.disabled = !live || b.result !== "PAUSED";
    });
    return (
      !!b.mode || ["devices", "calibration"].includes(location.hash.slice(1))
    );
  }
  main.addEventListener("input", (e) => {
    const a = e.target;
    if (a.hasAttribute("data-debug-range")) clearRangeChecks();
    if (["mechanicalChecked", "releasedChecked"].includes(a.id) || a.hasAttribute("data-debug-range"))
      update();
    if (a.dataset.pulse != null) {
      const i = +a.dataset.pulse;
      draft[i] = a.value === "" ? null : Number(a.value);
      const other = $(a.id.startsWith("bn") ? "br" + i : "bn" + i);
      other.value = a.value;
    }
    if (a.dataset.bstep != null)
      steps[+a.dataset.bstep] = a.value
        .split(",")
        .map((v) => (v.trim() ? Number(v) : null));
    if (a.id === "seqTitle") seqName = a.value;
    if (a.id === "port") port = a.value;
  });
  async function click(el, e) {
    const op = el.dataset.b;
    if (!op) return false;
    const b = B(),
      i = Number(el.dataset.axis),
      k = el.dataset.key,
      s = b.status;
    if (op === "devices") {
      go("devices");
      return true;
    }
    if (op === "selectReal" || op === "selectSim") {
      chosen = op === "selectReal" ? "HARDWARE" : "REHEARSAL";
      redraw();
      return true;
    }
    if (op === "scan") {
      ports = (await api("/api/ports")).ports;
      if (!ports.some((v) => v.port === port)) port = ports[0]?.port || "";
      redraw();
      return true;
    }
    if (op === "connect") {
      await send(op, {
        mode: chosen,
        port: $("port").value,
        device_label: $("deviceLabel").value,
        supported: checked("supported"),
        unpowered: checked("unpowered"),
        supervised: checked("supervised"),
      });
      redraw();
      return true;
    }
    if (["disconnect", "leave", "inspect", "halt", "stop"].includes(op)) {
      if (
        ["disconnect", "leave"].includes(op) &&
        s?.mask &&
        !window.confirm("断开将卸力，已支撑机械臂？")
      )
        return true;
      await send(op);
      redraw();
      return true;
    }
    if (op === "ready") {
      const yes = checked("powerChecked");
      await send(op, { supported: yes, supervised: yes, power_checked: yes });
      return true;
    }
    if (op === "fullRanges" || op === "loadRanges") {
      fillRanges(op === "fullRanges"
        ? b.hard.map(([lo, hi], i) => [lo, hi, s.ref[i]])
        : b.debug_ranges.draft);
      return true;
    }
    if (["saveRanges", "applyRanges", "restoreRanges"].includes(op)) {
      if (op === "restoreRanges") {
        await send("restore_debug", rangeConfirmation());
        fillRanges(B().debug_ranges.confirmed);
      } else {
        const ranges = b.names.map((_, i) => rangeKeys.map(key => num(rangeId(i, key))));
        if (op === "saveRanges") await send("save_debug", { ranges });
        else await send("apply_debug", { ranges, ...rangeConfirmation() });
        clearRangeChecks();
      }
      notify(op === "saveRanges" ? "六轴调试草稿已保存" : "已回读六轴行程，输出均已释放");
      return true;
    }
    if (op === "capacity")
      await send(op, {
        count: num("cap"),
        load_checked: checked("loadChecked"),
      });
    else if (op === "speed") await send(op, { speed: num("speed") });
    else if (op === "enable" || op === "release") await send(op, { axis: i });
    else if (op === "move") await send(op, { axis: i, target: num("bn" + i) });
    else if (op === "jog") return true;
    else if (op === "axis") {
      axis = i;
      redraw();
      return true;
    } else if (["copyWindow", "copyRef", "factory", "initial"].includes(op)) {
      if (op === "copyRef") {
        if (!s.sent_us[axis]) throw Error("该轴已释放");
        $("ref").value = s.sent_us[axis];
      } else {
        const v =
          op === "copyWindow"
            ? [s.low[axis], s.high[axis], s.ref[axis]]
            : op === "factory"
              ? [...b.hard[axis], b.initial[axis][2]]
              : b.initial[axis];
        ["lo", "hi", "ref"].forEach((k, i) => ($(k).value = v[i]));
      }
      return true;
    } else if (op === "saveCal") {
      const points = $("points")
        .value.trim()
        .split("\n")
        .filter((x) => x.trim())
        .map((l) => l.split(",").map((x) => (x.trim() ? Number(x) : null)));
      await send("draft", {
        axis,
        row: {
          axis,
          lo_us: num("lo"),
          hi_us: num("hi"),
          ref_us: num("ref"),
          reverse_jog: checked("reverse"),
          zero_us: $("zeroUs").value === "" ? null : num("zeroUs"),
          zero_deg: num("zeroDeg"),
          points,
          note: $("note").value,
        },
      });
    } else if (op === "applyCal")
      await send("apply", { axis, observed: checked("observed") });
    else if (op === "widen")
      await send(op, {
        axis,
        side: Number(el.dataset.side),
        observed: checked("observed"),
      });
    else if (op === "measure" || op === "zeroHere")
      await send(op === "measure" ? op : "zero_here", {
        axis,
        value: num("measured"),
        observed: checked("observed"),
      });
    else if (op === "geometry")
      await send(op, {
        geometry: {
          chain: "yaw-pitch-pitch-pitch-roll",
          confirmed: checked("geomOK"),
          base_height_mm: num("base"),
          links_mm: [0, 1, 2].map((i) => num("link" + i)),
          floor_mm: num("floor"),
        },
      });
    else if (op === "reload") {
      await refresh();
      redraw();
      return true;
    } else if (op === "import") {
      const f = $("calFile").files[0];
      if (!f || f.size > 2e6) throw Error("请选择 2 MB 以内标定文件");
      await send(op, { data: JSON.parse(await f.text()) });
    } else if (op === "export" || op === "exportCal") {
      const r = await send("export", { include_records: op === "export" }),
        a = document.createElement("a");
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(r.data, null, 2)], {
          type: "application/json",
        }),
      );
      a.href = url;
      a.download = "v3-" + b.mode + "-calibration.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } else if (op === "defaults") {
      if (!confirm("恢复本设备初始窗口并清除本设备的标定草稿？")) return true;
      await send(op, { confirmed: true });
    } else if (op === "loadPose") {
      draft = [...b.library.poses[k]];
      $("poseName").value = k;
      draft.forEach((v, i) => {
        $("bn" + i).value = $("br" + i).value = v;
      });
      return true;
    } else if (op === "savePose" || op === "capture")
      await send(op === "capture" ? "capture_pose" : "save_pose", {
        name: $("poseName").value,
        note: $("poseNote").value,
        pose: draft,
      });
    else if (op === "permit")
      await send(op, {
        kind: k,
        supervised: checked("pathOK"),
        path_checked: checked("pathOK"),
      });
    else if (op === "pose" || op === "sequence" || op === "cartesian")
      await send(op, {
        supervised: checked("pathOK"),
        pose: draft,
        steps,
        ...(op === "cartesian"
          ? {
              xyz: [0, 1, 2].map((n) => num("cart" + n)),
              pitch: num("cart3"),
              roll: num("cart4"),
            }
          : {}),
      });
    else if (op === "resume") await send(op, { supervised: checked("pathOK") });
    else if (op === "addPose" || op === "addStep") {
      steps.push(
        op === "addPose"
          ? [...b.library.poses[k]]
          : s.sent_us.map((v, i) => v || s.ref[i]),
      );
      showSteps();
      return true;
    } else if (["up", "down", "remove"].includes(op)) {
      const n = +el.dataset.i;
      if (op === "remove") steps.splice(n, 1);
      else {
        const j = op === "up" ? n - 1 : n + 1;
        if (j >= 0 && j < steps.length)
          [steps[n], steps[j]] = [steps[j], steps[n]];
      }
      showSteps();
      return true;
    } else if (op === "saveSeq")
      await send("save_sequence", { name: seqName, steps });
    else if (op === "loadSeq") {
      steps = b.library.sequences[k].map((p) => [...p]);
      seqName = k;
      redraw();
      return true;
    }
    if (
      [
        "saveCal",
        "applyCal",
        "measure",
        "zeroHere",
        "geometry",
        "defaults",
        "import",
        "capture",
        "savePose",
        "saveSeq",
        "widen",
      ].includes(op)
    )
      redraw();
    notify("操作已处理");
    return true;
  }
  async function dispatch(el, e) {
    if (!el.dataset.b) return false;
    if (["stop", "halt", "disconnect"].includes(el.dataset.b))
      return click(el, e);
    if (main.getAttribute("aria-busy") === "true") return true;
    main.setAttribute("aria-busy", "true");
    const controls = [...main.querySelectorAll("input,select,textarea")].filter(
      (c) => !c.disabled,
    );
    controls.forEach((c) => (c.disabled = true));
    try {
      return await click(el, e);
    } finally {
      controls.forEach((c) => (c.disabled = false));
      main.setAttribute("aria-busy", "false");
      update();
    }
  }
  return { render, update, click: dispatch, endJog, send };
}
