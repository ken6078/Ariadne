from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.path import Path as MplPath
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = ROOT / "docs" / "paper" / "figures"
KAI_FONT_PATH = Path("/usr/share/fonts/truetype/arphic/ukai.ttc")
TIMES_FALLBACK_PATH = Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf")
TIMES_BOLD_FALLBACK_PATH = Path(
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
)

# The thesis main result is one selected completed one-hour run per AUT from the
# online-attention family.  Five AUTs use the latest compatible complete run.
# Gadael uses the highest completed run among the recent fine-setting series,
# as requested by the author.  Do not replace these with latest_* aliases:
# those aliases currently mix dom-baseline/custom validation profiles.
SELECTED_RUNS = {
    "Realworld": RESULTS
    / "20260709/realworld/20260709_1651_realworld_online-attention-broad-auto",
    "4gaBoards": RESULTS
    / "20260711/4gaboards/20260711_2119_4gaboards_online-attention",
    "TimeOff": RESULTS
    / "20260709/timeoff/20260709_2131_timeoff_online-attention-broad-auto",
    "Gadael": RESULTS
    / "20260720/gadael/20260720_2127_gadael_online-attention",
    "Parabank": RESULTS
    / "20260711/parabank/20260711_2020_parabank_online-attention_60m_35.8-62.4",
    "Agilefant": RESULTS
    / "20260711/agilefant/20260711_2020_agilefant_online-attention",
}

SELECTED_PROFILES = {
    "Realworld": "online-attention-broad-auto",
    "4gaBoards": "online-attention",
    "TimeOff": "online-attention-broad-auto",
    "Gadael": "online-attention",
    "Parabank": "online-attention",
    "Agilefant": "online-attention",
}

# coverage_history.json stores the full-app telemetry used to draw the temporal
# curves.  Gadael's thesis comparison value uses the server-source-only scope
# saved in coverage.json, so its reported endpoint is intentionally distinct.
EXPECTED_HISTORY_FINAL = {
    "Realworld": (84.33, 71.10),
    "4gaBoards": (42.35, 32.55),
    "TimeOff": (63.49, 47.88),
    "Gadael": (45.81, 25.46),
    "Parabank": (35.79, 62.43),
    "Agilefant": (40.42, 69.13),
}

REPORTED_FINAL = {
    **EXPECTED_HISTORY_FINAL,
    "Gadael": (45.34, 24.71),
}

REPORT_SCOPE = {
    **{aut: "coverage-history/full-app" for aut in SELECTED_RUNS},
    "Gadael": "server-source-only",
}


