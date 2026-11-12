
import os
from pathlib import Path
from typing import Any, Dict

import requests
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import time
from copy import deepcopy
import csv
import math
import threading
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from fastapi.middleware.cors import CORSMiddleware


# backend/.env 파일에서 API 키 불러오기
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)
API_KEY = os.getenv("TDATA_API_KEY")
KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY")
KLID_SIGNAL_API_KEY = os.getenv("KLID_SIGNAL_API_KEY")


# 서울 T-Data 신호제어기 신호 잔여시간 Open API
TDATA_URL = (
    "https://t-data.seoul.go.kr/"
    "apig/apiman-gateway/"
    "tapi/v2xSignalPhaseTimingCurrentInfo/1.0"
)
FUSION_URL = (
    "https://t-data.seoul.go.kr/"
    "apig/apiman-gateway/"
    "tapi/v2xSignalPhaseTimingFusionCurrentInfo/1.0"
)
STATUS_URL = (
    "https://t-data.seoul.go.kr/"
    "apig/apiman-gateway/"
    "tapi/v2xSignalPhaseCurrentInfo/1.0"
)
KLID_API_BASE_URL = "https://apis.data.go.kr/B551982/rti"
KLID_INTERSECTION_URL = f"{KLID_API_BASE_URL}/crsrd_map_info"
KLID_SIGNAL_URL = f"{KLID_API_BASE_URL}/tl_drct_info"
KLID_SEOUL_CODE = "1100000000"
INTERSECTION_CSV = Path(__file__).resolve().parent / "data" / "intersections.csv"
SIGNAL_DEVICE_CSV = Path(__file__).resolve().parent / "data" / "remaining_time_signal_devices.csv"
SIGNAL_DEVICE_SOURCE_DATE = "2026-02-19"
KAKAO_WALK_URL = "https://dapi.kakao.com/v2/routing/walk"
GEOCODING_URL = "https://photon.komoot.io/api/"
geocode_cache = {}
geocode_lock = threading.Lock()
last_geocode_request = 0.0

def record_integration(name, started_at, success, error_type=None):
    """메모리 내 최소 외부 연동 관측값을 기록합니다. 입력/좌표/키는 기록하지 않습니다."""
    now = datetime.now(timezone.utc).isoformat()
    duration_ms = round((time.monotonic() - started_at) * 1000)
    with integration_state_lock:
        previous = integration_state.get(name, {})
        integration_state[name] = {
            "status": "ok" if success else "error",
            "lastCallAt": now,
            "lastSuccessAt": now if success else previous.get("lastSuccessAt"),
            "lastFailureAt": previous.get("lastFailureAt") if success else now,
            "lastErrorType": previous.get("lastErrorType") if success else error_type,
            "lastDurationMs": duration_ms,
        }


def integration_health(name, configured):
    if not configured:
        return {
            "configured": False, "status": "not_configured",
            "lastCallAt": None, "lastSuccessAt": None, "lastFailureAt": None,
            "lastErrorType": None, "lastDurationMs": None,
        }
    with integration_state_lock:
        state = dict(integration_state.get(name, {}))
    return {
        "configured": True,
        "status": state.pop("status", "unknown"),
        "lastCallAt": state.get("lastCallAt"),
        "lastSuccessAt": state.get("lastSuccessAt"),
        "lastFailureAt": state.get("lastFailureAt"),
        "lastErrorType": state.get("lastErrorType"),
        "lastDurationMs": state.get("lastDurationMs"),
    }


app = FastAPI(
    title="Signal Walk API",
    description="서울시 실시간 신호정보를 이용한 보행 최단시간 서비스",
    version="0.1.0",
)

# 신호등 API 응답을 임시 저장하는 공간
signal_cache = {}
route_signal_cache = {}

# 통합 API가 실시간 현시를 주므로 교차로 직접 조회도 짧게 캐시합니다.
CACHE_TTL = 15
ROUTE_SIGNAL_CACHE_TTL = 15
LIVE_SIGNAL_FRESHNESS_SECONDS = 30
ROUTE_SIGNAL_MATCH_RADIUS_M = 35
FALLBACK_SIGNAL_WAIT_SECONDS = 30
logger = logging.getLogger("signal_walk")
integration_state_lock = threading.Lock()
integration_state = {}
GREEN_SIGNAL_STATUSES = {
    "permissive-Movement-Allowed",
    "protected-Movement-Allowed",
}

# Shadow mode compares sources in a background task and never changes user responses.
SHADOW_COLLECTION_INTERVAL_SECONDS = 600
SHADOW_PAGE_SIZE = 1000
SHADOW_MAX_PAGES = 5
SHADOW_REQUEST_TIMEOUT_SECONDS = 4
SHADOW_INTERSECTION_MATCH_RADIUS_M = 75
shadow_collection_lock = threading.Lock()
shadow_last_scheduled_at = 0.0
shadow_comparison_lock = threading.Lock()
shadow_comparison_stats = {}

# The national map changes rarely; live signal snapshots refresh more often.
NATIONAL_MAP_CACHE_TTL_SECONDS = 6 * 60 * 60
NATIONAL_SIGNAL_CACHE_TTL_SECONDS = 180
NATIONAL_DATA_MAX_PAGES = 10
NATIONAL_REGION_CODES = (
    "1100000000", "2600000000", "2700000000", "2800000000",
    "2900000000", "3000000000", "3100000000", "3600000000",
    "4100000000", "4200000000", "4300000000", "4400000000",
    "4500000000", "4600000000", "4700000000", "4800000000",
    "5000000000",
)
national_map_lock = threading.Lock()
national_signal_lock = threading.Lock()
national_map_cache = {"timestamp": 0.0, "records": None, "availableRegions": None}
national_signal_cache = {}




