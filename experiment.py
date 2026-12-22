"""Run the coursework experiment and export per-run data and aggregates."""

from __future__ import annotations

import argparse
import csv
import json
import math
import platform
import statistics
from dataclasses import asdict, replace
from pathlib import Path
from typing import Iterator

from simulator import ALGORITHMS, GOSSIP, Config, simulate


LOSS_VALUES = (0, 0.05, 0.15, 0.30, 0.50)
FAILURE_VALUES = (0, 0.10, 0.30, 0.50)
CURVE_TIMES = (*range(0, 301, 5), *range(320, 1201, 20))
STRESS = {"loss": 0.30, "failure": 0.30}
BASE_SEED = 20261213


def designs() -> Iterator[tuple[str, Config]]:
    for algorithm in ALGORITHMS:
        base = Config(algorithm)
        stress = replace(base, **STRESS)
        for failure in FAILURE_VALUES:
            for loss in LOSS_VALUES:
                yield "faults", replace(base, loss=loss, failure=failure)
        for nodes in (256, 500):
            yield "scale", replace(base, nodes=nodes)
            yield "scale", replace(stress, nodes=nodes)
        if algorithm in GOSSIP:
            for fanout in (1, 2, 5, 8):
                yield "fanout", replace(stress, fanout=fanout)
        for low, high in ((10, 10), (15, 45)):
            yield "delay", replace(stress, delay_min_ms=low, delay_max_ms=high)


def quantile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    position = fraction * (len(values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def wilson(successes: int, total: int) -> tuple[float, float]:
    z = 1.959963984540054
    probability = successes / total
    denominator = 1 + z * z / total
    center = (probability + z * z / (2 * total)) / denominator
    radius = z * math.sqrt(probability * (1 - probability) / total
                           + z * z / (4 * total * total)) / denominator
    return max(0, center - radius), min(1, center + radius)


def summarize(rows: list[dict]) -> dict:
    summary = {
        "trials": len(rows), "failed_nodes": rows[0]["failed_nodes"], "live_nodes": rows[0]["live_nodes"],
        "coverage_mean": statistics.fmean(row["coverage"] for row in rows),
        "coverage_configured_mean": statistics.fmean(row["coverage_configured"] for row in rows),
        "copies_mean": statistics.fmean(row["copies"] for row in rows),
        "send_calls_mean": statistics.fmean(row["send_calls"] for row in rows),
        "duplicates_mean": statistics.fmean(row["duplicate_data"] for row in rows),
        "pull_copies_mean": statistics.fmean(row["pull_copies"] for row in rows),
    }
    for threshold in (50, 95, 100):
        key = f"t{threshold}"
        reached = [row[f"{key}_ms"] for row in rows if row[f"{key}_ms"] is not None]
        lower, upper = wilson(len(reached), len(rows))
        summary.update({
            f"{key}_reached": len(reached), f"{key}_prob": len(reached) / len(rows),
            f"{key}_wilson_low": lower, f"{key}_wilson_high": upper,
            f"{key}_median_ms": quantile(reached, 0.5), f"{key}_p95_ms": quantile(reached, 0.95),
        })
    return summary


def sample_coverage(trace: list[tuple[int, int]], live: int) -> Iterator[float]:
    position = 0
    for time_ms in CURVE_TIMES:
        while position + 1 < len(trace) and trace[position + 1][0] <= time_ms:
            position += 1
        yield trace[position][1] / live


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(output: Path, trials: int, base_seed: int) -> None:
    output.mkdir(parents=True, exist_ok=True)
    runs, summaries, curves = [], [], []
    current_algorithm = ""
    for suite, config in designs():
        if config.algorithm != current_algorithm:
            current_algorithm = config.algorithm
            print(f"Серия {current_algorithm}", flush=True)
        rows = []
        curves_for_config = []
        use_curve = suite == "faults" and (config.loss, config.failure) in ((0, 0), (0.30, 0.30))
        for number in range(trials):
            result = simulate(config, base_seed + number)
            rows.append({"suite": suite, **result.row()})
            if use_curve:
                curves_for_config.append(list(sample_coverage(result.coverage_trace, result.live)))
        summaries.append({"suite": suite, **asdict(config), **summarize(rows)})
        runs.extend(rows)
        if use_curve:
            for time_ms, values in zip(CURVE_TIMES, zip(*curves_for_config)):
                curves.append({
                    "algorithm": config.algorithm, "loss": config.loss, "failure": config.failure,
                    "time_ms": time_ms, "coverage_mean": statistics.fmean(values),
                })
    write_csv(output / "runs.csv", runs)
    write_csv(output / "summary.csv", summaries)
    write_csv(output / "coverage.csv", curves)
    metadata = {
        "python": platform.python_version(), "trials_per_configuration": trials,
        "base_seed": base_seed, "configurations": len(summaries), "runs": len(runs),
    }
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"{len(runs)} прогонов, {len(summaries)} конфигураций. Результаты в {output}.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Воспроизводимая серия экспериментов")
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--trials", type=int, default=120)
    parser.add_argument("--seed", type=int, default=BASE_SEED)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials должен быть ≥ 1")
    run(args.out, args.trials, args.seed)
