"""Read identity-checked landmark artifacts and attach bounded rows for experiments."""

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from time import monotonic
from typing import cast

import numpy as np
from numpy.typing import NDArray

from runmap.routing.deadlines import check_deadline
from runmap.routing.landmark_preparation import MODEL, file_sha256, source_identity
from runmap.routing.numeric_search import LoadedNumericGraph


DEFAULT_WORKING_BYTES = 512 * 1024**2


@dataclass(frozen=True)
class LandmarkArtifact:
    node_ids: NDArray[np.int64]
    distances: NDArray[np.float32]
    errors: NDArray[np.float64]
    manifest: dict[str, object]


def open_landmarks(directory: Path, numeric: sqlite3.Connection) -> LandmarkArtifact:
    """Verify immutable files once, then map them without decoding full tables."""
    manifest = cast(dict[str, object], json.loads((directory / "manifest.json").read_text()))
    if manifest.get("model") != MODEL or manifest.get("source_identity") != source_identity(numeric):
        raise ValueError("Landmark source or model identity mismatch")
    files = cast(dict[str, dict[str, str | int]], manifest["files"])
    for name in ("node-ids.npy", "distances.npy"):
        path = directory / name
        if path.stat().st_size != files[name]["bytes"] or file_sha256(path) != files[name]["sha256"]:
            raise ValueError("Landmark file checksum or size mismatch")
    ids = np.load(directory / "node-ids.npy", mmap_mode="r", allow_pickle=False)
    distances = np.load(directory / "distances.npy", mmap_mode="r", allow_pickle=False)
    errors = np.asarray(manifest["preparation_error"], dtype=np.float64)
    count, nodes = manifest["count"], manifest["node_count"]
    if (type(count) is not int or not 1 <= count <= 32 or type(nodes) is not int or nodes < 1
            or ids.dtype != np.dtype("<i8") or ids.shape != (nodes,)
            or np.any(ids < 0) or np.any(ids[1:] <= ids[:-1])
            or distances.dtype != np.dtype("<f4") or distances.shape != (nodes, count, 2)
            or errors.shape != (count, 2) or not np.isfinite(errors).all() or np.any(errors < 0)):
        raise ValueError("Invalid landmark manifest or array shape")
    return LandmarkArtifact(ids, distances, errors, manifest)


def attach_landmarks(graph: LoadedNumericGraph, artifact: LandmarkArtifact, count: int, *,
                     max_bytes: int = DEFAULT_WORKING_BYTES, deadline: float | None = None) -> int:
    """Attach a nested prefix to a graph from the artifact's validated generation."""
    check_deadline(deadline)
    if not 0 <= count <= artifact.distances.shape[1]:
        raise ValueError("Landmark subset exceeds the prepared count")
    if count == 0:
        graph.native.set_landmarks()
        return 0
    nodes = graph.native.landmark_row_count
    size = nodes * count * 8
    # Selection array, serialized bytes, native copy, IDs and searchsorted indices.
    transient = 3 * size + nodes * 16 + count * 16 + 256
    if transient > max_bytes:
        raise ValueError("Landmark attachment exceeds its working-memory budget")
    ids = np.frombuffer(graph.native.landmark_node_ids(), dtype="<i8")
    positions = np.searchsorted(artifact.node_ids, ids)
    if np.any(positions >= len(artifact.node_ids)) or not np.array_equal(artifact.node_ids[positions], ids):
        raise ValueError("Loaded graph contains nodes absent from landmark tables")
    rows = artifact.distances[positions, :count, :]
    check_deadline(deadline)
    graph.native.set_landmarks(rows.tobytes(order="C"), count=count,
        errors=artifact.errors[:count].reshape(-1).tolist(),
        timeout_seconds=None if deadline is None else max(0.0, deadline - monotonic()))
    check_deadline(deadline)
    return size + count * 16
