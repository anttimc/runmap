"""Measure ordered routing edits with explicit cache, input, and worker lifetimes."""

import argparse
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import platform
import resource
import sqlite3
from statistics import median
import subprocess
import sys
from threading import Barrier
from time import perf_counter
from typing import cast
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from runmap import _routing_native
from runmap.api.runs import EndpointRequest, PreferencesRequest, RunRequest, SettingsRequest
from runmap.api.sqlite_data import SQLitePathData
from runmap.api.sqlite_runs import RunAreaLimits
from runmap.experiments.benchmark_run_latency import PhaseTimes, _request_sample, _timed
from runmap.experiments.latency import latency_summary
from runmap.paths import routing_inputs


class EditScenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1)
    home: tuple[float, float]
    turnaround: tuple[float, float]
    preferences: PreferencesRequest = Field(default_factory=PreferencesRequest)
    settings: SettingsRequest = Field(default_factory=SettingsRequest)


@dataclass(frozen=True)
class EditBenchmarkSettings:
    cache_bytes: int = 128 * 1024**2
    repeats: int = 3
    timeout_s: float = 15
    environment_path: Path | None = None
    environment_raster_bundle: Path | None = None
    concurrency: int = 0
    concurrent_batches: int = 0
    os_cache_note: str = "uncontrolled"


def _request(data: SQLitePathData, scenario: EditScenario) -> RunRequest:
    return RunRequest(dataset_id=data.dataset_id,
        home=EndpointRequest(longitude=scenario.home[0], latitude=scenario.home[1]),
        turnaround=EndpointRequest(longitude=scenario.turnaround[0], latitude=scenario.turnaround[1]),
        preferences=scenario.preferences, settings=scenario.settings)


def _cache_state(data: SQLitePathData) -> dict[str, int]:
    if data.numeric is None:
        raise ValueError("Routing edit measurements require a matching numeric artifact")
    return dict(graphs=len(data.numeric.graphs), graph_bytes=data.numeric.resident_bytes,
                merged_indexes=len(data.numeric.chunk_store.indexes),
                merged_index_bytes=sum(index.size for index in data.numeric.chunk_store.indexes.values()),
                estimate_bytes=data.numeric.estimate_bytes,
                working_bytes=data.numeric.working_memory.resident_bytes,
                peak_working_bytes=data.numeric.working_memory.peak_bytes,
                working_budget_bytes=data.numeric.working_memory.capacity,
                chunks=len(data.numeric.chunk_store.chunks), chunk_bytes=data.numeric.chunk_store.resident_bytes,
                input_chunks=len(data.numeric.input_store.chunks) if data.numeric.input_store else 0,
                input_bytes=data.numeric.input_store.resident_bytes if data.numeric.input_store else 0,
                total_bytes=data.numeric.resident_bytes + data.numeric._shared_bytes())


def _peak_rss_bytes() -> int:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


def _measure_edit(data: SQLitePathData, scenario: EditScenario, settings: EditBenchmarkSettings, *,
                  instrument: bool = True) -> dict[str, object]:
    request = _request(data, scenario)
    before = _cache_state(data) if instrument else None
    sample = _request_sample(data, request, settings.timeout_s, instrument=instrument)
    return dict(name=scenario.name, request=request.model_dump(mode="json"),
                cache_before=before, cache_after=_cache_state(data) if instrument else None,
                process_peak_rss_bytes=_peak_rss_bytes(), **sample)


def _summarize(samples: list[dict[str, object]]) -> dict[str, object]:
    phases = [cast(dict[str, float], sample["phases_ms"]) for sample in samples]
    names = sorted({name for row in phases for name in row})
    return dict(**latency_summary([cast(float, sample["elapsed_ms"]) for sample in samples]),
                sample_count=len(samples), statuses=[sample["status"] for sample in samples],
                equivalent=len({cast(str, sample["response_sha256"]) for sample in samples}) == 1,
                median_phases_ms={name: median(row.get(name, 0) for row in phases) for name in names})


def _concurrent_samples(data: SQLitePathData, scenarios: tuple[EditScenario, ...],
                        settings: EditBenchmarkSettings) -> list[list[dict[str, object]]]:
    if settings.concurrency == 0:
        return []
    batches: list[list[dict[str, object]]] = []
    with ThreadPoolExecutor(max_workers=2) as workers:
        for _ in range(settings.concurrent_batches or settings.repeats):
            barrier = Barrier(2)

            def measure(scenario: EditScenario) -> dict[str, object]:
                barrier.wait(timeout=30)
                return _measure_edit(data, scenario, settings, instrument=False)

            # Global phase patches are deliberately absent while requests overlap.
            batches.append(list(workers.map(measure, (scenarios[0], scenarios[-1]))))
    return batches


def _open_data(database: Path, settings: EditBenchmarkSettings) -> tuple[SQLitePathData, float, dict[str, float]]:
    started = perf_counter()
    phases = PhaseTimes()
    with patch.object(routing_inputs, "packed_hill_identity", _timed(
            "packed_hill_identity", routing_inputs.packed_hill_identity, phases)), patch.object(
            routing_inputs, "input_identity", _timed("input_identity", routing_inputs.input_identity, phases)):
        data = SQLitePathData(database, numeric_cache_bytes=settings.cache_bytes,
                              environment_path=settings.environment_path,
                              environment_raster_bundle=settings.environment_raster_bundle)
    return data, (perf_counter() - started) * 1000, phases.milliseconds


