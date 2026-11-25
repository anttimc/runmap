/** Measure real planner requests from changed controls through MapLibre route rendering. */
import fs from "node:fs";
import path from "node:path";

const [scenarioPath, outputPath, repeatArgument = "10"] = process.argv.slice(2);
if (!scenarioPath || !outputPath) {
  throw new Error("Usage: node web/scripts/benchmark-routing.mjs SCENARIOS OUTPUT [REPEATS]");
}
const scenarios = JSON.parse(fs.readFileSync(scenarioPath, "utf8"));
const repeats = Number(repeatArgument);
if (!Number.isInteger(repeats) || repeats < 1 || !scenarios.length) {
  throw new Error("Positive repeats and nonempty scenarios are required");
}
const debuggerOrigin = `http://127.0.0.1:${process.env.RUNMAP_DEBUG_PORT ?? 9234}`;
const origin = process.env.RUNMAP_WEB_ORIGIN ?? "http://127.0.0.1:5173";
const tab = await (await fetch(`${debuggerOrigin}/json/new?about:blank`, { method: "PUT" })).json();
const socket = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((resolve) => socket.addEventListener("open", resolve));
const pending = new Map();
let sequence = 0;
const report = {
  measured_at: new Date().toISOString(),
  origin,
  repeats,
  samples: [],
  conditions: {
    viewport: [1440, 1000],
    concurrency: 1,
    network: "loopback, no throttling",
    boundary:
      "Control edit, immediate explicit Generate, real HTTP/JSON, route source loaded and rendered",
    exclusions:
      "Human delay before Generate, intermediate pins (unimplemented), physical screen scanout",
    os_cache: "uncontrolled",
    api_cache: "retained; restart API for process-cold measurements",
    renderer: "headless Chrome; record launch flags alongside report",
  },
  errors: [],
  complete: false,
};

function call(method, params = {}) {
  const id = ++sequence;
  const result = new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  socket.send(JSON.stringify({ id, method, params }));
  return result;
}

socket.addEventListener("message", async ({ data }) => {
  const message = JSON.parse(data);
  if (message.id) {
    const task = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) task.reject(new Error(message.error.message));
    else task.resolve(message.result);
  } else if (message.method === "Runtime.exceptionThrown") {
    report.errors.push(message.params.exceptionDetails);
  } else if (message.method === "Fetch.requestPaused") {
    try {
      const { requestId } = message.params;
      const response = await call("Fetch.getResponseBody", { requestId });
      const source = response.base64Encoded
        ? Buffer.from(response.body, "base64").toString()
        : response.body;
      await call("Fetch.fulfillRequest", {
        requestId,
        responseCode: 200,
        responseHeaders: [{ name: "Content-Type", value: "text/javascript" }],
        body: Buffer.from(
          source + '\nObject.defineProperty(window, "__map", {get: () => map});',
        ).toString("base64"),
      });
    } catch (error) {
      report.errors.push(String(error));
    }
  }
});

