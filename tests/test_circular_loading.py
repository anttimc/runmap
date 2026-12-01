"""Disk loading preserves crossing segments, frontier retries, and cache isolation."""

from contextlib import closing
from dataclasses import replace
import math
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
import unittest
from unittest.mock import patch

import numpy as np
from rasterio.warp import transform

from runmap.api.runs import SettingsRequest
from runmap.api.sqlite_runs import (RunAreaLimits, _area_exceeded, default_run_limits,
                                    generate_database_run, initial_run_bounds)
from runmap.paths.database import count_network_segments, export_network_database
from runmap.paths.graph import write_graph_outputs
from runmap.paths.numeric_database import export_numeric_database, numeric_chunk_ids, open_numeric_database
from runmap.routing.numeric_search import load_numeric_graph
from runmap.routing.search_region import disk_parameters, expand_disk
from runmap.routing.types import GraphDocument
from test_measurements import enrich
import test_numeric_runs
from test_routing import graph_document
from test_sqlite_runs import detour_graph


class CircularLoadingTests(unittest.TestCase):
    def test_envelope_selection_agrees_with_native_and_keeps_crossings(self) -> None:
        points = [(-1000, 0), (1000, 0), (450, 450), (490, 490), (500, -10), (500, 10)]
        lon, lat = transform("EPSG:3067", "EPSG:4326",
                             [375500+x for x, _ in points], [6675500+y for _, y in points])
        nodes = [(str(i), x, y) for i, (x, y) in enumerate(zip(lon, lat))]
        tags = {"highway": "path", "surface": "asphalt"}
        edges = [(name, str(a), str(b), math.dist(points[a], points[b]), 0, tags)
                 for name, a, b in (("crossing", 0, 1), ("corner", 2, 3), ("tangent", 4, 5))]
        graph = cast(GraphDocument, graph_document(nodes, edges, start="0"))
        for segment in graph["segments"]:
            segment["osm_way_id"] = segment["id"]
        graph["summary"] = {}
        graph["experiment"] = {"bounds_epsg3067": [374000, 6674000, 377000, 6677000]}
        enrich(graph, lambda i, record: (.01, 90))
        bounds = (375000., 6675000., 376000., 6676000.)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = write_graph_outputs(graph, root)["graph"]
            reference, numeric = root / "network.sqlite", root / "numeric.sqlite"
            with patch("runmap.paths.graph_chunks.MAX_CHUNK_SEGMENTS", 1):
                export_network_database(source, reference)
            export_numeric_database(reference, numeric)
            with closing(open_numeric_database(numeric)) as connection:
                self.assertEqual(len(numeric_chunk_ids(connection, bounds)), 3)
                self.assertEqual(len(numeric_chunk_ids(connection, bounds, circular=True)), 2)
                disk = load_numeric_graph(connection, bounds, circular=True)
                square = load_numeric_graph(connection, bounds)
                ids = {key: n for n, key in connection.execute(
                    "SELECT number, external_id FROM identities WHERE kind='segment'")}
                selected = set(np.frombuffer(disk.native.selected_segment_ids(), dtype="<i8"))
                self.assertEqual(selected, {ids["crossing"], ids["tangent"]})
                self.assertEqual(disk.native.segment_count, 2)
                self.assertEqual(square.native.segment_count, 3)
                nodes = {key: n for n, key in connection.execute(
                    "SELECT number, external_id FROM identities WHERE kind='node'")}
                for actual, expected in zip(disk.native.node_points([nodes["0"], nodes["1"]]),
                                            [(374500., 6675500.), (376500., 6675500.)]):
                    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-6)
                with self.assertRaises(ValueError):
                    disk.native.node_points([nodes["2"]])
                changed = square.native.reselect(bounds, circular=True)
                self.assertEqual(set(np.frombuffer(changed.selected_segment_ids(), dtype="<i8")), selected)
                self.assertEqual(changed.reselect(bounds).segment_count, 3)
                with self.assertRaises(ValueError):
                    square.native.reselect((0., 0., 1., 2.), circular=True)
            with closing(sqlite3.connect(reference)) as connection:
                self.assertEqual(count_network_segments(connection, bounds, limit=10, circular=True), 2)

    def test_circle_area_and_initial_radius(self) -> None:
        bounds = initial_run_bounds([(0., 0.), (1000., 0.)], 1000, 2.2)
        self.assertAlmostEqual(math.sqrt(disk_parameters(bounds)["radius2"]), 1100)
        self.assertFalse(_area_exceeded(bounds, 4, circular=True))
        self.assertTrue(_area_exceeded(bounds, 4))
        for invalid in ((0., 0., 1., 2.), (0., 0., 0., 0.), (0., 0., math.inf, 1.)):
            with self.assertRaises(ValueError):
                disk_parameters(invalid)

    def test_expansion_follows_pressure_and_contains_the_previous_disk(self) -> None:
        bounds = (-100., -100., 100., 100.)
        for points, center in (([], (0., 0.)), ([(100., 0.)], (25., 0.)),
                               ([(100., 0.), (-100., 0.)], (0., 0.)),
                               ([(0., 10000.)], (0., 25.))):
            grown = disk_parameters(expand_disk(bounds, points))
            radius = math.sqrt(grown["radius2"])
            self.assertAlmostEqual(radius, 150)
            self.assertAlmostEqual(grown["cx"], center[0])
            self.assertAlmostEqual(grown["cy"], center[1])
            self.assertLessEqual(math.hypot(grown["cx"], grown["cy"]) + 100, radius)