def _runtime_metadata() -> dict[str, object]:
    root = Path(__file__).resolve().parents[3]
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    changes = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True)
    return dict(platform=platform.platform(), python=platform.python_version(), machine=platform.machine(),
                sqlite=sqlite3.sqlite_version, revision=revision.stdout.strip() if revision.returncode == 0 else None,
                working_tree=changes.stdout if changes.returncode == 0 else None,
                native_sha256=hashlib.sha256(Path(_routing_native.__file__).read_bytes()).hexdigest())


def measure_edits(database: Path, scenarios: tuple[EditScenario, ...],
                  settings: EditBenchmarkSettings = EditBenchmarkSettings()) -> dict[str, object]:
    if not scenarios or len({s.name for s in scenarios}) != len(scenarios):
        raise ValueError("Scenarios must be nonempty and uniquely named")
    if settings.repeats < 1 or settings.cache_bytes < 0 or settings.concurrency not in (0, 2):
        raise ValueError("Invalid edit benchmark settings")
    if (settings.concurrent_batches < 0 or (settings.concurrent_batches and not settings.concurrency)
            or not math.isfinite(settings.timeout_s) or settings.timeout_s <= 0):
        raise ValueError("Invalid concurrency or timeout settings")
    measured_at = datetime.now(timezone.utc).isoformat()
    data, startup_ms, startup_phases = _open_data(database, settings)
    with closing(data):
        first = [_measure_edit(data, scenario, settings) for scenario in scenarios]
        repeated = [[_measure_edit(data, scenario, settings) for scenario in scenarios]
                    for _ in range(settings.repeats)]
        concurrent_started = perf_counter()
        concurrent = _concurrent_samples(data, scenarios, settings)
        concurrent_elapsed_s = perf_counter() - concurrent_started if concurrent else 0
        summaries = {scenario.name: _summarize([row[index] for row in repeated])
                     for index, scenario in enumerate(scenarios)}
        concurrent_summaries = ({scenario.name: _summarize([row[index] for row in concurrent])
                                 for index, scenario in enumerate((scenarios[0], scenarios[-1]))}
                                if concurrent else {})
        baselines = {cast(str, sample["name"]): sample["response_sha256"] for sample in first}
        equivalent = all(sample["response_sha256"] == baselines[cast(str, sample["name"])]
                         for batch in [*repeated, *concurrent] for sample in batch)
        return dict(dataset_id=data.dataset_id, feature_identity=data.metadata.feature_identity,
                    measured_at=measured_at, **_runtime_metadata(),
                    application_cache_state="empty at first edit; retained between subsequent edits",
                    os_cache_state=settings.os_cache_note, equivalent_to_first_pass=equivalent,
                    startup_ms=startup_ms, cache_budget_bytes=settings.cache_bytes, final_cache=_cache_state(data),
                    startup_phases_ms=startup_phases,
                    environment_path=str(settings.environment_path) if settings.environment_path else None,
                    environment_raster_bundle=str(settings.environment_raster_bundle) if settings.environment_raster_bundle else None,
                    packed_input_identity=(json.loads(data.numeric.input_connection.execute(
                        "SELECT value FROM metadata WHERE key='identity'").fetchone()[0])
                        if data.numeric is not None and data.numeric.input_connection is not None else None),
                    limits=RunAreaLimits().__dict__, timeout_s=settings.timeout_s,
                    first_pass=first, repeated_passes=repeated, summaries=summaries,
                    concurrent_batches=concurrent, concurrent_summaries=concurrent_summaries,
                    concurrent_elapsed_s=concurrent_elapsed_s,
                    concurrent_requests_per_s=(sum(map(len, concurrent)) / concurrent_elapsed_s
                                               if concurrent else None),
                    peak_rss_bytes=_peak_rss_bytes(),
                    note="Fresh worker, serial ordered edits, then optional two-request batches. Only the first edit starts with empty application caches. See os_cache_state for the external storage procedure; this harness does not reset OS caches. Timings include JSON serialization; HTTP, browser rendering, and debounce are excluded. Phase timers are nested; concurrent requests disable global instrumentation. Percentiles from few samples are descriptive, not production acceptance.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--cache-mib", type=int, default=128)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout-s", type=float, default=15)
    parser.add_argument("--environment", type=Path)
    parser.add_argument("--environment-raster-bundle", type=Path)
    parser.add_argument("--concurrency", type=int, choices=(0, 2), default=0)
    parser.add_argument("--concurrent-batches", type=int, default=0,
                        help="Sustained paired batches; zero uses the serial repeat count")
    parser.add_argument("--os-cache-note", default="uncontrolled",
                        help="Describe an external cache procedure; this command does not reset OS caches")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.worker:
        forwarded = sys.argv[1:]
        completed = subprocess.run([sys.executable, "-m", __spec__.name, *forwarded, "--worker"],
                                   stdout=subprocess.PIPE, text=True, check=True)
        print(completed.stdout, end="")
        return
    scenarios = tuple(TypeAdapter(list[EditScenario]).validate_json(args.scenarios.read_text()))
    report = measure_edits(args.database, scenarios, EditBenchmarkSettings(
        cache_bytes=args.cache_mib * 1024**2, repeats=args.repeats, timeout_s=args.timeout_s,
        environment_path=args.environment, environment_raster_bundle=args.environment_raster_bundle,
        concurrency=args.concurrency, concurrent_batches=args.concurrent_batches, os_cache_note=args.os_cache_note))
    payload = json.dumps(report, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(payload)
    print(payload, end="")


if __name__ == "__main__":
    main()
