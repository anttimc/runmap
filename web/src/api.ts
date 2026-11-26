/** HTTP transport, cancellation, and server error handling for map features. */
import type {
  RouteProfile,
  Traversal,
  Location,
  MapConfig,
  PathConfig,
  PathPolicy,
  PreferenceLevel,
  RunResponse,
  RunMode,
  SnapshotResponse,
  Snap,
  ShellMethod,
  ShellResponse,
} from "./api-types";

interface UnavailablePathConfig {
  status: "unavailable" | "failed";
  message: string;
}

interface SnapshotRequest extends PathPolicy {
  dataset_id: string;
  longitude: number;
  latitude: number;
  budget_km: number;
}

interface RunRequest extends PathPolicy {
  mode: RunMode;
  dataset_id: string;
  home: { longitude: number; latitude: number };
  turnaround: { longitude: number; latitude: number };
  settings: { avoidance_ratio: number; centre_enabled: boolean };
  preferences: {
    hills: PreferenceLevel;
    signals?: PreferenceLevel;
    environment_greenery?: PreferenceLevel;
    environment_water?: PreferenceLevel;
    environment_traffic?: PreferenceLevel;
    environment_wetland?: PreferenceLevel;
  };
}

async function errorMessage(response: Response): Promise<string> {
  if (response.status === 409) return "Dataset changed — reload the map.";
  const fallback = `Request failed (${response.status}).`;
  try {
    const body: unknown = await response.json();
    if (
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof body.detail === "string"
    ) {
      return body.detail;
    }
  } catch {
    // A proxy or server failure need not return JSON.
  }
  return fallback;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return (await response.json()) as T;
}

function postJson<T>(
  url: string,
  body: SnapshotRequest | RunRequest | { dataset_id: string; legs: Traversal[][] },
  signal: AbortSignal,
  headers: Record<string, string> = {},
): Promise<T> {
  return requestJson<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    signal,
    body: JSON.stringify(body),
  });
}

export function loadMapConfig(): Promise<MapConfig> {
  return requestJson("/api/config");
}

export function loadPathConfig(): Promise<PathConfig | UnavailablePathConfig> {
  return requestJson("/api/paths/config");
}

export function loadRouteProfile(
  datasetId: string,
  legs: Traversal[][],
  signal: AbortSignal,
): Promise<RouteProfile> {
  return postJson("/api/paths/run/profile", { dataset_id: datasetId, legs }, signal);
}

export function prepareSnapshot(
  body: SnapshotRequest,
  signal: AbortSignal,
): Promise<SnapshotResponse> {
  return postJson("/api/paths/snapshots", body, signal);
}

export function loadDistanceShells(
  datasetId: string,
  snapshotId: string,
  method: ShellMethod,
  signal: AbortSignal,
  subtractStraightLine = false,
  smoothingM = 25,
  extraTravelPercentage = false,
): Promise<ShellResponse> {
  const parameters = new URLSearchParams({ dataset_id: datasetId, method });
  parameters.set("subtract_straight_line", String(subtractStraightLine));
  parameters.set("smoothing_m", String(smoothingM));
  parameters.set("extra_travel_percentage", String(extraTravelPercentage));
  return requestJson(
    `/api/paths/snapshots/${encodeURIComponent(snapshotId)}/shells?${parameters}`,
    { signal },
  );
}

export async function snapEndpoint(
  datasetId: string,
  location: Location,
  policy: Readonly<PathPolicy>,
  signal: AbortSignal,
): Promise<Snap | null> {
  const parameters = new URLSearchParams({
    dataset_id: datasetId,
    longitude: String(location[0]),
    latitude: String(location[1]),
    surface: policy.surface,
    avoid_stairs: String(policy.avoid_stairs),
    radius_m: String(policy.radius_m),
  });
  const result = await requestJson<{ snap: Snap | null }>(`/api/paths/snap?${parameters}`, {
    signal,
  });
  return result.snap;
}

const runSession = Array.from(crypto.getRandomValues(new Uint32Array(4)), (value) =>
  value.toString(16).padStart(8, "0"),
).join("");
let runRevision = 0;

export function requestRun(body: RunRequest, signal: AbortSignal): Promise<RunResponse> {
  return postJson("/api/paths/run", body, signal, {
    "X-Runmap-Session": runSession,
    "X-Runmap-Revision": String(++runRevision),
  });
}

export interface TurnaroundRegion extends GeoJSON.FeatureCollection {
  dataset_id: string;
  snapshot_id: string;
  target_m: number;
  width: number;
  model: "cubic-extra-v1";
  uncertainty: {
    method: "held-start-residual-v1";
    nominal_mass: number;
    residual_per_separation: [number, number];
    sampled_separation_m: [number, number];
    independently_calibrated: boolean;
  };
}

export function loadTurnaroundRegion(
  datasetId: string,
  snapshotId: string,
  targetM: number,
  width: number,
  signal: AbortSignal,
): Promise<TurnaroundRegion> {
  const parameters = new URLSearchParams({
    dataset_id: datasetId,
    target_m: String(targetM),
    width: String(width),
  });
  return requestJson(
    `/api/paths/snapshots/${encodeURIComponent(snapshotId)}/turnaround?${parameters}`,
    { signal },
  );
}