def setup_fonts() -> None:
    font_manager.fontManager.addfont(str(KAI_FONT_PATH))
    font_manager.fontManager.addfont(str(TIMES_FALLBACK_PATH))
    font_manager.fontManager.addfont(str(TIMES_BOLD_FALLBACK_PATH))
    kai_family = font_manager.FontProperties(fname=str(KAI_FONT_PATH)).get_name()
    times_family = font_manager.FontProperties(
        fname=str(TIMES_FALLBACK_PATH)
    ).get_name()
    plt.rcParams.update(
        {
            # Matplotlib does not reliably fall back per glyph when the first
            # family lacks CJK characters.  Use the Kai-style font for mixed
            # Chinese labels, then assign the Times-compatible face explicitly
            # to the all-Latin legend and numeric tick labels below.
            "font.family": kai_family,
            "axes.unicode_minus": False,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def load_histories() -> dict[str, list[dict[str, float]]]:
    histories: dict[str, list[dict[str, float]]] = {}
    for aut, run_dir in SELECTED_RUNS.items():
        path = run_dir / "logs" / "coverage_history.json"
        history = json.loads(path.read_text(encoding="utf-8"))
        if not history:
            raise RuntimeError(f"empty coverage history: {path}")
        actual = (float(history[-1]["line_pct"]), float(history[-1]["branch_pct"]))
        expected = EXPECTED_HISTORY_FINAL[aut]
        if any(abs(a - e) > 0.005 for a, e in zip(actual, expected)):
            raise RuntimeError(f"{aut}: final {actual} != expected {expected}")
        if aut == "Gadael":
            coverage_path = run_dir / "logs" / "coverage.json"
            coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
            server = coverage["summary"]["server_source_scope"]
            reported = (
                float(server["line_coverage_rate"]),
                float(server["branch_coverage_rate"]),
            )
            if any(
                abs(a - e) > 0.005
                for a, e in zip(reported, REPORTED_FINAL["Gadael"])
            ):
                raise RuntimeError(
                    f"Gadael: server-source final {reported} "
                    f"!= expected {REPORTED_FINAL['Gadael']}"
                )
        histories[aut] = history
    return histories


def write_manifest(histories: dict[str, list[dict[str, float]]]) -> None:
    path = OUT / "latest_result_manifest_20260727.tsv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(
            [
                "AUT",
                "profile",
                "run_directory",
                "elapsed_s",
                "steps",
                "history_line_pct",
                "history_branch_pct",
                "reported_scope",
                "reported_line_pct",
                "reported_branch_pct",
            ]
        )
        for aut, run_dir in SELECTED_RUNS.items():
            final = histories[aut][-1]
            writer.writerow(
                [
                    aut,
                    SELECTED_PROFILES[aut],
                    run_dir.relative_to(ROOT),
                    f'{float(final["elapsed_s"]):.1f}',
                    int(final["step"]),
                    f'{float(final["line_pct"]):.2f}',
                    f'{float(final["branch_pct"]):.2f}',
                    REPORT_SCOPE[aut],
                    f"{REPORTED_FINAL[aut][0]:.2f}",
                    f"{REPORTED_FINAL[aut][1]:.2f}",
                ]
            )


def plot_coverage(histories: dict[str, list[dict[str, float]]]) -> None:
    colors = {
        "Realworld": "#0B5CAD",
        "TimeOff": "#00856A",
        "4gaBoards": "#E07A1F",
        "Gadael": "#7A4FB3",
        "Agilefant": "#C33C54",
        "Parabank": "#5C6670",
    }
    order = ["Realworld", "TimeOff", "4gaBoards", "Gadael", "Agilefant", "Parabank"]
    fig, ax = plt.subplots(figsize=(10.8, 6.2))
    for aut in order:
        history = histories[aut]
        x = [float(item["elapsed_s"]) / 60.0 for item in history]
        y = [float(item["line_pct"]) for item in history]
        final = y[-1]
        ax.step(
            x,
            y,
            where="post",
            linewidth=2.2,
            color=colors[aut],
            label=(
                f"{aut} (full-app history)  {final:.2f}%"
                if aut == "Gadael"
                else f"{aut}  {final:.2f}%"
            ),
        )
        ax.scatter([x[-1]], [final], s=28, color=colors[aut], zorder=4)
        if aut == "Gadael":
            ax.scatter(
                [x[-1]],
                [REPORTED_FINAL[aut][0]],
                marker="*",
                s=130,
                color="#C58A00",
                edgecolor="white",
                linewidth=0.7,
                zorder=6,
                label=(
                    "Gadael (server-only endpoint)  "
                    f"{REPORTED_FINAL[aut][0]:.2f}%"
                ),
            )
            ax.plot(
                [x[-1], x[-1]],
                [REPORTED_FINAL[aut][0], final],
                color="#C58A00",
                linewidth=1.0,
                linestyle=":",
                zorder=5,
            )

    ax.set_xlim(0, 61.5)
    ax.set_ylim(0, 90)
    ax.set_xticks(range(0, 61, 10))
    ax.set_yticks(range(0, 91, 10))
    times_ticks = font_manager.FontProperties(
        fname=str(TIMES_FALLBACK_PATH), size=10.5
    )
    for label in [*ax.get_xticklabels(), *ax.get_yticklabels()]:
        label.set_fontproperties(times_ticks)
    times_labels = font_manager.FontProperties(
        fname=str(TIMES_FALLBACK_PATH), size=12
    )
    ax.set_xlabel("Execution time (minutes)", fontproperties=times_labels)
    ax.set_ylabel("Line coverage (%)", fontproperties=times_labels)
    ax.grid(True, color="#D9DEE7", linewidth=0.8, alpha=0.8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(
        loc="lower right",
        frameon=True,
        framealpha=0.96,
        edgecolor="#BBC3D0",
        prop=font_manager.FontProperties(
            fname=str(TIMES_FALLBACK_PATH), size=9.8
        ),
        ncol=2,
    )
    ax.set_title(
        "Line Coverage over Time by AUT (Selected Single Runs)",
        fontsize=15,
        weight="bold",
        pad=12,
        fontproperties=font_manager.FontProperties(
            fname=str(TIMES_BOLD_FALLBACK_PATH), size=15
        ),
    )
    fig.tight_layout()
    fig.savefig(OUT / "coverage_time_all_auts_latest_20260727.png", dpi=300)
    plt.close(fig)


def architecture_figure() -> None:
    fig, ax = plt.subplots(figsize=(15.5, 9.2))
    ax.set_xlim(0, 15.5)
    ax.set_ylim(0, 9.2)
    ax.axis("off")

    navy = "#24314F"
    stage_gray = "#F0F2F5"
    stage_blue = "#E8F2FC"
    stage_violet = "#EFEAF8"
    stage_amber = "#FFF3DD"
    box_white = "#FFFFFF"
    box_blue = "#F7FBFF"
    box_violet = "#FBF9FE"
    box_amber = "#FFFDF7"
    times = font_manager.FontProperties(fname=str(TIMES_FALLBACK_PATH))

    def box(
        x,
        y,
        w,
        h,
        text,
        fc=box_white,
        *,
        size=10.2,
        bold=False,
        radius=0.10,
        linewidth=1.25,
    ):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=f"round,pad=0.02,rounding_size={radius}",
            linewidth=linewidth,
            edgecolor=navy,
            facecolor=fc,
        )
        ax.add_patch(patch)
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=size,
            weight="bold" if bold else "normal",
            color="#17213A",
            linespacing=1.25,
            fontproperties=font_manager.FontProperties(
                fname=str(TIMES_FALLBACK_PATH),
                size=size,
                weight="bold" if bold else "normal",
            ),
        )
        return patch

    def arrow(
        x1,
        y1,
        x2,
        y2,
        *,
        label=None,
        dashed=False,
        curve=0.0,
        label_dx=0.0,
        label_dy=0.10,
    ):
        patch = FancyArrowPatch(
            (x1, y1),
            (x2, y2),
            arrowstyle="-|>",
            mutation_scale=13,
            linewidth=1.35,
            color=navy,
            linestyle="--" if dashed else "-",
            connectionstyle=f"arc3,rad={curve}",
        )
        ax.add_patch(patch)
        if label:
            ax.text(
                (x1 + x2) / 2 + label_dx,
                (y1 + y2) / 2 + label_dy,
                label,
                ha="center",
                va="center",
                fontsize=8.0,
                color="#36425E",
                bbox=dict(facecolor="white", edgecolor="none", alpha=0.92, pad=1.4),
                fontproperties=font_manager.FontProperties(
                    fname=str(TIMES_FALLBACK_PATH), size=8.0
                ),
            )

    def stage_band(y, h, label, color):
        ax.add_patch(
            FancyBboxPatch(
                (0.25, y),
                15.0,
                h,
                boxstyle="round,pad=0.02,rounding_size=0.12",
                linewidth=0.9,
                edgecolor="#AAB3C2",
                facecolor=color,
            )
        )
        box(
            0.42,
            y + 0.18,
            1.35,
            h - 0.36,
            label,
            "#FFFFFF",
            size=10.0,
            bold=True,
            linewidth=1.0,
        )

    ax.text(
        7.75,
        8.92,
        "CovWebAgent: Coverage-Guided Web Exploration Architecture",
        ha="center",
        va="center",
        fontsize=16.0,
        weight="bold",
        color=navy,
        fontproperties=font_manager.FontProperties(
            fname=str(TIMES_FALLBACK_PATH), size=16.0, weight="bold"
        ),
    )

    # Colored stage backgrounds.
    stage_band(7.10, 1.40, "STAGE 0\nSETUP", stage_gray)
    stage_band(5.15, 1.55, "STAGE 1\nOBSERVE", stage_blue)
    stage_band(3.02, 1.70, "STAGE 2\nREASON", stage_violet)
    stage_band(0.72, 1.86, "STAGE 3\nACT & LEARN", stage_amber)

    # Stage 0: environment and measurement setup.
    env_x = [2.00, 5.22, 8.44, 11.66]
    env_text = [
        "Target Web App\nDocker deployment",
        "Run Configuration\nprofile · credentials · seeds",
        "Coverage Instrumentation\nIstanbul · V8 · JaCoCo",
        "Budget & Health Guards\n1 h · memory · endpoint checks",
    ]
    for x, text_value in zip(env_x, env_text):
        box(x, 7.38, 2.75, 0.84, text_value, box_white, bold=True, size=9.6)

    # Stage 1: observation and state extraction.
    obs_x = [2.10, 6.18, 10.26]
    obs_text = [
        "Browser Observation\nPlaywright · DOM · roles · forms",
        "Structured UI State\nUI fingerprint · page family",
        "Workflow & Resource Signals\ncontrols · IDs · mutation evidence",
    ]
    for x, text_value in zip(obs_x, obs_text):
        box(x, 5.45, 3.35, 0.98, text_value, box_blue, bold=True, size=10.0)
    arrow(5.45, 5.94, 6.18, 5.94, label="raw observation")
    arrow(9.53, 5.94, 10.26, 5.94, label="structured state")

    # Stage 2: memory, scheduling, and bounded decision making.
    reason_x = [1.95, 5.13, 8.31, 11.49]
    reason_text = [
        "Persistent Memory\nWebGraph · PlanTree · ResourcePool",
        "Candidate Frontier\nunvisited edges · blocked routes",
        "Online Scheduler\npath quality · stall · low-yield penalty",
        "Decision Controller\nrules first · conditional LLM",
    ]
    for x, text_value in zip(reason_x, reason_text):
        box(x, 3.39, 2.72, 0.98, text_value, box_violet, bold=True, size=9.6)
    arrow(4.67, 3.88, 5.13, 3.88, label="goals & resources")
    arrow(7.85, 3.88, 8.31, 3.88, label="candidates")
    arrow(11.03, 3.88, 11.49, 3.88, label="ranked frontier")

    # Stage 3: execution, validation, coverage, and feedback.
    # The final row flows right-to-left so the decision controller can hand
    # off directly to browser execution without a crossing diagonal.
    act_x = [12.94, 10.11, 7.28, 4.45, 1.62]
    act_w = 2.35
    act_text = [
        "Browser Execution\nnavigate · fill · select · submit",
        "Outcome Validation\nDOM · URL · write request",
        "Coverage Measurement\nfixed denominator · line / branch",
        "Feedback Updates\nmemory · weights · cooldown",
        "Reproducible Artifacts\ntrace · config · manifest",
    ]
    for x, text_value in zip(act_x, act_text):
        box(x, 1.12, act_w, 1.08, text_value, box_amber, bold=True, size=9.15)
    for i, label in enumerate(
        ["result", "validated outcome", "coverage delta", "persist"]
    ):
        arrow(
            act_x[i],
            1.66,
            act_x[i + 1] + act_w,
            1.66,
            label=label,
            label_dy=0.12,
        )

    # Transitions between stage bands.
    arrow(3.38, 7.38, 3.38, 6.43, label="page response", label_dx=0.72)
    arrow(11.94, 5.45, 12.55, 4.37, label="workflow evidence", curve=0.06)
    arrow(12.85, 3.39, 14.12, 2.20, label="action command", curve=-0.06)

    # Feedback paths back to memory and scheduling.
    arrow(
        5.63,
        2.20,
        9.67,
        3.39,
        label="coverage / stall signal",
        dashed=True,
        curve=0.10,
        label_dx=0.30,
    )
    arrow(
        5.40,
        2.20,
        3.31,
        3.39,
        label="state & workflow updates",
        dashed=True,
        curve=0.22,
        label_dx=-0.35,
    )

    ax.text(
        7.75,
        0.31,
        "Solid arrows: main execution path     Dashed arrows: feedback into memory and scheduling",
        ha="center",
        va="center",
        fontsize=9.2,
        color="#46516A",
        fontproperties=font_manager.FontProperties(
            fname=str(TIMES_FALLBACK_PATH), size=9.2
        ),
    )
    fig.tight_layout(pad=0.35)
    fig.savefig(OUT / "covwebagent_architecture_latest_20260727.png", dpi=300)
    plt.close(fig)


