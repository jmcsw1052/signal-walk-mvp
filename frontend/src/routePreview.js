export const ROUTE_PREVIEW_EVENT = "signalwalk:route-preview-position";

const EARTH_RADIUS_METERS = 6371008.8;
const MIN_PREVIEW_DISTANCE_METERS = 5;

export function kakaoCoordinatesToLatLon(coordinates) {
  if (!Array.isArray(coordinates) || coordinates.length < 2) return [];
  const points = [];
  for (const coordinate of coordinates) {
    if (!Array.isArray(coordinate) || coordinate.length < 2) return [];
    const lon = Number(coordinate[0]);
    const lat = Number(coordinate[1]);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) ||
        lat < -90 || lat > 90 || lon < -180 || lon > 180) return [];
    points.push([lat, lon]);
  }
  return points;
}

export function haversineMeters(a, b) {
  const toRadians = (degrees) => degrees * Math.PI / 180;
  const deltaLat = toRadians(b[0] - a[0]);
  const deltaLon = toRadians(b[1] - a[1]);
  const lat1 = toRadians(a[0]);
  const lat2 = toRadians(b[0]);
  const raw = Math.sin(deltaLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(deltaLon / 2) ** 2;
  const arc = 2 * Math.atan2(Math.sqrt(Math.min(1, raw)), Math.sqrt(Math.max(0, 1 - raw)));
  return EARTH_RADIUS_METERS * arc;
}

function fingerprint(points) {
  const source = points.map(([lat, lon]) => `${lat.toFixed(6)},${lon.toFixed(6)}`).join(";");
  let hash = 2166136261;
  for (let index = 0; index < source.length; index += 1) {
    hash ^= source.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `${points.length}-${(hash >>> 0).toString(36)}`;
}

export function buildRouteMetrics(routePositions) {
  if (!Array.isArray(routePositions) || routePositions.length < 2) return null;
  const points = [];
  const cumulativeMeters = [];
  let totalMeters = 0;

  for (const coordinate of routePositions) {
    if (!Array.isArray(coordinate) || coordinate.length < 2) return null;
    const lat = Number(coordinate[0]);
    const lon = Number(coordinate[1]);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) ||
        lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
    const point = [lat, lon];
    if (points.length === 0) {
      points.push(point);
      cumulativeMeters.push(0);
      continue;
    }
    const segmentMeters = haversineMeters(points[points.length - 1], point);
    if (!Number.isFinite(segmentMeters)) return null;
    if (segmentMeters < 0.01) continue;
    totalMeters += segmentMeters;
    points.push(point);
    cumulativeMeters.push(totalMeters);
  }

  if (points.length < 2 || totalMeters < MIN_PREVIEW_DISTANCE_METERS) return null;
  return { points, cumulativeMeters, totalMeters, signature: fingerprint(points) };
}

export function positionAtProgress(metrics, progress) {
  if (!metrics?.points?.length || !Number.isFinite(metrics.totalMeters) || metrics.totalMeters <= 0) return null;
  const fraction = Math.max(0, Math.min(1, Number(progress) || 0));
  const targetMeters = fraction * metrics.totalMeters;
  const lastIndex = metrics.points.length - 1;
  if (targetMeters >= metrics.totalMeters) return [...metrics.points[lastIndex]];

  let low = 0;
  let high = lastIndex;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (metrics.cumulativeMeters[middle] < targetMeters) low = middle + 1;
    else high = middle;
  }
  let endIndex = low;
  while (endIndex < lastIndex &&
    metrics.cumulativeMeters[endIndex] <= metrics.cumulativeMeters[endIndex - 1]) {
    endIndex += 1;
  }
  if (endIndex <= 0) return [...metrics.points[0]];
  const startIndex = endIndex - 1;
  const segmentMeters = metrics.cumulativeMeters[endIndex] - metrics.cumulativeMeters[startIndex];
  if (segmentMeters <= 0) return [...metrics.points[endIndex]];
  const segmentProgress = Math.max(0, Math.min(1,
    (targetMeters - metrics.cumulativeMeters[startIndex]) / segmentMeters));
  const start = metrics.points[startIndex];
  const end = metrics.points[endIndex];
  return [
    start[0] + (end[0] - start[0]) * segmentProgress,
    start[1] + (end[1] - start[1]) * segmentProgress,
  ];
}

export function routePreviewDuration(metrics, walkingSeconds, walkingSpeedMps) {
  const routeSeconds = Number(walkingSeconds);
  if (Number.isFinite(routeSeconds) && routeSeconds > 0) return Math.max(1, routeSeconds);
  const speed = Number(walkingSpeedMps);
  if (!metrics || !Number.isFinite(speed) || speed <= 0) return 0;
  return Math.max(1, metrics.totalMeters / speed);
}

export function transitionPreviewState(state, action) {
  if (action === "reset") return "ready";
  if (action === "play" &&
      (state === "ready" || state === "paused" || state === "finished")) return "playing";
  if (action === "pause" && state === "playing") return "paused";
  if (action === "finish" && state === "playing") return "finished";
  return state;
}
