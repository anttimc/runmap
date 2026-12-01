"""Conservative disk selection over stored segment and chunk envelopes."""

import math
from collections.abc import Sequence

from runmap.routing.types import Bounds, Point


DISK_BOX_SQL = """
    max(west - :cx, 0, :cx - east) * max(west - :cx, 0, :cx - east)
  + max(south - :cy, 0, :cy - north) * max(south - :cy, 0, :cy - north)
    <= :radius2
"""


def disk_parameters(bounds: Bounds) -> dict[str, float]:
    """Use a square envelope so a disk has one unambiguous radius."""
    west, south, east, north = bounds
    width, height = east - west, north - south
    if (not all(math.isfinite(v) for v in bounds) or width <= 0
            or not math.isclose(width, height, rel_tol=1e-12, abs_tol=1e-6)):
        raise ValueError("Circular selection requires finite square bounds")
    return dict(cx=(west + east) / 2, cy=(south + north) / 2, radius2=(width / 2)**2)


def expand_disk(bounds: Bounds, points: Sequence[Point]) -> Bounds:
    """Follow boundary pressure while retaining the previous disk and a buffer."""
    parameters = disk_parameters(bounds)
    x, y = parameters["cx"], parameters["cy"]
    radius = math.sqrt(parameters["radius2"])
    directions = [(a-x, b-y, math.hypot(a-x, b-y)) for a, b in points]
    directions = [(a/d, b/d) for a, b, d in directions if d > 0]
    if directions:
        # Opposing frontiers cancel; a single-sided frontier shifts by at most
        # a quarter radius, leaving growth on the opposite side as well.
        x += .25 * radius * math.fsum(a for a, _ in directions) / len(directions)
        y += .25 * radius * math.fsum(b for _, b in directions) / len(directions)
    radius *= 1.5
    return x-radius, y-radius, x+radius, y+radius