def _nested_api_items(data):
    """Extract list/single-item shapes used by data.go.kr JSON envelopes."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("response", "body", "items", "item", "data", "result"):
        if key not in data:
            continue
        value = data[key]
        if key == "item" and isinstance(value, dict):
            return [value]
        found = _nested_api_items(value)
        if found:
            return found
    if any(key in data for key in ("crsrdId", "crsrd_id", "itstId", "itst_id")):
        return [data]
    return []


def _nested_total_count(data):
    if isinstance(data, dict):
        for key in ("totalCount", "total_count", "totalcount"):
            value = data.get(key)
            try:
                if value is not None:
                    return max(0, int(value))
            except (TypeError, ValueError):
                pass
        for key in ("response", "body", "items", "result"):
            if key in data:
                found = _nested_total_count(data[key])
                if found is not None:
                    return found
    return None


def _first_present(item, keys):
    for key in keys:
        if key in item and item[key] not in (None, ""):
            return item[key], key
    return None, None


def _as_finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


SHADOW_SIGNAL_DIRECTIONS = {
    "north": "nt", "east": "et", "south": "st", "west": "wt",
    "northeast": "ne", "southeast": "se", "southwest": "sw", "northwest": "nw",
}


def normalize_national_signal_item(item):
    """Normalize pedestrian fields without allowing national data into routing."""
    if not isinstance(item, dict):
        return None
    intersection_id, _ = _first_present(item, (
        "crsrdId", "crsrd_id", "itstId", "itst_id", "intersectionId", "intersection_id",
    ))
    if intersection_id is None:
        return None
    signals = {}
    for direction, prefix in SHADOW_SIGNAL_DIRECTIONS.items():
        status, _ = _first_present(item, (
            f"{prefix}PdsgStatNm", f"{prefix}PdsgSttusNm", f"{prefix}PdsgSttsNm",
            f"{prefix}PdsgStatusNm", f"{prefix}PedestrianSignalStatus",
        ))
        remaining, remaining_key = _first_present(item, (
            f"{prefix}PdsgRmdrCs", f"{prefix}PdsgRmndCs",
            f"{prefix}PdsgRmdrSec", f"{prefix}PdsgRemainSec",
            f"{prefix}PedestrianSignalRemainingSeconds",
        ))
        seconds = None
        numeric = _as_finite_number(remaining)
        if numeric is not None and numeric >= 0:
            key_lower = (remaining_key or "").casefold()
            if key_lower.endswith(("rmdrcs", "rmndcs", "remainingcs")):
                seconds = to_seconds(remaining)
            elif key_lower.endswith(("sec", "seconds")) or "remainingseconds" in key_lower:
                seconds = numeric
        signals[direction] = {"status": status, "remainingSeconds": seconds}
    region_code, _ = _first_present(item, ("stdgCd", "stdg_cd", "regionCode", "region_code"))
    return {
        "intersectionId": str(intersection_id),
        "regionCode": str(region_code) if region_code is not None else None,
        "pedestrianSignals": signals,
    }


def _canonical_signal_status(value):
    if value is None:
        return None
    value = " ".join(str(value).casefold().split())
    if not value:
        return None
    if value in {status.casefold() for status in GREEN_SIGNAL_STATUSES}:
        return "green"
    if any(token in value for token in ("stop", "remain", "red", "정지", "대기")):
        return "red"
    if any(token in value for token in ("allowed", "green", "진행", "가능")):
        return "green"
    return value


def _extract_map_intersection(item):
    intersection_id, _ = _first_present(item, (
        "crsrdId", "crsrd_id", "itstId", "itst_id", "intersectionId", "intersection_id",
    ))
    lat, _ = _first_present(item, (
        "lat", "latitude", "crsrdLat", "crsrd_lat", "itstLat", "mapCtptIntLat",
    ))
    lon, _ = _first_present(item, (
        "lon", "lng", "longitude", "lot", "crsrdLon", "crsrdLot",
        "crsrd_lon", "crsrd_lot", "itstLon", "mapCtptIntLot",
    ))
    lat_number, lon_number = _as_finite_number(lat), _as_finite_number(lon)
    if intersection_id is None or lat_number is None or lon_number is None:
        return None
    if not (-90 <= lat_number <= 90 and -180 <= lon_number <= 180):
        return None
    name, _ = _first_present(item, ("crsrdNm", "crsrd_nm", "itstNm", "name", "intersectionName"))
    region_code, _ = _first_present(item, ("stdgCd", "stdg_cd", "regionCode", "region_code"))
    region_name, _ = _first_present(item, ("lclgvNm", "lclgv_nm", "regionName", "region_name"))
    return {
        "intersectionId": str(intersection_id),
        "name": str(name) if name is not None else "",
        "lat": lat_number,
        "lon": lon_number,
        "regionCode": str(region_code) if region_code is not None else None,
        "regionName": str(region_name) if region_name is not None else None,
    }


def _fetch_national_pages(
    url,
    page_size=SHADOW_PAGE_SIZE,
    region_code=KLID_SEOUL_CODE,
    max_pages=SHADOW_MAX_PAGES,
):
    """Fetch paginated national API rows; omit stdgCd to request all regions."""
    records = []
    seen_pages = set()
    total_count = None
    for page in range(1, max_pages + 1):
        params = {
            "serviceKey": KLID_SIGNAL_API_KEY,
            "pageNo": page,
            "numOfRows": page_size,
            "type": "json",
        }
        if region_code is not None:
            params["stdgCd"] = region_code
        response = requests.get(
            url,
            params=params,
            timeout=SHADOW_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
        page_items = _nested_api_items(payload)
        if not page_items:
            break
        fingerprint = tuple(
            (
                str(_first_present(item, ("stdgCd", "stdg_cd", "regionCode", "region_code"))[0] or ""),
                str(_first_present(item, ("crsrdId", "crsrd_id", "itstId", "itst_id"))[0] or ""),
            )
            for item in page_items[:8]
        )
        if fingerprint in seen_pages:
            break
        seen_pages.add(fingerprint)
        records.extend(page_items)
        if total_count is None:
            total_count = _nested_total_count(payload)
        if total_count is not None and len(records) >= total_count:
            break
        if len(page_items) < page_size and total_count is None:
            break
    return records


def _match_national_signal(sample, national_by_id, national_map):
    identifier = str(sample["intersection"]["intersectionId"])
    if identifier in national_by_id:
        return national_by_id[identifier], "id"
    crossing = sample["intersection"]
    nearest = None
    for record in national_map:
        distance = haversine_m(
            crossing["lat"], crossing["lon"], record["lat"], record["lon"]
        )
        if nearest is None or distance < nearest[0]:
            nearest = (distance, record["intersectionId"])
    if nearest and nearest[0] <= SHADOW_INTERSECTION_MATCH_RADIUS_M:
        return national_by_id.get(nearest[1]), "coordinate"
    return None, None


def compare_signal_sources(samples, national_map_items, national_signal_items):
    """Return aggregate-only comparison statistics; never alters source samples."""
    national_map = [
        result for item in national_map_items
        if (result := _extract_map_intersection(item)) is not None
    ]
    national_by_id = {}
    for item in national_signal_items:
        normalized = normalize_national_signal_item(item)
        if normalized:
            national_by_id[normalized["intersectionId"]] = normalized

    matched = coordinate_matched = comparable_status = matching_status = 0
    comparable_time = 0
    absolute_time_differences = []
    live_samples = [item for item in samples if item.get("source") == "live"]
    for sample in live_samples:
        national, method = _match_national_signal(sample, national_by_id, national_map)
        if not national:
            continue
        matched += 1
        coordinate_matched += method == "coordinate"
        for direction, tdata_signal in sample.get("signals", {}).items():
            klid_signal = national["pedestrianSignals"].get(direction, {})
            tdata_status = _canonical_signal_status(tdata_signal.get("status"))
            klid_status = _canonical_signal_status(klid_signal.get("status"))
            if tdata_status is not None and klid_status is not None:
                comparable_status += 1
                matching_status += tdata_status == klid_status
            tdata_remaining = _as_finite_number(tdata_signal.get("remainingSeconds"))
            klid_remaining = _as_finite_number(klid_signal.get("remainingSeconds"))
            if tdata_remaining is not None and klid_remaining is not None:
                comparable_time += 1
                absolute_time_differences.append(abs(tdata_remaining - klid_remaining))

    return {
        "sampledIntersections": len(live_samples),
        "matchedIntersections": matched,
        "coordinateMatchedIntersections": coordinate_matched,
        "comparableDirections": comparable_status,
        "matchingStatuses": matching_status,
        "comparableRemainingTimes": comparable_time,
        "meanAbsoluteRemainingDifferenceSeconds": (
            round(sum(absolute_time_differences) / comparable_time, 3)
            if comparable_time else None
        ),
        "regionCode": KLID_SEOUL_CODE,
    }


def collect_national_signal_shadow(samples):
    """Run best-effort source comparison after the user response has already been sent."""
    if not KLID_SIGNAL_API_KEY or not samples:
        return
    started = time.monotonic()
    try:
        map_items = _fetch_national_pages(KLID_INTERSECTION_URL)
        signal_items = _fetch_national_pages(KLID_SIGNAL_URL)
        stats = compare_signal_sources(samples, map_items, signal_items)
        stats["mapRows"] = len(map_items)
        stats["signalRows"] = len(signal_items)
        stats["durationMs"] = round((time.monotonic() - started) * 1000)
        with shadow_comparison_lock:
            shadow_comparison_stats.clear()
            shadow_comparison_stats.update(stats)
        logger.info(
            "signal shadow comparison region=%s sampled=%d matched=%d coordinate_matched=%d "
            "status_pairs=%d status_matches=%d time_pairs=%d mean_abs_time_diff_s=%s "
            "map_rows=%d signal_rows=%d duration_ms=%d",
            stats["regionCode"], stats["sampledIntersections"], stats["matchedIntersections"],
            stats["coordinateMatchedIntersections"], stats["comparableDirections"],
            stats["matchingStatuses"], stats["comparableRemainingTimes"],
            stats["meanAbsoluteRemainingDifferenceSeconds"], stats["mapRows"],
            stats["signalRows"], stats["durationMs"],
        )
    except requests.exceptions.Timeout:
        logger.warning("signal shadow comparison failed stage=upstream error=timeout")
    except requests.exceptions.RequestException as exc:
        logger.warning(
            "signal shadow comparison failed stage=upstream error=%s",
            type(exc).__name__,
        )
    except (ValueError, TypeError) as exc:
        logger.warning(
            "signal shadow comparison failed stage=normalize error=%s",
            type(exc).__name__,
        )


def queue_signal_shadow_comparison(background_tasks, samples):
    """Rate-limited scheduling; user-facing request data is not changed."""
    global shadow_last_scheduled_at
    if not KLID_SIGNAL_API_KEY:
        return False
    live_samples = [sample for sample in samples if sample.get("source") == "live"]
    if not live_samples:
        return False
    now = time.monotonic()
    with shadow_collection_lock:
        if now - shadow_last_scheduled_at < SHADOW_COLLECTION_INTERVAL_SECONDS:
            return False
        shadow_last_scheduled_at = now
    background_tasks.add_task(collect_national_signal_shadow, deepcopy(live_samples))
    return True


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    web_index = Path(__file__).resolve().parent / "static" / "index.html"
    if web_index.is_file():
        return FileResponse(web_index)
    return {
        "service": "Signal Walk",
        "status": "running",
        "version": "0.1.0",
    }


def first_value(obj: Dict[str, Any], *keys: str):
    """주어진 키 중 처음 발견되는 값을 반환합니다."""
    for key in keys:
        if key in obj:
            return obj[key]
    return None







def to_seconds(value):
    """T-Data 잔여시간(0.1초 단위)을 초로 변환합니다."""
    if value is None or value == "":
        return None

    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return None

    if not numeric_value.is_integer() or numeric_value < 0:
        return None

    # 확인되지 않은 특수값은 계산에서 제외
    if numeric_value == 36001:
        return None

    # T-Data 명세의 단위는 1/10초입니다.
    return numeric_value / 10


def normalize_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """원본 신호정보를 서비스에서 사용하기 편한 구조로 변환합니다."""
    directions = {
        "north": ("ntPdsgStatNm", "ntPdsgRmdrCs"),
        "south": ("stPdsgStatNm", "stPdsgRmdrCs"),
        "east": ("etPdsgStatNm", "etPdsgRmdrCs"),
        "west": ("wtPdsgStatNm", "wtPdsgRmdrCs"),
        "northeast": ("nePdsgStatNm", "nePdsgRmdrCs"),
        "northwest": ("nwPdsgStatNm", "nwPdsgRmdrCs"),
        "southeast": ("sePdsgStatNm", "sePdsgRmdrCs"),
        "southwest": ("swPdsgStatNm", "swPdsgRmdrCs"),
    }

    pedestrian_signals = {}

    for direction, (status_key, remaining_key) in directions.items():
        raw_remaining = item.get(remaining_key)

        pedestrian_signals[direction] = {
            "status": item.get(status_key),
            "remainingSeconds": to_seconds(raw_remaining),
            "rawRemaining": raw_remaining,
        }

    return {
        "intersectionId": first_value(item, "itstId", "itst_id"),
        "equipmentId": first_value(item, "eqmnId", "eqmn_id"),
        "transmissionUtcTime": first_value(
            item, "trsmUtcTime", "trsm_utc_time"
        ),
        "messageCreatedTime": first_value(
            item, "msgCreatTime", "msg_creat_time"
        ),
        "pedestrianSignals": pedestrian_signals,
        "raw": item,
    }


def extract_items(data: Any):
    """API 응답에서 신호정보 배열을 찾아 반환합니다."""
    if isinstance(data, list):
        return data

    if not isinstance(data, dict):
        return []

    for key in ("data", "items", "item", "body", "result"):
        value = data.get(key)

        if isinstance(value, list):
            return value

        if isinstance(value, dict):
            nested = extract_items(value)
            if nested:
                return nested

    return []


def load_national_intersections():
    """Load each top-level jurisdiction explicitly; an omitted code defaults to Seoul."""
    if not KLID_SIGNAL_API_KEY:
        return None
    now = time.monotonic()
    with national_map_lock:
        cached_records = national_map_cache.get("records")
        if cached_records is not None and now - national_map_cache["timestamp"] < NATIONAL_MAP_CACHE_TTL_SECONDS:
            return cached_records

        records_by_key = {}
        available_regions = set()
        failed_regions = []
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {
                region_code: executor.submit(
                    _fetch_national_pages,
                    KLID_INTERSECTION_URL,
                    region_code=region_code,
                    max_pages=NATIONAL_DATA_MAX_PAGES,
                )
                for region_code in NATIONAL_REGION_CODES
            }
            for region_code, future in futures.items():
                try:
                    items = future.result()
                except (requests.exceptions.RequestException, ValueError, TypeError) as exc:
                    failed_regions.append(region_code)
                    logger.warning(
                        "national intersection map request failed region=%s error=%s",
                        region_code, type(exc).__name__,
                    )
                    continue
                for item in items:
                    record = _extract_map_intersection(item)
                    if not record or not record["name"]:
                        continue
                    if not record["regionCode"]:
                        record["regionCode"] = region_code
                    key = (record["regionCode"], record["intersectionId"])
                    records_by_key[key] = record
                    available_regions.add(record["regionCode"])

        records = list(records_by_key.values())
        if not records:
            logger.warning("national intersection map returned no usable records")
            return cached_records
        national_map_cache.update({
            "timestamp": now,
            "records": records,
            "availableRegions": frozenset(available_regions),
        })
        logger.info(
            "national intersection map refreshed records=%d available_regions=%d failed_regions=%d",
            len(records), len(available_regions), len(failed_regions),
        )
        return records


def load_national_signal_snapshot(region_code=None):
    """Load a short-lived pedestrian-signal snapshot for one jurisdiction."""
    if not KLID_SIGNAL_API_KEY:
        return None
    region_key = str(region_code) if region_code else None
    # Map rows are the source of truth for jurisdictions that currently publish data.
    # Avoid a second API call for a region that returned no usable map records.
    if region_key:
        load_national_intersections()
        with national_map_lock:
            available_regions = national_map_cache.get("availableRegions")
        if available_regions is not None and region_key not in available_regions:
            logger.info("national signal snapshot skipped unavailable_region=%s", region_key)
            return None
    now = time.monotonic()
    with national_signal_lock:
        cached_snapshot = national_signal_cache.get(region_key)
        if cached_snapshot and now - cached_snapshot["timestamp"] < NATIONAL_SIGNAL_CACHE_TTL_SECONDS:
            return cached_snapshot
        try:
            items = _fetch_national_pages(
                KLID_SIGNAL_URL,
                region_code=region_key,
                max_pages=NATIONAL_DATA_MAX_PAGES,
            )
        except (requests.exceptions.RequestException, ValueError, TypeError) as exc:
            logger.warning(
                "national signal snapshot request failed region=%s error=%s",
                region_key or "all", type(exc).__name__,
            )
            return cached_snapshot
        by_intersection = {}
        id_candidates = {}
        for item in items:
            normalized = normalize_national_signal_item(item)
            if not normalized:
                continue
            if not normalized["regionCode"] and region_key:
                normalized["regionCode"] = region_key
            key = (normalized.get("regionCode") or "", normalized["intersectionId"])
            by_intersection[key] = normalized
            id_candidates.setdefault(normalized["intersectionId"], []).append(normalized)
        if not by_intersection:
            logger.warning("national signal snapshot returned no usable records region=%s", region_key or "all")
            return cached_snapshot
        by_id = {
            identifier: rows[0]
            for identifier, rows in id_candidates.items()
            if len(rows) == 1
        }
        snapshot = {
            "timestamp": now,
            "observedAt": time.time(),
            "byIntersection": by_intersection,
            "byId": by_id,
        }
        national_signal_cache[region_key] = snapshot
        return snapshot


def load_intersections():
    """Use nationwide live map records when available, retaining the Seoul CSV fallback."""
    national_records = load_national_intersections()
    if national_records is not None:
        return national_records
    if not INTERSECTION_CSV.exists():
        return []
    records = []
    with INTERSECTION_CSV.open("r", encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            try:
                lat = float(row.get("mapCtptIntLat", ""))
                lon = float(row.get("mapCtptIntLot", ""))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(lat) or not math.isfinite(lon):
                continue
            records.append({
                "intersectionId": row.get("itstId"),
                "name": row.get("itstNm"),
                "lat": lat,
                "lon": lon,
                "regionCode": KLID_SEOUL_CODE,
                "regionName": "서울특별시",
            })
    return records


@lru_cache(maxsize=1)
def load_signal_devices():
    """서울시 잔여시간 표시 장치 현황의 실제 설치 좌표를 읽습니다."""
    if not SIGNAL_DEVICE_CSV.exists():
        return []
    records = []
    with SIGNAL_DEVICE_CSV.open("r", encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            try:
                lat = float(row.get("lat", ""))
                lon = float(row.get("lon", ""))
                device_count = int(row.get("deviceCount", "1"))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(lat) and math.isfinite(lon)):
                continue
            records.append({
                "lat": lat,
                "lon": lon,
                "deviceCount": device_count,
                "managementIds": row.get("managementIds", ""),
                "intersectionNames": row.get("intersectionNames", ""),
                "districts": row.get("districts", ""),
                "addresses": row.get("addresses", ""),
                "intersectionTypes": row.get("intersectionTypes", ""),
                "colors": row.get("colors", ""),
                "xKorea2000": row.get("xKorea2000", ""),
                "yKorea2000": row.get("yKorea2000", ""),
            })
    return records


def haversine_m(lat1, lon1, lat2, lon2):
    radius = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def point_to_route_distance_m(lat, lon, path_points):
    """교차로 중심점에서 위경도 경로 선분까지의 최소 근사 거리(미터)."""
    return point_to_route_metrics(lat, lon, path_points)[0]


def point_to_route_metrics(lat, lon, path_points):
    """교차로 중심점의 경로 최소거리와 경로 시작점부터의 거리(미터)."""
    if not path_points:
        return math.inf, 0.0
    longitude_scale = 111320 * math.cos(math.radians(lat))
    route_xy = [
        ((point_lon - lon) * longitude_scale, (point_lat - lat) * 110540)
        for point_lat, point_lon in path_points
    ]
    if len(route_xy) == 1:
        return math.hypot(*route_xy[0]), 0.0

    nearest = math.inf
    nearest_progress = 0.0
    traveled = 0.0
    for (x1, y1), (x2, y2) in zip(route_xy, route_xy[1:]):
        dx, dy = x2 - x1, y2 - y1
        segment_length = math.hypot(dx, dy)
        if segment_length == 0:
            fraction = 0.0
            distance = math.hypot(x1, y1)
        else:
            fraction = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / (segment_length * segment_length)))
            distance = math.hypot(x1 + fraction * dx, y1 + fraction * dy)
        if distance < nearest:
            nearest = distance
            nearest_progress = traveled + fraction * segment_length
        traveled += segment_length
    return nearest, nearest_progress


@app.get("/api/geocode")
def geocode(query: str):
    """사용자가 직접 제출한 주소/장소 검색을 좌표 후보로 변환합니다."""
    normalized_query = " ".join(query.split())
    if len(normalized_query) < 2 or len(normalized_query) > 120:
        raise HTTPException(status_code=422, detail="검색어는 2~120자로 입력해 주세요.")

    cache_key = normalized_query.casefold()
    cached = geocode_cache.get(cache_key)
    if cached and time.time() - cached["timestamp"] < 86400:
        return {"query": normalized_query, "results": deepcopy(cached["results"]), "cached": True}

    global last_geocode_request
    try:
        # Photon 공개 인스턴스의 부담을 줄이도록 요청을 초당 1회 이하로 제한합니다.
        with geocode_lock:
            wait_seconds = 1.0 - (time.monotonic() - last_geocode_request)
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            response = requests.get(
                GEOCODING_URL,
                params={"q": normalized_query, "limit": 5},
                headers={"User-Agent": "SignalWalk/0.2 (local pedestrian routing app)", "Accept-Language": "ko"},
                timeout=10,
            )
            last_geocode_request = time.monotonic()
        response.raise_for_status()
        data = response.json()
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=504, detail="장소 검색 응답 시간이 초과되었습니다.")
    except requests.exceptions.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"장소 검색 서비스 연결 실패: {type(exc).__name__}")
    except ValueError:
        raise HTTPException(status_code=502, detail="장소 검색 응답을 해석할 수 없습니다.")

    results = []
    for feature in data.get("features", []):
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        properties = feature.get("properties", {})
        if len(coordinates) < 2:
            continue
        lon, lat = coordinates[:2]
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        label_parts = [properties.get("name"), properties.get("street"), properties.get("housenumber"), properties.get("district"), properties.get("city"), properties.get("state")]
        label = ", ".join(dict.fromkeys(str(part) for part in label_parts if part))
        results.append({"label": label or normalized_query, "lat": lat, "lon": lon})

    geocode_cache[cache_key] = {"timestamp": time.time(), "results": results}
    return {"query": normalized_query, "results": results, "cached": False}


@app.get("/api/places/search")
def search_kakao_places(query: str):
    """카카오 로컬 키워드 검색으로 장소 후보를 찾아 좌표를 반환합니다."""
    normalized_query = " ".join(query.split())
    if len(normalized_query) < 2 or len(normalized_query) > 120:
        raise HTTPException(status_code=422, detail="검색어는 2~120자로 입력해 주세요.")
    if not KAKAO_REST_API_KEY:
        raise HTTPException(status_code=503, detail="장소 검색을 사용하려면 backend/.env의 KAKAO_REST_API_KEY를 설정해 주세요.")

    cache_key = f"kakao:{normalized_query.casefold()}"
    cached = geocode_cache.get(cache_key)
    if cached and time.time() - cached["timestamp"] < 86400:
        return {"query": normalized_query, "results": deepcopy(cached["results"]), "cached": True}

    request_started = time.monotonic()
    try:
        response = requests.get(
            "https://dapi.kakao.com/v2/local/search/keyword.json",
            params={"query": normalized_query, "size": 10},
            headers={"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"},
            timeout=10,
        )
        if response.status_code in (401, 403):
            record_integration("kakao_places", request_started, False, "authentication")
            raise HTTPException(status_code=502, detail="카카오 장소 검색 인증에 실패했습니다. REST API 키와 Kakao Local 사용 설정을 확인해 주세요.")
        if response.status_code == 429:
            record_integration("kakao_places", request_started, False, "rate_limit")
            raise HTTPException(status_code=503, detail="카카오 장소 검색 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.")
        response.raise_for_status()
        data = response.json()
        record_integration("kakao_places", request_started, True)
    except HTTPException:
        raise
    except requests.exceptions.Timeout:
        record_integration("kakao_places", request_started, False, "timeout")
        raise HTTPException(status_code=504, detail="카카오 장소 검색 응답 시간이 초과되었습니다.")
    except requests.exceptions.RequestException as exc:
        record_integration("kakao_places", request_started, False, "upstream_error")
        raise HTTPException(status_code=502, detail=f"카카오 장소 검색 연결 실패: {type(exc).__name__}")
    except ValueError:
        record_integration("kakao_places", request_started, False, "invalid_json")
        raise HTTPException(status_code=502, detail="카카오 장소 검색 응답을 해석할 수 없습니다.")

    results = []
    for place in data.get("documents", []):
        try:
            lon, lat = float(place["x"]), float(place["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        label = place.get("place_name") or place.get("address_name") or normalized_query
        address = place.get("road_address_name") or place.get("address_name")
        category = place.get("category_name")
        details = " · ".join(part for part in (category, address) if part)
        results.append({"label": label, "lat": lat, "lon": lon, "address": address, "category": category, "placeUrl": place.get("place_url"), "details": details})

    geocode_cache[cache_key] = {"timestamp": time.time(), "results": results}
    return {"query": normalized_query, "results": results, "cached": False}


def parse_fusion_items(data):
    if isinstance(data, dict) and any(key in data for key in ("itstId", "itst_id")):
        return [data]
    return [item for item in extract_items(data) if isinstance(item, dict)]


def estimated_signal_wait(item):
    """방향 판별 전 MVP 추정: 각 교차로의 보행 잔여시간 중 작은 값."""
    values = []
    for direction in ("nt", "st", "et", "wt", "ne", "nw", "se", "sw"):
        raw = item.get(f"{direction}PdsgRmdrCs")
        seconds = to_seconds(raw)
        if seconds is not None and 0 <= seconds <= 180:
            values.append(seconds)
    if values:
        return min(values), "live"
    # 데이터 미수신 시 알려진 보행주기 정보 없이 30초/교차로만 사용
    return 30.0, "fallback"


def get_route_signal_estimate(crossing):
    intersection_id = str(crossing["intersectionId"])
    region_code = str(crossing.get("regionCode") or "")
    cache_key = f"{region_code}:{intersection_id}"
    cached = route_signal_cache.get(cache_key)
    if cached and time.time() - cached["timestamp"] < ROUTE_SIGNAL_CACHE_TTL:
        return cached["source"], deepcopy(cached["signals"]), cached["observedAt"]

    source = "fallback"
    signals = {}
    national_snapshot = load_national_signal_snapshot(region_code or None)
    if national_snapshot:
        national_item = national_snapshot["byIntersection"].get((region_code, intersection_id))
        if national_item is None:
            national_item = national_snapshot["byId"].get(intersection_id)
        if national_item is not None:
            signals = deepcopy(national_item["pedestrianSignals"])
            if any(value.get("remainingSeconds") is not None or value.get("status") for value in signals.values()):
                source = "live"
                observed_at = national_snapshot["observedAt"]
                route_signal_cache[cache_key] = {
                    "timestamp": time.time(), "observedAt": observed_at,
                    "source": source, "signals": signals,
                }
                return source, deepcopy(signals), observed_at

    # T-Data remains a fallback for the Seoul-only CSV and when the national API is unavailable.
    if API_KEY and region_code in ("", KLID_SEOUL_CODE):
        direction_prefixes = {
            "north": "nt", "south": "st", "east": "et", "west": "wt",
            "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
        }
        params = {
            "apikey": API_KEY,
            "type": "json",
            "pageNo": 1,
            "numOfRows": 10,
            "itstId": intersection_id,
        }
        request_started = time.monotonic()
        try:
            signal_response = requests.get(FUSION_URL, params=params, timeout=5)
            if signal_response.ok:
                items = parse_fusion_items(signal_response.json())
                if items:
                    item = items[0]
                    for direction, prefix in direction_prefixes.items():
                        signals[direction] = {
                            "status": item.get(f"{prefix}PdsgStatNm"),
                            "remainingSeconds": to_seconds(item.get(f"{prefix}PdsgRmdrCs")),
                        }
                    if any(value["remainingSeconds"] is not None or value["status"] for value in signals.values()):
                        source = "live"
                record_integration("tdata", request_started, source == "live", None if source == "live" else "empty_signal_data")
            else:
                record_integration("tdata", request_started, False, f"http_{signal_response.status_code}")
        except requests.exceptions.Timeout:
            record_integration("tdata", request_started, False, "timeout")
        except requests.exceptions.RequestException:
            record_integration("tdata", request_started, False, "upstream_error")
        except ValueError:
            record_integration("tdata", request_started, False, "invalid_json")

    observed_at = time.time()
    route_signal_cache[cache_key] = {
        "timestamp": observed_at, "observedAt": observed_at,
        "source": source, "signals": signals,
    }
    return source, deepcopy(signals), observed_at


def predict_signal_wait(signals, eta_seconds, sample_age_seconds=0):
    """도착 시점에 남을 신호시간을 추정합니다. 실제 횡단 방향은 미확인입니다."""
    estimates = []
    for direction, signal in signals.items():
        status = signal.get("status")
        remaining = signal.get("remainingSeconds")
        if remaining is not None:
            remaining = max(0.0, float(remaining) - max(0.0, sample_age_seconds))
        if status == "stop-And-Remain" and remaining is not None:
            if eta_seconds < remaining:
                wait = remaining - eta_seconds
                message = "현재 빨간불 잔여시간에서 도착 시간을 뺐어요"
            else:
                wait = FALLBACK_SIGNAL_WAIT_SECONDS
                message = "현재 빨간불 종료 뒤 다음 보행 주기를 몰라 30초로 가정했어요"
        elif status in GREEN_SIGNAL_STATUSES and remaining is not None and eta_seconds <= remaining:
            wait = 0.0
            message = "현재 보행 가능 신호가 도착 예상까지 이어질 수 있어요"
        elif status in GREEN_SIGNAL_STATUSES and remaining is not None:
            wait = FALLBACK_SIGNAL_WAIT_SECONDS
            message = "현재 녹색 신호가 끝난 뒤 주기 정보가 없어 30초로 가정했어요"
        else:
            wait = FALLBACK_SIGNAL_WAIT_SECONDS
            message = "도착 시점의 신호 주기 정보가 없어 30초로 가정했어요"
        estimates.append((wait, direction, status, remaining, message))
    if not estimates:
        return FALLBACK_SIGNAL_WAIT_SECONDS, None, None, None, "실시간 신호를 받지 못해 30초로 가정했어요"
    recognized = [
        entry for entry in estimates
        if entry[2] == "stop-And-Remain" or entry[2] in GREEN_SIGNAL_STATUSES
    ]
    if not recognized:
        return FALLBACK_SIGNAL_WAIT_SECONDS, None, None, None, "신호 상태를 확인할 수 없어 30초로 가정했어요"
    return min(recognized, key=lambda entry: entry[0])


@app.get("/api/intersections/nearby")
def nearby_intersections(lat: float, lon: float, radius_m: float = 800, limit: int = 30):
    """경로점 주변 T-Data 교차로 후보를 찾습니다."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=422, detail="좌표 범위가 올바르지 않습니다.")
    if radius_m <= 0 or radius_m > 5000 or limit <= 0 or limit > 100:
        raise HTTPException(status_code=422, detail="검색 반경 또는 개수 범위가 올바르지 않습니다.")
    national_records = load_national_intersections()
    records = national_records if national_records is not None else load_intersections()
    data_source = "KLID nationwide API" if national_records is not None else "T-Data CSV"
    nearby = []
    for item in records:
        distance = haversine_m(lat, lon, item["lat"], item["lon"])
        if distance <= radius_m:
            nearby.append({**item, "distanceMeters": round(distance)})
    nearby.sort(key=lambda item: item["distanceMeters"])
    return {"count": min(len(nearby), limit), "intersections": nearby[:limit], "dataSource": data_source}