async function evaluate(expression) {
  const result = await call("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}

async function ready() {
  for (let attempt = 0; attempt < 300; attempt++) {
    if (await evaluate("window.__map && !document.getElementById('plan-mode').disabled")) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("Planner startup timed out");
}

// Executed in the page: no route responses or planner operations are mocked.
async function measureInPage(scenario) {
  const control = (id) => document.getElementById(id);
  const map = window.__map;
  const started = performance.now();
  const timings = {};
  const originalFetch = window.fetch;
  let requestBody;
  let responseBody;
  let responseStatus;
  window.fetch = async (input, options) => {
    if (!String(input).endsWith("/api/paths/run")) return originalFetch(input, options);
    requestBody = JSON.parse(options.body);
    timings.submit_ms = performance.now() - started;
    const response = await originalFetch(input, options);
    timings.headers_ms = performance.now() - started;
    responseStatus = response.status;
    const originalJson = response.json.bind(response);
    response.json = async () => {
      responseBody = await originalJson();
      timings.json_ms = performance.now() - started;
      return responseBody;
    };
    return response;
  };
  const selectPoint = (id, point) => {
    if (control(id).getAttribute("aria-pressed") !== "true") control(id).click();
    const [lng, lat] = point;
    map.fire("click", {
      lngLat: { lng, lat },
      point: map.project(point),
      originalEvent: new MouseEvent("click"),
    });
  };
  const setLevel = (id, value) => {
    const input = control(id);
    const index = JSON.parse(input.dataset.levels).indexOf(value);
    if (index < 0) throw new Error(`Unsupported ${id}: ${value}`);
    input.value = String(index);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };
  let timer;
  let sourceLoaded = false;
  const source = (event) => {
    if (event.sourceId === "run-geometry" && event.isSourceLoaded && timings.json_ms !== undefined)
      sourceLoaded = true;
  };
  let render;
  try {
    const previous = window.__routingBenchmarkLast;
    if (JSON.stringify(previous?.home) !== JSON.stringify(scenario.home))
      selectPoint("run-home", scenario.home);
    if (JSON.stringify(previous?.turnaround) !== JSON.stringify(scenario.turnaround))
      selectPoint("run-turnaround", scenario.turnaround);
    window.__routingBenchmarkLast = scenario;
    control("run-avoidance").value = String(scenario.settings?.avoidance_ratio ?? 0.18);
    control("run-avoidance").dispatchEvent(new Event("input", { bubbles: true }));
    for (const key of [
      "hills",
      "signals",
      "environment_greenery",
      "environment_water",
      "environment_traffic",
      "environment_wetland",
    ]) {
      setLevel(`run-${key}`, scenario.preferences?.[key] ?? "off");
    }
    const rendered = new Promise((resolve, reject) => {
      timer = setTimeout(
        () => reject(new Error(`Route render timed out: ${control("run-status").textContent}`)),
        45000,
      );
      render = () => {
        if (!sourceLoaded || control("run-generate").getAttribute("aria-busy") === "true") return;
        const features = map.getSource("run-geometry").serialize().data.features;
        const route = features.find((feature) => feature.properties.kind === "route");
        if (!route || control("run-status").textContent !== "Run ready.") return;
        const visible = map.queryRenderedFeatures({ layers: ["run-route"] }).length;
        if (!visible) return;
        resolve({
          ...timings,
          visible_ms: performance.now() - started,
          rendered_features: visible,
          route_points: route.geometry.coordinates.length,
        });
      };
      map.on("sourcedata", source);
      map.on("render", render);
    });
    control("run-generate").click();
    const result = await rendered;
    const canonical = { ...responseBody };
    delete canonical.elapsed_s;
    const digest = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(JSON.stringify(canonical)),
    );
    const responseSha256 = Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    return {
      ...result,
      request: requestBody,
      http_status: responseStatus,
      status: responseBody.status,
      response_sha256: responseSha256,
      server_ms: responseBody.elapsed_s * 1000,
      distances_m: responseBody.candidates.map((c) => c.distance_m),
      decoded_response_bytes: new TextEncoder().encode(JSON.stringify(responseBody)).length,
      ui_status: control("run-status").textContent,
    };
  } finally {
    clearTimeout(timer);
    map.off("sourcedata", source);
    if (render) map.off("render", render);
    window.fetch = originalFetch;
  }
}

function save() {
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  fs.writeFileSync(outputPath, JSON.stringify(report, null, 2) + "\n");
}

try {
  await call("Page.enable");
  await call("Runtime.enable");
  report.browser = await call("Browser.getVersion");
  await call("Emulation.setDeviceMetricsOverride", {
    width: 1440,
    height: 1000,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await call("Fetch.enable", {
    patterns: [{ urlPattern: "*/src/main.ts*", requestStage: "Response" }],
  });
  await call("Page.navigate", { url: origin });
  await ready();
  await evaluate(`(() => {
    const manual = document.getElementById('run-target-manual'); manual.checked = true; manual.dispatchEvent(new Event('change'));
    const mode = document.getElementById('plan-mode'); mode.value = 'round_trip'; mode.dispatchEvent(new Event('change'));
    window.__map.fitBounds([${JSON.stringify(scenarios.flatMap((s) => [s.home, s.turnaround])).slice(1, -1)}].reduce((bounds, p) =>
      [[Math.min(bounds[0][0], p[0]), Math.min(bounds[0][1], p[1])], [Math.max(bounds[1][0], p[0]), Math.max(bounds[1][1], p[1])]], [[180,90],[-180,-90]]), {duration:0, padding:150});
  })()`);
  await evaluate(`new Promise((resolve, reject) => {
    const map = window.__map;
    const timer = setTimeout(() => reject(new Error('Initial viewport did not become idle')), 45000);
    const done = () => { clearTimeout(timer); resolve(); };
    if (map.loaded()) done(); else map.once('idle', done);
  })`);
  report.viewport_ready_ms = await evaluate("performance.now()");
  for (let pass = 0; pass <= repeats; pass++) {
    for (const scenario of scenarios) {
      const result = await evaluate(`(${measureInPage.toString()})(${JSON.stringify(scenario)})`);
      report.samples.push({ name: scenario.name, pass, ...result });
      save();
      console.log(`${pass} ${scenario.name}: ${result.visible_ms.toFixed(0)} ms`);
    }
  }
  report.complete = true;
} catch (error) {
  report.failure = String(error);
  throw error;
} finally {
  save();
  await call("Fetch.disable");
  socket.close();
  await fetch(`${debuggerOrigin}/json/close/${tab.id}`);
}
