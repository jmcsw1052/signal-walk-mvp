import React, { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Circle, MapContainer, Marker, Polyline, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { ROUTE_PREVIEW_EVENT } from "./routePreview.js";

const API_BASE = import.meta.env.VITE_API_BASE_URL ??
  (import.meta.env.DEV ? "http://127.0.0.1:8001" : "");
const labels = {
  north: "서쪽 횡단보도", south: "동쪽 횡단보도", east: "북쪽 횡단보도", west: "남쪽 횡단보도",
  northeast: "북서쪽 횡단보도", northwest: "남서쪽 횡단보도",
  southeast: "북동쪽 횡단보도", southwest: "남동쪽 횡단보도",
};
function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const minutes = Math.floor(total / 60), remainder = total % 60;
  if (!minutes) return `${remainder}초`;
  return remainder === 0 ? `${minutes}분` : `${minutes}분 ${remainder}초`;
}
function MapClickHandler({ onMapClick }) {
  useMapEvents({ click(event) { onMapClick(event.latlng); } });
  return null;
}
function MapFocus({ point }) {
  const map = useMap();
  useEffect(() => {
    if (point) map.flyTo(point, Math.max(map.getZoom(), 16), { duration: 0.7 });
  }, [map, point]);
  return null;
}
function MapSignalsLoader({ onSignals, onDevices }) {
  const map = useMap();
  useEffect(() => {
    let timer, active = true;
    const load = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const centerPoint = map.getCenter();
        const params = new URLSearchParams({
          lat: String(centerPoint.lat), lon: String(centerPoint.lng), radius_m: "700", limit: "4",
        });
        try {
          const response = await fetch(`${API_BASE}/api/map/signals?${params}`);
          const data = await response.json().catch(() => ({}));
          if (active && response.ok) onSignals(data.signals ?? []);
          const deviceParams = new URLSearchParams(params);
          deviceParams.set("limit", "300");
          const deviceResponse = await fetch(`${API_BASE}/api/map/signal-devices?${deviceParams}`);
          const deviceData = await deviceResponse.json().catch(() => ({}));
          if (active && deviceResponse.ok) onDevices(deviceData.devices ?? []);
        } catch {
          if (active) { onSignals([]); onDevices([]); }
        }
      }, 400);
    };
    map.on("moveend", load);
    load();
    return () => { active = false; clearTimeout(timer); map.off("moveend", load); };
  }, [map, onSignals, onDevices]);
  return null;
}
function RoutePreviewMarker({ enabled, startPoint, previewKey }) {
  const markerRef = useRef(null);
  useEffect(() => {
    if (!enabled) return undefined;
    const updatePosition = (event) => {
      const point = event.detail;
      if (!Array.isArray(point) || point.length < 2) return;
      markerRef.current?.setLatLng(point);
    };
    window.addEventListener(ROUTE_PREVIEW_EVENT, updatePosition);
    return () => window.removeEventListener(ROUTE_PREVIEW_EVENT, updatePosition);
  }, [enabled, previewKey]);
  if (!enabled || !startPoint) return null;
  return <Marker
    ref={markerRef}
    position={startPoint}
    icon={L.divIcon({
      className: "route-preview-icon",
      html: '<span class="route-preview-character" role="img" aria-label="선택 경로를 따라 이동하는 미리보기 캐릭터">🚶</span>',
      iconSize: [30, 30],
      iconAnchor: [15, 15],
    })}
    interactive={false}
    zIndexOffset={-40}
  />;
}

export default function LeafletMapView({
  center, focusPoint, start, destination, currentLocation, routePositions,
  signalMarkers, deviceMarkers, previewEnabled, previewStart, previewKey,
  onMapClick, onSignals, onDevices,
}) {
  return <MapContainer center={center} zoom={15} style={{ height: "100%", width: "100%" }}>
    <TileLayer
      attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    />
    <MapClickHandler onMapClick={onMapClick} />
    <MapFocus point={focusPoint} />
    <MapSignalsLoader onSignals={onSignals} onDevices={onDevices} />
    {routePositions.length > 0 && <Polyline positions={routePositions} pathOptions={{ color: "#2563eb", weight: 6 }} />}
    <RoutePreviewMarker enabled={previewEnabled} startPoint={previewStart} previewKey={previewKey} />
    {start && !currentLocation && <Marker position={start}><Popup>출발지</Popup></Marker>}
    {destination && <Marker position={destination}><Popup>도착지</Popup></Marker>}
    {currentLocation && <>
      <Circle center={[currentLocation.lat, currentLocation.lng]} radius={Math.max(10, currentLocation.accuracy || 25)} pathOptions={{ color: "#2563eb", fillColor: "#3b82f6", fillOpacity: 0.12, weight: 2 }} />
      <Marker position={[currentLocation.lat, currentLocation.lng]}><Popup>현재 위치 (GPS)<br />정확도 약 {Math.round(currentLocation.accuracy)}m</Popup></Marker>
    </>}
    {deviceMarkers.map((device) => <Marker key={`${device.lat},${device.lon}`} position={[device.lat, device.lon]} icon={L.divIcon({ className: "signal-device-icon", html: "🚦", iconSize: [30, 30], iconAnchor: [15, 15] })}>
      <Popup>
        <strong>{device.intersectionNames || "잔여시간 표시 신호등"}</strong><br />
        잔여시간 표시 장치 {device.deviceCount}대<br />
        <small>관리번호: {device.managementIds || "정보 없음"}</small><br />
        <small>{device.districts} {device.addresses}</small><br />
        <small>서울시 현황 자료 · 2026.02.19 기준</small>
      </Popup>
    </Marker>)}
    {signalMarkers.map((signal) => <Marker key={signal.intersectionId} position={[signal.lat, signal.lon]}>
      <Popup>
        <strong>{signal.name || `교차로 ${signal.intersectionId}`}</strong><br />
        <small>마커는 실제 신호등 기둥이 아니라 교차로 중심점입니다.</small>
        <div className="signal-popup-grid">
          {Object.entries(signal.pedestrianSignals ?? {}).filter(([, value]) => value.status != null || value.remainingSeconds != null).map(([direction, value]) => <div key={direction}>
            <span>{labels[direction] ?? direction}</span>
            <b>{value.status === "protected-Movement-Allowed" || value.status === "permissive-Movement-Allowed" ? "보행 가능" : value.status === "stop-And-Remain" ? "대기" : "상태 미수신"}</b>
            <span>{value.remainingSeconds != null ? `${formatDuration(value.remainingSeconds)} 남음` : "잔여시간 없음"}</span>
          </div>)}
        </div>
        {Object.values(signal.pedestrianSignals ?? {}).every((value) => value.status == null && value.remainingSeconds == null) && <small>현재 수신 중인 보행신호가 없습니다.</small>}
        {signal.estimateSource === "fallback" && <small>현재 신호정보를 받지 못했습니다.</small>}
      </Popup>
    </Marker>)}
  </MapContainer>;
}
