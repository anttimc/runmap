"""Explore continuous Gaussian travel costs with first-order fast marching."""

from dataclasses import dataclass
import heapq
import math

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import map_coordinates


FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class DistanceField:
    axis: FloatArray
    values: FloatArray
    spacing: float
    goal_radius: float
    strength: float


def upwind_value(first: float, second: float, step_cost: float) -> float:
    """Solve the causal, isotropic two-axis eikonal update."""
    low, high = sorted((first, second))
    if not math.isfinite(low):
        return math.inf
    if high - low >= step_cost:
        return low + step_cost
    return (low + high + math.sqrt(max(0.0, 2 * step_cost**2 - (high - low)**2))) / 2


def _neighbors(row: int, col: int, size: int) -> list[tuple[int, int]]:
    return [(r, c) for r, c in ((row - 1, col), (row + 1, col),
                                (row, col - 1), (row, col + 1))
            if 0 <= r < size and 0 <= c < size]


def _candidate(values: FloatArray, accepted: NDArray[np.bool_], row: int, col: int,
               step_cost: float) -> float:
    size = values.shape[0]
    horizontal = min((float(values[row, c]) for c in (col - 1, col + 1)
                      if 0 <= c < size and accepted[row, c]), default=math.inf)
    vertical = min((float(values[r, col]) for r in (row - 1, row + 1)
                    if 0 <= r < size and accepted[r, col]), default=math.inf)
    return upwind_value(horizontal, vertical, step_cost)


def solve_field(goal_radius: float, strength: float, requested_spacing: float,
                extent: float, alignment_multiple: int = 1) -> DistanceField:
    """March from an exactly aligned point goal on a finite square domain."""
    parameters = (goal_radius, strength, requested_spacing, extent)
    if not all(math.isfinite(value) for value in parameters):
        raise ValueError("Field parameters must be finite")
    if goal_radius < 0 or strength < 0 or requested_spacing <= 0 or extent <= goal_radius:
        raise ValueError("Require nonnegative radius/strength, positive spacing, extent > goal")
    if alignment_multiple < 1:
        raise ValueError("Alignment multiple must be positive")
    # Align both the centre and the goal rather than introducing a snapped source.
    goal_steps = max(alignment_multiple, math.ceil(goal_radius / (requested_spacing * alignment_multiple))
                     * alignment_multiple)
    spacing = goal_radius / goal_steps if goal_radius else requested_spacing
    half = math.ceil(extent / (spacing * alignment_multiple)) * alignment_multiple
    axis = np.arange(-half, half + 1, dtype=np.float64) * spacing
    size = len(axis)
    density = 1 + strength * np.exp(-(axis[:, None] ** 2 + axis[None, :] ** 2) / 2)
    values = np.full((size, size), np.inf, dtype=np.float64)
    accepted = np.zeros((size, size), dtype=np.bool_)
    source = (half, half + goal_steps if goal_radius else half)
    values[source] = 0
    queue = [(0.0, *source)]
    while queue:
        cost, row, col = heapq.heappop(queue)
        if accepted[row, col] or cost > values[row, col]:
            continue
        accepted[row, col] = True
        for r, c in _neighbors(row, col, size):
            if accepted[r, c]:
                continue
            candidate = _candidate(values, accepted, r, c, float(density[r, c]) * spacing)
            if candidate < values[r, c]:
                values[r, c] = candidate
                heapq.heappush(queue, (candidate, r, c))
    return DistanceField(axis, values, spacing, goal_radius, strength)


def sample_field(field: DistanceField, x: FloatArray, y: FloatArray) -> FloatArray:
    """Interpolate only inside the solved square; never clamp outside queries."""
    if x.shape != y.shape or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("Sample coordinates must have matching shapes and finite values")
    if np.any(np.maximum(np.abs(x), np.abs(y)) > field.axis[-1] + 1e-12):
        raise ValueError("Sample lies outside the solved domain")
    indices = np.array([(y - field.axis[0]) / field.spacing,
                        (x - field.axis[0]) / field.spacing])
    return np.asarray(map_coordinates(field.values, indices, order=1, mode="nearest"),
                      dtype=np.float64)


def polar_table(field: DistanceField, radii: FloatArray, cosines: FloatArray) -> FloatArray:
    x = radii[:, None] * cosines[None, :]
    y = radii[:, None] * np.sqrt(np.maximum(0, 1 - cosines[None, :] ** 2))
    return sample_field(field, x, y)


def radial_cost(first: float, second: float, strength: float) -> float:
    """Exact cost between points on the same radial ray."""
    return abs(second - first + strength * math.sqrt(math.pi / 2)
               * (math.erf(second / math.sqrt(2)) - math.erf(first / math.sqrt(2))))


def trace_path(field: DistanceField, start: tuple[float, float]) -> FloatArray:
    """Trace a diagnostic descent curve; not a certified optimal path."""
    gy, gx = np.gradient(field.values, field.spacing)
    point = np.array(start, dtype=np.float64)
    goal = np.array([field.goal_radius, 0.0])
    path = [point.copy()]
    for _ in range(int(20 * field.axis[-1] / field.spacing)):
        if np.linalg.norm(point - goal) <= 2 * field.spacing:
            path.append(goal)
            break
        index = ((point - field.axis[0]) / field.spacing)[::-1, None]
        gradient = np.array([map_coordinates(component, index, order=1)[0]
                             for component in (gx, gy)])
        norm = float(np.linalg.norm(gradient))
        if norm < 1e-12:
            break
        point = point - 0.4 * field.spacing * gradient / norm
        if np.max(np.abs(point)) > field.axis[-1]:
            break
        path.append(point.copy())
    return np.asarray(path)