@app.get("/api/intersections/search")
def search_intersections(query: str, limit: int = 20):
    """T-Data 교차로 공개 데이터에서 교차로 이름을 검색합니다."""
    normalized_query = " ".join(query.split()).casefold()
    if len(normalized_query) < 2 or len(normalized_query) > 80:
        raise HTTPException(status_code=422, detail="교차로 이름을 두 글자 이상 입력해 주세요.")
    if limit < 1 or limit > 50:
        raise HTTPException(status_code=422, detail="검색 결과 개수는 1~50 사이여야 합니다.")

    national_records = load_national_intersections()
    records = national_records if national_records is not None else load_intersections()
    data_source = "KLID nationwide API" if national_records is not None else "T-Data CSV"
    matches = [
        crossing for crossing in records
        if crossing.get("name") and normalized_query in crossing["name"].casefold()
    ]
    matches.sort(key=lambda crossing: (
        crossing["name"].casefold() != normalized_query,
        not crossing["name"].casefold().startswith(normalized_query),
        crossing["name"].casefold(),
    ))
    return {"count": min(len(matches), limit), "intersections": matches[:limit], "dataSource": data_source}


@app.get("/api/map/signals")
def map_signals(background_tasks: BackgroundTasks, lat: float, lon: float, radius_m: float = 700, limit: int = 6):
    """지도 중심 주변 교차로와 방향별 실시간 보행신호를 가져옵니다."""
    nearby = nearby_intersections(lat, lon, radius_m, limit)
    signals = []
    shadow_samples = []
    for crossing in nearby["intersections"]:
        source, directions, observed_at = get_route_signal_estimate(crossing)
        if source == "live":
            shadow_samples.append({
                "intersection": crossing,
                "source": source,
                "signals": directions,
                "observedAt": observed_at,
            })
        current_remaining = [
            value["remainingSeconds"] for value in directions.values()
            if value.get("remainingSeconds") is not None
        ]
        signals.append({
            **crossing,
            "signalWaitSeconds": round(min(current_remaining) if current_remaining else FALLBACK_SIGNAL_WAIT_SECONDS),
            "estimateSource": source,
            "observedAt": observed_at,
            "pedestrianSignals": directions,
        })
    result = {"count": len(signals), "signals": signals, "dataSource": nearby["dataSource"]}
    return result


