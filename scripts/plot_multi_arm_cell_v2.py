"""Read-only visualisation of a completed MAC-V2 report. No MuJoCo imports."""

import argparse
import json
from pathlib import Path

import matplotlib as mpl
import numpy as np

mpl.use("Agg")
from matplotlib import font_manager
from matplotlib import pyplot as plt
from matplotlib.lines import Line2D

INK = "#142d3a"
MUTED = "#465e6c"
GRID = "#dbe5e9"
GREEN = "#007862"
BLUE = "#3566a2"
RUST = "#bb4725"
PAPER = "#f7fafb"


def load_events(folder):
    with (folder / "events.jsonl").open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def style():
    available = set(font_manager.get_font_names())
    fonts = [f for f in ("Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC",
                         "PingFang SC", "SimHei") if f in available]
    if not fonts:
        raise RuntimeError("Chinese plot labels require a CJK font, e.g. Noto Sans CJK SC")
    mpl.rcParams.update({
        "font.family": fonts, "font.size": 11, "axes.unicode_minus": False,
        "figure.facecolor": PAPER, "axes.facecolor": PAPER, "text.color": INK,
        "xtick.color": MUTED, "ytick.color": MUTED, "axes.labelcolor": MUTED,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.spines.bottom": False, "axes.titleweight": "bold", "axes.titlepad": 13,
        "xtick.major.size": 0, "ytick.major.size": 0, "axes.axisbelow": True,
        "grid.color": GRID, "grid.linewidth": .9, "legend.frameon": False,
    })


def heading(fig, index, title, caption):
    fig.text(.045, .94, f"MAC-V2    /    {index}", color=GREEN, weight="bold", fontsize=12)
    fig.text(.045, .87, title, fontsize=22, weight="bold")
    fig.text(.045, .818, caption, color=MUTED, fontsize=11.5)


def chart_pairs(results):
    pairs = results["pairs"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(14, 7.5), width_ratios=[1.17, 1])
    fig.subplots_adjust(left=.108, right=.963, bottom=.22, top=.695, wspace=.30)
    heading(fig, "01    串并行对照", "相同散件场景，比较有效产出与三臂重叠",
            "每个种子单独从同一初态运行两次。吞吐仅统计经独立评分通过的装配和卸料，录像复跑不计入。")
    y = np.arange(len(pairs))
    names = [str(p["seed"]) for p in pairs]
    max_rate = max((p[k]["validated_per_sim_min"] for p in pairs for k in ("serial", "parallel")),
                   default=1.) or 1.
    for mode, offset, color, title in (("serial", -.185, BLUE, "串行"), ("parallel", .185, GREEN, "并发")):
        values = [p[mode]["validated_per_sim_min"] for p in pairs]
        bars = left.barh(y + offset, values, height=.28, color=color, label=title)
        for bar, value, pair in zip(bars, values, pairs):
            data = pair[mode]
            left.text(value + .02 * max_rate, bar.get_y() + .14,
                      f"{value:.3f}   {data['validated']}/{data['planned']}", va="center", fontsize=10)
    left.set(xlim=(0., max_rate * 1.35), yticks=y, yticklabels=names)
    left.set_title("有效吞吐    件 / 模拟分钟", loc="left")
    left.legend(ncol=2, loc="upper right", bbox_to_anchor=(1.02, 1.16))
    times = [p["parallel"]["longest_triple_s"] for p in pairs]
    bound = max([1.] + times)
    right.barh(y, times, height=.4, color=[GREEN if v >= 1 else RUST for v in times])
    right.axvline(1., color=RUST, lw=1.4, ls="--")
    for index, value in enumerate(times):
        right.text(value + .025 * bound, index, f"{value:.2f} s", va="center")
    right.set(xlim=(0., bound * 1.29), yticks=y, yticklabels=names)
    right.set_title("三臂持不同件运动的最长连续时段", loc="left")
    right.text(1., -.55, "  目标 1 s", color=RUST, ha="left", va="bottom", fontsize=10)
    for ax in (left, right):
        ax.set_ylim(len(y) - .45, -.68)
        ax.grid(axis="x")
        ax.tick_params(axis="y", pad=13)
    gain = results["totals"]["gain"]
    if gain is not None:
        fig.text(.045, .105, f"合计有效吞吐变化  {gain:+.2%}", fontsize=16, weight="bold", color=GREEN)
    changes = "       ".join(f"{p['seed']}    {p['gain']:+.2%}" for p in pairs if p["gain"] is not None)
    fig.text(.465, .108, changes, fontsize=12)
    fig.text(.045, .044, "开发验证   /   同一世界内的事件存在相关性。每 20 ms 核验关节或末端位移及真实双指接触，排除等待和空爪预定位。",
             color=MUTED, fontsize=10)
    return fig


def force_data(events):
    series = [e for e in events if e["event"] == "wrist"]
    if not series:
        return None
    return np.array([[e["sim_s"] - series[0]["sim_s"], e["force_n"], e["torque_nm"]] for e in series])


