"""Prepare smaller coverage controls from the same network snapshot and terrain samples."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
from typing import cast

from runmap.paths.database import (
    export_network_database, network_metadata, open_network_database, query_network,
)
from runmap.paths.measurements import graph_digest
from runmap.paths.numeric_database import export_numeric_database
from runmap.routing.types import Bounds, GraphDocument, MeasurementDocument


def prepare_control(source: Path, destination: Path, bounds: Bounds) -> None:
    """Reprepare a true extract, including its new identity and source-boundary policy."""
    if destination.exists():
        raise FileExistsError(destination)
    if not (bounds[0] < bounds[2] and bounds[1] < bounds[3]):
        raise ValueError("Coverage controls require ordered bounds with positive area")
    with closing(open_network_database(source)) as connection:
        metadata = network_metadata(connection)
        if metadata.method is None:
            raise ValueError("Coverage controls require prepared terrain measurements")
        window = query_network(connection, bounds)
        if not window.graph["segments"]:
            raise ValueError("Coverage control has no segments")
        graph = cast(dict[str, object], json.loads(connection.execute(
            "SELECT value FROM metadata WHERE key='graph_metadata'").fetchone()[0]))
    graph.update(window.graph)
    graph.pop("measurements", None)
    graph.pop("summary", None)
    graph.pop("start_snap", None)
    graph["experiment"] = {"bounds_epsg3067": bounds}
    document = MeasurementDocument(schema_version=1, method=metadata.method,
        graph_digest=graph_digest(cast(GraphDocument, graph)), segments=window.measurements)
    payload = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
    checksum = hashlib.sha256(payload).hexdigest()
    graph["measurements"] = {"file": "measurements.json", "sha256": checksum}
    destination.mkdir(parents=True)
    (destination / "measurements.json").write_bytes(payload)
    graph_path = destination / "graph.json"
    graph_path.write_text(json.dumps(graph, separators=(",", ":"), allow_nan=False))
    (destination / "provenance.json").write_text(json.dumps(dict(
        source=str(source), source_dataset_id=metadata.dataset_id,
        source_feature_identity=metadata.feature_identity, bounds_epsg3067=bounds,
        segments=len(window.graph["segments"]), measurement_sha256=checksum,
        note="Same source records and terrain samples, re-prepared with extract boundaries. Compare interior routes; boundary policy and dataset identities intentionally differ."
    ), indent=2) + "\n")
    export_network_database(graph_path, destination / "network.sqlite")
    export_numeric_database(destination / "network.sqlite", destination / "numeric-routing-v2.sqlite")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--bounds", type=float, nargs=4, required=True, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    args = parser.parse_args()
    prepare_control(args.database, args.destination, cast(Bounds, tuple(args.bounds)))


if __name__ == "__main__":
    main()
