"""Render metric comparisons of traced segments, routes, and loaded query windows."""

from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, cast
import json

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
from numpy.typing import NDArray

from runmap.routing.geometry import projected_points
from runmap.routing.types import Bounds, Segment

if TYPE_CHECKING:
    from runmap.experiments.gaussian_search_footprint import PolicyTrace

FloatArray = NDArray[np.float64]
Geometry = dict[int, FloatArray]
BASELINE = '#d97706'
GAUSSIAN = '#2563eb'
SHARED = '#b6bec8'
ROUTE = '#006b50'


def load_geometry(connection: sqlite3.Connection, ids: set[int]) -> Geometry:
    coordinates: list[tuple[float, float]] = []
    lengths: list[tuple[int, int]] = []
    numbers = sorted(ids)
    for offset in range(0, len(numbers), 800):
        batch = numbers[offset:offset + 800]
        placeholders = ','.join('?' for _ in batch)
        for number, payload in connection.execute(
                f'SELECT number, payload FROM segments WHERE number IN ({placeholders})', batch):
            segment = cast(Segment, json.loads(payload))
            points = [(float(p[0]), float(p[1])) for p in segment['geometry']]
            lengths.append((number, len(points)))
            coordinates.extend(points)
    if len(lengths) != len(ids):
        raise ValueError('Searched segment geometry is missing')
    points = np.asarray(projected_points(coordinates)) / 1000
    geometry: Geometry = {}
    offset = 0
    for number, length in lengths:
        geometry[number] = points[offset:offset + length]
        offset += length
    return geometry


def _lines(ax: Axes, ids: set[int], geometry: Geometry, color: str, width: float = .45) -> None:
    if ids:
        ax.add_collection(LineCollection([geometry[n] for n in sorted(ids)], colors=color,
                         linewidths=width, alpha=.85, rasterized=True, zorder=2))


def _window(ax: Axes, bounds: Bounds, label: str, expanded: bool) -> None:
    west, south, east, north = np.array(bounds) / 1000
    ax.add_patch(Rectangle((west, south), east-west, north-south, fill=False, linewidth=1.3,
                 linestyle='--' if expanded else '-', edgecolor='#475569', zorder=5))
    ax.text(west + .1, north - .12, label, fontsize=8, va='top', color='#334155',
            bbox=dict(facecolor='white', edgecolor='none', alpha=.85), zorder=6)


def _decorate(ax: Axes, bounds: Bounds) -> None:
    west, south, east, north = np.array(bounds) / 1000
    pad = (east-west) * .035
    ax.set_xlim(west-pad, east+pad)
    ax.set_ylim(south-pad, north+pad)
    ax.set_aspect('equal')
    ax.set(xlabel='EPSG:3067 easting (km)', ylabel='Northing (km)')
    ax.ticklabel_format(useOffset=False, style='plain')
    ax.grid(alpha=.12)
    ax.set_facecolor('#fafbfc')


def _route(ax: Axes, trace: 'PolicyTrace') -> None:
    for candidate in trace.response.candidates:
        for leg in candidate.legs:
            points = np.asarray(projected_points(leg.coordinates)) / 1000
            ax.plot(points[:, 0], points[:, 1], color=ROUTE, linewidth=1.5, zorder=4, alpha=.8)
    assert trace.response.home is not None and trace.response.turnaround is not None
    points = np.asarray(projected_points([(s.longitude, s.latitude)
        for s in (trace.response.home, trace.response.turnaround)])) / 1000
    ax.scatter(points[:, 0], points[:, 1], marker='o', s=30, facecolors='white',
               edgecolors='#111827', zorder=8)
    for point, label in zip(points, ['H', 'T']):
        ax.annotate(label, point, xytext=(5, 4), textcoords='offset points', weight='bold', zorder=8)


def plot_footprints(name: str, traces: tuple['PolicyTrace', 'PolicyTrace'], geometry: Geometry, output: Path,
                    *, initial_only: bool = False) -> None:
    from runmap.experiments.gaussian_search_footprint import segment_set

    rows = (True,) if initial_only else (True, False)
    fig, axes = plt.subplots(len(rows), 3, figsize=(18, 6.5 if initial_only else 12),
                             squeeze=False, constrained_layout=True)
    bottom = .075 if initial_only else .045
    fig.set_layout_engine('constrained', rect=(0, bottom, 1, 1-bottom))
    initial_bounds = traces[0].legs[0].bounds
    assert initial_bounds == traces[1].legs[0].bounds
    all_bounds = [leg.bounds for t in traces for leg in t.legs]
    final_bounds = (min(b[0] for b in all_bounds), min(b[1] for b in all_bounds),
                    max(b[2] for b in all_bounds), max(b[3] for b in all_bounds))
    for row, initial in enumerate(rows):
        sets = [segment_set(t, initial) for t in traces]
        limit = initial_bounds if initial else final_bounds
        label = 'Initial area' if initial else 'All area attempts'
        for col, (trace, ids, color) in enumerate(zip(traces, sets, (BASELINE, GAUSSIAN))):
            ax = axes[row, col]
            _lines(ax, ids, geometry, color)
            windows = list(dict.fromkeys(leg.bounds for leg in trace.legs))
            if initial:
                windows = windows[:1]
            for i, bounds in enumerate(windows):
                _window(ax, bounds, f'Area {i+1}', i > 0)
            _route(ax, trace)
            expanded = sum(leg.expanded for leg in trace.legs if not initial or leg.bounds == initial_bounds)
            ax.set_title(f'{"Baseline" if col == 0 else "Gaussian guidance"} · {label}\n'
                         f'{len(ids):,} segments · {expanded:,} expanded states', fontsize=11)
            _decorate(ax, limit)
        ax = axes[row, 2]
        _lines(ax, sets[0] & sets[1], geometry, SHARED)
        _lines(ax, sets[0] - sets[1], geometry, BASELINE, .6)
        _lines(ax, sets[1] - sets[0], geometry, GAUSSIAN, .6)
        _window(ax, initial_bounds, 'Initial area', False)
        ax.set_title(f'Footprint difference · {label}\n'
            f'{len(sets[0]-sets[1]):,} baseline only · {len(sets[1]-sets[0]):,} Gaussian only', fontsize=11)
        _decorate(ax, limit)
    retries = [t.response.search.retries for t in traces if t.response.search]
    fig.suptitle(f'{name.replace("_", " ").title()} — searched physical segments\n'
                 f'Area expansions: baseline {retries[0]}, Gaussian {retries[1]}', fontsize=16)
    handles = [Line2D([], [], color=color, lw=2, label=label) for color, label in
               [(BASELINE, 'Baseline examined'), (GAUSSIAN, 'Gaussian examined'),
                (SHARED, 'Examined by both (difference panels)'), (ROUTE, 'Final loop routes')]]
    fig.legend(handles=handles, loc='lower center', bbox_to_anchor=(.5, .005), ncol=4)
    suffix = '-initial' if initial_only else ''
    fig.savefig(output / f'{name}{suffix}.png', dpi=180)
    if not initial_only:
        fig.savefig(output / f'{name}.pdf', dpi=180)
    plt.close(fig)
