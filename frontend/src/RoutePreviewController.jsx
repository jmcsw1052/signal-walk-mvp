import React, { useCallback, useEffect, useReducer, useRef, useState } from "react";
import {
  positionAtProgress,
  ROUTE_PREVIEW_EVENT,
  transitionPreviewState,
} from "./routePreview.js";

function formatDuration(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  const remainder = total % 60;
  if (!minutes) return `${remainder}초`;
  return remainder ? `${minutes}분 ${remainder}초` : `${minutes}분`;
}

function useReducedMotion() {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(media.matches);
    media.addEventListener?.("change", update);
    return () => media.removeEventListener?.("change", update);
  }, []);
  return reduced;
}

function emitPosition(position) {
  window.dispatchEvent(new CustomEvent(ROUTE_PREVIEW_EVENT, { detail: position }));
}

export default function RoutePreviewController({ metrics, durationSeconds, previewKey }) {
  const [state, dispatch] = useReducer(transitionPreviewState, "ready");
  const [elapsedDisplay, setElapsedDisplay] = useState(0);
  const elapsedRef = useRef(0);
  const frameRef = useRef(null);
  const reducedMotion = useReducedMotion();
  const duration = Math.max(1, Number(durationSeconds) || 1);

  const emitElapsedPosition = useCallback((elapsed) => {
    emitPosition(positionAtProgress(metrics, elapsed / duration));
  }, [metrics, duration]);

  useEffect(() => {
    elapsedRef.current = 0;
    setElapsedDisplay(0);
    emitElapsedPosition(0);
    return () => {
      if (frameRef.current != null) cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
      emitPosition(null);
    };
  }, [previewKey, emitElapsedPosition]);

  useEffect(() => {
    if (reducedMotion && state === "playing") dispatch("pause");
  }, [reducedMotion, state]);

  useEffect(() => {
    if (state !== "playing" || reducedMotion) return undefined;
    let lastFrame = null;
    let lastDisplayUpdate = 0;
    const animate = (timestamp) => {
      if (lastFrame == null) lastFrame = timestamp;
      const deltaSeconds = Math.max(0, (timestamp - lastFrame) / 1000);
      lastFrame = timestamp;
      elapsedRef.current = Math.min(duration, elapsedRef.current + deltaSeconds);
      emitElapsedPosition(elapsedRef.current);

      if (timestamp - lastDisplayUpdate >= 100 || elapsedRef.current >= duration) {
        lastDisplayUpdate = timestamp;
        setElapsedDisplay(elapsedRef.current);
      }
      if (elapsedRef.current >= duration) {
        emitElapsedPosition(duration);
        dispatch("finish");
        frameRef.current = null;
        return;
      }
      frameRef.current = requestAnimationFrame(animate);
    };
    frameRef.current = requestAnimationFrame(animate);
    return () => {
      if (frameRef.current != null) cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
    };
  }, [state, reducedMotion, duration, emitElapsedPosition]);

  if (!metrics || !Number.isFinite(durationSeconds) || durationSeconds <= 0) return null;

  const stateLabel = reducedMotion
    ? "동작 줄이기 설정으로 출발점에 정지 표시"
    : state === "playing" ? "경로 미리보기 재생 중"
      : state === "paused" ? "일시정지"
        : state === "finished" ? "목적지 도착"
          : "재생 준비됨";
  const playLabel = state === "playing" ? "일시정지"
    : state === "paused" ? "재개"
      : state === "finished" ? "다시 재생" : "재생";
  const progress = Math.min(100, elapsedDisplay / duration * 100);

  function togglePlay() {
    if (reducedMotion) return;
    if (state === "playing") {
      dispatch("pause");
      return;
    }
    if (state === "finished") {
      elapsedRef.current = 0;
      setElapsedDisplay(0);
      emitElapsedPosition(0);
    }
    dispatch("play");
  }

  function restart() {
    elapsedRef.current = 0;
    setElapsedDisplay(0);
    emitElapsedPosition(0);
    dispatch("reset");
  }

  return <section className="map-preview-controls" aria-label="도보 경로 미리보기 제어">
    <div className="preview-control-heading">
      <b>🚶 경로 미리보기</b>
      <span role="status">{stateLabel}</span>
    </div>
    <progress aria-label="경로 미리보기 진행률" max="100" value={progress} />
    <div className="preview-control-row">
      <span>{formatDuration(elapsedDisplay)} / {formatDuration(duration)}</span>
      <div>
        <button type="button" onClick={togglePlay} disabled={reducedMotion} aria-label={playLabel}>{playLabel}</button>
        <button type="button" onClick={restart} aria-label="경로 미리보기를 처음부터 다시 보기">처음부터</button>
      </div>
    </div>
    <small>경로 재생 미리보기예요. 실제 이동·신호 대기와 다를 수 있으며 GPS를 추적하지 않습니다.</small>
  </section>;
}
