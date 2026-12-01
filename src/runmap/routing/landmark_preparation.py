"""Prepare a policy-relaxed directed distance graph and nested landmark tables."""

from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import mkdtemp
from time import perf_counter

import numpy as np
import scipy
from numpy.typing import NDArray
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra

from runmap.paths.numeric_database import open_numeric_database, read_numeric_payload
from runmap.paths.numeric_format import decode_numeric_chunk


MAX_LANDMARKS = 32
MODEL = "directed-relaxed-distance-f32-v1"


@dataclass(frozen=True)
class RelaxedGraph:
    node_ids: NDArray[np.int64]
    directed: csr_matrix
    placement: csr_matrix


def source_identity(connection: sqlite3.Connection) -> str:
    """Bind tables to the exact topology generation, including preparation metadata."""
    digest = hashlib.sha256()
    for query in ("SELECT key, value FROM metadata ORDER BY key",
                  "SELECT number, sha256, byte_size FROM numeric_chunks ORDER BY number"):
        for row in connection.execute(query):
            digest.update(json.dumps(row, separators=(",", ":")).encode() + b"\n")
    return digest.hexdigest()


def _minimum_graph(nodes: int, sources: NDArray[np.int64], targets: NDArray[np.int64],
                   costs: NDArray[np.float64]) -> csr_matrix:
    order = np.lexsort((targets, sources))
    sources, targets, costs = sources[order], targets[order], costs[order]
    starts = np.flatnonzero(np.r_[True, (sources[1:] != sources[:-1]) | (targets[1:] != targets[:-1])])
    return csr_matrix((np.minimum.reduceat(costs, starts), (sources[starts], targets[starts])),
                      shape=(nodes, nodes))


def relaxed_graph(connection: sqlite3.Connection) -> RelaxedGraph:
    """Ignore access restrictions and retain the cheapest parallel directed arc."""
    nodes: list[NDArray[np.int64]] = []
    ends: list[NDArray[np.int64]] = []
    lengths: list[NDArray[np.float64]] = []
    for (number,) in connection.execute("SELECT number FROM numeric_chunks ORDER BY number"):
        stored = read_numeric_payload(connection, number, verify_checksums=True)
        chunk = decode_numeric_chunk(stored.payload)
        arrays = chunk.arrays
        ids = np.asarray(arrays["node_ids"], dtype=np.int64)
        arcs = np.asarray(arrays["arc_nodes"], dtype=np.int64)
        segments = np.asarray(arrays["arc_segments"], dtype=np.int64)
        costs = np.asarray(arrays["arc_lengths"], dtype=np.float64)
        if not np.isfinite(costs).all() or np.any(costs < 0):
            raise ValueError("Invalid relaxed arc costs")
        # Endpoint splitting uses one canonical length per segment. Relax the tiny
        # permitted directional length discrepancy too, so every split stays safe.
        minimum = np.full(chunk.counts.segments, np.inf)
        np.minimum.at(minimum, segments, costs)
        nodes.append(ids.copy())
        ends.append(ids[arcs])
        lengths.append(minimum[segments])
    if not nodes or not any(len(row) for row in ends):
        raise ValueError("Landmarks require a nonempty routing graph")
    ids = np.unique(np.concatenate(nodes))
    endpoints = np.searchsorted(ids, np.concatenate(ends))
    costs = np.concatenate(lengths)
    sources, targets = endpoints[:, 0], endpoints[:, 1]
    directed = _minimum_graph(len(ids), sources, targets, costs)
    placement = _minimum_graph(len(ids), np.r_[sources, targets], np.r_[targets, sources], np.r_[costs, costs])
    return RelaxedGraph(ids, directed, placement)


def _candidate_mask(graph: RelaxedGraph) -> NDArray[np.bool_]:
    count, labels = connected_components(graph.placement, directed=False)
    sizes = np.bincount(labels, minlength=count)
    # Spend the initial budget on the main weak component; others use geometry.
    return labels == int(np.argmax(sizes))


