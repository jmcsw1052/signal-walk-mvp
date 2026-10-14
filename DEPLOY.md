# 클라우드 배포 안내 (Render)

이 앱은 프론트엔드와 FastAPI 백엔드를 Docker 이미지 하나로 묶어 배포합니다. 배포 후에는 `/`에서 웹 화면, `/api/...`에서 API를 같은 도메인으로 제공합니다.

## 준비물

- GitHub 계정과 이 프로젝트를 담은 저장소
- Render 계정
- 기존 T-Data REST 키, Kakao REST 키, Kakao JavaScript 키
- Kakao Developers에서 배포된 `onrender.com` 도메인을 JavaScript SDK 허용 도메인에 등록

API 키는 저장소에 올리지 마세요. `backend/.env`와 `frontend/.env.local`은 `.gitignore`에 제외되어 있습니다. Render Blueprint 생성 시 `TDATA_API_KEY`, `KAKAO_REST_API_KEY`, `VITE_KAKAO_MAP_KEY`를 Render 대시보드의 환경 변수 입력란에 등록합니다. REST 키 둘은 서버 런타임에만 쓰이고, JavaScript 키는 브라우저 빌드에 포함되므로 Kakao Developers에서 웹 도메인을 제한해야 합니다.

## 배포

1. 프로젝트 루트(`Dockerfile`, `render.yaml`이 있는 폴더)를 GitHub 저장소에 올립니다.
2. Render에서 **New → Blueprint**를 선택하고 저장소를 연결한 뒤 `render.yaml` 구성을 확인합니다.
3. 키 세 개를 환경 변수에 안전하게 입력하고 `free` 웹 서비스를 생성합니다.
4. Render가 알려주는 `https://<서비스이름>.onrender.com` 주소를 Kakao Developers의 JavaScript SDK 허용 도메인에 추가합니다.
5. 도메인 설정 후 Render에서 **Manual Deploy → Deploy latest commit**으로 다시 배포합니다.
6. `https://<서비스이름>.onrender.com/api/health`가 성공 응답을 주고 웹 화면에서 장소 검색·경로 검색이 되는지 확인합니다.

무료 웹 서비스는 PC를 꺼도 공개 주소로 접속할 수 있지만, 15분간 요청이 없으면 잠듭니다. 다음 방문자의 첫 요청에 깨어나며 약 1분 정도 걸릴 수 있습니다. 무료 시간은 워크스페이스 전체가 월 750시간을 공유하고, 사용량이 한도에 닿으면 서비스가 일시 중지될 수 있습니다. 파일 시스템도 임시 저장이지만, 이 앱은 지도 데이터 CSV를 배포 이미지에 포함하고 사용자 파일을 저장하지 않아 현재 기능에서는 영구 디스크가 필요하지 않습니다. [Render 무료 플랜 제한](https://render.com/docs/free)

예상치 못한 과금을 피하려면 서비스 생성 화면에서 `free`를 선택하고 유료 옵션을 추가하지 마세요. Render에 결제수단이 등록되어 있으면 월간 무료 포함량을 초과한 빌드/대역폭 사용에 추가 요금이 발생할 수 있습니다. 결제수단이 없으면 한도 초과 시 서비스나 새 빌드가 중지될 수 있습니다. 자세한 한도와 현재 사용량은 Render Billing 화면에서 확인하세요.

## 로컬 실행은 그대로 유지

- Backend: `cd backend; uvicorn main:app --reload --port 8001`
- Frontend: `cd frontend; npm run dev -- --host 127.0.0.1`
- 로컬 Vite는 `VITE_API_BASE_URL`을 따로 지정하지 않으면 기존처럼 `http://127.0.0.1:8001`을 호출합니다.

## 배포 범위와 한계

- 서버와 정적 파일은 Render에서 실행되므로 사용자 PC가 꺼져 있어도 접속할 수 있습니다. 단, 클라우드 사업자 장애·배포 중단·과금 문제까지 포함해 무중단을 보장하는 것은 아닙니다.
- 실시간 T-Data API 키가 클라우드 서버에서 유효해야 합니다. 키 발급 조건에 IP 허용 목록이나 도메인 제한이 있으면 Render의 outbound IP 제한을 별도로 확인해야 합니다.
- 도보 경로 및 장소 검색은 Kakao REST API를 서버에서 호출합니다. Kakao 쪽 서비스 쿼터·요금·이용 조건을 확인하세요.
- 현재 signal CSV는 Docker 이미지 안에 포함됩니다. 실행 중 파일 변경이나 사용자 데이터 저장 기능은 없습니다.