def chart_wrist(root):
    fig, axes = plt.subplots(2, 3, figsize=(14, 8.4), sharex=True, sharey="row")
    fig.subplots_adjust(left=.1, right=.96, top=.69, bottom=.205, hspace=.23, wspace=.16)
    heading(fig, "02    机械保护", "工装横移 7 mm 后的腕部响应",
            "数字标注触发时的读数。横轴显示受阻前 0.6 模拟秒，同配方正常试验按进给开始后的相同时间取样。")
    cases = (("D1 法兰轴承", 8101, 8481), ("D2 锥齿轮 18 齿", 8102, 8482),
             ("D3 锥齿轮 22 齿", 8104, 8483))
    for col, (name, normal, blocked) in enumerate(cases):
        normal_events = load_events(root / f"normal-{normal}")
        block_events = load_events(root / f"blocked-{blocked}")
        reference, fault = force_data(normal_events), force_data(block_events)
        axes[0, col].set_title(f"{name}     {normal} / {blocked}", fontsize=12)
        for row, (unit, threshold) in enumerate((("力增量 / N", 1.75), ("力矩增量 / N·m", .085))):
            ax = axes[row, col]
            ax.grid(axis="y")
            ax.axhline(threshold, color=MUTED, ls="--", lw=1.2)
            ax.set_xlim(-.6, .065)
            ax.set_xticks([-.6, -.4, -.2, 0])
            if col == 0:
                ax.set_ylabel(unit, labelpad=11)
            if fault is None:
                ax.text(.5, .43, "无进给记录", transform=ax.transAxes, ha="center")
                continue
            for data, color, marker in ((reference, BLUE, "s"), (fault, RUST, "o")):
                if data is None:
                    continue
                t = data[:, 0] - fault[-1, 0]
                use = (t >= -.62) & (t <= 0.)
                ax.plot(t[use], data[use, row + 1], marker=marker, ms=3.6, lw=2, color=color)
            value = fault[-1, row + 1]
            lift = 20 if .75 * threshold < value < threshold else 8
            ax.annotate(f"{value:.3f}", (0., value), xytext=(-6, lift), textcoords="offset points",
                        color=RUST, fontsize=10, ha="right", weight="bold",
                        bbox={"facecolor": PAPER, "edgecolor": "none", "pad": 1.1})
            ax.margins(y=.22)
    fig.legend(handles=[Line2D([], [], color=BLUE, marker="s", label="正常"),
                        Line2D([], [], color=RUST, marker="o", label="工装偏移"),
                        Line2D([], [], color=MUTED, ls="--", label="持续阈值")],
               loc="lower left", bbox_to_anchor=(.035, .074), ncol=3)
    fig.text(.62, .115, "横轴为相对受阻检测时刻的模拟秒", color=MUTED)
    fig.text(.045, .044, "保护每 1 ms 评估。力超过 1.75 N 或力矩超过 0.085 N·m 持续 12 步触发，力超过 5 N 立即触发。图示为约 40 ms 间隔日志和触发点。",
             color=MUTED, fontsize=10)
    return fig


def chart_inspection(root):
    fig, axes = plt.subplots(2, 4, figsize=(14, 9.1))
    fig.subplots_adjust(left=.045, right=.955, top=.742, bottom=.11, wspace=.075, hspace=.38)
    heading(fig, "03    固定相机", "从侧立恢复与翻面，到实际释放后的复检",
            "上排为侧立轴承 8201，下排为反面小锥齿轮 8106。画面取自各次三帧观测的最后一帧，保留原始视野。")
    layouts = (("edge-8201", [("I", 0, "侧立"), ("I", 1, "推倒后"), ("B", 0, "交接"), ("D1", 0, "释放后")]),
               ("normal-8106", [("I", 0, "反面"), ("C", 1, "翻面后"), ("B", 0, "交接"), ("D2", 0, "释放后")]))
    for cells, (trial, layout) in zip(axes, layouts):
        folder = root / trial
        events = load_events(folder)
        frames = {e["frame"]: e for e in events if e["event"] == "frame"}
        for ax, (zone, index, caption) in zip(cells, layout):
            observations = [e for e in events if e["event"] == "observation" and e["zone"] == zone]
            ax.set_axis_off()
            if index >= len(observations):
                ax.text(.5, .5, f"{zone}  无确认帧", ha="center", color=RUST)
                continue
            obs = observations[index]
            frame = frames[obs["frames"][-1]]
            ax.imshow(plt.imread(folder / frame["images"][0]))
            ax.set_title(f"{zone}   {caption}", loc="left", fontsize=12, pad=7)
            ax.text(0., -.086, f"#{frame['frame']:03d}    {frame['sim_s']:.2f} s      "
                    f"{obs['estimate']['face']}   {obs['estimate']['quality']:.2f}",
                    transform=ax.transAxes, fontsize=10, color=MUTED)
    fig.text(.045, .04, "标签依次为帧号、模拟时间、可见面与轮廓质量分。圆轴是否实际进入孔内、承托和卸料结果另由独立三维几何评价确认。",
             color=MUTED, fontsize=10)
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    style()
    report = json.loads((args.root / "validation.json").read_text(encoding="utf-8"))
    target = args.output or args.root / "figures"
    target.mkdir(parents=True, exist_ok=False)
    for name, fig in (("throughput", chart_pairs(report)), ("wrist", chart_wrist(args.root)),
                      ("inspection", chart_inspection(args.root))):
        fig.savefig(target / f"{name}.png", dpi=150)
        plt.close(fig)
    print(target)


if __name__ == "__main__":
    main()
