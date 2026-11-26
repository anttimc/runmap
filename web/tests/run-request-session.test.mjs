/** Run edits share a page session while preserving the planner request body. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { requestRun } from "../src/api.ts";

test("run requests carry one session and increasing revisions", async () => {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return new Response("{}", { status: 200 });
  };
  try {
    const body = { dataset_id: "test", home: { longitude: 24, latitude: 60 } };
    const signal = new AbortController().signal;
    await requestRun(body, signal);
    await requestRun(body, signal);
    assert.equal(calls.length, 2);
    const first = calls[0].options.headers;
    const second = calls[1].options.headers;
    assert.match(first["X-Runmap-Session"], /^[a-f0-9]{32}$/);
    assert.equal(first["X-Runmap-Session"], second["X-Runmap-Session"]);
    assert.equal(Number(second["X-Runmap-Revision"]), Number(first["X-Runmap-Revision"]) + 1);
    for (const call of calls) {
      assert.equal(call.url, "/api/paths/run");
      assert.equal(call.options.signal, signal);
      assert.deepEqual(JSON.parse(call.options.body), body);
    }
  } finally {
    globalThis.fetch = original;
  }
});
