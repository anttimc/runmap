"""Benchmarks distinguish full requests from raw numeric-buffer access."""

from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
import tracemalloc
import unittest
from unittest.mock import patch

from rasterio.warp import transform

from runmap.api import sqlite_runs
from runmap import _routing_native
from runmap.api.runs import PreferencesRequest, SettingsRequest
from runmap.experiments.benchmark_numeric_chunks import probe_numeric_window
from runmap.experiments.benchmark_run_latency import measure_worker
from runmap.experiments.benchmark_native_routing import benchmark_native_routing
from runmap.experiments.benchmark_routing_edits import EditBenchmarkSettings, EditScenario, measure_edits
from runmap.experiments import benchmark_routing_edits
from runmap.paths.database import export_network_database, network_metadata, open_network_database, query_network
from runmap.experiments.prepare_routing_benchmark import prepare_control
from runmap.paths.numeric_database import export_numeric_database
from test_database_features import BOUNDS
from test_path_database import publish_fixture


class RoutingBenchmarkTests(unittest.TestCase):
    def test_coverage_control_preserves_source_samples_and_rebinds_identity(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database = root / "network.sqlite"
            export_network_database(source, database)
            bounds = (374500, 6674500, 375700, 6675500)
            control = root / "control"
            prepare_control(database, control, bounds)
            with closing(open_network_database(database)) as original, closing(
                    open_network_database(control / "network.sqlite")) as extracted:
                expected = query_network(original, bounds)
                actual = query_network(extracted, bounds)
                self.assertEqual(actual.graph, expected.graph)
                self.assertEqual(actual.measurements, expected.measurements)
                self.assertNotEqual(network_metadata(original).dataset_id, network_metadata(extracted).dataset_id)
            self.assertTrue((control / "numeric-routing-v2.sqlite").is_file())
            with self.assertRaises(FileExistsError):
                prepare_control(database, control, bounds)
            with self.assertRaises(ValueError):
                prepare_control(database, root / "empty", (375000, 6674500, 375000, 6675500))
            self.assertFalse((root / "empty").exists())

    def test_edit_sequence_preserves_results_and_disables_global_timers_for_concurrency(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database = root / "network.sqlite"
            export_network_database(source, database)
            export_numeric_database(database, root / "numeric-routing-v2.sqlite")
            lon, lat = transform("EPSG:3067", "EPSG:4326", [375025, 375075, 375080], [6675000]*3)
            first = EditScenario(name="baseline", home=(lon[0], lat[0]), turnaround=(lon[1], lat[1]),
                                 settings=SettingsRequest(avoidance_ratio=0))
            moved = EditScenario(name="moved", home=first.home, turnaround=(lon[2], lat[2]),
                                 preferences=PreferencesRequest(hills="high"))
            original_chunk = _routing_native.NumericChunk
            report = measure_edits(database, (first, moved), EditBenchmarkSettings(
                repeats=2, concurrency=2, concurrent_batches=3))
            self.assertIs(_routing_native.NumericChunk, original_chunk)
            self.assertEqual(report["first_pass"][0]["cache_before"]["total_bytes"], 0)
            self.assertGreater(report["first_pass"][0]["phase_calls"]["chunk_prepare"], 0)
            self.assertGreater(report["first_pass"][0]["phases_ms"]["chunk_access"], 0)
            self.assertLessEqual(report["final_cache"]["total_bytes"], report["cache_budget_bytes"])
            self.assertTrue(report["equivalent_to_first_pass"])
            self.assertEqual(len(report["concurrent_batches"]), 3)
            self.assertGreater(report["concurrent_requests_per_s"], 0)
            self.assertEqual(report["os_cache_state"], "uncontrolled")
            for name in ("baseline", "moved"):
                self.assertTrue(report["summaries"][name]["equivalent"])
                self.assertEqual(report["summaries"][name]["statuses"], ["complete"]*2)
                self.assertTrue(report["concurrent_summaries"][name]["equivalent"])
            for batch in report["concurrent_batches"]:
                for sample in batch:
                    self.assertIsNone(sample["cache_before"])
                    self.assertEqual(set(sample["phases_ms"]), {"json_serialization"})

    def test_edit_benchmark_rejects_unusable_measurement_conditions(self) -> None:
        scenario = EditScenario(name="baseline", home=(24.8, 60.2), turnaround=(24.81, 60.21))
        for settings in (EditBenchmarkSettings(timeout_s=float("nan")),
                         EditBenchmarkSettings(timeout_s=0),
                         EditBenchmarkSettings(concurrent_batches=1),
                         EditBenchmarkSettings(concurrency=2, concurrent_batches=-1)):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                measure_edits(Path("unused.sqlite"), (scenario,), settings)

    def test_edit_equivalence_includes_the_first_uncached_response(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database = root / "network.sqlite"
            export_network_database(source, database)
            export_numeric_database(database, root / "numeric-routing-v2.sqlite")
            lon, lat = transform("EPSG:3067", "EPSG:4326", [375025, 375075], [6675000]*2)
            scenario = EditScenario(name="baseline", home=(lon[0], lat[0]), turnaround=(lon[1], lat[1]))
            with patch.object(benchmark_routing_edits, "_measure_edit", side_effect=[
                dict(name="baseline", response_sha256="cold", elapsed_ms=1, phases_ms={}, status="complete"),
                dict(name="baseline", response_sha256="warm", elapsed_ms=1, phases_ms={}, status="complete"),
                dict(name="baseline", response_sha256="warm", elapsed_ms=1, phases_ms={}, status="complete"),
            ]):
                report = measure_edits(database, (scenario,), EditBenchmarkSettings(repeats=2))
            self.assertTrue(report["summaries"]["baseline"]["equivalent"])
            self.assertFalse(report["equivalent_to_first_pass"])

    def test_native_benchmark_compares_run_costs_and_labels_preparation(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database, numeric = root / "network.sqlite", root / "numeric.sqlite"
            export_network_database(source, database)
            export_numeric_database(database, numeric)
            lon, lat = transform("EPSG:3067", "EPSG:4326", [375025, 375075], [6675000, 6675000])
            report = benchmark_native_routing(database, numeric, BOUNDS,
                home=(lon[0], lat[0]), turnaround=(lon[1], lat[1]), repeats=2, compare_reference=True)
            self.assertTrue(report["deterministic"])
            self.assertTrue(report["comparison"]["equivalent_costs"])
            self.assertEqual(report["outcomes"], ("complete", "complete"))
            self.assertEqual(len(report["native_run_ms"]), 2)
            self.assertGreater(report["native_index_ms"], 0)
            self.assertGreater(report["distance_reached_nodes"], 0)

    def test_full_request_phases_preserve_results_and_restore_instrumented_functions(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database = root / "network.sqlite"
            export_network_database(source, database)
            lon, lat = transform("EPSG:3067", "EPSG:4326", [375025, 375075], [6675000, 6675000])
            original_snap = sqlite_runs._snap
            report = measure_worker(database, (lon[0], lat[0]), (lon[1], lat[1]), repeats=2)
            self.assertIs(sqlite_runs._snap, original_snap)
            self.assertTrue(report["equivalent"])
            self.assertEqual(report["first_request"]["status"], "complete")
            candidate = report["first_request"]["candidates"][0]
            self.assertAlmostEqual(candidate["distance_m"],
                                   candidate["outbound_distance_m"] + candidate["returning_distance_m"])
            self.assertGreater(candidate["expanded_nodes"], 0)
            self.assertEqual(report["first_request"]["phase_calls"]["snap"], 2)
            self.assertEqual(report["first_request"]["phase_calls"]["prepare"], 1)
            for phase in ("topology", "features", "index", "search", "render", "json_serialization"):
                self.assertIn(phase, report["first_request"]["phases_ms"])
            self.assertEqual(len(report["repeated_requests"]), 2)
            self.assertLessEqual(report["repeated_summary"]["p50_ms"], report["repeated_summary"]["p99_ms"])

    def test_full_request_benchmark_applies_explicit_limits(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database = root / "network.sqlite"
            export_network_database(source, database)
            lon, lat = transform("EPSG:3067", "EPSG:4326", [375025, 375075], [6675000, 6675000])
            report = measure_worker(database, (lon[0], lat[0]), (lon[1], lat[1]), repeats=1,
                                    limits=sqlite_runs.RunAreaLimits(max_segments=1, max_retries=0))
            self.assertEqual(report["max_segments"], 1)
            self.assertEqual(report["max_retries"], 0)
            for sample in [report["first_request"], *report["repeated_requests"]]:
                self.assertEqual(sample["status"], "area_limited")
                self.assertEqual(sample["search"]["area_limited_reason"], "maximum_segments")
                self.assertFalse(sample["candidates"])

    def test_numeric_probe_counts_exact_segments_and_separates_allocation_measurement(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, _, _ = publish_fixture(root)
            database, numeric = root / "network.sqlite", root / "numeric.sqlite"
            export_network_database(source, database)
            export_numeric_database(database, numeric)
            report = probe_numeric_window(numeric, BOUNDS, repeats=2, trace_allocations=True)
            self.assertFalse(tracemalloc.is_tracing())
            self.assertEqual(report["selected_segments"], 3)
            self.assertGreater(report["buffer_bytes"], 0)
            self.assertEqual(len(report["repeated_load_ms"]), 2)
            self.assertGreater(report["allocations"]["traced_peak_bytes"], 0)
            self.assertNotIn("search", report)
