"""Create the figures used in the coursework from the experiment CSV files."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

from simulator import ALGORITHMS, GOSSIP, LABELS


COLORS = ("#4e596a", "#94641b", "#9b445f", "#245aa3", "#267b64", "#7352a1")
MARKERS = ("x", "v", "D", "o", "s", "^")
PATTERNS = ("--", "-.", ":", "--", "-.", "-")
STYLES = dict(zip(ALGORITHMS, zip(COLORS, MARKERS, PATTERNS)))


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def add_line(ax, xs, ys, algorithm: str, *, markers: bool = True) -> None:
    color, marker, pattern = STYLES[algorithm]
    ax.plot(xs, ys, label=LABELS[algorithm], color=color,
            linestyle=pattern, marker=marker if markers else None, linewidth=1.6, markersize=3.6)


def legend(fig, handles, labels, columns: int) -> None:
    fig.legend(handles, labels, loc="outside lower center", ncols=columns,
               frameon=False, columnspacing=1.4, handlelength=2.25)


def save(fig, directory: Path, name: str) -> None:
    fig.savefig(directory / f"{name}.png", dpi=220, facecolor="white")
    plt.close(fig)


def coverage(curves: list[dict], target: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.65), layout="constrained", sharey=True)
    for ax, value, title in zip(axes, (0, 0.3), ("Без потерь и отказов", "30% потерь, 30% отказов")):
        for algorithm in ALGORITHMS:
            points = [r for r in curves if r["algorithm"] == algorithm and float(r["loss"]) == value
                      and int(r["time_ms"]) <= 300]
            add_line(ax, [int(r["time_ms"]) for r in points],
                     [float(r["coverage_mean"]) for r in points], algorithm, markers=False)
        ax.set(title=title, xlabel="Модельное время, мс", ylim=(0, 1.04), xlim=(0, 300))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].set_ylabel("Средний охват живых узлов")
    legend(fig, *axes[0].get_legend_handles_labels(), 3)
    save(fig, target, "01_coverage")


def loss(rows: list[dict], target: Path) -> None:
    data = [r for r in rows if r["suite"] == "faults" and r["algorithm"] == "broadcast"
            and float(r["failure"]) == 0]
    x = [float(r["loss"]) for r in data]
    live = int(data[0]["live_nodes"])
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.45), layout="constrained")
    axes[0].plot(x, [(1 + (live - 1) * (1 - p)) / live for p in x],
                 label="Расчёт", color="#4e596a", linewidth=1.6)
    axes[0].plot(x, [float(r["coverage_mean"]) for r in data], label="Моделирование",
                 color="#9b445f", marker="o", linestyle="none", markersize=4.7)
    axes[0].set(ylabel="Средний конечный охват", ylim=(0.43, 1.05))
    axes[0].legend(frameon=False, loc="lower left")

    rates = [float(r["t95_prob"]) for r in data]
    axes[1].errorbar(x, rates, yerr=[
        [max(0, v - float(r["t95_wilson_low"])) for r, v in zip(data, rates)],
        [max(0, float(r["t95_wilson_high"]) - v) for r, v in zip(data, rates)],
    ], label="Доля прогонов, 95% ДИ", color="#245aa3", marker="o", capsize=4, linewidth=1.4)
    axes[1].set(ylabel="Доля прогонов с охватом ≥ 95%", ylim=(-0.06, 1.07))
    axes[1].legend(frameon=False, loc="upper right")
    for ax in axes:
        ax.set(xlabel="Вероятность потери пакета", xticks=x)
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    save(fig, target, "02_loss")


def faults(rows: list[dict], target: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.45), layout="constrained", sharey=True)
    for ax, p in zip(axes, (0.0, 0.30)):
        for algorithm in GOSSIP:
            data = [r for r in rows if r["suite"] == "faults" and r["algorithm"] == algorithm
                    and float(r["loss"]) == p]
            x = [float(r["failure"]) for r in data]
            add_line(ax, x, [float(r["t100_median_ms"]) for r in data], algorithm)
        ax.set(title=f"Потери {p:.0%}", xlabel="Доля отключённых узлов", xticks=x)
        ax.xaxis.set_major_formatter(PercentFormatter(1))
    axes[0].set_ylabel("Медиана T100, мс")
    legend(fig, *axes[0].get_legend_handles_labels(), 3)
    save(fig, target, "03_failures")


def scale(rows: list[dict], target: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.65), layout="constrained")
    for ax, value, algorithms, title in zip(
        axes, (0, 0.30), (ALGORITHMS, GOSSIP), ("Без потерь и отказов", "30% потерь, 30% отказов")
    ):
        for algorithm in algorithms:
            data = [r for r in rows if r["suite"] in ("faults", "scale") and r["algorithm"] == algorithm
                    and float(r["loss"]) == float(r["failure"]) == value]
            add_line(ax, [int(r["nodes"]) for r in data],
                     [float(r["t100_median_ms"]) for r in data], algorithm)
        ax.set(title=title, xlabel="Число узлов сети", xticks=[128, 256, 500], ylim=(0, None))
    axes[0].set_ylabel("Медиана T100, мс")
    legend(fig, *axes[0].get_legend_handles_labels(), 3)
    save(fig, target, "04_scale")


def fanout(rows: list[dict], target: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.5), layout="constrained")
    for ax, key, label in zip(axes, ("t100_median_ms", "copies_mean"),
                              ("Медиана T100, мс", "Среднее число копий")):
        for algorithm in GOSSIP:
            data = [r for r in rows if r["suite"] in ("faults", "fanout") and r["algorithm"] == algorithm
                    and float(r["loss"]) == float(r["failure"]) == 0.30]
            data.sort(key=lambda row: int(row["fanout"]))
            x = [int(r["fanout"]) for r in data]
            add_line(ax, x, [float(r[key]) for r in data], algorithm)
        ax.set(xlabel="Начальный fan-out", ylabel=label, xticks=x)
    legend(fig, *axes[0].get_legend_handles_labels(), 3)
    save(fig, target, "05_fanout")


def main() -> None:
    parser = argparse.ArgumentParser(description="Построение графиков эксперимента")
    parser.add_argument("--data", type=Path, default=Path("results"))
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    target = options.out or options.data / "figures"
    target.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 10.5, "axes.grid": True,
        "axes.spines.top": False, "axes.spines.right": False, "grid.alpha": 0.22,
        "axes.axisbelow": True, "legend.fontsize": 9.5,
    })
    rows = read(options.data / "summary.csv")
    coverage(read(options.data / "coverage.csv"), target)
    for plot in (loss, faults, scale, fanout):
        plot(rows, target)


if __name__ == "__main__":
    main()
