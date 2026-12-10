// Painter's projection of the same FK chain returned by the server, in millimetres.
export function armView(canvas, data) {
  const ctx = canvas.getContext("2d");
  let az = -0.88,
    tilt = 0.52,
    zoom = 1,
    desired = az,
    velocity = 0,
    frame = 0,
    drag = null;
  function draw() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight,
      dpr = Math.min(2, window.devicePixelRatio || 1);
    if (!w || !h) return;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    if (!data) return;
    ctx.scale(dpr, dpr);
    const scale = Math.min(w / 350, h / 218) * zoom,
      ca = Math.cos(az),
      sa = Math.sin(az);
    function xy([x, y, z]) {
      x -= 90;
      return [
        w * 0.5 + (x * ca - y * sa) * scale,
        h * 0.66 +
          ((x * sa + y * ca) * Math.sin(tilt) - z * Math.cos(tilt)) * scale,
      ];
    }
    function line(a, b, color, width = 1) {
      const p = xy(a),
        q = xy(b);
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(...p);
      ctx.lineTo(...q);
      ctx.stroke();
    }
    function polygon(points, fill, stroke) {
      ctx.beginPath();
      points.forEach((v, i) =>
        i ? ctx.lineTo(...xy(v)) : ctx.moveTo(...xy(v)),
      );
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1;
        ctx.stroke();
      }
    }
    for (let i = -200; i <= 360; i += 20) {
      line([i, -180, 0], [i, 180, 0], i === 0 ? "#9eada2" : "#c6d2c5");
      line([-200, i, 0], [360, i, 0], i === 0 ? "#9eada2" : "#c6d2c5");
    }
    function disk(x, y, z, r, color) {
      polygon(
        Array.from({ length: 40 }, (_, i) => [
          x + r * Math.cos((i * Math.PI) / 20),
          y + r * Math.sin((i * Math.PI) / 20),
          z,
        ]),
        color,
      );
    }
    disk(3, 3, 0, 34, "#abb6a9");
    disk(0, 0, 2, 30, "#42544d");
    disk(0, 0, 9, 30, "#596e62");
    const p = data.points_mm;
    for (let i = 1; i < p.length; i++) {
      const a = p[i - 1],
        b = p[i],
        thickness = i === 1 ? 20 : i === 4 ? 9 : 14;
      line(a, b, "#243b35", (thickness + 4) * scale);
      line(a, b, i === 1 ? "#607568" : "#c8d9ad", thickness * scale);
      if (i > 1) {
        line(
          [a[0], a[1], a[2] + 3],
          [b[0], b[1], b[2] + 3],
          "#e6efd7",
          2 * scale,
        );
      }
      const pt = xy(a);
      for (const [r, c] of [
        [9, "#344a41"],
        [5.5, "#94a596"],
        [2, "#263b34"],
      ]) {
        ctx.beginPath();
        ctx.arc(...pt, r * scale, 0, Math.PI * 2);
        ctx.fillStyle = c;
        ctx.fill();
      }
    }
    const tip = p.at(-1),
      yaw = (data.model_deg[0] * Math.PI) / 180,
      roll = (data.roll_deg * Math.PI) / 180;
    const gap =
      data.opening_mm == null
        ? Math.max(4, Math.min(17, (data.gripper_us - 730) / 17))
        : data.opening_mm / 2;
    for (const sign of [-1, 1]) {
      const v = gap * sign,
        end = [
          tip[0] - Math.sin(yaw) * v * Math.cos(roll),
          tip[1] + Math.cos(yaw) * v * Math.cos(roll),
          tip[2] + v * Math.sin(roll),
        ];
      line(tip, end, "#34483e", 5 * scale);
      line(
        end,
        [end[0] + 12 * Math.cos(yaw), end[1] + 12 * Math.sin(yaw), end[2]],
        "#33483e",
        4 * scale,
      );
    }
    const [tx, ty] = xy(tip);
    ctx.strokeStyle = "#b66432";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(tx + 6, ty - 5);
    ctx.lineTo(tx + 24, ty - 24);
    ctx.lineTo(tx + 49, ty - 24);
    ctx.stroke();
    ctx.fillStyle = "#845036";
    ctx.font = "11px Consolas,monospace";
    ctx.fillText("TCP", tx + 29, ty - 29);
  }
  function spring() {
    const d = desired - az;
    velocity = (velocity + d * 0.17) * 0.68;
    az += velocity;
    draw();
    frame =
      Math.abs(d) + Math.abs(velocity) > 0.0002
        ? requestAnimationFrame(spring)
        : 0;
  }
  function turn(delta) {
    desired += delta;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      az = desired;
      draw();
    } else if (!frame) frame = requestAnimationFrame(spring);
  }
  canvas.onpointerdown = (e) => {
    canvas.setPointerCapture(e.pointerId);
    drag = [e.clientX, e.clientY];
  };
  canvas.onpointermove = (e) => {
    if (drag) {
      turn((e.clientX - drag[0]) * 0.014);
      tilt = Math.max(0.1, Math.min(1.1, tilt + (e.clientY - drag[1]) * 0.008));
      drag = [e.clientX, e.clientY];
    }
  };
  canvas.onlostpointercapture = () => {
    drag = null;
  };
  canvas.onkeydown = (e) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      turn(e.key === "ArrowLeft" ? -0.18 : 0.18);
    }
  };
  canvas.onwheel = (e) => {
    e.preventDefault();
    zoom = Math.max(0.65, Math.min(1.6, zoom - Math.sign(e.deltaY) * 0.08));
    draw();
  };
  const observer = new ResizeObserver(draw);
  observer.observe(canvas);
  draw();
  return {
    update(next) {
      data = next;
      draw();
    },
    destroy() {
      observer.disconnect();
      cancelAnimationFrame(frame);
    },
  };
}