def architecture_figure_portrait() -> None:
    """English, print-readable architecture with colored stage bands."""
    fig, ax = plt.subplots(figsize=(9.0, 10.5))
    ax.set_xlim(0, 9.0)
    ax.set_ylim(0, 10.5)
    ax.axis("off")

    navy = "#24314F"
    stage_gray = "#F0F2F5"
    stage_blue = "#E8F2FC"
    stage_violet = "#EFEAF8"
    stage_amber = "#FFF3DD"
    def fp(size, bold=False):
        return font_manager.FontProperties(
            fname=str(
                TIMES_BOLD_FALLBACK_PATH if bold else TIMES_FALLBACK_PATH
            ),
            size=size,
        )

    def box(x, y, w, h, text, *, size=10.2, all_bold=False, fill="#FFFFFF"):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.02,rounding_size=0.08",
                linewidth=1.2,
                edgecolor=navy,
                facecolor=fill,
            )
        )
        lines = text.split("\n", 1)
        if len(lines) == 1 or all_bold:
            ax.text(
                x + w / 2,
                y + h / 2,
                text,
                ha="center",
                va="center",
                color="#17213A",
                linespacing=1.18,
                fontproperties=fp(size, True),
            )
        else:
            ax.text(
                x + w / 2,
                y + h / 2 + 0.11,
                lines[0],
                ha="center",
                va="center",
                color="#17213A",
                fontproperties=fp(size, True),
            )
            ax.text(
                x + w / 2,
                y + h / 2 - 0.12,
                lines[1],
                ha="center",
                va="center",
                color="#17213A",
                fontproperties=fp(max(size - 0.4, 7.0), False),
            )

    def arrow(
        x1,
        y1,
        x2,
        y2,
        *,
        label=None,
        dashed=False,
        curve=0.0,
        lx=0.0,
        ly=0.08,
    ):
        ax.add_patch(
            FancyArrowPatch(
                (x1, y1),
                (x2, y2),
                arrowstyle="-|>",
                mutation_scale=13,
                linewidth=1.25,
                color=navy,
                linestyle="--" if dashed else "-",
                connectionstyle=f"arc3,rad={curve}",
            )
        )
        if label:
            ax.text(
                (x1 + x2) / 2 + lx,
                (y1 + y2) / 2 + ly,
                label,
                ha="center",
                va="center",
                color="#46516A",
                bbox=dict(facecolor="white", edgecolor="none", alpha=0.92, pad=1.0),
                fontproperties=fp(7.7),
            )

    def routed_arrow(points, *, dashed=False):
        path = MplPath(
            points,
            [MplPath.MOVETO] + [MplPath.LINETO] * (len(points) - 1),
        )
        ax.add_patch(
            FancyArrowPatch(
                path=path,
                arrowstyle="-|>",
                mutation_scale=13,
                linewidth=1.25,
                color=navy,
                linestyle="--" if dashed else "-",
            )
        )

    def stage(y, h, label, color):
        ax.add_patch(
            FancyBboxPatch(
                (0.12, y),
                8.76,
                h,
                boxstyle="round,pad=0.02,rounding_size=0.10",
                linewidth=0.9,
                edgecolor="#AAB3C2",
                facecolor=color,
            )
        )
        box(0.28, y + 0.18, 1.12, h - 0.36, label, size=9.6, all_bold=True)

    ax.text(
        4.5,
        10.20,
        "CovWebAgent: Coverage-Guided Web Exploration Architecture",
        ha="center",
        va="center",
        color=navy,
        fontproperties=fp(15.0, True),
    )

    stage(7.85, 2.02, "STAGE 0\nSETUP", stage_gray)
    stage(5.92, 1.55, "STAGE 1\nOBSERVE", stage_blue)
    stage(3.28, 2.28, "STAGE 2\nREASON", stage_violet)
    stage(0.52, 2.40, "STAGE 3\nACT & LEARN", stage_amber)

    # Stage 0: a 2x2 setup grid.
    box(
        1.62,
        8.86,
        3.18,
        0.68,
        "Target Web App\nDocker deployment",
        size=10.2,
    )
    box(
        5.10,
        8.86,
        3.42,
        0.68,
        "Run Configuration\nprofile · credentials · seeds",
        size=10.0,
    )
    box(
        1.62,
        8.05,
        3.18,
        0.68,
        "Coverage Instrumentation\nIstanbul · V8 · JaCoCo",
        size=9.9,
    )
    box(
        5.10,
        8.05,
        3.42,
        0.68,
        "Budget & Health Guards\n1 h · memory · endpoint checks",
        size=9.7,
    )

    # Stage 1: observation pipeline.
    obs_x = [1.55, 3.98, 6.41]
    obs_text = [
        "Browser Observation\nPlaywright · DOM · roles · forms",
        "Structured UI State\nUI fingerprint · page family",
        "Workflow & Resource Signals\ncontrols · IDs · mutation evidence",
    ]
    for x, txt in zip(obs_x, obs_text):
        box(x, 6.27, 2.14, 0.86, txt, size=9.3, fill="#F8FBFF")
    arrow(3.69, 6.70, 3.98, 6.70, label="raw")
    arrow(6.12, 6.70, 6.41, 6.70, label="state")

    # Stage 2: a snake-shaped reasoning flow.
    box(
        1.62,
        4.58,
        3.15,
        0.72,
        "Persistent Memory\nWebGraph · PlanTree · ResourcePool",
        size=9.7,
        fill="#FBF9FE",
    )
    box(
        5.10,
        4.58,
        3.42,
        0.72,
        "Candidate Frontier\nunvisited edges · blocked routes",
        size=9.7,
        fill="#FBF9FE",
    )
    box(
        5.10,
        3.55,
        3.42,
        0.72,
        "Online Scheduler\npath quality · stall · low-yield penalty",
        size=9.5,
        fill="#FBF9FE",
    )
    box(
        1.62,
        3.55,
        3.15,
        0.72,
        "Decision Controller\nrules first · conditional LLM",
        size=9.7,
        fill="#FBF9FE",
    )
    arrow(4.77, 4.94, 5.10, 4.94, label="candidates")
    arrow(6.81, 4.58, 6.81, 4.27, label="rank")
    arrow(5.10, 3.91, 4.77, 3.91, label="priority")

    # Stage 3: execute left-to-right, then persist on the second row.
    act_top_x = [1.52, 3.88, 6.24]
    act_top_text = [
        "Browser Execution\nnavigate · fill · select · submit",
        "Outcome Validation\nDOM · URL · write request",
        "Coverage Measurement\nfixed denominator · line / branch",
    ]
    for x, txt in zip(act_top_x, act_top_text):
        box(x, 1.80, 2.08, 0.78, txt, size=9.1, fill="#FFFDF8")
    arrow(3.60, 2.19, 3.88, 2.19, label="result")
    arrow(5.96, 2.19, 6.24, 2.19, label="validated")
    box(
        3.00,
        0.82,
        2.42,
        0.66,
        "Feedback Updates\nmemory · weights · cooldown",
        size=9.4,
        fill="#FFFDF8",
    )
    box(
        5.78,
        0.82,
        2.42,
        0.66,
        "Reproducible Artifacts\ntrace · config · manifest",
        size=9.3,
        fill="#FFFDF8",
    )
    arrow(7.28, 1.80, 5.42, 1.48, label="coverage delta", curve=0.08)
    arrow(5.42, 1.15, 5.78, 1.15, label="persist")

    # Stage transitions and feedback.
    arrow(3.20, 8.05, 2.62, 7.13, label="page response", curve=0.04, lx=0.34)
    arrow(7.48, 6.27, 3.20, 5.30, label="workflow evidence", curve=-0.10)
    arrow(3.20, 3.55, 2.56, 2.58, label="action command", curve=0.05, lx=-0.48)
    # Route feedback through the right-side gutter and the gap between stages.
    # This keeps both dashed paths completely outside every process box.
    routed_arrow(
        [
            (4.42, 1.48),
            (4.42, 1.64),
            (8.70, 1.64),
            (8.70, 5.74),
            (3.20, 5.74),
            (3.20, 5.30),
        ],
        dashed=True,
    )
    routed_arrow([(8.70, 3.91), (8.52, 3.91)], dashed=True)

    ax.text(
        4.5,
        0.20,
        "Solid arrows: main execution path     Dashed arrows: feedback to memory and scheduling",
        ha="center",
        va="center",
        color="#46516A",
        fontproperties=fp(8.7),
    )
    fig.tight_layout(pad=0.25)
    fig.savefig(OUT / "covwebagent_architecture_latest_20260727.png", dpi=300)
    plt.close(fig)


