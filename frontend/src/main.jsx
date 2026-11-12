
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";


import "leaflet/dist/leaflet.css";

import L from "leaflet";
window.L = L;
import "leaflet-routing-machine";
import "leaflet-routing-machine/dist/leaflet-routing-machine.css";

import {
  MapContainer,
  TileLayer,
  Marker,
  Circle,
  Popup,
  Polyline,
  useMapEvents,
  useMap,
} from "react-leaflet";
import { useEffect } from "react";

// 개발 중에는 로컬 백엔드를 호출하고, 배포 시에는 같은 도메인의 API를 호출합니다.
const API_BASE = import.meta.env.VITE_API_BASE_URL ??
  (import.meta.env.DEV ? "http://127.0.0.1:8001" : "");
const KAKAO_MAP_KEY = import.meta.env.VITE_KAKAO_MAP_KEY;

const labels = {
  north: "서쪽 횡단보도",
  south: "동쪽 횡단보도",
  east: "북쪽 횡단보도",
  west: "남쪽 횡단보도",
  northeast: "북서쪽 횡단보도",
  northwest: "남서쪽 횡단보도",
  southeast: "북동쪽 횡단보도",
  southwest: "남동쪽 횡단보도",
};

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  const remainder = total % 60;
  if (minutes === 0) return `${remainder}초`;
  return remainder === 0 ? `${minutes}분` : `${minutes}분 ${remainder}초`;
}

function SignalBuddy({ signal, walkingSpeed }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, [signal?.intersectionId]);
  if (!signal) return null;
  const eta = Math.max(0, Number(signal.arrivalSeconds) || 0);
  const remaining = Math.max(0, eta - elapsed);
  const progress = eta > 0 ? Math.min(100, elapsed / eta * 100) : 100;
  const pace = signal.routeProgressMeters && eta > 0 ? signal.routeProgressMeters / eta : walkingSpeed;
  const greenMatchSpeed = Number(signal.greenMatchSpeedMps);
  const paceHint = Number.isFinite(greenMatchSpeed) && greenMatchSpeed >= 0.5 && greenMatchSpeed <= 1.5
    ? `약 ${greenMatchSpeed.toFixed(1)}m/s로 걸으면 계산상 신호가 바뀔 즈음 도착할 수 있어요.`
    : Number.isFinite(greenMatchSpeed) && greenMatchSpeed > 1.5
      ? `이번 신호에 맞추려면 ${greenMatchSpeed.toFixed(1)}m/s가 필요해 빠른 속도예요. 서두르지 말고 다음 신호를 기다려요.`
      : Number.isFinite(greenMatchSpeed) && greenMatchSpeed < 0.5
        ? "현재 계산상 천천히 출발하거나 잠시 기다리면 신호 전환에 맞출 수 있어요."
        : pace > 1.5
          ? "이번 신호에 맞추려면 빠른 걸음이 필요해요. 서두르지 말고 다음 신호를 기다려요."
          : signal.estimatedWaitSeconds > 0
            ? `약 ${pace.toFixed(1)}m/s로 걸어도 도착 뒤 ${formatDuration(signal.estimatedWaitSeconds)} 정도 기다릴 수 있어요.`
            : "지금 속도로 걸으면 도착할 즈음 보행 신호가 켜질 가능성이 있어요.";
  return <section className="signal-buddy" aria-label="신호 도착 예측 동행 안내">
    <div className="buddy-heading"><span className="buddy-face" aria-hidden="true">🚦</span><div><b>초롱이의 신호 산책</b><small>실제 위치 추적이 아닌 속도 미리보기예요</small></div><span className="buddy-pill">예측</span></div>
    <div className="buddy-track" aria-label={`신호까지 ${formatDuration(remaining)} 예상`}>
      <span className="buddy-start">출발</span><span className="buddy-road"><i style={{ left: `${progress}%` }}>🚶</i></span><span className="buddy-end">🚦</span>
    </div>
    <div className="buddy-arrival"><b>{signal.name || "다음 교차로"}</b><span>도착까지 {formatDuration(remaining)}</span></div>
    <p>{paceHint}</p>
    <small>{signal.forecastMessage || "실시간 신호와 도착 시간을 이용한 참고 예측입니다."} 방향별 횡단보도와 경로의 연결은 확인되지 않았어요.</small>
  </section>;
}

function getTransitTypeLabel(type) {
  if (type === "BUS") return "버스";
  if (type === "SUBWAY") return "지하철";
  return "버스 + 지하철";
}

function getTransitStepLabel(type) {
  if (type === "BUS") return "버스";
  if (type === "SUBWAY") return "지하철";
  return "도보";
}

