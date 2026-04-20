# Admeme Backend — FastAPI

> 밈 기반 광고 영상 자동 생성 플랫폼(**Admeme**) 의 백엔드 API 서버.
> SK Networks Family AI Camp 19기 Final 4팀 · 팀 프로젝트

---

## 📋 레포지토리 안내

이 레포는 팀 프로젝트의 **포트폴리오용 개인 사본**입니다.
- 원본은 팀 Organization([SKN19-Final-4team](https://github.com/SKN19-Final-4team))에 비공개로 보관되어 있습니다
- 프로젝트 전체 소개와 시스템 아키텍처는 **[`admeme` 메인 레포](https://github.com/jongminkim-KR1/admeme)** 를 참고해주세요
- 본인(김종민)은 AI 파이프라인과 함께 Backend의 **AI 연동 · 비동기 처리 · 상태 관리 · 스키마 설계** 영역에 깊이 관여했습니다 ([기여 섹션](#-본인-기여-영역-김종민) 참조)

## 🔗 관련 레포
- [admeme](https://github.com/jongminkim-KR1/admeme) — 전체 시스템 monorepo (권장 시작점)
- [admeme-ai](https://github.com/jongminkim-KR1/admeme-ai) — AI 파이프라인 상세 ⭐
- [admeme-frontend](https://github.com/jongminkim-KR1/admeme-frontend) — Next.js 프론트엔드

---

## 🛠️ Backend가 해결한 문제 (트러블슈팅 스토리)

### ① 장시간 AI 태스크와 HTTP Timeout

**문제**
영상 생성은 30초~3분 걸리는데, 기본 HTTP 타임아웃은 30초. 사용자가 "생성" 버튼을 누르면 프론트엔드에 504 Gateway Timeout이 뜨고, Backend는 계속 작업 중인 엉망인 상태가 반복됐습니다.

**원인**
- AI 파이프라인을 동기 엔드포인트에서 `await ai_client.generate_video()` 로 기다리고 있었음
- uvicorn keep-alive / nginx proxy_read_timeout 모두 기본값
- 프론트 axios 기본 timeout도 짧음

**해결**
1. `generate_ad_character/scenario/video` 3개 엔드포인트를 **FastAPI `BackgroundTasks`** 로 전환
2. 즉시 `{"status": "generating_*"}` 반환 → 프론트는 HTTP 응답을 1초 이내로 받음
3. `GET /{ad_id}/status` 경량 폴링 엔드포인트 신설 — status / current_stage / progress만 반환 (payload 최소화)
4. 프론트는 5분 타임아웃까지 폴링, 초과 시 "다시 시도" UI

**배운 점**
- `BackgroundTasks`는 요청 프로세스 내에서 실행 → Celery 없이도 충분
- 하지만 DB 세션은 **request scope 밖이라 닫혀있음** → 백그라운드 함수에서 `SessionLocal()`로 새 세션 생성 필수
- `asyncio.run()`을 sync 함수에서 호출해 async AI 클라이언트 사용

### ② Race Condition — 중복 생성

**문제**
사용자가 "생성" 버튼을 빠르게 두 번 누르면 같은 ad_id에 대해 시나리오가 2번 생성되어 **DB UNIQUE 제약 위반**으로 500 에러 발생. 로그 확인해 보니 시나리오 번호 충돌이 초당 여러 건.

**해결**
```python
async def _check_not_generating(ad_id: UUID, db: Session):
    ad = crud.ad_request.get(db, ad_id)
    if ad.status and ad.status.startswith("generating_"):
        raise HTTPException(409, "Already generating")
```
각 생성 엔드포인트 진입부에 호출 → 이미 생성 중이면 **409 Conflict** 반환.

**한계 인정 (면접 대비)**
- Check-then-act 사이에 타이밍 윈도우 존재. 엄밀하게는 `SELECT FOR UPDATE` 또는 **Redis INCR + TTL 분산 락**이 정답
- 단일 인스턴스 환경에선 가드만으로 사실상 100% 방지, 수평 확장 시점에 분산 락 도입 예정으로 README 기록

### ③ 트랜잭션 정합성 — AdRequest + WorkflowExecution 이중 커밋

**문제**
`update_ad_status()`가 기존에 AdRequest 테이블과 WorkflowExecution 테이블을 **순차적으로 2번 커밋**하고 있었습니다. 첫 번째 커밋 후 두 번째 실패 시 → AdRequest는 업데이트됐지만 WorkflowExecution은 이전 상태 → 프론트가 혼란스러운 상태 표시.

**해결**
두 업데이트를 **단일 트랜잭션**으로 통합:
```python
def update_ad_status(db, ad_id, status, stage):
    with db.begin():  # 단일 트랜잭션
        db.query(AdRequest).filter(...).update({"status": status})
        db.query(WorkflowExecution).filter(...).update({"current_stage": stage})
        # commit() 자동 호출, 실패 시 자동 rollback
```

### ④ AI 응답 계약 — Pydantic 스키마 전면 도입

**문제**
AI 클라이언트(Direct/HTTP/Mock)가 반환하는 JSON이 **dict[str, Any]** 로 처리되고 있어서, 프론트엔드 개발자가 "필드 이름이 뭐예요" 물어볼 때마다 코드를 뒤져야 했습니다. 게다가 Mock과 Direct의 반환 구조가 달라 간헐적 버그 발생.

**해결**
- `backend/app/schemas/ai_response.py` 신규 작성
- Pydantic 모델 7개: `CharacterImageResponse`, `VoiceDesignResponse`, `ScenarioResponse`, `TTSResponse`, `SceneImageResponse`, `VideoGenerationResponse`, `VerificationResponse`
- `AdRequestStatus`, `VideoStatus`, `ScenarioApprovalStatus` 3개 Enum으로 상태값 문자열 리터럴 통일
- 모든 AI 클라이언트가 같은 Pydantic 모델 반환 → **Mock ↔ Direct ↔ HTTP 완전 동일 계약**

**결과**
- 프론트엔드 개발자가 TypeScript 타입으로 변환해서 사용 (자동화된 codegen은 아직)
- `"completed"` 와 `"ok"` 혼용 이슈 (런타임 에러 원인) 완전 제거

### ⑤ 3-Way Adapter — Direct / HTTP / Mock 모드 스위치

**문제**
개발 초반에 각 개발자마다 "나는 AI 서버 띄우기 싫다", "나는 로컬에서 빠르게 호출하고 싶다", "나는 프로덕션처럼 HTTP로 테스트하고 싶다" 요구가 갈렸습니다.

**해결**
세 개의 클라이언트가 **완전히 같은 인터페이스**를 구현하고, 환경변수로 스위치:
```python
# backend/app/api/v1/endpoints/content_pipeline.py
ai_client = get_ai_client()  # 환경변수에 따라 자동 선택

# AI_PIPELINE_DIRECT_MODE=true → 같은 프로세스에서 AI 함수 호출 (lazy import)
# AI_PIPELINE_MOCK_MODE=true   → 고정 응답 반환 (프론트/테스트용)
# (기본값)                      → HTTP로 별도 AI 서버 호출
```

**Lazy Import 트릭**
```python
class AIPipelineDirectClient:
    def generate_scenario(self, ...):
        from content_pipeline.pipeline import run_scenario_step  # 호출 시점 import
        return run_scenario_step(...)
```
→ AI 패키지(mutagen, langchain, torch 등)가 설치되지 않은 환경에서도 Backend 서버 기동 가능.

---



## 버전 정보
- **마이그레이션 버전**: dc27a30675c3
- **데이터베이스**: PostgreSQL 14.20
- **총 테이블 수**: 24개

## 프로젝트 구조

```
backend/
├── app/                      # 메인 애플리케이션
│   ├── main.py              # FastAPI 엔트리포인트 (60+ routes)
│   ├── core/                # 핵심 설정
│   │   ├── config.py        # 환경 변수 및 전역 설정
│   │   └── security.py      # JWT, 비밀번호 해싱
│   ├── db/                  # 데이터베이스
│   │   ├── base.py          # SQLAlchemy Base
│   │   └── session.py       # DB 연결 및 세션
│   ├── models/              # SQLAlchemy 모델 (24개 테이블)
│   │   ├── account.py       # Account, Client, Admin
│   │   ├── company.py       # Company, CompanyMember, CompanyCharacter
│   │   ├── meme.py          # Meme, MemeExample
│   │   ├── ad_request.py    # AdRequest
│   │   ├── scenario.py      # ScenarioScript
│   │   ├── asset.py         # SceneAsset, VoiceGeneration, ImageGeneration, SceneVideo
│   │   ├── video.py         # Video
│   │   ├── workflow.py      # WorkflowExecution, WorkflowStage
│   │   ├── youtube.py       # AdminYoutubeChannel, AdminVideoPost
│   │   └── analytics.py     # PerformanceMetric, PromptVersion, PromptUsageLog, RetryQueue
│   ├── schemas/             # Pydantic 스키마
│   │   ├── auth.py          # 인증 관련
│   │   ├── users.py         # 사용자 관리
│   │   ├── video.py         # 영상 관련
│   │   ├── scenario.py      # 시나리오 관련
│   │   ├── admin.py         # Admin 관련
│   │   ├── analytics.py     # 성과 분석
│   │   ├── costs.py         # 비용 관리
│   │   └── quality.py       # 품질 관리
│   ├── crud/                # DB 작업 로직
│   │   ├── auth.py          # 인증 CRUD (Client, Admin 비밀번호 로그인)
│   │   ├── users.py         # 사용자 관리 CRUD
│   │   ├── video.py         # 영상 CRUD
│   │   ├── scenario.py      # 시나리오 CRUD
│   │   ├── status.py        # 상태 추적 CRUD
│   │   ├── final.py         # 영상 다운로드 CRUD
│   │   ├── admin.py         # Admin CRUD
│   │   ├── analytics.py     # 성과 분석 CRUD
│   │   ├── costs.py         # 비용 관리 CRUD
│   │   └── quality.py       # 품질 관리 CRUD
│   └── api/v1/endpoints/    # API v1 엔드포인트
│       ├── auth.py          # 인증 API (회원가입, 로그인, 토큰 관리)
│       ├── users.py         # 사용자 관리 API
│       ├── video.py         # 영상 생성 API
│       ├── status.py        # 상태 추적 API
│       ├── scenario.py      # 시나리오 검수 API
│       ├── final.py         # 영상 다운로드 API
│       ├── admin.py         # Admin 관리 API
│       ├── analytics.py     # 성과 분석 API
│       ├── costs.py         # 비용 관리 API
│       └── quality.py       # 품질 관리 API
│
├── alembic/                 # 데이터베이스 마이그레이션
│   ├── versions/            # 마이그레이션 파일
│   │   └── 20260125_2248_dc27a30675c3_initial_schema_with_all_tables.py
│   ├── env.py              # Alembic 환경 설정
│   └── script.py.mako      # 마이그레이션 템플릿
│
├── docs/                    # API 문서
│   ├── auth/               # 인증 API 문서
│   ├── generation/         # 영상 생성 API 문서
│   ├── scenario/           # 시나리오 API 문서
│   ├── status/             # 상태 추적 API 문서
│   ├── final/              # 영상 다운로드 API 문서
│   ├── admin/              # Admin API 문서
│   ├── db_env/             # 데이터베이스 및 환경 설정 문서
│   │   └── DATABASE_MIGRATION_GUIDE.md
│   ├── COMPLETE_SCHEMA.sql # 전체 데이터베이스 스키마 (단일 진실 공급원)
│   └── API_SPECIFICATION.md
│
├── scripts/                 # 레거시 백업 (사용 안 함)
│   └── README_LEGACY.md    # 레거시 설명
│
├── .env                     # 환경 변수
├── .env.example            # 환경 변수 예시
├── .gitignore
├── alembic.ini             # Alembic 설정
├── pyproject.toml          # 프로젝트 설정
├── uv.lock
└── README.md
```

## 실행 방법

### 1. 패키지 설치

```bash
# uv를 사용한 의존성 설치
uv sync
```

### 2. 환경 변수 설정

`.env.example` 파일을 복사하여 `.env` 파일 생성:

```bash
cp .env.example .env
```

`.env` 파일에 실제 값 입력:

```env
# 데이터베이스
DATABASE_URL=postgresql://user:password@host:port/database
DB_URL=postgresql://user:password@host:port/database

# JWT 인증
JWT_SECRET_KEY=your-secret-key-here-use-strong-random-string
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# AWS S3
AWS_ACCESS_KEY_ID=your-aws-access-key
AWS_SECRET_ACCESS_KEY=your-aws-secret-key
AWS_REGION=ap-northeast-2
S3_BUCKET_NAME=your-s3-bucket-name

# OpenAI
OPENAI_API_KEY=your-openai-api-key-here

# Google OAuth (YouTube 자동 포스팅용, 사용자 로그인 아님)
GOOGLE_CLIENT_ID=your-google-client-id
GOOGLE_CLIENT_SECRET=your-google-client-secret

# 기타
DEBUG=False
MOCK_MODE=false
```

### 3. 데이터베이스 마이그레이션

```bash
# 마이그레이션 파일 생성 (이미 생성됨)
uv run alembic revision --autogenerate -m "migration_name"

# 마이그레이션 적용
uv run alembic upgrade head

# 현재 마이그레이션 버전 확인
uv run alembic current
```

### 4. 서버 실행

```bash
# 개발 모드 (권장)
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 프로덕션 모드
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```

**Windows 환경**: `127.0.0.1` 또는 `localhost` 사용 가능

### 5. API 문서 확인

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI JSON**: http://localhost:8000/openapi.json
- **헬스 체크**: http://localhost:8000/health

## API 엔드포인트

### 인증 (Auth) - `/api/v1/auth`
- `POST /signup` - 회원가입 (Client, Admin 모두 비밀번호 기반)
- `POST /login` - 로그인
- `POST /logout` - 로그아웃
- `POST /refresh` - 토큰 갱신
- `GET /me` - 현재 사용자 정보
- `POST /password-reset/request` - 비밀번호 재설정 요청
- `POST /password-reset/confirm` - 비밀번호 재설정 확인

### 영상 생성 (Video) - `/api/v1/videos`
- `POST /generate` - 영상 제작 요청
- `GET /character/{character_id}` - 캐릭터 미리보기
- `POST /character/{character_id}/approve` - 캐릭터 승인/거부
- `GET /characters` - 회사 캐릭터 목록
- `GET /my-projects` - 내 프로젝트 목록

### 상태 추적 (Status) - `/api/v1/status`
- `GET /{execution_id}` - 워크플로우 기본 상태
- `GET /{execution_id}/detail` - 워크플로우 상세 상태
- `GET /my-projects` - 내 프로젝트 상태 목록

### 시나리오 검수 (Scenario) - `/api/v1/videos`
- `GET /{job_id}/scenarios` - 시나리오 후보 조회
- `POST /{job_id}/scenarios/{script_id}/approve` - 시나리오 승인
- `POST /{job_id}/scenarios/{script_id}/revise` - 시나리오 수정 요청

### 영상 다운로드 (Final) - `/api/v1/videos`
- `GET /{video_id}/download` - 영상 다운로드 링크
- `POST /{video_id}/approve` - 영상 승인
- `POST /{video_id}/reject` - 영상 거부

### Admin 관리 - `/api/v1/admin`
- `GET /videos/all` - 전체 영상 목록
- `GET /videos/pending` - 게시 대기 영상
- `POST /videos/{video_id}/publish` - YouTube 게시 승인
- `POST /videos/{video_id}/hold` - 게시 보류
- `GET /workflows` - 워크플로우 목록
- `GET /workflows/{execution_id}/logs` - 워크플로우 상세 로그
- `POST /workflows/{execution_id}/retry` - 워크플로우 재시도
- `POST /workflows/{execution_id}/cancel` - 워크플로우 취소

### 성과 분석 (Analytics) - `/api/v1/admin/analytics`
- `GET /dashboard` - 대시보드
- `GET /memes` - 밈 분석
- `GET /categories` - 카테고리 분석
- `GET /trends` - 트렌드 분석
- `POST /export` - 데이터 내보내기
- `GET /export/{export_id}` - 내보내기 결과 조회
- `GET /companies` - 회사별 분석

### 사용자 관리 (Users) - `/api/v1/admin/users`
- `GET /` - 사용자 목록
- `GET /{account_id}` - 사용자 상세
- `PATCH /{account_id}/status` - 사용자 상태 변경
- `PATCH /{account_id}/role` - 사용자 권한 변경
- `GET /{account_id}/activity-logs` - 사용자 활동 로그
- `DELETE /{account_id}` - 사용자 삭제
- `GET /statistics/summary` - 사용자 통계
- `POST /bulk-action` - 일괄 작업

### 비용 관리 (Costs) - `/api/v1/admin/costs`
- `GET /companies` - 회사별 비용
- `GET /statistics` - 비용 통계
- `GET /details` - 비용 상세
- `GET /optimization-suggestions` - 최적화 제안

### 품질 관리 (Quality) - `/api/v1/admin/quality`
- `GET /low-score-videos` - 낮은 점수 영상
- `GET /validation-failures` - 검증 실패 목록
- `POST /validation/{validation_id}/retry` - 검증 재시도
- `POST /validation/{validation_id}/approve` - 검증 승인
- `GET /trends` - 품질 트렌드

## 데이터베이스 스키마

### 테이블 목록 (24개)

**계정 관리**:
- `accounts` - 통합 계정 정보
- `clients` - Client 계정 (비밀번호 로그인)
- `admins` - Admin 계정 (비밀번호 로그인)

**회사 관리**:
- `companies` - 회사 정보
- `company_members` - 회사 멤버
- `company_characters` - 회사별 캐릭터

**밈 관리**:
- `memes` - 밈 정보
- `meme_examples` - 밈 예시

**광고 제작**:
- `ad_requests` - 광고 영상 제작 요청
- `scenario_scripts` - 시나리오 스크립트
- `scene_assets` - 씬 에셋
- `voice_generations` - 음성 생성 기록
- `image_generations` - 이미지 생성 기록
- `scene_videos` - 씬 영상
- `videos` - 최종 영상

**워크플로우**:
- `workflow_execution` - 워크플로우 실행 기록
- `workflow_stages` - 워크플로우 단계
- `retry_queue` - 재시도 큐

**Admin 기능**:
- `admin_youtube_channels` - Admin YouTube 채널 (OAuth 정보)
- `admin_video_posts` - Admin YouTube 포스팅 기록

**분석 및 로깅**:
- `performance_metrics` - 성과 지표
- `prompt_versions` - 프롬프트 버전
- `prompt_usage_logs` - 프롬프트 사용 로그

**시스템**:
- `alembic_version` - 마이그레이션 버전

### 스키마 문서
전체 DDL 및 제약조건은 `docs/COMPLETE_SCHEMA.sql` 참조

### 마이그레이션 가이드
데이터베이스 마이그레이션 및 환경 설정은 `docs/db_env/DATABASE_MIGRATION_GUIDE.md` 참조

## 아키텍처

### 레이어 분리

1. **API Layer** (`app/api/v1/endpoints/`)
   - FastAPI 라우터 정의
   - 요청 검증 및 응답 반환
   - JWT 인증 처리

2. **Schema Layer** (`app/schemas/`)
   - Pydantic 모델로 요청/응답 검증
   - 타입 안정성 보장

3. **CRUD Layer** (`app/crud/`)
   - 데이터베이스 작업 로직
   - 비즈니스 로직 분리

4. **Model Layer** (`app/models/`)
   - SQLAlchemy ORM 모델
   - 데이터베이스 스키마 정의

5. **Core Layer** (`app/core/`)
   - 설정 관리 (환경변수)
   - 보안 (JWT, 비밀번호 해싱)

### 인증 방식

- **Client**: 비밀번호 기반 로그인 (JWT)
- **Admin**: 비밀번호 기반 로그인 (JWT)
- **Google OAuth**: YouTube 자동 포스팅 전용 (사용자 로그인 아님)

### 주요 특징

- FastAPI 표준 구조
- API 버전 관리 (`/api/v1/`)
- 도메인별 라우터 분리
- Alembic 마이그레이션
- JWT 기반 인증
- PostgreSQL 24개 테이블
- 워크플로우 상태 추적
- Admin 관리 기능 (성과 분석, 비용 관리, 품질 관리)

## 개발 상태

### 완료된 작업
- ✅ 데이터베이스 스키마 정의 (24개 테이블)
- ✅ SQLAlchemy 모델 완전 구현
- ✅ Alembic 마이그레이션 설정 및 적용
- ✅ 인증 시스템 (Client, Admin 비밀번호 로그인)
- ✅ 영상 생성 API
- ✅ 상태 추적 API
- ✅ 시나리오 검수 API
- ✅ 영상 다운로드 API
- ✅ Admin 관리 API
- ✅ 성과 분석 API
- ✅ 사용자 관리 API
- ✅ 비용 관리 API
- ✅ 품질 관리 API
- ✅ API 문서 (Swagger UI, ReDoc)
- ✅ 환경 설정 및 검증

### 진행 중인 작업
- 🔄 실제 워크플로우 로직 구현
- 🔄 외부 API 연동 (OpenAI, AWS S3 등)
- 🔄 YouTube 자동 포스팅 기능
- 🔄 프론트엔드 연동

### 향후 계획
- 📋 단위 테스트 작성
- 📋 통합 테스트 작성
- 📋 성능 최적화
- 📋 배포 자동화

## 개발 가이드

## 개발 가이드

### 새 기능 추가 방법

1. **모델 정의** (`app/models/`)
   ```python
   from sqlalchemy import Column, Integer, String
   from app.db.base import Base
   
   class NewModel(Base):
       __tablename__ = "new_table"
       id = Column(Integer, primary_key=True)
       name = Column(String(100))
   ```

2. **스키마 정의** (`app/schemas/`)
   ```python
   from pydantic import BaseModel
   
   class NewModelCreate(BaseModel):
       name: str
   
   class NewModelResponse(BaseModel):
       id: int
       name: str
   ```

3. **CRUD 함수** (`app/crud/`)
   ```python
   from sqlalchemy.orm import Session
   from app.models.new_model import NewModel
   
   def create_new_model(db: Session, name: str):
       model = NewModel(name=name)
       db.add(model)
       db.commit()
       return model
   ```

4. **API 엔드포인트** (`app/api/v1/endpoints/`)
   ```python
   from fastapi import APIRouter, Depends
   from sqlalchemy.orm import Session
   from app.db.session import get_db
   
   router = APIRouter()
   
   @router.post("/new")
   def create_new(name: str, db: Session = Depends(get_db)):
       return create_new_model(db, name)
   ```

5. **라우터 등록** (`app/main.py`)
   ```python
   from app.api.v1.endpoints import new_endpoint
   
   app.include_router(
       new_endpoint.router,
       prefix="/api/v1/new",
       tags=["New Feature"]
   )
   ```

6. **마이그레이션 생성 및 적용**
   ```bash
   uv run alembic revision --autogenerate -m "add new_table"
   uv run alembic upgrade head
   ```

### 코드 스타일

- Python 3.11+ 사용
- Type hints 필수
- Pydantic 모델로 검증
- SQLAlchemy 2.0 스타일
- FastAPI 의존성 주입 활용

### 환경변수 추가

1. `.env.example`에 예시 추가
2. `app/core/config.py`의 `Settings` 클래스에 필드 추가
3. `docs/db_env/DATABASE_MIGRATION_GUIDE.md` 업데이트


## 문서

- **API 명세**: `docs/API_SPECIFICATION.md`
- **데이터베이스 스키마**: `docs/COMPLETE_SCHEMA.sql`
- **마이그레이션 가이드**: `docs/db_env/DATABASE_MIGRATION_GUIDE.md`
- **인증 API**: `docs/auth/`
- **영상 생성 API**: `docs/generation/`
- **시나리오 API**: `docs/scenario/`
- **상태 추적 API**: `docs/status/`
- **영상 다운로드 API**: `docs/final/`
- **Admin API**: `docs/admin/`

## 기술 스택

- **Framework**: FastAPI 0.128.0+
- **Database**: PostgreSQL 14.20
- **ORM**: SQLAlchemy 2.0+
- **Migration**: Alembic 1.13.0+
- **Authentication**: JWT (python-jose)
- **Password Hashing**: bcrypt
- **Validation**: Pydantic 2.5+
- **Package Manager**: uv
- **Python**: 3.11+
---

## 👤 본인 기여 영역 (김종민)

Backend는 팀원들과 함께 개발했으며, 본인은 **AI 연동 · 비동기 처리 · 상태 관리 · 스키마 설계** 영역을 주로 담당했습니다.

### 1. AI Pipeline 연동 (3-Way Adapter)
- `app/services/ai_pipeline_direct.py` — Direct 클라이언트 전체 설계/구현 (Lazy Import 적용)
- `app/services/ai_pipeline_client.py` — HTTP 클라이언트 인터페이스 정비
- `app/services/ai_pipeline_mock.py` — Mock 클라이언트 구현 + 3-way 동일 계약 유지
- `AI_PIPELINE_DIRECT_MODE` 환경변수 및 `get_ai_client()` 선택 로직

### 2. 비동기 전환 + 상태 관리
- 3개 생성 엔드포인트(`generate_ad_character/scenario/video`)를 `BackgroundTasks` 로 전환
- `_check_not_generating()` 상태 가드로 race condition 방지 (409 반환)
- `update_ad_status()` 를 단일 트랜잭션으로 통합 (기존 2회 커밋 → 1회)
- `GET /{ad_id}/status` 경량 폴링 엔드포인트 신설
- 에러 발생 시 `status=failed` 명시적 rollback 로직

### 3. 스키마 · Enum 표준화
- `app/schemas/ai_response.py` (신규) — AI 응답 Pydantic 모델 7개
- `AdRequestStatus` / `VideoStatus` / `ScenarioApprovalStatus` 3개 Enum
- `"completed"` / `"ok"` 혼용 제거

### 4. AI 재생성 파이프라인 연결
- `regenerate_video()` — DB 조회 → `run_video_regeneration_step()` 호출, Gemini 검수 포함 최대 3회 재시도
- `regenerate_character_image()` — 캐릭터 수정 시 AI 검수 포함 재생성
- `final.py`의 Direct 모드 분기 추가 (기존 Mock/HTTP만 지원)
- 시나리오 재생성: 휴먼 피드백 형식(`{feedback_type, scene_feedback}`) 연동

### 5. Content Pipeline 엔드포인트 실제 연결
- `generate_video()` 엔드포인트 전면 재구현 — 캐릭터 조회(image_url, voice_id) → TTS 씬별 생성 → `run_video_step()` → Video 레코드 업데이트
- `voice_design_prompt` 자동 저장 (캐릭터 생성 응답에서 character_style 분리하여 DB에 저장)
- `voice_description` 우선순위 로직 (요청값 > 저장값 > 기본값)

### 6. CRUD / 데이터 정합성
- `crud/video.py` — `get_scenario_by_ad()` 정렬을 `created_at DESC` → `script_id DESC` (PK 기반으로 교체)
- 영상 레코드 업데이트 로직 일관화 (s3_url, status 동시 갱신)
