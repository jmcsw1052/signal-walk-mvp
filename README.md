# Signal Walk — 서울 실시간 신호 기반 도보 최단시간 서비스

## 현재 버전
- React 기반 웹 화면
- FastAPI 기반 서버
- 서울 T-Data 실시간 신호 API 연결
- - 방향별 보행신호 상태/잔여시간을 서비스용 JSON으로 정규화
- API 키는 `.env`로 관리

## 실행 방법

### 1. Backend
```bash
cd backend
python -m venv venv
```

Windows:
```bash
venv\Scripts\activate
```

macOS/Linux:
```bash
source venv/bin/activate
```

```bash
pip install -r requirements.txt
copy .env.example .env   # Windows
# 또는 cp .env.example .env
```

`.env`에 서울 T-Data API 키를 입력합니다.

```env
TDATA_API_KEY=발급받은_API_키
KAKAO_REST_API_KEY=카카오_REST_API_키
```

서버 실행:
```bash
uvicorn main:app --reload
```

서버:
http://127.0.0.1:8001

API 문서:
http://127.0.0.1:8001/docs

### 2. Frontend

선택 사항: 카카오 지도를 사용하려면 카카오 앱의 JavaScript 키에서 JavaScript SDK 도메인 `http://127.0.0.1:5173`을 등록한 뒤 `frontend/.env.local`의 `VITE_KAKAO_MAP_KEY`에 키를 입력하고 Vite를 재시작합니다. REST API 키와 JavaScript 키는 다릅니다. 키가 비어 있으면 OpenStreetMap을 표시합니다.
새 터미널에서:
```bash
cd frontend
npm install
npm run dev
```

웹:
http://localhost:5173

## 테스트
웹 화면에서 교차로 ID를 입력하고 조회합니다.

API 직접 테스트:
```text
http://127.0.0.1:8001/api/signal/1537
```

## 주의
- API 키를 GitHub 등에 올리지 마세요.
- T-Data API의 이용조건과 호출 제한은 실제 활용신청 조건을 따릅니다.
- 현재 버전은 "실시간 신호 데이터 연결/확인" MVP입니다.
- 지도 클릭으로 출발지/목적지를 정하고, 최단거리/신호 대기 포함 예상시간 경로 기준을 선택합니다.
- Kakao Local 장소 검색으로 주소/장소를 찾고 출발지 또는 목적지로 지정할 수 있습니다.
- 도보 경로는 Kakao Walk REST API를 사용합니다. `SHORTEST`는 최단거리, 신호 대기 포함 예상시간은 Kakao 경로 모드 후보에 T-Data 대기 추정치를 더해 비교합니다.
- 도보와 버스·지하철 경로는 backend/.env의 `KAKAO_REST_API_KEY`를 사용하며, 선택한 출발·도착 좌표가 카카오로 전달됩니다.
- T-Data 교차로 좌표 CSV와 실시간 잔여시간 API를 이용해 경로 주변 교차로를 지도에 표시합니다.

## 경로 및 신호 데이터 메모

- 교차로 좌표 데이터: `backend/data/intersections.csv` (T-Data 공개 교차로 MAP CSV, 2024-11-14 파일)
- C-ITS 보조 지도 자료: `backend/data/v2xLaneMapInformation.csv`, `backend/data/v2xSignalConnectionMapInformation.csv`, `backend/data/v2xNodeMapInformation.csv` (2024-10 공개 CSV)
- 경로 API: `GET /api/route?start_lat=37.56&start_lon=126.97&end_lat=37.57&end_lon=126.98&mode=time`
- 지도 주변 신호 API: `GET /api/map/signals?lat=37.56&lon=126.97&radius_m=700&limit=4`
- 장소 검색 API: `GET /api/places/search?query=서울시청` (Kakao Local 기반)
- 교차로 이름 검색 API: `GET /api/intersections/search?query=서울역` (T-Data CSV 로컬 검색)
- 대중교통 경로 API: `GET /api/transit-route?start_lat=37.56&start_lon=126.97&end_lat=37.57&end_lon=126.98` (Kakao REST API)
- 장소 검색은 검색어를 Kakao Local API로 전달하고, 같은 검색어는 로컬에서 24시간 캐시합니다.
- `mode=distance`는 Kakao Walk의 `SHORTEST` 경로를 사용합니다. `mode=time`은 Kakao의 넓은 길 우선/최단/편안한 길 결과에 예상 신호 대기를 더해 비교합니다.
- T-Data API에서 현재 신호 잔여시간은 0.1초 단위로 받아오며 5분간 캐시합니다. 방향별 횡단보도 연결은 아직 하지 않아 교차로의 사용 가능한 보행 잔여시간 중 가장 작은 값을 대표값으로 사용합니다.
- 현재 API 정보가 없으면 교차로당 30초를 임시 추정치로 씁니다. 화면에서도 참고용 추정치임을 알립니다.
- 지도에서는 중심점 기준 가까운 교차로 4곳과 방향별 보행신호 상태/잔여시간을 표시합니다. 현재 T-Data 교차로 좌표는 교차로 중심 좌표라 실제 신호등 기둥 좌표로 오해하지 않도록 팝업에 안내합니다.
- 선택된 경로의 교차로 후보는 지도 좌표 CSV와 경로 선형의 근접성(약 35m)으로 찾습니다. 보행신호 방향을 보행 경로와 완전히 매칭하는 로직은 아직 없어 경로별 대기 합계는 참고 추정치입니다.
- T-Data 통합 신호·잔여시간 API는 현재 프로젝트 키로 HTTP 404를 반환하여 사용하지 않습니다. 현재 승인된 잔여시간 및 신호 상태 API를 각각 조회하고 5분 캐시합니다.
- T-Data의 `교차로 Map 정보` OpenAPI는 현재 프로젝트 키 요청에서 HTTP 404를 반환했습니다. 공개 CSV 파일을 대신 사용합니다. CSV가 갱신되면 해당 파일을 다시 내려받아 교체해야 합니다.

## 실행 주소

- 프론트엔드: http://127.0.0.1:5173
- 백엔드: http://127.0.0.1:8001
- API 문서: http://127.0.0.1:8001/docs

## 클라우드 배포

배포 설정과 Render 배포 절차는 [DEPLOY.md](DEPLOY.md)를 참고하세요. 클라우드 배포는 프론트엔드와 백엔드를 한 도메인에서 서비스하며, API 키는 호스팅 서비스의 환경 변수에 설정합니다.

Windows PowerShell에서 실행:

```powershell
# 백엔드 터미널
cd "C:\Users\jmcsw\OneDrive\문서\ChatGPT\지도만들기\signal-walk-mvp\signal-walk\backend"
uvicorn main:app --reload --port 8001

# 별도 프론트엔드 터미널
cd "C:\Users\jmcsw\OneDrive\문서\ChatGPT\지도만들기\signal-walk-mvp\signal-walk\frontend"
npm run dev -- --host 127.0.0.1
```