@app.get("/api/map/signal-devices")
def map_signal_devices(lat: float, lon: float, radius_m: float = 700, limit: int = 300):
    """서울시 잔여시간 표시 장치 현황의 설치 지점을 지도에 제공합니다."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=422, detail="좌표 범위가 올바르지 않습니다.")
    if radius_m <= 0 or radius_m > 5000 or limit <= 0 or limit > 500:
        raise HTTPException(status_code=422, detail="검색 반경 또는 개수 범위가 올바르지 않습니다.")
    devices = []
    for device in load_signal_devices():
        distance = haversine_m(lat, lon, device["lat"], device["lon"])
        if distance <= radius_m:
            devices.append({**device, "distanceMeters": round(distance)})
    devices.sort(key=lambda item: item["distanceMeters"])
    return {
        "count": min(len(devices), limit),
        "devices": devices[:limit],
        "dataSource": "서울시 잔여시간 표시 신호등 현황",
        "sourceDate": SIGNAL_DEVICE_SOURCE_DATE,
        "coordinateSystem": "EPSG:5186 추정 변환, WGS84 표시",
        "isLive": False,
    }


def find_route_signal_crossings(intersections, path_points, max_distance_m=ROUTE_SIGNAL_MATCH_RADIUS_M):
    """경로 주변 교차로 후보를 진행 순서대로 반환합니다. 실제 횡단점/방향 연결은 하지 않습니다."""
    matches = []
    for crossing in intersections:
        nearest, progress = point_to_route_metrics(crossing["lat"], crossing["lon"], path_points)
        if nearest <= max_distance_m:
            matches.append({
                **crossing,
                "routeProgressMeters": round(progress),
                "routeDistanceMeters": round(nearest, 1),
            })
    return sorted(matches, key=lambda item: item["routeProgressMeters"])


def classify_signal_estimate(source, sample_age_seconds):
    """가시화용 신뢰도 구분. 횡단 방향이 미연결이므로 live도 낮은 신뢰도입니다."""
    age = max(0.0, float(sample_age_seconds or 0))
    if source != "live":
        return "very_low", "assumed_no_live_data", "매우 낮음 · 실시간 신호 미수신, 교차로당 30초 임시값"
    if age > LIVE_SIGNAL_FRESHNESS_SECONDS:
        return "very_low", "stale_live_data", f"매우 낮음 · 신호값이 {round(age)}초 경과함"
    return "low", "direction_unverified", "낮음 · 실시간 신호값이나 실제 횡단 방향 미확인"


def select_route_candidate(candidates, mode):
    """신호 비교가 불가능하면 0초를 최적값 취급하지 않고 걷는 시간만 비교합니다."""
    if mode == "distance":
        return min(candidates, key=lambda item: item["distanceMeters"]), "shortest_distance"
    live_candidates = [
        item for item in candidates
        if item.get("signals") and item.get("liveSignalCount", 0) > 0
    ]
    if live_candidates:
        return min(live_candidates, key=lambda item: item["estimatedTotalSeconds"]), "low_confidence_live_signal"
    return min(candidates, key=lambda item: item["walkingSeconds"]), "walking_time_no_live_signal"


def fetch_kakao_walk_candidate(route_mode, start_lat, start_lon, end_lat, end_lon, api_key):
    """경로 후보 한 건을 조회해 실패를 격리하고, 좌표 없는 진단값만 반환합니다."""
    started_at = time.monotonic()
    data, failure = None, None
    try:
        response = requests.get(
            KAKAO_WALK_URL,
            headers={"Authorization": f"KakaoAK {api_key}"},
            params={
                "start_x": start_lon, "start_y": start_lat,
                "end_x": end_lon, "end_y": end_lat,
                "input_coord": "WGS84", "output_coord": "WGS84",
                "route_mode": route_mode,
            },
            timeout=20,
        )
        if response.status_code in (401, 403):
            failure = "authentication"
        elif response.status_code == 429:
            failure = "rate_limit"
        else:
            response.raise_for_status()
            data = response.json()
    except requests.exceptions.Timeout:
        failure = "timeout"
    except requests.exceptions.RequestException:
        failure = "upstream_error"
    except ValueError:
        failure = "invalid_json"
    record_integration("kakao_walk", started_at, failure is None, failure)
    duration_ms = round((time.monotonic() - started_at) * 1000)
    if failure:
        logger.warning("kakao_walk mode=%s outcome=%s duration_ms=%s", route_mode, failure, duration_ms)
    else:
        logger.info("kakao_walk mode=%s outcome=ok duration_ms=%s", route_mode, duration_ms)
    return {"routeMode": route_mode, "data": data, "failure": failure, "durationMs": duration_ms}


@app.get("/api/route")
def pedestrian_route(background_tasks: BackgroundTasks, start_lat: float, start_lon: float, end_lat: float, end_lon: float, mode: str = "time", walking_speed_mps: float = 1.2):
    """카카오 도보 경로 후보에 T-Data 보행신호 대기 추정치를 더해 반환합니다."""
    for lat, lon in ((start_lat, start_lon), (end_lat, end_lon)):
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(status_code=422, detail="좌표 범위가 올바르지 않습니다.")
    if mode not in ("distance", "time"):
        raise HTTPException(status_code=422, detail="mode는 distance 또는 time이어야 합니다.")
    if not 0.5 <= walking_speed_mps <= 2.0:
        raise HTTPException(status_code=422, detail="walking_speed_mps는 0.5~2.0 사이여야 합니다.")
    if not KAKAO_REST_API_KEY:
        raise HTTPException(status_code=503, detail="카카오 도보 경로를 사용하려면 backend/.env의 KAKAO_REST_API_KEY를 설정해 주세요.")

    # Kakao Walk returns one route per route_mode. For distance, request the
    # shortest mode; for signal-aware time, compare distinct available modes.
    route_modes = ["SHORTEST"] if mode == "distance" else ["BROAD_FIRST", "SHORTEST", "ACCESSIBLE"]
    with ThreadPoolExecutor(max_workers=len(route_modes)) as executor:
        route_attempts = list(executor.map(
            lambda route_mode: fetch_kakao_walk_candidate(
                route_mode, start_lat, start_lon, end_lat, end_lon, KAKAO_REST_API_KEY
            ),
            route_modes,
        ))
    if any(attempt["failure"] == "authentication" for attempt in route_attempts):
        raise HTTPException(status_code=502, detail="카카오 도보 경로 인증에 실패했습니다. REST API 키와 카카오맵 API 사용 설정을 확인해 주세요.")
    route_responses = [
        (attempt["routeMode"], attempt["data"])
        for attempt in route_attempts if attempt["data"] is not None
    ]
    candidate_failures = [
        {"routeMode": attempt["routeMode"], "reason": attempt["failure"], "durationMs": attempt["durationMs"]}
        for attempt in route_attempts if attempt["failure"]
    ]
    if not route_responses:
        failures = {attempt["failure"] for attempt in route_attempts}
        if failures == {"rate_limit"}:
            raise HTTPException(status_code=503, detail="카카오 도보 경로 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.")
        if failures == {"timeout"}:
            raise HTTPException(status_code=504, detail="카카오 도보 경로 응답 시간이 초과되었습니다.")
        raise HTTPException(status_code=502, detail="카카오 도보 경로 후보를 모두 불러오지 못했습니다.")

    candidates = []
    all_intersections = load_intersections()
    route_signatures = set()
    shadow_samples = {}
    for route_mode, data in route_responses:
        route = data.get("route") or {}
        if data.get("status") != "OK" or not route:
            continue
        coords = []
        for leg in route.get("legs", []):
            for step in leg.get("steps", []):
                for point in step.get("path", {}).get("points", []):
                    if len(point) >= 2:
                        coords.append([float(point[0]), float(point[1])])
        if len(coords) < 2:
            continue
        signature = tuple((round(point[0], 5), round(point[1], 5)) for point in coords)
        if signature in route_signatures:
            continue
        route_signatures.add(signature)
        properties = route.get("properties", {})
        path_points = [(point[1], point[0]) for point in coords if len(point) >= 2]
        route_signals = find_route_signal_crossings(all_intersections, path_points)
        live_signals = []
        estimated_wait = 0.0
        live_count = 0
        for crossing in route_signals:
            progress = crossing["routeProgressMeters"]
            source, directions, observed_at = get_route_signal_estimate(crossing)
            if source == "live":
                shadow_samples.setdefault(str(crossing["intersectionId"]), {
                    "intersection": crossing,
                    "source": source,
                    "signals": directions,
                    "observedAt": observed_at,
                })
            sample_age = max(0.0, time.time() - observed_at)
            eta_seconds = progress / walking_speed_mps
            wait, direction, status, remaining, message = predict_signal_wait(
                directions, eta_seconds, sample_age
            )
            confidence, estimate_status, confidence_label = classify_signal_estimate(source, sample_age)
            estimated_wait += wait
            live_count += source == "live"
            live_signals.append({
                **crossing, "arrivalSeconds": round(eta_seconds),
                "estimatedWaitSeconds": round(wait, 1), "estimateSource": source,
                "sampleAgeSeconds": round(sample_age, 1),
                "estimateConfidence": confidence, "estimateStatus": estimate_status,
                "estimateLabel": confidence_label,
                "observedAt": observed_at, "forecastDirection": direction,
                "forecastStatus": status, "forecastRemainingSeconds": remaining,
                "greenMatchSpeedMps": round(progress / max(remaining - 2, 1), 2)
                    if status == "stop-And-Remain" and remaining is not None and remaining > 2 else None,
                "forecastMessage": message, "pedestrianSignals": directions,
            })
        distance_meters = float(properties.get("totalDistance", 0))
        walking_seconds = distance_meters / walking_speed_mps
        candidates.append({
            "id": len(candidates),
            "routeMode": route_mode,
            "routeModeLabel": {"BROAD_FIRST": "넓은 길 우선", "SHORTEST": "최단 경로", "ACCESSIBLE": "편안한 길"}.get(route_mode, route_mode),
            "distanceMeters": round(distance_meters),
            "walkingSeconds": round(walking_seconds),
            "providerWalkingSeconds": round(float(properties.get("totalTime", 0))),
            "walkingSpeedMps": walking_speed_mps,
            "signalWaitSeconds": round(estimated_wait),
            "estimatedTotalSeconds": round(walking_seconds + estimated_wait),
            "signals": live_signals,
            "geometry": {"type": "LineString", "coordinates": coords},
            "liveSignalCount": live_count,
            "signalEstimateStatus": (
                "no_matched_crossings" if not route_signals
                else "direction_unverified" if live_count
                else "assumed_no_live_data"
            ),
            "signalEstimateConfidence": (
                "none" if not route_signals
                else "low" if live_count
                else "very_low"
            ),
            "signalEstimateLabel": (
                "확인 불가 · 경로 35m 안에 교차로 후보가 없음" if not route_signals
                else "낮음 · 실제 횡단 방향 미확인" if live_count
                else "매우 낮음 · 실시간 신호 미수신, 30초 임시값 사용"
            ),
        })

    if not candidates:
        raise HTTPException(status_code=404, detail="카카오에서 선택한 두 위치 사이의 도보 경로를 찾지 못했습니다.")

    selected, selection_basis = select_route_candidate(candidates, mode)
    selected = {**selected, "selectionBasis": selection_basis}
    if selection_basis == "walking_time_no_live_signal":
        selected["signalWaitSeconds"] = None
        selected["estimatedTotalSeconds"] = selected["walkingSeconds"]
    selected_mode = "distance" if mode == "distance" else "estimatedTotalTime"
    response = {
        "success": True,
        "mode": selected_mode,
        "selectedRoute": selected,
        "candidates": candidates,
        "estimateNotice": f"경로 중심선 기준 {ROUTE_SIGNAL_MATCH_RADIUS_M}m 이내 교차로 후보와 선택 속도 {walking_speed_mps:.1f}m/s를 사용한 참고 추정입니다. 실제 보행 횡단 위치·방향 연결이나 신호 주기는 확인되지 않았으며, 관측 통행으로 보정되지 않았습니다.",
        "signalEstimateStatus": selected["signalEstimateStatus"],
        "signalEstimateConfidence": selected["signalEstimateConfidence"],
        "signalEstimateLabel": selected["signalEstimateLabel"],
        "selectionBasis": selection_basis,
        "candidateFailures": candidate_failures,
        "candidateDiagnostics": [
            {"routeMode": attempt["routeMode"], "durationMs": attempt["durationMs"],
             "status": "ok" if attempt["failure"] is None else attempt["failure"]}
            for attempt in route_attempts
        ],
        "signalDataAvailable": any(candidate["liveSignalCount"] > 0 for candidate in candidates),
        "routeProvider": "Kakao Walk",
    }
    return response


@app.get("/api/transit-route")
def transit_route(start_lat: float, start_lon: float, end_lat: float, end_lon: float):
    """Kakao 대중교통 경로를 받아 지도 표시용 경로와 요약으로 정리합니다."""
    for lat, lon in ((start_lat, start_lon), (end_lat, end_lon)):
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(status_code=422, detail="좌표 범위가 올바르지 않습니다.")
    if not KAKAO_REST_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="대중교통 경로를 사용하려면 backend/.env의 KAKAO_REST_API_KEY를 설정하고 백엔드를 다시 시작해 주세요.",
        )

    request_started = time.monotonic()
    try:
        response = requests.get(
            "https://dapi.kakao.com/v2/routing/publictraffic",
            headers={"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"},
            params={
                "start_x": start_lon, "start_y": start_lat,
                "end_x": end_lon, "end_y": end_lat,
                "input_coord": "WGS84", "output_coord": "WGS84",
            },
            timeout=20,
        )
        if response.status_code == 401:
            record_integration("kakao_transit", request_started, False, "authentication")
            raise HTTPException(status_code=502, detail="카카오 REST API 키가 올바른지 확인해 주세요.")
        if response.status_code == 403:
            record_integration("kakao_transit", request_started, False, "forbidden")
            try:
                kakao_error = response.json()
            except ValueError:
                kakao_error = {}
            kakao_message = str(kakao_error.get("message", ""))
            if "disabled OPEN_MAP_AND_LOCAL service" in kakao_message:
                detail = "카카오디벨로퍼스에서 이 앱의 카카오맵 API 사용 설정을 ON으로 켜 주세요."
            else:
                detail = "카카오맵 API가 비활성 상태이거나 호출 권한이 없습니다. 카카오 앱의 사용 설정과 REST API 키 상태를 확인해 주세요."
            raise HTTPException(status_code=502, detail=detail)
        if response.status_code == 429:
            record_integration("kakao_transit", request_started, False, "rate_limit")
            raise HTTPException(status_code=503, detail="카카오 대중교통 API 호출 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.")
        response.raise_for_status()
        data = response.json()
        record_integration("kakao_transit", request_started, True)
    except HTTPException:
        raise
    except requests.exceptions.Timeout:
        record_integration("kakao_transit", request_started, False, "timeout")
        raise HTTPException(status_code=502, detail="카카오 대중교통 경로 서비스 응답 시간이 초과되었습니다.")
    except requests.exceptions.RequestException as exc:
        record_integration("kakao_transit", request_started, False, "upstream_error")
        raise HTTPException(status_code=502, detail=f"카카오 대중교통 경로 서비스를 연결할 수 없습니다: {type(exc).__name__}")
    except ValueError:
        record_integration("kakao_transit", request_started, False, "invalid_json")
        raise HTTPException(status_code=502, detail="카카오 대중교통 경로 응답을 해석할 수 없습니다.")

    if data.get("status") != "OK":
        status = data.get("status", "NO_RESULTS")
        messages = {
            "STARTNODES_NULL": "출발지 주변에서 대중교통 정류장이나 역을 찾지 못했습니다.",
            "ENDNODES_NULL": "목적지 주변에서 대중교통 정류장이나 역을 찾지 못했습니다.",
            "EQUAL_POINTS": "출발지와 목적지가 같습니다.",
            "NO_RESULTS": "두 위치 사이 대중교통 경로가 없습니다.",
        }
        raise HTTPException(status_code=404, detail=messages.get(status, f"대중교통 경로를 찾지 못했습니다 ({status})."))

    routes = []
    for index, route in enumerate(data.get("routes", [])):
        properties = route.get("properties", {})
        geometry = []
        steps = []
        for step in route.get("steps", []):
            step_props = step.get("properties", {})
            step_type = step_props.get("type", "WALKING")
            guidance = step_props.get("guidance", "")
            vehicles = step_props.get("vehicles", []) or []
            stops = step_props.get("stops", []) or []
            steps.append({
                "type": step_type,
                "guidance": guidance,
                "distanceMeters": step_props.get("distance", 0),
                "durationSeconds": step_props.get("time", 0),
                "vehicles": [vehicle.get("name") or vehicle.get("type") for vehicle in vehicles],
                "stops": [stop.get("name") for stop in stops if stop.get("name")],
            })
            for point in step.get("path", {}).get("points", []):
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    coordinate = [point[0], point[1]]
                    if not geometry or coordinate != geometry[-1]:
                        geometry.append(coordinate)
        fare = properties.get("fare", {}) or {}
        routes.append({
            "id": index,
            "type": properties.get("type", "BUS_AND_SUBWAY"),
            "totalDistanceMeters": properties.get("totalDistance", 0),
            "totalTimeSeconds": properties.get("totalTime", 0),
            "transfers": properties.get("transfers", 0),
            "fare": fare.get("value", fare.get("min")),
            "geometry": geometry,
            "steps": steps,
        })

    if not routes:
        raise HTTPException(status_code=404, detail="두 위치 사이 대중교통 경로가 없습니다.")
    routes.sort(key=lambda item: item["totalTimeSeconds"])
    return {
        "success": True,
        "routes": routes[:5],
        "landingURL": data.get("properties", {}).get("landingURL"),
        "routeCount": data.get("properties", {}).get("total", len(routes)),
    }


@app.get("/api/health")
def health():
    """프로세스 상태, 키 설정 여부, 이 프로세스가 마지막으로 관측한 외부 연동 상태를 반환합니다."""
    return {
        "status": "ok",
        "checkedAt": datetime.now(timezone.utc).isoformat(),
        "apiKeysConfigured": {
            "tdata": bool(API_KEY),
            "kakaoRest": bool(KAKAO_REST_API_KEY),
        },
        "integrations": {
            "tdata": integration_health("tdata", bool(API_KEY)),
            "kakaoWalk": integration_health("kakao_walk", bool(KAKAO_REST_API_KEY)),
            "kakaoPlaces": integration_health("kakao_places", bool(KAKAO_REST_API_KEY)),
            "kakaoTransit": integration_health("kakao_transit", bool(KAKAO_REST_API_KEY)),
        },
        "diagnosticScope": "외부 상태는 현재 프로세스가 마지막으로 수행한 요청 결과이며, probe 호출이나 재시작 전 기록 보존은 하지 않습니다.",
    }


@app.get("/api/signal/{itst_id}")

def get_signal(itst_id: int):
    """교차로 ID를 이용해 T-Data 신호정보를 조회합니다."""

    # 1. 저장된 정보가 있는지 확인
    cached = signal_cache.get(itst_id)

    if cached:
        elapsed = time.time() - cached["timestamp"]

        if elapsed < CACHE_TTL:
            result = deepcopy(cached["result"])
            result["cached"] = True
            result["cacheAgeSeconds"] = int(elapsed)
            return result

    # 2. API 키 확인
    if not API_KEY:
        raise HTTPException(
            status_code=500,
            detail=(
                "TDATA_API_KEY가 설정되지 않았습니다. "
                "backend/.env 파일을 확인하세요."
            ),
        )

    # 3. 서울시 API 요청
    
    params = {
        "apikey": API_KEY,
        "type": "json",
        "pageNo": 1,
        "numOfRows": 10,
        "itstId": itst_id,
    }


    try:
        response = requests.get(
            FUSION_URL,
            params=params,
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

   
    except requests.exceptions.Timeout:
        raise HTTPException(
            status_code=504,
            detail="신호 상태 API 응답 시간이 초과되었습니다.",
        )

    except requests.exceptions.HTTPError as exc:
        status = (
            exc.response.status_code
            if exc.response is not None
            else 502
        )
        body = (
            exc.response.text[:1000]
            if exc.response is not None
            else ""
        )
        raise HTTPException(
            status_code=502,
            detail=f"T-Data HTTP 오류 {status}: {body}",
        )

    except requests.exceptions.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"신호 상태 API 연결 실패: {type(exc).__name__}",
        )

    except ValueError:
        raise HTTPException(
            status_code=502,
            detail="신호 상태 API 응답을 JSON으로 해석할 수 없습니다.",
        )

    except requests.exceptions.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"T-Data 연결 실패: {type(exc).__name__}",
        )

    # 4. 받아온 데이터를 화면에 맞게 정리
    items = extract_items(data)

    normalized = [
        normalize_item(item)
        for item in items
        if isinstance(item, dict)
    ]

    result = {
        "success": True,
        "intersectionId": itst_id,
        "count": len(normalized),
        "signals": normalized,
        "rawResponse": data,
        "cached": False,
        "cacheAgeSeconds": 0,
    }

    # 5. 성공한 결과를 5분 동안 저장
    signal_cache[itst_id] = {
        "timestamp": time.time(),
        "result": deepcopy(result),
    }

    return result

@app.get("/signal-status/{itst_id}")

def get_signal_status(itst_id: str):
    """서울시 신호 상태 API 응답을 확인합니다."""
    
    params = {
        "apikey": API_KEY,
        "type": "json",
        "pageNo": 1,
        "numOfRows": 10,
        "itstId": itst_id,
    }


    try:
        response = requests.get(
            STATUS_URL,
            params=params,
            timeout=10,
        )

        # HTTP 오류의 상태 코드와 응답 본문을 확인
        if not response.ok:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"T-Data HTTP 오류 {response.status_code}: "
                    f"{response.text[:1000]}"
                ),
            )

        data = response.json()

        return {
            "success": True,
            "intersectionId": itst_id,
            "rawResponse": data,
        }

    except requests.exceptions.Timeout:
        raise HTTPException(
            status_code=504,
            detail="신호 상태 API 응답 시간이 초과되었습니다.",
        )

    except requests.exceptions.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"신호 상태 API 연결 실패: {type(exc).__name__}",
        )

    except ValueError:
        raise HTTPException(
            status_code=502,
            detail="신호 상태 API 응답을 JSON으로 해석할 수 없습니다.",
        )


WEB_DIST = Path(__file__).resolve().parent / "static"
if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str):
    # API 등 백엔드 경로 오타는 SPA 문서 대신 실제 404로 유지합니다.
    if full_path == "api" or full_path.startswith(("api/", "signal-status/")):
        raise HTTPException(status_code=404, detail="Not found")

    candidate = (WEB_DIST / full_path).resolve()
    if WEB_DIST.resolve() in candidate.parents and candidate.is_file():
        return FileResponse(candidate)

    web_index = WEB_DIST / "index.html"
    if web_index.is_file():
        return FileResponse(web_index)
    raise HTTPException(status_code=404, detail="Not found")
