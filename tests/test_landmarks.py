"""Directed ALT preserves shortest-path costs with float32 tables and split endpoints."""

from contextlib import closing
from dataclasses import replace
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from typing import cast

import numpy as np
from rasterio.warp import transform
from scipy.sparse.csgraph import dijkstra

from runmap.paths.database import export_network_database
from runmap.paths.numeric_database import export_numeric_database, open_numeric_database
from runmap.paths.environment_join import EnvironmentInterval
from runmap.environment_fields import EnvironmentValues, EnvironmentSupport
from runmap.routing.environment_costs import EnvironmentWeights
from runmap.routing.landmark_preparation import prepare_landmarks, relaxed_graph
from runmap.routing.landmarks import attach_landmarks, open_landmarks
from runmap.routing.numeric_search import NumericEndpoint, NumericShapeCosts, load_numeric_graph, numeric_shortest_path
from runmap.routing.run_types import RunSettings
from runmap.routing.types import GraphDocument
from runmap.routing.profiles import exploration_profile
import test_numeric_search
from test_routing import graph_document


class LandmarkFixtureTests(unittest.TestCase):
    setUp = test_numeric_search.NumericSearchTests.setUp
    _endpoint = test_numeric_search.NumericSearchTests._endpoint

    def prepare(self) -> None:
        self.directory = self.root / "landmarks"
        self.manifest = prepare_landmarks(self.numeric, self.directory)
        with closing(open_numeric_database(self.numeric)) as connection:
            self.artifact = open_landmarks(self.directory, connection)

    def test_directed_tables_subsets_partial_arcs_and_policies(self) -> None:
        self.prepare()
        endpoints = [self._endpoint(key) for key in self.nodes]
        endpoints += [NumericEndpoint(segment_id=segment, graph_offset_m=offset)
                      for key, segment in self.segments.items()
                      for offset in (0.0, 25.0000003, 75.0)]
        # Fixture segments are 100 m; test both directions, same-span splits,
        # blocked stairs and disconnected components, including zero-length legs.
        for avoid_stairs in (False, True):
            profile = exploration_profile(avoid_stairs=avoid_stairs)
            for start in endpoints:
                for end in endpoints:
                    self.graph.native.set_landmarks()
                    try:
                        expected = numeric_shortest_path(self.graph, start, end, profile=profile)
                    except ValueError:
                        continue
                    for count in (1, self.artifact.distances.shape[1]):
                        attach_landmarks(self.graph, self.artifact, count)
                        actual = numeric_shortest_path(self.graph, start, end, profile=profile)
                        if expected.cost is None:
                            self.assertIsNone(actual.cost)
                        else:
                            self.assertAlmostEqual(actual.cost, expected.cost, places=8)

    def test_additive_costs_signals_shape_and_shared_selection(self) -> None:
        self.prepare()
        segment = self.segments["sb"]
        self.graph.native.set_environment_intervals([(number, [EnvironmentInterval(str(number), 0, 100, 100,
            EnvironmentValues(.2, .1, .9, .4), EnvironmentSupport(1, 1))]) for number in self.segments.values()])
        self.graph.native.set_signals([(segment, 50.0, False, 3)], [])
        start, end = NumericEndpoint(segment_id=segment, graph_offset_m=12.3), self._endpoint("c")
        shape = NumericShapeCosts((375012.3, 6675000), (375200, 6675000), RunSettings(), True,
                                  used_spans=((segment, 20, 80),))
        for weight in (0.0, 6.0):
            self.graph.native.set_landmarks()
            expected = numeric_shortest_path(self.graph, start, end, hill_weight=weight, shape=shape,
                environment_weights=EnvironmentWeights(traffic=4), signal_weight=60)
            attach_landmarks(self.graph, self.artifact, self.artifact.distances.shape[1])
            selected = replace(self.graph, native=self.graph.native.reselect(self.graph.bounds))
            actual = numeric_shortest_path(selected, start, end, hill_weight=weight, shape=shape,
                environment_weights=EnvironmentWeights(traffic=4), signal_weight=60)
            self.assertAlmostEqual(actual.cost, expected.cost, places=7)

    def test_identity_checksums_budgets_deadlines_and_count_validation(self) -> None:
        self.prepare()
        for count in (-1, 33):
            with self.assertRaises(ValueError):
                attach_landmarks(self.graph, self.artifact, count)
        with self.assertRaisesRegex(ValueError, "budget"):
            attach_landmarks(self.graph, self.artifact, 1, max_bytes=1)
        with self.assertRaises(TimeoutError):
            attach_landmarks(self.graph, self.artifact, 1, deadline=monotonic() - 1)
        manifest_path = self.directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["source_identity"] = "different"
        manifest_path.write_text(json.dumps(manifest))
        with closing(open_numeric_database(self.numeric)) as connection:
            with self.assertRaisesRegex(ValueError, "identity"):
                open_landmarks(self.directory, connection)
            manifest_path.write_text(json.dumps(self.manifest))
            table = self.directory / "distances.npy"
            with table.open("r+b") as stream:
                stream.seek(-1, 2)
                stream.write(b"\xff")
            with self.assertRaisesRegex(ValueError, "checksum"):
                open_landmarks(self.directory, connection)
        with self.assertRaises(FileExistsError):
            prepare_landmarks(self.numeric, self.directory)