def _next_landmark(nearest: NDArray[np.float64], candidates: NDArray[np.bool_]) -> int:
    return int(np.argmax(np.where(candidates, nearest, -np.inf)))


def _preparation_error(distances: NDArray[np.float64], nodes: int) -> float:
    finite = distances[np.isfinite(distances)]
    if not len(finite):
        return 0.0
    # A simple nonnegative shortest path has at most N-1 additions. Enlarge the
    # standard gamma_N error bound for the minimum over rounded path sums.
    neps = nodes * np.finfo(np.float64).eps
    if neps >= .01:
        raise ValueError("Graph exceeds the supported preprocessing error bound")
    return float(np.nextafter(4 * neps / (1 - neps) * max(float(finite.max()), 1.0), np.inf))


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _write_tables(graph: RelaxedGraph, staging: Path, maximum: int) -> tuple[list[int], list[list[float]]]:
    candidates = _candidate_mask(graph)
    count = min(maximum, int(candidates.sum()))
    tables = np.lib.format.open_memmap(staging / "distances.npy", mode="w+", dtype="<f4",
                                      shape=(len(graph.node_ids), count, 2))
    nearest = np.full(len(graph.node_ids), np.inf)
    chosen: list[int] = []
    errors: list[list[float]] = []
    seed = int(np.flatnonzero(candidates)[0])
    initial = dijkstra(graph.placement, indices=seed, directed=True)
    current = _next_landmark(initial, candidates)
    reverse = graph.directed.transpose().tocsr()
    for index in range(count):
        chosen.append(current)
        row_errors: list[float] = []
        for direction, network in enumerate((graph.directed, reverse)):
            distances = dijkstra(network, indices=current, directed=True)
            if np.any(np.isfinite(distances) & (distances > np.finfo(np.float32).max / 2)):
                raise ValueError("Landmark distances exceed float32 encoding range")
            tables[:, index, direction] = distances
            row_errors.append(_preparation_error(distances, len(graph.node_ids)))
        errors.append(row_errors)
        spread = dijkstra(graph.placement, indices=current, directed=True)
        np.minimum(nearest, spread, out=nearest)
        candidates[current] = False
        current = _next_landmark(nearest, candidates)
    tables.flush()
    del tables
    return chosen, errors


def prepare_landmarks(numeric: Path, destination: Path, *, maximum: int = MAX_LANDMARKS) -> dict[str, object]:
    """Publish immutable float32 tables atomically without modifying routing data."""
    if not 1 <= maximum <= MAX_LANDMARKS:
        raise ValueError("Landmark count must be between 1 and 32")
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(mkdtemp(prefix="landmarks-", dir=destination.parent))
    started = perf_counter()
    try:
        with closing(open_numeric_database(numeric)) as connection:
            connection.execute("BEGIN")
            identity = source_identity(connection)
            graph = relaxed_graph(connection)
        chosen, errors = _write_tables(graph, staging, maximum)
        count = len(chosen)
        np.save(staging / "node-ids.npy", graph.node_ids.astype("<i8", copy=False), allow_pickle=False)
        manifest: dict[str, object] = dict(model=MODEL, source_identity=identity, count=count,
            node_count=len(graph.node_ids), landmark_node_ids=graph.node_ids[chosen].tolist(),
            preparation_error=errors, selection="farthest-undirected-main-weak-component-v1",
            preparation_seconds=perf_counter() - started,
            numpy_version=np.__version__, scipy_version=scipy.__version__,
            files={name: dict(sha256=file_sha256(staging / name), bytes=(staging / name).stat().st_size)
                   for name in ("node-ids.npy", "distances.npy")})
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n")
        if destination.exists():
            raise FileExistsError(destination)
        os.rename(staging, destination)
        return manifest
    finally:
        if staging.exists():
            shutil.rmtree(staging)
