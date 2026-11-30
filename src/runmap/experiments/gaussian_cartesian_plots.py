"""Visualize Cartesian lookup accuracy, continuous correction, and slice selection."""

from pathlib import Path
import json
from typing import TYPE_CHECKING

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from runmap.experiments.gaussian_cartesian_lookup import continuous_bound, interpolate
from runmap.experiments.gaussian_eikonal import FloatArray

if TYPE_CHECKING:
    from runmap.experiments.gaussian_cartesian import Prototype


def plot_prototype(prototype: "Prototype", selection: FloatArray, output: Path) -> None:
    plot_fields(prototype, output / "cartesian-fields.png")
    plot_tradeoffs(prototype, output / "resolution-tradeoffs.png")
    plot_selection(selection, output / "goal-selection.png")


def plot_fields(prototype: "Prototype", output: Path) -> None:
    fig, axes = plt.subplots(len(prototype.goals), 3, squeeze=False,
                             figsize=(15, 4.4 * len(prototype.goals)), constrained_layout=True)
    size = int(np.sqrt(len(prototype.points)))
    x = prototype.points[:, 0].reshape(size, size)
    y = prototype.points[:, 1].reshape(size, size)
    for i, goal in enumerate(prototype.goals):
        table = next(table for table, report in zip(prototype.tables, prototype.measurements)
                      if table.goal_radius == goal and report.stride == 4)
        raw = interpolate(table, prototype.points)[0]
        bound = continuous_bound(table, prototype.points)
        geometric = np.hypot(prototype.points[:, 0] - goal, prototype.points[:, 1])
        panels = [(raw - geometric, "Raw numerical excess cost", "viridis"),
                  (np.maximum(bound - geometric, 0), "Retained continuous-bound gain", "viridis"),
                  (raw - prototype.references[i], "Lookup minus fine reference", "coolwarm")]
        for j, (values, title, color) in enumerate(panels):
            ax = axes[i, j]
            image = ax.pcolormesh(x, y, values.reshape(size, size), shading="auto", cmap=color,
                                 rasterized=True)
            ax.plot(goal, 0, "*", color="#ef4444", markersize=10)
            ax.plot(0, 0, "+", color="#111827")
            ax.set(title=f"v={goal:.3g}: {title}", xlabel="Normalized x along goal",
                   ylabel="Normalized perpendicular y", aspect="equal")
            fig.colorbar(image, ax=ax, label="Normalized cost")
    strength = prototype.tables[0].strength
    fig.suptitle(f"Cartesian prototype, strength {strength:g} — continuous experiment, not a graph heuristic")
    fig.savefig(output, dpi=150)
    plt.close(fig)


def plot_tradeoffs(prototype: "Prototype", output: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5), constrained_layout=True)
    for goal in prototype.goals:
        reports = [report for report in prototype.measurements if report.goal_radius == goal]
        steps = [report.spacing for report in reports]
        label = f"Goal radius {goal:.3g}"
        axes[0].plot(steps, [report.value_bytes / 1024 for report in reports], "o-", label=label)
        axes[1].plot(steps, [report.adjusted_mean_gain for report in reports], "o-", label=label)
        axes[2].plot(steps, [report.reference_p95_abs for report in reports], "o-", label=label)
    for ax in axes:
        ax.set(xlabel="Cartesian grid spacing")
        ax.grid(alpha=.25)
        ax.legend(fontsize=8)
    axes[0].set(ylabel="Float32 table KiB", title="Active slice size")
    axes[1].set(ylabel="Mean gain over Euclidean distance", title="Gain after continuous correction")
    axes[2].set(ylabel="95th percentile absolute difference", title="Lookup versus fine numerical reference")
    fig.savefig(output, dpi=160)
    plt.close(fig)


def plot_selection(selection: FloatArray, output: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), constrained_layout=True)
    axes[0].plot(selection[:, 0], selection[:, 2])
    axes[0].set(ylabel="Conservative goal-transport subtraction", title="Cost of sparse goal-radius slices")
    axes[1].plot(selection[:, 0], selection[:, 3])
    axes[1].set(ylabel="Mean remaining gain over Euclidean distance", title="Nearest-slice selection after correction")
    for ax in axes:
        ax.set(xlabel="Requested normalized goal radius")
        ax.grid(alpha=.25)
    fig.savefig(output, dpi=160)
    plt.close(fig)


def plot_native_timing(report: Path, output: Path) -> None:
    records = json.loads(report.read_text())["measurements"]
    goals = sorted({record["goal_radius"] for record in records})
    fig, axes = plt.subplots(1, len(goals), squeeze=False,
                             figsize=(5 * len(goals), 4.5), constrained_layout=True)
    for column, goal in enumerate(goals):
        ax = axes[0, column]
        selected = [record for record in records if record["goal_radius"] == goal]
        for name in ("geometric", "raw_combined", "continuous_combined"):
            costs = [next(variant["median_ns_per_node"] for variant in record["variants"]
                          if variant["name"] == name) for record in selected]
            ax.plot([record["spacing"] for record in selected], costs, "o-", label=name)
        ax.set(title=f"Goal radius {goal:.3g}", xlabel="Cartesian spacing",
               ylabel="Median ns per node, warmed batch")
        ax.grid(alpha=.25)
        ax.legend(fontsize=8)
    fig.suptitle("Standalone native microbenchmark — excludes graph search and attachment")
    fig.savefig(output, dpi=160)
    plt.close(fig)
