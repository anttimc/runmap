"""Experimental Cartesian lookup and continuous subsolution construction."""

from dataclasses import dataclass
import math
from pathlib import Path
import struct

import numpy as np
from numpy.typing import NDArray

from runmap.experiments.gaussian_eikonal import DistanceField, FloatArray


@dataclass(frozen=True)
class CartesianTable:
    values: NDArray[np.float32]
    spacing: float
    x_min: float
    goal_radius: float
    strength: float
    multiplier: float = 1.0
    offset: float = 0.0


@dataclass(frozen=True)
class ContinuousCorrection:
    offset: float
    multiplier: float
    max_active_gradient_ratio: float
    mean_gain: float
    improved_fraction: float


def extract_table(field: DistanceField, stride: int) -> CartesianTable:
    """Retain the reflected half-plane directly, without polar resampling."""
    half = len(field.axis) // 2
    goal_index = int(round(field.goal_radius / field.spacing))
    if stride < 1 or half % stride or goal_index % stride:
        raise ValueError("Stride must preserve the centre, goal, and domain endpoints")
    return CartesianTable(field.values[half::stride, ::stride].astype(np.float32),
                          field.spacing * stride, float(field.axis[0]),
                          field.goal_radius, field.strength)


def transform_points(points: FloatArray, centre: tuple[float, float],
                     goal: tuple[float, float], scale: float) -> FloatArray:
    if scale <= 0 or not math.isfinite(scale):
        raise ValueError("Scale must be finite and positive")
    direction = np.asarray(goal, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    length = float(np.linalg.norm(direction))
    if length == 0 or not math.isfinite(length):
        raise ValueError("Goal must be finite and distinct from centre")
    direction /= length * scale
    relative = points - np.array(centre)
    return np.column_stack((relative @ direction,
                            abs(relative[:, 1] * direction[0] - relative[:, 0] * direction[1])))


def interpolate(table: CartesianTable, points: FloatArray) -> tuple[FloatArray, NDArray[np.bool_]]:
    """Return raw bilinear samples and a mask; outside values remain zero."""
    if points.ndim != 2 or points.shape[1] != 2 or not np.all(np.isfinite(points)):
        raise ValueError("Points must be a finite N by 2 array")
    ny, nx = table.values.shape
    tx = (points[:, 0] - table.x_min) / table.spacing
    ty = abs(points[:, 1]) / table.spacing
    inside = (tx >= 0) & (tx <= nx - 1) & (ty <= ny - 1)
    result = np.zeros(len(points), dtype=np.float64)
    x = tx[inside]
    y = ty[inside]
    ix = np.minimum(x.astype(np.int64), nx - 2)
    iy = np.minimum(y.astype(np.int64), ny - 2)
    fx, fy = x - ix, y - iy
    # Upcast before subtraction: certification uses the stored values as exact data.
    a = table.values[iy, ix].astype(np.float64)
    b = table.values[iy, ix + 1].astype(np.float64)
    c = table.values[iy + 1, ix].astype(np.float64)
    d = table.values[iy + 1, ix + 1].astype(np.float64)
    result[inside] = (1 - fy) * (a + fx * (b - a)) + fy * (c + fx * (d - c))
    return result, inside


def continuous_bound(table: CartesianTable, points: FloatArray) -> FloatArray:
    """Bound the ideal continuous metric; graph costs require a separate proof."""
    raw, inside = interpolate(table, points)
    ny, nx = table.values.shape
    x_max = table.x_min + (nx - 1) * table.spacing
    y_max = (ny - 1) * table.spacing
    boundary = np.minimum.reduce((points[:, 0] - table.x_min,
                                  x_max - points[:, 0], y_max - abs(points[:, 1])))
    return np.where(inside, np.maximum(0, np.minimum(table.multiplier * (raw - table.offset),
                                                    boundary)), 0)


def _cell_bounds(table: CartesianTable) -> tuple[FloatArray, FloatArray]:
    values = table.values.astype(np.float64)
    a, b = values[:-1, :-1], values[:-1, 1:]
    c, d = values[1:, :-1], values[1:, 1:]
    dx0, dx1 = (b - a) / table.spacing, (d - c) / table.spacing
    dy0, dy1 = (c - a) / table.spacing, (d - b) / table.spacing
    gradient = np.sqrt(np.maximum.reduce((dx0**2 + dy0**2, dx0**2 + dy1**2,
                                          dx1**2 + dy0**2, dx1**2 + dy1**2)))
    x = table.x_min + np.arange(values.shape[1]) * table.spacing
    y = np.arange(values.shape[0]) * table.spacing
    far_x = np.maximum(abs(x[:-1]), abs(x[1:]))
    minimum_density = 1 + table.strength * np.exp(-(far_x[None, :] ** 2 + y[1:, None] ** 2) / 2)
    maxima = np.maximum.reduce((a, b, c, d))
    # Numerical margin on explicit analytical bounds, not a formal interval proof.
    return gradient / minimum_density * (1 + 1e-10), maxima


def choose_continuous_correction(table: CartesianTable, points: FloatArray
                                 ) -> tuple[CartesianTable, list[ContinuousCorrection]]:
    """Suppress the source singularity, then enforce the continuous gradient bound."""
    ratios, maxima = _cell_bounds(table)
    goal_value = float(interpolate(table, np.array([[table.goal_radius, 0.]]))[0][0])
    goal_density = 1 + table.strength * math.exp(-table.goal_radius**2 / 2)
    geometric = np.hypot(points[:, 0] - table.goal_radius, points[:, 1])
    candidates: list[ContinuousCorrection] = []
    for factor in (0., 1., 2., 4., 8., 16.):
        offset = max(goal_value, factor * table.spacing * goal_density)
        active = ratios[maxima > offset]
        ratio = float(np.max(active)) if active.size else 1.0
        multiplier = min(1., 1 / max(ratio, 1.))
        adjusted = CartesianTable(table.values, table.spacing, table.x_min, table.goal_radius,
                                  table.strength, multiplier, offset)
        gain = np.maximum(continuous_bound(adjusted, points) - geometric, 0)
        candidates.append(ContinuousCorrection(offset, multiplier, ratio, float(np.mean(gain)),
                                                float(np.mean(gain > 1e-8))))
    best = max(candidates, key=lambda candidate: candidate.mean_gain)
    return CartesianTable(table.values, table.spacing, table.x_min, table.goal_radius,
                          table.strength, best.multiplier, best.offset), candidates


def goal_radius_correction(requested: float, stored: float, strength: float) -> float:
    if min(requested, stored, strength) < 0 or not all(map(math.isfinite, (requested, stored, strength))):
        raise ValueError("Goal radii and strength must be finite and nonnegative")
    return abs(requested - stored) * (1 + strength * math.exp(-min(requested, stored)**2 / 2))


def write_table(table: CartesianTable, path: Path) -> None:
    """Write the versioned experimental native benchmark format, not a routing artifact."""
    ny, nx = table.values.shape
    header = struct.pack("<8sII6d", b"GCTEXP01", nx, ny, table.spacing, table.x_min,
                         table.goal_radius, table.strength, table.multiplier, table.offset)
    path.write_bytes(header + table.values.astype("<f4").tobytes())
