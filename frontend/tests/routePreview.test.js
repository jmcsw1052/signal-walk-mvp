import test from "node:test";
import assert from "node:assert/strict";
import {
  buildRouteMetrics,
  kakaoCoordinatesToLatLon,
  positionAtProgress,
  routePreviewDuration,
  transitionPreviewState,
} from "../src/routePreview.js";

test("Kakao GeoJSON [lon, lat] coordinates convert to map [lat, lon]", () => {
  assert.deepEqual(kakaoCoordinatesToLatLon([[126.98, 37.56], [126.99, 37.57]]), [
    [37.56, 126.98], [37.57, 126.99],
  ]);
  assert.deepEqual(kakaoCoordinatesToLatLon([[126.98, "bad"]]), []);
});

test("route metrics precompute cumulative distance and ignore duplicate adjacent points", () => {
  const metrics = buildRouteMetrics([
    [37.56, 126.98], [37.56, 126.98], [37.56, 126.981],
  ]);
  assert.ok(metrics);
  assert.equal(metrics.points.length, 2);
  assert.equal(metrics.cumulativeMeters[0], 0);
  assert.ok(metrics.totalMeters > 80 && metrics.totalMeters < 100);
});

test("progress interpolation returns endpoints and a point along the route", () => {
  const metrics = buildRouteMetrics([[37.56, 126.98], [37.56, 126.981]]);
  assert.deepEqual(positionAtProgress(metrics, 0), [37.56, 126.98]);
  assert.deepEqual(positionAtProgress(metrics, 1), [37.56, 126.981]);
  const middle = positionAtProgress(metrics, 0.5);
  assert.ok(Math.abs(middle[0] - 37.56) < 1e-8);
  assert.ok(Math.abs(middle[1] - 126.9805) < 1e-6);
  assert.equal(positionAtProgress(null, 0.5), null);
});

test("invalid, missing, and very short routes disable preview safely", () => {
  assert.equal(buildRouteMetrics(null), null);
  assert.equal(buildRouteMetrics([[91, 126], [37, 127]]), null);
  assert.equal(buildRouteMetrics([[37, 126], [37, 126.000001]]), null);
});

test("duration follows route estimate and falls back to selected walking speed", () => {
  const metrics = buildRouteMetrics([[37.56, 126.98], [37.56, 126.981]]);
  assert.equal(routePreviewDuration(metrics, 42, 1.2), 42);
  assert.ok(Math.abs(routePreviewDuration(metrics, null, 2) - metrics.totalMeters / 2) < 1e-8);
});

test("playback state supports play, pause, resume, finish, and restart", () => {
  let state = "ready";
  state = transitionPreviewState(state, "play");
  assert.equal(state, "playing");
  state = transitionPreviewState(state, "pause");
  assert.equal(state, "paused");
  state = transitionPreviewState(state, "play");
  assert.equal(state, "playing");
  state = transitionPreviewState(state, "finish");
  assert.equal(state, "finished");
  state = transitionPreviewState(state, "reset");
  assert.equal(state, "ready");
});
