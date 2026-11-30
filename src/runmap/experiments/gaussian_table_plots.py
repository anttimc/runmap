"""Plot exploratory Gaussian distance fields and polar lookup samples."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from runmap.experiments.gaussian_eikonal import DistanceField, FloatArray, trace_path


def plot_fields(fields: list[DistanceField], output: Path) -> None:
    strengths = sorted({field.strength for field in fields})
    goals = sorted({field.goal_radius for field in fields})
    fig, axes = plt.subplots(len(goals), len(strengths), squeeze=False,
                             figsize=(5 * len(strengths), 4.5 * len(goals)),
                             constrained_layout=True)
    for field in fields:
        ax = axes[goals.index(field.goal_radius), strengths.index(field.strength)]
        x, y = np.meshgrid(field.axis, field.axis)
        image = ax.pcolormesh(x, y, 1 + field.strength * np.exp(-(x*x + y*y)/2),
                             shading="auto", cmap="YlOrBr", rasterized=True,
                             vmin=1, vmax=1 + max(.01, field.strength))
        ax.contour(x, y, field.values, levels=16, colors="#42637b", linewidths=.7)
        start_radius = min(field.goal_radius, field.axis[-1] - 1)
        for angle in (0.55 * np.pi, 0.8 * np.pi, 0.98 * np.pi):
            path = trace_path(field, (start_radius * np.cos(angle), start_radius * np.sin(angle)))
            ax.plot(path[:, 0], path[:, 1], color="#064e3b", linewidth=1.5)
            ax.plot(path[0, 0], path[0, 1], ".", color="#064e3b")
        ax.plot(field.goal_radius, 0, "*", color="#be123c", markersize=11)
        ax.plot(0, 0, "+", color="#111827")
        ax.set(title=f"Goal radius {field.goal_radius:.3g}, strength {field.strength:.3g}",
               xlabel="x / Gaussian scale", ylabel="y / Gaussian scale", aspect="equal")
        fig.colorbar(image, ax=ax, label="Cost density")
    fig.suptitle("Numerical distance contours and gradient-descent paths (not certified)")
    fig.savefig(output, dpi=150)
    plt.close(fig)


def plot_tables(radii: FloatArray, cosines: FloatArray, tables: FloatArray,
                goals: list[float], strengths: list[float], output: Path) -> None:
    fig, axes = plt.subplots(len(goals), len(strengths), squeeze=False,
                             figsize=(5 * len(strengths), 3.8 * len(goals)),
                             constrained_layout=True)
    for i, goal in enumerate(goals):
        geometric = np.sqrt(np.maximum(0, radii[:, None] ** 2 + goal**2
                                        - 2 * goal * radii[:, None] * cosines[None, :]))
        for j, strength in enumerate(strengths):
            ax = axes[i, j]
            image = ax.pcolormesh(cosines, radii, tables[i, j] - geometric,
                                 shading="auto", cmap="viridis", rasterized=True)
            ax.plot(1, goal, "*", color="#ef4444", markersize=9)
            ax.set(title=f"Goal radius {goal:.3g}, strength {strength:.3g}",
                   xlabel="cos(angle to goal)", ylabel="Node radius / Gaussian scale")
            fig.colorbar(image, ax=ax, label="Numerical cost minus straight-line distance")
    fig.suptitle("Radius–cosine tables: Gaussian effect plus discretization error")
    fig.savefig(output, dpi=150)
    plt.close(fig)


def plot_sections(radii: FloatArray, cosines: FloatArray, tables: FloatArray,
                  coarse: FloatArray, goals: list[float], strengths: list[float],
                  output: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), constrained_layout=True)
    angle = np.degrees(np.arccos(cosines))
    for i, goal in enumerate(goals):
        index = int(np.argmin(abs(radii - goal)))
        for j, strength in enumerate(strengths):
            if strength == 0:
                continue
            label = f"v={goal:.3g}, strength={strength:.3g}"
            axes[0].plot(angle, tables[i, j, index], label=label)
            axes[1].plot(angle, coarse[i, j, index] - tables[i, j, index], label=label)
    axes[0].set(ylabel="Numerical weighted distance", title="Node radius nearest goal radius")
    axes[1].set(ylabel="Coarse minus fine distance", title="Resolution sensitivity (not an error certificate)")
    for ax in axes:
        ax.set(xlabel="Angle to goal (degrees)", xlim=(0, 180))
        ax.grid(alpha=.25)
        ax.legend(fontsize=8)
    fig.savefig(output, dpi=160)
    plt.close(fig)