def representative_two_stage_figure() -> None:
    """Neutral conceptual figure for Section 2.2.

    The earlier figure reproduced one named system in detail, which made the
    related-work section look like a point-by-point rebuttal.  This version
    preserves the useful two-stage contrast without assigning implementation
    details to a single baseline.
    """
    fig, ax = plt.subplots(figsize=(5.8, 10.2))
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 10.5)
    ax.axis("off")
    navy = "#26324F"
    fill = "#F3F6FA"
    gate = "#FFF0CC"
    times = font_manager.FontProperties(fname=str(TIMES_FALLBACK_PATH))
    times_bold = font_manager.FontProperties(
        fname=str(TIMES_BOLD_FALLBACK_PATH)
    )

    def box(x, y, w, h, text, color=fill):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.02,rounding_size=0.07",
                linewidth=1.5,
                edgecolor=navy,
                facecolor=color,
            )
        )
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=11.2,
            color=navy,
            fontproperties=times,
        )

    def arrow(y1, y2, label):
        ax.add_patch(
            FancyArrowPatch(
                (3, y1),
                (3, y2),
                arrowstyle="-|>",
                mutation_scale=14,
                linewidth=1.4,
                color=navy,
            )
        )
        ax.text(
            3.18,
            (y1 + y2) / 2,
            label,
            ha="left",
            va="center",
            fontsize=9.2,
            color="#3C4760",
            fontproperties=times,
        )

    ax.text(
        3,
        10.05,
        "Representative two-stage\ncoverage-guided method",
        ha="center",
        va="center",
        fontsize=15,
        color=navy,
        fontproperties=times_bold,
    )
    box(0.8, 8.25, 4.4, 1.05, "Stage 1: broad state exploration")
    arrow(8.25, 7.55, "states and transitions")
    box(1.35, 6.25, 3.3, 1.3, "Coverage progress gate", gate)
    arrow(6.25, 5.55, "stagnation signal")
    box(0.8, 4.5, 4.4, 1.05, "Summarize explored behavior")
    arrow(4.5, 3.8, "structured evidence")
    box(0.8, 2.75, 4.4, 1.05, "Generate bounded deep tasks")
    arrow(2.75, 2.05, "task plan")
    box(0.8, 0.75, 4.4, 1.3, "Execute tasks and return\ncoverage feedback")
    fig.tight_layout(pad=0.4)
    fig.savefig(OUT / "representative_two_stage_method_20260727.png", dpi=300)
    plt.close(fig)