function getStatusLabel(status) {
  if (!status) return "정보 없음";

  if (status === "stop-And-Remain") {
    return "보행 정지";
  }

  if (
    status === "permissive-Movement-Allowed" ||
    status === "protected-Movement-Allowed"
  ) {
    return "보행 허용";
  }

  return status;
}

function MapClickHandler({ onMapClick }) {
  useMapEvents({
    click(event) {
      onMapClick(event.latlng);
    },
  });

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
    let timer;
    let active = true;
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
    return () => {
      active = false;
      clearTimeout(timer);
      map.off("moveend", load);
    };
  }, [map, onSignals, onDevices]);
  return null;
}


let kakaoMapSdkPromise;

function loadKakaoMapSdk() {
  if (!kakaoMapSdkPromise) {
    kakaoMapSdkPromise = new Promise((resolve, reject) => {
      const finish = () => {
        if (!window.kakao?.maps) return reject(new Error("카카오 지도 SDK를 불러오지 못했습니다."));
        window.kakao.maps.load(() => resolve(window.kakao));
      };
      if (window.kakao?.maps) return finish();
      let script = document.querySelector("script[data-kakao-map-sdk]");
      if (!script) {
        script = document.createElement("script");
        script.dataset.kakaoMapSdk = "true";
        script.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${encodeURIComponent(KAKAO_MAP_KEY)}&autoload=false`;
        script.async = true;
      }
      script.addEventListener("load", finish, { once: true });
      script.addEventListener("error", () => reject(new Error("카카오 지도 SDK를 불러오지 못했습니다. JavaScript 키의 앱 연결과 등록 도메인을 확인해 주세요.")), { once: true });
      if (!script.isConnected) document.head.appendChild(script);
      else if (window.kakao?.maps) finish();
    });
  }
  return kakaoMapSdkPromise;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
  })[char]);
}

function KakaoMapView({ center, focusPoint, start, destination, currentLocation, routePositions, signalMarkers, deviceMarkers, onMapClick, onSignals, onDevices, onLoadError }) {
  const containerRef = React.useRef(null);
  const mapRef = React.useRef(null);
  const overlaysRef = React.useRef([]);
  const deviceInfoWindowsRef = React.useRef([]);
  const callbacksRef = React.useRef({ onMapClick, onSignals, onDevices, onLoadError });
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");

  useEffect(() => { callbacksRef.current = { onMapClick, onSignals, onDevices, onLoadError }; }, [onMapClick, onSignals, onDevices, onLoadError]);

  useEffect(() => {
    let active = true;
    loadKakaoMapSdk().then((kakao) => {
      if (!active || !containerRef.current) return;
      const map = new kakao.maps.Map(containerRef.current, {
        center: new kakao.maps.LatLng(center[0], center[1]), level: 4,
      });
      mapRef.current = map;
      kakao.maps.event.addListener(map, "click", (event) => {
        const point = event.latLng;
        callbacksRef.current.onMapClick({ lat: point.getLat(), lng: point.getLng() });
      });
      let timer;
      kakao.maps.event.addListener(map, "idle", () => {
        clearTimeout(timer);
        timer = setTimeout(async () => {
          const point = map.getCenter();
          const params = new URLSearchParams({ lat: String(point.getLat()), lon: String(point.getLng()), radius_m: "700", limit: "4" });
          try {
            const response = await fetch(`${API_BASE}/api/map/signals?${params}`);
            const data = await response.json().catch(() => ({}));
            if (active && response.ok) callbacksRef.current.onSignals(data.signals ?? []);
            const deviceParams = new URLSearchParams(params);
            deviceParams.set("limit", "300");
            const deviceResponse = await fetch(`${API_BASE}/api/map/signal-devices?${deviceParams}`);
            const deviceData = await deviceResponse.json().catch(() => ({}));
            if (active && deviceResponse.ok) callbacksRef.current.onDevices(deviceData.devices ?? []);
          } catch {
            if (active) { callbacksRef.current.onSignals([]); callbacksRef.current.onDevices([]); }
          }
        }, 350);
      });
      setLoaded(true);
    }).catch((error) => {
      if (active) {
        setLoadError(error.message);
        callbacksRef.current.onLoadError?.(error.message);
      }
    });
    return () => { active = false; };
  }, [center[0], center[1]]);

  useEffect(() => {
    const map = mapRef.current;
    if (!loaded || !map || !focusPoint) return;
    map.panTo(new window.kakao.maps.LatLng(focusPoint[0], focusPoint[1]));
    map.setLevel(3);
  }, [focusPoint, loaded]);

  useEffect(() => {
    const map = mapRef.current;
    if (!loaded || !map) return;
    const kakao = window.kakao;
    overlaysRef.current.forEach((overlay) => overlay.setMap(null));
    overlaysRef.current = [];
    deviceInfoWindowsRef.current.forEach((info) => info.close());
    deviceInfoWindowsRef.current = [];
    if (routePositions.length > 1) {
      const line = new kakao.maps.Polyline({
        path: routePositions.map(([lat, lon]) => new kakao.maps.LatLng(lat, lon)),
        strokeWeight: 6, strokeColor: "#2563eb", strokeOpacity: 0.9, strokeStyle: "solid",
      });
      line.setMap(map);
      overlaysRef.current.push(line);
    }
    const addMarker = (point, title, content = null, image = null) => {
      const marker = new kakao.maps.Marker({ position: new kakao.maps.LatLng(point[0], point[1]), title, image, map });
      overlaysRef.current.push(marker);
      if (content) {
        const info = new kakao.maps.InfoWindow({ content, removable: true });
        kakao.maps.event.addListener(marker, "click", () => info.open(map, marker));
      }
    };
    if (start && !currentLocation) addMarker(start, "출발지");
    if (destination) addMarker(destination, "목적지");
    if (currentLocation) {
      const position = new kakao.maps.LatLng(currentLocation.lat, currentLocation.lng);
      const accuracy = new kakao.maps.Circle({
        center: position, radius: Math.max(10, Number(currentLocation.accuracy) || 25),
        strokeWeight: 2, strokeColor: "#2563eb", strokeOpacity: 0.75,
        fillColor: "#3b82f6", fillOpacity: 0.12, map,
      });
      overlaysRef.current.push(accuracy);
      overlaysRef.current.push(new kakao.maps.Marker({ position, title: "현재 위치 (GPS)", map }));
    }
    const intersectionImage = new kakao.maps.MarkerImage(
      `data:image/svg+xml;charset=utf-8,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22"><circle cx="11" cy="11" r="8" fill="#2563eb" stroke="white" stroke-width="3"/></svg>')}`,
      new kakao.maps.Size(22, 22),
      { offset: new kakao.maps.Point(11, 11) },
    );
    const deviceSvg = `<svg xmlns="http://www.w3.org/2000/svg" width="36" height="42" viewBox="0 0 36 42"><path d="M18 41S2 23 2 16a16 16 0 1 1 32 0c0 7-16 25-16 25Z" fill="#ef4444" stroke="white" stroke-width="2"/><circle cx="18" cy="12" r="3" fill="white"/><circle cx="18" cy="20" r="3" fill="#facc15"/><circle cx="18" cy="28" r="3" fill="#22c55e"/></svg>`;
    const deviceImage = new kakao.maps.MarkerImage(
      `data:image/svg+xml;charset=utf-8,${encodeURIComponent(deviceSvg)}`,
      new kakao.maps.Size(36, 42),
      { offset: new kakao.maps.Point(18, 40) },
    );
    for (const device of deviceMarkers) {
      const title = device.intersectionNames || device.addresses || "잔여시간 표시 신호등";
      const marker = new kakao.maps.Marker({
        position: new kakao.maps.LatLng(device.lat, device.lon),
        title: `${title} · 장치 ${device.deviceCount}대`, image: deviceImage, zIndex: 5, map,
      });
      overlaysRef.current.push(marker);
      const content = `<div style="padding:10px;min-width:210px;font:13px sans-serif;color:#17202a"><b>🚦 ${escapeHtml(title)}</b><div style="margin-top:6px">잔여시간 표시 장치 ${escapeHtml(device.deviceCount)}대</div><small style="display:block;margin-top:5px;color:#64748b">관리번호: ${escapeHtml(device.managementIds || "정보 없음")}</small><small style="display:block;color:#64748b">${escapeHtml(device.districts || "")} ${escapeHtml(device.addresses || "")}</small><small style="display:block;margin-top:5px;color:#64748b">서울시 현황 자료 · 2026.02.19 기준</small></div>`;
      const info = new kakao.maps.InfoWindow({ content, removable: true });
      deviceInfoWindowsRef.current.push(info);
      kakao.maps.event.addListener(marker, "click", () => info.open(map, marker));
    }
    for (const signal of signalMarkers) {
      const entries = Object.entries(signal.pedestrianSignals ?? {}).filter(([, value]) => value.status != null || value.remainingSeconds != null);
      const rows = entries.map(([direction, value]) => {
        const status = value.status === "protected-Movement-Allowed" || value.status === "permissive-Movement-Allowed" ? "보행 가능" : value.status === "stop-And-Remain" ? "대기" : "상태 미수신";
        const remaining = value.remainingSeconds != null ? `${formatDuration(value.remainingSeconds)} 남음` : "잔여시간 없음";
        return `<div style="padding:5px 7px;background:#f1f5f9;border-radius:6px;margin-top:4px"><b>${escapeHtml(labels[direction] ?? direction)}</b> · ${status}<br><span style="color:#64748b">${remaining}</span></div>`;
      }).join("");
      const empty = entries.length ? "" : "<p>현재 수신 중인 보행신호가 없습니다.</p>";
      const content = `<div style="padding:10px;min-width:190px;font:13px sans-serif;color:#17202a"><b>${escapeHtml(signal.name || `교차로 ${signal.intersectionId}`)}</b><br><small>마커는 실제 신호등 기둥이 아니라 교차로 중심점입니다.</small>${rows}${empty}</div>`;
      addMarker([signal.lat, signal.lon], signal.name || `교차로 ${signal.intersectionId}`, content, intersectionImage);
    }
    return () => {
      overlaysRef.current.forEach((overlay) => overlay.setMap(null));
      deviceInfoWindowsRef.current.forEach((info) => info.close());
    };
  }, [loaded, start, destination, currentLocation, routePositions, signalMarkers, deviceMarkers]);

  return <div className="kakao-map-shell">
    <div ref={containerRef} style={{ height: "100%", width: "100%" }} />
    {loadError && <div className="kakao-map-error">{loadError} 기존 지도를 사용하려면 JavaScript 키를 확인해 주세요.</div>}
  </div>;
}

function SignalMap() {
  const center = [37.5665, 126.9780];
  const [panelCollapsed, setPanelCollapsed] = useState(false);
  const [start, setStart] = useState(null);
  const [destination, setDestination] = useState(null);
  const [selecting, setSelecting] = useState("start");
  const [mode, setMode] = useState("time");
  const [walkingSpeed, setWalkingSpeed] = useState(1.2);
  const [travelMode, setTravelMode] = useState("walking");
  const [transitRouteIndex, setTransitRouteIndex] = useState(0);
  const [routeResult, setRouteResult] = useState(null);
  const [routeLoading, setRouteLoading] = useState(false);
  const [routeError, setRouteError] = useState("");
  const [searchTarget, setSearchTarget] = useState("start");
  const [searchKind, setSearchKind] = useState("place");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [focusPoint, setFocusPoint] = useState(null);
  const [currentLocation, setCurrentLocation] = useState(null);
  const [locationLoading, setLocationLoading] = useState(false);
  const [locationMessage, setLocationMessage] = useState("");
  const [mapSignals, setMapSignals] = useState([]);
  const [signalDevices, setSignalDevices] = useState([]);
  const [useKakaoMap, setUseKakaoMap] = useState(Boolean(KAKAO_MAP_KEY));
  const [mapLoadError, setMapLoadError] = useState("");

  async function searchLocation(event) {
    event.preventDefault();
    const query = searchQuery.trim();
    if (query.length < 2) {
      setSearchError("장소명이나 주소를 두 글자 이상 입력해 주세요.");
      return;
    }
    setSearchLoading(true);
    setSearchError("");
    setSearchResults([]);
    try {
      const params = new URLSearchParams({ query });
      const endpoint = searchKind === "intersection" ? "/api/intersections/search" : "/api/places/search";
      const response = await fetch(`${API_BASE}${endpoint}?${params}`);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || `검색 오류 (HTTP ${response.status})`);
      const results = searchKind === "intersection"
        ? (data.intersections ?? []).map((item) => ({ ...item, label: item.name }))
        : (data.results ?? []);
      setSearchResults(results);
      if (!results.length) setSearchError(searchKind === "intersection" ? "교차로 이름 검색 결과가 없습니다." : "검색 결과가 없습니다. 다른 이름이나 도로명 주소로 검색해 보세요.");
    } catch (error) {
      setSearchError(`장소를 검색하지 못했습니다: ${error.message}`);
    } finally {
      setSearchLoading(false);
    }
  }

  function chooseSearchResult(result) {
    const point = [Number(result.lat), Number(result.lon)];
    if (searchKind === "intersection") {
      setFocusPoint(point);
      setSearchQuery(result.name);
      setSearchResults([]);
      setSearchError("");
      return;
    }
    if (searchTarget === "start") {
      setStart(point);
      setSelecting("destination");
      setSearchTarget("destination");
    } else {
      setDestination(point);
      setSelecting("start");
      setSearchTarget("start");
    }
    setFocusPoint(point);
    setSearchQuery(result.label);
    setSearchResults([]);
    setSearchError("");
  }

  useEffect(() => {
    if (!start || !destination) {
      setRouteResult(null);
      return;
    }
    let cancelled = false;
    setRouteLoading(true);
    setRouteError("");
    const params = new URLSearchParams({
      start_lat: String(start[0]), start_lon: String(start[1]),
      end_lat: String(destination[0]), end_lon: String(destination[1]),
    });
    if (travelMode === "walking") params.set("mode", mode);
    if (travelMode === "walking") params.set("walking_speed_mps", String(walkingSpeed));
    const routeUrl = travelMode === "transit" ? "/api/transit-route" : "/api/route";
    setRouteResult(null);
    setTransitRouteIndex(0);
    fetch(`${API_BASE}${routeUrl}?${params}`)
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `경로 조회 오류 (HTTP ${response.status})`);
        return data;
      })
      .then((data) => { if (!cancelled) setRouteResult(data); })
      .catch((err) => { if (!cancelled) setRouteError(err.message); })
      .finally(() => { if (!cancelled) setRouteLoading(false); });
    return () => { cancelled = true; };
  }, [start, destination, mode, travelMode, walkingSpeed]);

  function handleMapClick(latlng) {
    const point = [latlng.lat, latlng.lng];
    if (selecting === "start") {
      setStart(point);
      setDestination(null);
      setSelecting("destination");
    } else {
      setDestination(point);
      setSelecting("start");
    }
  }

  function locateMe() {
    if (!navigator.geolocation) {
      setLocationMessage("이 브라우저는 위치 정보를 지원하지 않습니다.");
      return;
    }
    setLocationLoading(true);
    setLocationMessage("현재 위치를 확인하고 있어요…");
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const { latitude, longitude, accuracy } = position.coords;
        setCurrentLocation({ lat: latitude, lng: longitude, accuracy });
        setStart([latitude, longitude]);
        setSelecting("destination");
        setSearchTarget("destination");
        setFocusPoint([latitude, longitude]);
        setLocationMessage(`현재 위치를 출발지로 설정했어요 (정확도 약 ${Math.round(accuracy)}m)`);
        setLocationLoading(false);
      },
      (error) => {
        const message = error.code === 1
          ? "위치 권한이 꺼져 있어요. 브라우저 주소창의 위치 권한을 허용해 주세요."
          : error.code === 2
            ? "현재 위치를 확인할 수 없어요. GPS나 네트워크 연결을 확인해 주세요."
            : "위치 확인 시간이 초과됐어요. 다시 눌러 주세요.";
        setLocationMessage(message);
        setLocationLoading(false);
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 },
    );
  }

  const chosen = travelMode === "transit" ? routeResult?.routes?.[transitRouteIndex] : routeResult?.selectedRoute;
  const routeCoordinates = chosen?.geometry?.coordinates ?? chosen?.geometry ?? [];
  const routePositions = routeCoordinates.map(([lon, lat]) => [lat, lon]);
  const signalMarkers = [...new Map([...mapSignals, ...(chosen?.signals ?? [])].map((signal) => [signal.intersectionId, signal])).values()];

  return (
    <section className="map-card">
      <div className="map-canvas">
        <div className="map-data-legend"><span><i className="legend-device">🚦</i>잔여시간 표시기 위치</span><span><i className="legend-intersection" />교차로 신호 정보</span><small>위치 자료 기준일 2026.02.19</small></div>
        {useKakaoMap ? <KakaoMapView
          center={center} focusPoint={focusPoint} start={start} destination={destination} currentLocation={currentLocation}
          routePositions={routePositions} signalMarkers={signalMarkers} deviceMarkers={signalDevices}
          onMapClick={handleMapClick} onSignals={setMapSignals} onDevices={setSignalDevices}
          onLoadError={(message) => { setMapLoadError(message); setUseKakaoMap(false); }}
        /> : <MapContainer center={center} zoom={15} style={{ height: "100%", width: "100%" }}>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <MapClickHandler onMapClick={handleMapClick} />
          <MapFocus point={focusPoint} />
          <MapSignalsLoader onSignals={setMapSignals} onDevices={setSignalDevices} />
          {routePositions.length > 0 && <Polyline positions={routePositions} pathOptions={{ color: "#2563eb", weight: 6 }} />}
          {start && !currentLocation && <Marker position={start}><Popup>출발지</Popup></Marker>}
          {destination && <Marker position={destination}><Popup>목적지</Popup></Marker>}
          {currentLocation && <>
            <Circle center={[currentLocation.lat, currentLocation.lng]} radius={Math.max(10, currentLocation.accuracy || 25)} pathOptions={{ color: "#2563eb", fillColor: "#3b82f6", fillOpacity: 0.12, weight: 2 }} />
            <Marker position={[currentLocation.lat, currentLocation.lng]}><Popup>현재 위치 (GPS)<br />정확도 약 {Math.round(currentLocation.accuracy)}m</Popup></Marker>
          </>}
          {signalDevices.map((device) => <Marker key={`${device.lat},${device.lon}`} position={[device.lat, device.lon]} icon={L.divIcon({ className: "signal-device-icon", html: "🚦", iconSize: [30, 30], iconAnchor: [15, 15] })}>
            <Popup>
              <strong>{device.intersectionNames || "잔여시간 표시 신호등"}</strong>
              <br />잔여시간 표시 장치 {device.deviceCount}대
              <br /><small>관리번호: {device.managementIds || "정보 없음"}</small>
              <br /><small>{device.districts} {device.addresses}</small>
              <br /><small>서울시 현황 자료 · 2026.02.19 기준</small>
            </Popup>
          </Marker>)}
          {signalMarkers.map((signal) => <Marker key={signal.intersectionId} position={[signal.lat, signal.lon]}>
            <Popup>
              <strong>{signal.name || `교차로 ${signal.intersectionId}`}</strong>
              <br /><small>마커는 실제 신호등 기둥이 아니라 교차로 중심점입니다.</small>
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
        </MapContainer>}
      </div>
      <div className="location-control">
        <button type="button" className="locate-button" onClick={locateMe} disabled={locationLoading} aria-label="현재 위치를 출발지로 설정">
          <span aria-hidden="true">◎</span>{locationLoading ? "위치 확인 중…" : "내 위치"}
        </button>
        {locationMessage && <div className="location-message" role="status">{locationMessage}</div>}
      </div>
      <aside className={`route-panel ${panelCollapsed ? "is-collapsed" : ""}`}>
        <button
          type="button"
          className="panel-collapse-button"
          aria-label={panelCollapsed ? "경로 검색 패널 펼치기" : "경로 검색 패널 접기"}
          aria-expanded={!panelCollapsed}
          title={panelCollapsed ? "경로 검색 열기" : "검색 패널 접기"}
          onClick={() => setPanelCollapsed((collapsed) => !collapsed)}
        >{panelCollapsed ? "↗" : "−"}</button>
        <header className="panel-header">
          <div className="brand-lockup">
            <span className="brand-mark" aria-hidden="true">↗</span>
            <span><b>Signal Walk</b><small>WALK WITH THE LIGHTS</small></span>
          </div>
          <span className="live-indicator"><i /> 신호 정보</span>
          <h1>걸어서 갈 때도<br />신호까지 생각해요</h1>
          <p>출발지와 도착지를 정하면 보행 경로와 교차로 정보를 함께 보여드려요.</p>
        </header>
        <div className="selection-hint"><span className="hint-dot" />{selecting === "start" ? "지도에서 출발지를 선택하세요" : "지도에서 도착지를 선택하세요"}</div>
      <form className="place-search" onSubmit={searchLocation}>
        <label htmlFor="place-search-query">장소 검색</label>
        <div className="place-search-row">
          <select aria-label="검색 종류" value={searchKind} onChange={(event) => { setSearchKind(event.target.value); setSearchResults([]); setSearchError(""); }}>
            <option value="place">장소·주소</option>
            <option value="intersection">신호등 교차로 이름</option>
          </select>
          {searchKind === "place" && <select aria-label="검색한 위치 지정" value={searchTarget} onChange={(event) => setSearchTarget(event.target.value)}>
            <option value="start">출발지로 지정</option>
            <option value="destination">목적지로 지정</option>
          </select>}
          <input id="place-search-query" value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder={searchKind === "intersection" ? "예: 서울역, 수서역, 난곡우체국앞" : "예: 서울시청, 강남역, 도로명 주소"} />
          <button type="submit" disabled={searchLoading}>{searchLoading ? "검색 중..." : "검색"}</button>
        </div>
        <small>{searchKind === "intersection" ? "T-Data 교차로 이름으로 검색해 지도에서 위치를 확인합니다." : "카카오 장소 검색으로 장소와 주소를 찾습니다."}</small>
        {searchError && <p className="route-error search-message">{searchError}</p>}
        {searchResults.length > 0 && <ul className="place-results">
          {searchResults.map((result, index) => <li key={`${result.lat}-${result.lon}-${index}`}>
            <button type="button" onClick={() => chooseSearchResult(result)}>{result.label}<span>{searchKind === "intersection" ? "지도에서 보기" : "이 위치 선택"}</span></button>
          </li>)}
        </ul>}
      </form>
      <div className="route-modes" role="group" aria-label="이동 방법">
        <button className={travelMode === "walking" ? "mode-button active" : "mode-button"} onClick={() => setTravelMode("walking")}>
          도보
        </button>
        <button className={travelMode === "transit" ? "mode-button active" : "mode-button"} onClick={() => setTravelMode("transit")}>
          버스·지하철
        </button>
      </div>
      {travelMode === "transit" && <small className="transit-data-notice">대중교통 경로를 요청하면 선택한 출발지와 목적지 좌표가 카카오에 전달됩니다.</small>}
      {travelMode === "walking" && <div className="route-modes" role="group" aria-label="도보 경로 기준">
        <button className={mode === "distance" ? "mode-button active" : "mode-button"} onClick={() => setMode("distance")}>
          최단거리
        </button>
        <button className={mode === "time" ? "mode-button active" : "mode-button"} onClick={() => setMode("time")}>
          신호 대기 포함 예상시간
        </button>
      </div>}
      {travelMode === "walking" && <div className="pace-picker" role="group" aria-label="걷는 속도">
        <span>내 걷는 속도</span>
        {[ [0.9, "천천히"], [1.2, "보통"], [1.5, "빠르게"] ].map(([speed, label]) => <button key={speed} className={walkingSpeed === speed ? "active" : ""} onClick={() => setWalkingSpeed(speed)}>{label}<small>{speed}m/s</small></button>)}
      </div>}
      {mapLoadError && <p className="route-error">카카오 지도를 불러오지 못해 기본 지도를 표시합니다. 카카오 Developers에서 JavaScript 키와 현재 서비스 도메인 등록을 확인해 주세요. ({mapLoadError})</p>}
      {!KAKAO_MAP_KEY && <small className="map-key-note">카카오 지도를 사용하려면 Kakao Developers에서 JavaScript 키와 서비스 도메인을 설정해 주세요.</small>}
      <div className="route-selection">
        <div className={`route-endpoint ${start ? "has-value" : ""}`}>
          <span className="endpoint-dot start-dot" />
          <span className="endpoint-copy"><small>출발</small><b>{start ? `${start[0].toFixed(5)}, ${start[1].toFixed(5)}` : "장소를 검색하거나 지도에서 선택"}</b></span>
        </div>
        <div className="endpoint-connector" />
        <div className={`route-endpoint ${destination ? "has-value" : ""}`}>
          <span className="endpoint-dot destination-dot" />
          <span className="endpoint-copy"><small>도착</small><b>{destination ? `${destination[0].toFixed(5)}, ${destination[1].toFixed(5)}` : "장소를 검색하거나 지도에서 선택"}</b></span>
        </div>
        <button className="reset-button" onClick={() => { setStart(null); setDestination(null); setSelecting("start"); setRouteResult(null); }}>위치 다시 선택</button>
      </div>
      {routeLoading && <p className="route-status">선택한 출발지와 목적지의 경로를 계산하고 있습니다...</p>}
      {routeError && <p className="route-error">경로를 찾지 못했습니다: {routeError}</p>}
      {chosen && travelMode === "walking" && <div className="route-summary">
        <strong>{mode === "distance" ? "선택 경로: 최단거리" : "선택 경로: 신호 대기 포함 예상시간 최소"}</strong>
        <small>도보 경로 제공: Kakao · {chosen.routeModeLabel || "경로"}</small>
        <div className="route-stats">
          <span>거리 <b>{chosen.distanceMeters.toLocaleString()}m</b></span>
          <span>걷는 시간 <b>{formatDuration(chosen.walkingSeconds)}</b></span>
          <span>신호 대기 <b>{formatDuration(chosen.signalWaitSeconds)}</b></span>
          <span>총 예상 <b>{formatDuration(chosen.estimatedTotalSeconds)}</b></span>
        </div>
        <small>{routeResult.estimateNotice}</small>
        {mode === "time" && <SignalBuddy signal={chosen.signals?.[0]} walkingSpeed={walkingSpeed} />}
        <details className="signal-estimate-details">
          <summary>신호 대기 계산 내역 ({chosen.signals?.length ?? 0}개 교차로 · 실시간 {chosen.liveSignalCount ?? 0}개)</summary>
          {(chosen.signals?.length ?? 0) === 0 ? <p>경로 35m 안에서 T-Data 교차로를 찾지 못해 신호 대기 0초로 계산했습니다.</p> : <ul>
            {chosen.signals.map((signal) => {
              return <li key={signal.intersectionId}>
                <b>{signal.name || `교차로 ${signal.intersectionId}`}</b>
                <span>도착 후 {formatDuration(signal.estimatedWaitSeconds)}</span>
                {signal.estimateSource === "live"
                  ? <small>도착까지 {formatDuration(signal.arrivalSeconds)} · {signal.forecastMessage} · 예시 방향: {signal.forecastDirection ? labels[signal.forecastDirection] : "확인 불가"} (실제 횡단 방향은 미확인)</small>
                  : <small>실시간 보행신호 잔여값 미수신 · 교차로당 30초 임시값</small>}
              </li>;
            })}
          </ul>}
        </details>
      </div>}
      {chosen && travelMode === "transit" && <div className="route-summary transit-summary">
        <strong>대중교통 경로 · {routeResult.routeCount}개 중 빠른 경로 최대 5개 표시</strong>
        <div className="transit-route-options">
          {routeResult.routes.map((route, index) => <button key={route.id} className={index === transitRouteIndex ? "transit-option active" : "transit-option"} onClick={() => setTransitRouteIndex(index)}>
            <b>{getTransitTypeLabel(route.type)}</b>
            <span>{formatDuration(route.totalTimeSeconds)}</span>
            <small>{route.transfers ? `환승 ${route.transfers}회` : "환승 없음"}{route.fare != null ? ` · ${Number(route.fare).toLocaleString()}원` : ""}</small>
          </button>)}
        </div>
        <div className="transit-steps">
          {chosen.steps.map((step, index) => <div key={`${chosen.id}-${index}`}>
            <b>{getTransitStepLabel(step.type)}</b>
            <span>{step.guidance || step.vehicles.join(", ") || "이동"}</span>
            {step.stops.length > 0 && <small>{step.stops.join(" → ")}</small>}
          </div>)}
        </div>
        <small>소요시간과 노선은 카카오 대중교통 경로 안내 결과입니다.</small>
        {routeResult.landingURL && <a className="transit-map-link" href={routeResult.landingURL} target="_blank" rel="noreferrer">카카오맵에서 전체 안내 보기</a>}
      </div>}
      </aside>
    </section>
  );
}

/*
function RoutingControl({ start, destination }) {
  const map = useMap();

  useEffect(() => {
    if (!start || !destination) return;

    const routingControl = L.Routing.control({
      router: L.Routing.osrmv1({
        serviceUrl:
          "https://routing.openstreetmap.de/routed-foot/route/v1",
      }),
      waypoints: [
        L.latLng(start[0], start[1]),
        L.latLng(destination[0], destination[1]),
      ],
      routeWhileDragging: false,
      show: true,
      addWaypoints: false,
      fitSelectedRoutes: true,
      lineOptions: {
        styles: [{ color: "#2563eb", weight: 6 }],
      },
      createMarker: () => null,
    }).addTo(map);

    routingControl.on("routesfound", function (event) {
      const route = event.routes[0];
      const seconds = route.summary.totalTime;
      const distance = Math.round(route.summary.totalDistance);
      const walkingMinutes = Math.round(seconds / 60);

      console.log("보행 시간:", walkingMinutes, "분");
      console.log("경로 거리:", distance, "미터");
      console.log("신호 대기시간: 아직 계산 전");
    });

    return () => {
      map.removeControl(routingControl);
    };
  }, [map, start, destination]);

  return null;
}



function LegacySignalMap() {
  const center = [37.5665, 126.9780];

  const [start, setStart] = useState(null);
  const [destination, setDestination] = useState(null);
  const [selecting, setSelecting] = useState("start");

  function handleMapClick(latlng) {
    const point = [latlng.lat, latlng.lng];

    if (selecting === "start") {
      setStart(point);
      setSelecting("destination");
    } else {
      setDestination(point);
      setSelecting("start");
    }
  }

  return (
    <section className="card map-card">
      <h2>보행 경로 지도</h2>

      <p className="muted">
        {selecting === "start"
          ? "지도를 클릭해 출발지를 선택하세요."
          : "지도를 클릭해 목적지를 선택하세요."}
      </p>

      <MapContainer
        center={center}
        zoom={15}
        style={{ height: "400px", width: "100%" }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        <MapClickHandler onMapClick={handleMapClick} />
        <RoutingControl start={start} destination={destination} /> 

        {start && (
          <Marker position={start}>
            <Popup>출발지</Popup>
          </Marker>
        )}

        {destination && (
          <Marker position={destination}>
            <Popup>목적지</Popup>
          </Marker>
        )}
      </MapContainer>

      <div className="route-selection">
        <p>
          출발지: {start
            ? `${start[0].toFixed(5)}, ${start[1].toFixed(5)}`
            : "선택되지 않음"}
        </p>

        <p>
          목적지: {destination
            ? `${destination[0].toFixed(5)}, ${destination[1].toFixed(5)}`
            : "선택되지 않음"}
        </p>

        <button
          onClick={() => {
            setStart(null);
            setDestination(null);
            setSelecting("start");
          }}
        >
          위치 다시 선택
        </button>
      </div>
    </section>
  );
}
*/


function App() {
  return (
    <main className="page app-shell">
      <SignalMap />
      <footer className="map-attribution">
        <span>Signal Walk MVP 0.2</span>
        <span>장소 검색: Kakao · 지도: {KAKAO_MAP_KEY ? "Kakao Map" : "OpenStreetMap"} · 신호 교차로: T-Data</span>
      </footer>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