def _grid_graph() -> GraphDocument:
    grid = [(x, y) for y in range(7) for x in range(7)]
    longitude, latitude = transform("EPSG:3067", "EPSG:4326",
        [375000 + 100 * x for x, _ in grid], [6675000 + 100 * y for _, y in grid])
    nodes = [(f"{x}-{y}", lon, lat) for (x, y), lon, lat in zip(grid, longitude, latitude)]
    edges = [(f"{x}-{y}-{dx}-{dy}", f"{x}-{y}", f"{x+dx}-{y+dy}",
              100.000003 + ((x * 7 + y) % 3), 0, {"highway": "path"})
             for x, y in grid for dx, dy in ((1, 0), (0, 1)) if x + dx < 7 and y + dy < 7
             if not (x == 3 and dx and y != 1)]
    document = cast(GraphDocument, graph_document(nodes, edges, start="0-0"))
    # Make one direction unavailable on selected segments and retain the others.
    for segment in document["segments"][::4]:
        segment["backward"] = False
    document["arcs"] = [arc for arc in document["arcs"] if not (arc["id"].endswith(":b")
        and any(s["id"] == arc["segment_id"] and not s["backward"] for s in document["segments"]))]
    return document


class LandmarkGridTests(unittest.TestCase):
    def test_nested_8_16_32_and_rounded_tables_match_geometric_control(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, database, numeric = root / "graph.json", root / "network.sqlite", root / "numeric.sqlite"
            source.write_text(json.dumps(_grid_graph()))
            export_network_database(source, database)
            export_numeric_database(database, numeric)
            directory = root / "landmarks"
            manifest = prepare_landmarks(numeric, directory)
            self.assertEqual(manifest["count"], 32)
            with closing(open_numeric_database(numeric)) as connection:
                graph = load_numeric_graph(connection, (374000, 6674000, 377000, 6677000))
                artifact = open_landmarks(directory, connection)
                relaxed = relaxed_graph(connection)
                distances = dijkstra(relaxed.directed)
                chosen = np.searchsorted(artifact.node_ids, np.asarray(manifest["landmark_node_ids"]))
                self.assertTrue(np.allclose(artifact.distances[:, :, 0], distances[chosen].T, rtol=1e-6))
                self.assertTrue(np.allclose(artifact.distances[:, :, 1], distances[:, chosen], rtol=1e-6))
                smaller = root / "landmarks8"
                prepare_landmarks(numeric, smaller, maximum=8)
                prefix = open_landmarks(smaller, connection)
                np.testing.assert_array_equal(prefix.distances, artifact.distances[:, :8])
            pairs = [(0, 48), (1, 47), (7, 40), (28, 6), (33, 3), (48, 0)]
            expected = []
            for first, last in pairs:
                graph.native.set_landmarks()
                expected.append(numeric_shortest_path(graph, NumericEndpoint(node_id=int(artifact.node_ids[first])),
                    NumericEndpoint(node_id=int(artifact.node_ids[last]))))
            for count in (8, 16, 32):
                size = attach_landmarks(graph, artifact, count)
                self.assertGreaterEqual(graph.native.index_bytes, size)
                for (first, last), control in zip(pairs, expected):
                    actual = numeric_shortest_path(graph, NumericEndpoint(node_id=int(artifact.node_ids[first])),
                        NumericEndpoint(node_id=int(artifact.node_ids[last])))
                    self.assertTrue(math.isclose(actual.cost, control.cost, rel_tol=1e-10))
            attach_landmarks(graph, artifact, 0)


if __name__ == "__main__":
    unittest.main()