def rule_first_form_figure() -> None:
    """Core form-execution path used by the selected runs.

    Blanket LLM field filling is intentionally absent: it is not a consistent
    setting across the six selected runs and is documented as an auxiliary
    experiment in Appendix A.
    """
    fig, ax = plt.subplots(figsize=(5.8, 9.2))
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 9.4)
    ax.axis("off")
    navy = "#26324F"
    fill = "#F3F6FA"
    memory = "#E9F4EC"
    gate = "#FFF0CC"
    times = font_manager.FontProperties(fname=str(TIMES_FALLBACK_PATH))
    times_bold = font_manager.FontProperties(
        fname=str(TIMES_BOLD_FALLBACK_PATH)
    )

    def box(x, y, w, h, text, color=fill, bold=False):
        ax.add_patch(
            FancyBboxPatch(
                (x, y),
                w,
                h,
                boxstyle="round,pad=0.02,rounding_size=0.07",
                linewidth=1.5,
                edgecolor=navy,
                facecolor=color,
            )
        )
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=10.8,
            color=navy,
            fontproperties=times_bold if bold else times,
        )

    def arrow(y1, y2, label=""):
        ax.add_patch(
            FancyArrowPatch(
                (3, y1),
                (3, y2),
                arrowstyle="-|>",
                mutation_scale=14,
                linewidth=1.4,
                color=navy,
            )
        )
        if label:
            ax.text(
                3.18,
                (y1 + y2) / 2,
                label,
                ha="left",
                va="center",
                fontsize=8.8,
                color="#46516A",
                fontproperties=times,
            )

    ax.text(
        3,
        9.05,
        "Rule-first form execution",
        ha="center",
        va="center",
        fontsize=15,
        color=navy,
        fontproperties=times_bold,
    )
    box(0.75, 7.85, 4.5, 0.8, "Observe visible form controls")
    arrow(7.85, 7.35, "field evidence")
    box(
        0.75,
        6.30,
        4.5,
        1.05,
        "Assign semantic roles from\nname, label, type, and context",
    )
    arrow(6.30, 5.80, "typed controls")
    box(
        0.75,
        4.75,
        4.5,
        1.05,
        "Reuse verified identifiers;\notherwise use constrained synthetic data",
        memory,
    )
    arrow(4.75, 4.25, "candidate values")
    box(
        0.75,
        3.20,
        4.5,
        1.05,
        "Complete visible empty fields and\nmirror confirmation controls",
        gate,
    )
    arrow(3.20, 2.70, "complete form")
    box(0.75, 1.85, 4.5, 0.85, "Submit and verify observable outcome")
    arrow(1.85, 1.35, "result evidence")
    box(
        0.75,
        0.35,
        4.5,
        1.00,
        "Update field-value memory,\nresource pool, and failure history",
        memory,
    )

    # Failure feedback is routed through the outer gutter, never through boxes.
    ax.add_patch(
        FancyArrowPatch(
            (0.75, 2.27),
            (0.75, 3.72),
            arrowstyle="-|>",
            mutation_scale=14,
            linewidth=1.3,
            linestyle="--",
            color="#6A748C",
            connectionstyle="arc3,rad=-0.48",
        )
    )
    ax.text(
        0.10,
        2.98,
        "validation\nfailure",
        ha="center",
        va="center",
        fontsize=8.5,
        color="#46516A",
        fontproperties=times,
    )
    fig.tight_layout(pad=0.35)
    fig.savefig(OUT / "rule_first_form_execution_20260728.png", dpi=300)
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    setup_fonts()
    histories = load_histories()
    write_manifest(histories)
    plot_coverage(histories)
    architecture_figure_portrait()
    representative_two_stage_figure()
    rule_first_form_figure()
    mean_line = sum(REPORTED_FINAL[a][0] for a in SELECTED_RUNS) / len(SELECTED_RUNS)
    print(f"generated assets; selected-run mean line coverage={mean_line:.4f}%")


if __name__ == "__main__":
    main()