class CircularRunTests(unittest.TestCase):
    setUp = test_numeric_runs.NumericRunTests.setUp
    publish = test_numeric_runs.NumericRunTests.publish
    options = test_numeric_runs.NumericRunTests.options

    def test_numeric_defaults_use_radius_1_1_and_one_gib_retention(self) -> None:
        data, _ = self.publish(detour_graph())
        response = generate_database_run(data, self.options(data, detour=True))
        self.assertEqual(response.status, "complete")
        assert data.numeric is not None and response.search is not None
        self.assertEqual(data.numeric.cache_bytes, 1024**3)
        first = response.search.attempts[0]
        self.assertTrue(first.circular)
        self.assertAlmostEqual(first.bounds_epsg3067[2]-first.bounds_epsg3067[0], 2200, places=4)
        self.assertEqual(default_run_limits(numeric=False), RunAreaLimits())

    def test_disk_retries_and_square_cache_remain_independent(self) -> None:
        data, _ = self.publish(detour_graph())
        options = self.options(data, detour=True).model_copy(update={
            "settings": SettingsRequest(avoidance_ratio=0)})
        square = generate_database_run(data, options, limits=RunAreaLimits())
        limits = RunAreaLimits(circular=True)
        disk = generate_database_run(data, options, limits=limits)
        repeated = generate_database_run(data, options, limits=limits)
        self.assertEqual(square.status, "complete")
        self.assertEqual(disk.status, "complete")
        self.assertEqual(repeated.status, "complete")
        assert disk.search is not None
        self.assertGreater(disk.search.retries, 0)
        self.assertTrue(all(attempt.circular for attempt in disk.search.attempts))
        first, second = [disk_parameters(a.bounds_epsg3067) for a in disk.search.attempts[:2]]
        self.assertGreater(second["cy"], first["cy"])
        for a, b in zip(disk.search.attempts, disk.search.attempts[1:]):
            old, new = disk_parameters(a.bounds_epsg3067), disk_parameters(b.bounds_epsg3067)
            old_radius, new_radius = math.sqrt(old["radius2"]), math.sqrt(new["radius2"])
            self.assertAlmostEqual(new_radius / old_radius, 1.5)
            self.assertLessEqual(math.dist((old["cx"], old["cy"]), (new["cx"], new["cy"]))
                                 + old_radius, new_radius)
        for a, b in zip(square.candidates, disk.candidates):
            for x, y in zip(a.legs, b.legs):
                self.assertAlmostEqual(x.cost, y.cost)
        self.assertEqual([c.legs for c in disk.candidates], [c.legs for c in repeated.candidates])
        limited = generate_database_run(data, options, limits=replace(limits, max_retries=0))
        self.assertEqual(limited.status, "area_limited")
