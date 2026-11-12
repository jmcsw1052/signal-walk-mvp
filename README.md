# Signal Walk — 서울 실시간 신호 기반 도보 최단시간 서비스

## 현재 버전
- React 기반 웹 화면
- FastAPI 기반 서버
- 서울 T-Data 실시간 신호 API 연결
- 방향별 보행신호 상태/잔여시간을 서비스 JSON으로 정규화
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

## 테스트와 CI

백엔드 단위 테스트:
```bash
python -m unittest discover -s backend/tests -t . -v
```

프론트엔드 빌드:
```bash
cd frontend
npm ci
npm run build
```

GitHub Actions는 push와 pull request마다 위 백엔드 테스트와 프론트엔드 빌드를 실행합니다.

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

- 교차로 좌표: `backend/data/intersections.csv` (T-Data 공개 교차로 지도 자료).
- 잔여시간 표시 장치 위치: `backend/data/remaining_time_signal_devices.csv` (서울시 현황 자료, 2026-02-19 기준). 모든 보행 신호등이 아니라 잔여시간 표시 장치가 있는 위치만 포함합니다. 원본 좌표계는 명확히 확인되지 않아 WGS84 변환 위치는 근사치입니다.
- 도보 경로: Kakao Walk API. `mode=distance`는 최단거리, `mode=time`은 경로 후보와 신호 대기 추정치를 비교합니다.
- T-Data 통합 신호 API는 방향별 잔여시간을 0.1초 단위로 제공합니다. 앱은 최근 값을 15초 캐시합니다.
- 경로상의 교차로 후보는 경로 중심선 35m 이내의 교차로 중심점을 기준으로 매칭합니다. 보행자가 실제 건너는 위치와 횡단 방향이 연결되어 있지 않습니다.
- 따라서 실시간 값이 있어도 신뢰도는 낮음으로 표시합니다. 데이터가 없거나 오래된 값은 매우 낮음으로 구분하며, 방향 연결이 없는 후보를 신호 대기 0초로 오인해 시간 최적 경로로 선택하지 않습니다.
- 아직 실제 통행 관측값을 수집해 오차를 보정하지 않았습니다. 표시 시간은 검증된 도착 보장이 아닌 참고 추정입니다.
- `GET /api/route`: 도보 경로 후보와 신호 추정. 일부 Kakao 후보 요청이 실패하면 성공한 후보를 반환하고 실패 모드·소요시간도 응답에 포함합니다.
- `GET /api/map/signals`: 지도 중심 인근의 교차로 신호정보.
- `GET /api/map/signal-devices`: 지도에 표시할 잔여시간 표시 장치 위치.
- `GET /api/places/search?query=서울시청`: Kakao 장소 검색.
- `GET /api/intersections/search?query=서울역`: 로컬 교차로 이름 검색.
- `GET /api/transit-route`: Kakao 대중교통 경로.
- `GET /api/health`: 프로세스 상태, 키 설정 여부, 현재 프로세스가 마지막으로 관측한 T-Data/Kakao 연동 결과를 반환합니다. 외부 API에 매번 새 probe를 보내지는 않으며, 진단 기록은 프로세스 재시작 뒤 보존되지 않습니다.
- 지도 기본 경로는 카카오 지도를 사용합니다. Leaflet 대체 지도와 관련 코드는 카카오 지도를 사용할 수 없을 때만 지연 로딩합니다.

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


## Google 검색 등록

페이지에 한국어 제목·설명, canonical 주소, Open Graph, WebApplication 구조화 데이터와 크롤링용 sitemap/robots.txt를 제공합니다. Google 검색 노출을 요청하려면 배포 후 다음을 진행하세요.

1. Google Search Console에서 URL 접두어 속성 `https://signal-walk.onrender.com/`을 추가합니다.
2. Search Console이 안내하는 소유권 확인 방법(HTML 파일 또는 메타태그)을 적용합니다. 계정별 확인 값은 저장소에 미리 넣지 않았습니다.
3. 사이트맵 `https://signal-walk.onrender.com/sitemap.xml`을 제출하고 URL 검사에서 홈페이지 색인 생성을 요청합니다.

등록은 크롤링과 색인 요청을 위한 준비이며, Google의 노출·색인 시점이나 검색 순위를 보장하지 않습니다. Search Console의 URL 검사 및 사이트맵 보고서에서 처리 상태를 확인하세요.


## 전국 신호 데이터 연동

- 백엔드는 `KLID_SIGNAL_API_KEY`를 설정하면 공공데이터포털 전국 통합 API의 교차로 지도 정보와 방향별 보행신호 실시간 정보를 사용합니다. API 키는 서버 환경에만 저장합니다.
- 전국 교차로 목록은 `stdgCd` 지역 필터를 보내지 않고 페이지 단위로 가져옵니다. 최대 10,000건까지 읽고 메모리에 6시간 캐시합니다. 보행신호 스냅샷은 메모리에 3분 캐시해 호출량을 제한합니다.
- 지도 주변 신호, 교차로 이름 검색, 도보 경로상의 신호 후보가 같은 전국 교차로 목록을 사용합니다. API가 실패하거나 키가 없으면 기존 서울 교차로 CSV와 서울 T-Data 신호 API로 돌아갑니다.
- 이 API의 좌표는 교차로 중심점입니다. 각 보행 신호등 기둥의 정밀 위치나 실제 횡단보도 방향 연결을 뜻하지 않습니다. 대기시간과 경로 계산은 참고 추정이며 실제 신호·보행과 다를 수 있습니다.
- 잔여시간 표시 장치의 별도 설치 좌표 자료(`remaining_time_signal_devices.csv`)는 서울시 데이터만 포함하므로, 그 장치 전용 마커는 서울에 한정됩니다. 전국의 교차로/방향 신호 정보는 위 전국 API를 사용합니다.
- 사용자 화면 구성과 공개 `/api/health` 응답에는 수집 진단이나 공급처 선택 UI를 추가하지 않습니다.
