# 영상 생성 API v3

## 개요

새로운 멀티 테이블 구조 기반 영상 제작 시스템 (video_projects, company_characters, workflow_execution)

**작업 기간**: 2026-01-22  
**위치**: `scripts/generation/v3/`

---

## v2에서 변경된 사항

### 추가된 것
- **캐릭터 재사용**: 승인된 캐릭터를 여러 프로젝트에서 재사용 가능
- **캐릭터 자산 관리**: company_characters 테이블로 회사별 캐릭터 관리
- **프로젝트 분리**: video_projects 테이블로 프로젝트와 워크플로우 분리
- **필터링 & 페이지네이션**: 프로젝트 목록 조회 시 다양한 필터 옵션
- **워크플로우 단계 추적**: workflow_stages 테이블로 단계별 상세 로그
- **평균 처리 시간 계산**: 통계 기능 추가

### 개선된 것
- **데이터 구조**: 프로젝트(video_projects) ↔ 실행(workflow_execution) 분리
- **캐릭터 관리**: 승인된 캐릭터는 company_characters에 저장되어 재사용
- **확장성**: 멀티 테이블 구조로 향후 기능 추가 용이

---

## 시스템 구조

### 케이스 1: 기존 캐릭터 사용
```
사용자 요청 (character_id 제공)
  ↓
VideoProject 생성 (character_id 연결)
  ↓
WorkflowExecution 생성 (status="processing")
  ↓
영상 생성 시작
  ↓
완료 (status="completed")
```

### 케이스 2: 새 캐릭터 생성
```
사용자 요청 (분위기/스타일 입력)
  ↓
VideoProject 생성 (character_id=null)
  ↓
WorkflowExecution 생성 (status="generating_character")
  ↓
AI가 캐릭터 생성
  ↓
CompanyCharacter 생성 (approval_status="pending")
  ↓
사용자 검수 (미리보기)
  ↓
승인 (approval_status="approved", is_active=true)
  ↓
VideoProject에 character_id 연결
  ↓
영상 생성 시작 (status="processing")
  ↓
완료 (status="completed")
```

---

## 데이터베이스 구조

### video_projects 테이블
```sql
CREATE TABLE video_projects (
    project_id            SERIAL PRIMARY KEY,
    company_id            INT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    account_id            INT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    character_id          INT REFERENCES company_characters(character_id) ON DELETE SET NULL,
    
    -- 제품 정보
    item_name             VARCHAR(255) NOT NULL,
    item_category         VARCHAR(100),
    item_keymessage       TEXT,
    item_url              VARCHAR(500),
    item_images           TEXT[] DEFAULT '{}',
    
    -- 캐릭터 입력값 (새로 생성할 때)
    character_mood        VARCHAR(255),
    character_style       VARCHAR(255),
    voice_tone            VARCHAR(255),
    voice_description     TEXT,
    
    -- 밈 정보
    meme_id               INT REFERENCES memes(meme_id) ON DELETE SET NULL,
    
    -- 최종 결과물
    final_video_url       TEXT,
    
    -- 상태 및 관리
    status                VARCHAR(50) DEFAULT 'draft',
    reference_notes       TEXT,
    
    -- 비용 및 시간
    cost_estimate         NUMERIC(10, 4) DEFAULT 0,
    processing_time       INT,
    
    -- 시간 정보
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at          TIMESTAMPTZ,
    
    -- 제약 조건
    CONSTRAINT chk_item_images_count CHECK (cardinality(item_images) <= 3)
);

-- 인덱스
CREATE INDEX idx_video_projects_company ON video_projects(company_id);
CREATE INDEX idx_video_projects_account ON video_projects(account_id);
CREATE INDEX idx_video_projects_character ON video_projects(character_id);
CREATE INDEX idx_video_projects_status ON video_projects(status);
CREATE INDEX idx_video_projects_created ON video_projects(created_at DESC);
```

**참고**: `company_name`은 테이블에 저장하지 않고, 조회 시 `companies` 테이블과 JOIN하여 가져옵니다.

### company_characters 테이블
```sql
CREATE TABLE company_characters (
    character_id SERIAL PRIMARY KEY,
    company_id INT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    character_name VARCHAR(255) NOT NULL,
    character_mood VARCHAR(255) NOT NULL,
    character_style VARCHAR(255) NOT NULL,
    voice_tone VARCHAR(255) NOT NULL,
    image_url TEXT NOT NULL,
    voice_url TEXT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    approval_status VARCHAR(20) DEFAULT 'approved' CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
```

### workflow_execution 테이블 (V3)
```sql
CREATE TABLE workflow_execution (
    execution_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    project_id INT NOT NULL REFERENCES video_projects(project_id) ON DELETE CASCADE,
    company_id INT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    account_id INT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    meme_id INT REFERENCES memes(meme_id) ON DELETE SET NULL,
    
    workflow_type VARCHAR(50) DEFAULT 'video',
    status VARCHAR(50) DEFAULT 'created' CHECK (status IN (
        'created', 'generating_character', 'pending_approval', 
        'approved', 'rejected', 'processing', 'completed', 'failed', 'cancelled'
    )),
    current_stage VARCHAR(100),
    progress_percentage INT DEFAULT 0 CHECK (progress_percentage BETWEEN 0 AND 100),
    approval_status VARCHAR(50),
    
    total_cost_usd NUMERIC(10, 4) DEFAULT 0,
    retry_count INT DEFAULT 0 CHECK (retry_count BETWEEN 0 AND 10),
    error_message TEXT,
    
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
);
```

### workflow_stages 테이블 (단계별 로그)
```sql
CREATE TABLE workflow_stages (
    stage_id SERIAL PRIMARY KEY,
    execution_id UUID NOT NULL REFERENCES workflow_execution(execution_id) ON DELETE CASCADE,
    
    stage_name VARCHAR(100) NOT NULL,
    stage_order INT NOT NULL,
    status VARCHAR(50) DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'completed', 'failed', 'skipped')),
    
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    duration_seconds INT,
    
    error_message TEXT
);
```

---

## API 엔드포인트

### 1. POST /api/videos/generate

영상 제작 요청 (기존 캐릭터 사용 OR 새 캐릭터 생성)

**요청 (Multipart Form Data)**

**케이스 1: 기존 캐릭터 사용**
```
필수 필드:
- product_name (string): 제품 이름
- product_category (string): 제품 카테고리
- product_highlight (string): 제품 강조문구 (DB의 item_keymessage에 저장)
- character_id (int): 기존 캐릭터 ID
- product_images (file[]): 제품 이미지 (최대 3장)

선택 필드:
- item_url (string): 제품 상세 페이지 URL
- meme_id (int): 밈 ID
- reference_notes (string): 참고 사항
```

**케이스 2: 새 캐릭터 생성**
```
필수 필드:
- product_name (string): 제품 이름
- product_category (string): 제품 카테고리
- product_highlight (string): 제품 강조문구 (DB의 item_keymessage에 저장)
- character_mood (string): 캐릭터 분위기 (예: "밝고 활기찬")
- character_style (string): 캐릭터 스타일 (예: "20대 여성")
- voice_tone (string): 음성 톤 (예: "친근한")
- character_name (string): 캐릭터 이름
- product_images (file[]): 제품 이미지 (최대 3장)

선택 필드:
- item_url (string): 제품 상세 페이지 URL
- meme_id (int): 밈 ID
- reference_notes (string): 참고 사항
```

**응답 (기존 캐릭터 사용)**
```json
{
  "execution_id": "uuid",
  "project_id": 123,
  "status": "processing",
  "message": "영상 생성이 시작되었습니다"
}
```

**응답 (새 캐릭터 생성)**
```json
{
  "execution_id": "uuid",
  "project_id": 123,
  "status": "generating_character",
  "message": "캐릭터 생성 요청이 접수되었습니다. 잠시 후 미리보기를 확인하세요"
}
```

### 2. GET /api/videos/character/{character_id}

캐릭터 미리보기 조회

**응답**
```json
{
  "character_id": 1,
  "character_name": "밝은 여성 캐릭터",
  "character_mood": "밝고 활기찬",
  "character_style": "20대 여성",
  "voice_tone": "친근한",
  "image_url": "presigned_url",
  "voice_url": "presigned_url",
  "approval_status": "pending",
  "created_at": "2026-01-22T10:30:00Z"
}
```

### 3. POST /api/videos/character/{character_id}/approve

캐릭터 승인/거부

**요청**
```json
{
  "approved": true,
  "rejection_reason": "음성 톤이 맞지 않음"
}
```

**응답 (승인 시)**
```json
{
  "character_id": 1,
  "status": "approved",
  "message": "캐릭터가 승인되었습니다. 영상 생성이 시작됩니다"
}
```

**응답 (거부 시)**
```json
{
  "character_id": 1,
  "status": "rejected",
  "message": "캐릭터가 거부되었습니다"
}
```

### 4. GET /api/videos/characters

회사 캐릭터 목록 조회

**쿼리 파라미터**
- `active_only` (bool): 활성화된 캐릭터만 조회 (기본 true)

**응답**
```json
[
  {
    "character_id": 1,
    "character_name": "밝은 여성 캐릭터",
    "character_mood": "밝고 활기찬",
    "character_style": "20대 여성",
    "voice_tone": "친근한",
    "image_url": "s3://bucket/characters/1/image.jpg",
    "is_active": true,
    "created_at": "2026-01-22T10:30:00Z"
  }
]
```

### 5. GET /api/videos/my-projects

내 프로젝트 목록 조회 (필터링, 페이지네이션)

**쿼리 파라미터**
- `offset` (int): 시작 위치 (기본 0)
- `limit` (int): 조회 개수 (기본 10, 최대 100)
- `status` (string): 상태 필터 (created, processing, completed, failed 등)
- `date_from` (string): 시작 날짜 (ISO 8601 형식)
- `date_to` (string): 종료 날짜 (ISO 8601 형식)
- `sort_by` (string): 정렬 기준 (created_at, completed_at)
- `order` (string): 정렬 순서 (asc, desc)

**응답**
```json
{
  "total_count": 50,
  "offset": 0,
  "limit": 10,
  "workflows": [
    {
      "execution_id": "uuid",
      "project_id": 123,
      "status": "completed",
      "current_stage": "영상 생성 완료",
      "progress_percentage": 100,
      "error_message": null,
      "created_at": "2026-01-22T10:00:00Z",
      "completed_at": "2026-01-22T11:30:00Z"
    }
  ]
}
```

---

## 주요 파일

### scripts/generation/v3/video_routes_v3.py

API 엔드포인트 정의

주요 변경사항:
- `generate_video()`: 기존 캐릭터 사용 OR 새 캐릭터 생성 선택 가능
- `get_character_preview()`: 캐릭터 미리보기 조회
- `approve_character_endpoint()`: 캐릭터 승인/거부
- `get_company_characters()`: 회사 캐릭터 목록 조회
- `get_my_projects()`: 필터링 & 페이지네이션 지원

### scripts/generation/v3/database_v3.py

데이터베이스 모델 및 함수

주요 변경사항:
- `VideoProject`: 프로젝트 정보 저장
- `CompanyCharacter`: 회사별 캐릭터 자산 관리
- `WorkflowExecution`: 실행 상태 관리 (project_id 참조)
- `WorkflowStage`: 단계별 상세 로그
- `get_workflows_by_company_filtered()`: 필터링 & 페이지네이션
- `get_average_processing_time()`: 평균 처리 시간 계산

---

## 테스트 방법

### 1. 서버 실행

```bash
uv run uvicorn scripts.main:app --reload --port 8000
```

### 2. API 테스트 - 기존 캐릭터 사용

```python
import requests

# 로그인
response = requests.post('http://localhost:8000/auth/v3/login', json={
    'email': 'user@company.com',
    'password': 'password'
})
token = response.json()['access_token']

# 캐릭터 목록 조회
headers = {'Authorization': f'Bearer {token}'}
response = requests.get('http://localhost:8000/api/videos/characters', headers=headers)
characters = response.json()
character_id = characters[0]['character_id']

# 영상 생성 요청 (기존 캐릭터 사용)
files = {
    'product_images': ('product.jpg', open('product.jpg', 'rb'), 'image/jpeg')
}
data = {
    'product_name': '제품명',
    'product_category': '카테고리',
    'product_highlight': '강조문구',
    'character_id': character_id,
    'item_url': 'https://example.com/product'
}

response = requests.post(
    'http://localhost:8000/api/videos/generate',
    files=files,
    data=data,
    headers=headers
)
print(response.json())
```

### 3. API 테스트 - 새 캐릭터 생성

```python
# 영상 생성 요청 (새 캐릭터 생성)
files = {
    'product_images': ('product.jpg', open('product.jpg', 'rb'), 'image/jpeg')
}
data = {
    'product_name': '제품명',
    'product_category': '카테고리',
    'product_highlight': '강조문구',
    'character_mood': '밝고 활기찬',
    'character_style': '20대 여성',
    'voice_tone': '친근한',
    'character_name': '밝은 여성 캐릭터',
    'item_url': 'https://example.com/product'
}

response = requests.post(
    'http://localhost:8000/api/videos/generate',
    files=files,
    data=data,
    headers=headers
)
result = response.json()
execution_id = result['execution_id']

# 캐릭터 미리보기 조회 (AI가 생성 완료 후)
# character_id는 워크플로우에서 확인 필요
response = requests.get(
    f'http://localhost:8000/api/videos/character/{character_id}',
    headers=headers
)
print(response.json())

# 캐릭터 승인
response = requests.post(
    f'http://localhost:8000/api/videos/character/{character_id}/approve',
    json={'approved': True},
    headers=headers
)
print(response.json())
```

### 4. 프로젝트 목록 조회 (필터링)

```python
# 완료된 프로젝트만 조회
params = {
    'status': 'completed',
    'limit': 20,
    'sort_by': 'completed_at',
    'order': 'desc'
}
response = requests.get(
    'http://localhost:8000/api/videos/my-projects',
    params=params,
    headers=headers
)
print(response.json())

# 날짜 범위로 조회
params = {
    'date_from': '2026-01-01T00:00:00Z',
    'date_to': '2026-01-31T23:59:59Z',
    'offset': 0,
    'limit': 50
}
response = requests.get(
    'http://localhost:8000/api/videos/my-projects',
    params=params,
    headers=headers
)
print(response.json())
```

---

## 상태 전환 흐름

### 기존 캐릭터 사용
```
created (요청 접수)
  ↓
processing (영상 생성 중)
  ↓
completed (완료)
```

### 새 캐릭터 생성
```
created (요청 접수)
  ↓
generating_character (AI가 캐릭터 생성 중)
  ↓
pending_approval (사용자 검수 대기)
  ↓
  ├─ approved (승인) → processing (영상 생성) → completed
  │
  └─ rejected (거부) → (재생성 가능)
```

---

## v2 대비 장점

### 1. 캐릭터 재사용
- 승인된 캐릭터를 company_characters에 저장
- 여러 프로젝트에서 동일 캐릭터 재사용 가능
- 캐릭터 생성 시간 및 비용 절약

### 2. 데이터 구조 개선
- 프로젝트(video_projects)와 실행(workflow_execution) 분리
- 프로젝트 정보 영구 보관
- 워크플로우 재실행 가능

### 3. 캐릭터 자산 관리
- 회사별 캐릭터 라이브러리 구축
- 캐릭터 활성화/비활성화 관리
- 캐릭터 검색 및 필터링

### 4. 고급 필터링
- 상태별, 날짜별 프로젝트 조회
- 페이지네이션으로 대량 데이터 처리
- 정렬 옵션 (생성일, 완료일)

### 5. 통계 기능
- 평균 처리 시간 계산
- 회사별 통계 분석 가능
- 워크플로우 단계별 소요 시간 추적

### 6. 확장성
- 멀티 테이블 구조로 기능 추가 용이
- 캐릭터 버전 관리 가능
- 프로젝트 템플릿 기능 추가 가능

---

## 팀원과의 협업 (DB 기반 통신)

### 팀원이 구현할 부분 1: 캐릭터 생성

```python
# 1. DB에서 status="generating_character" 워크플로우 찾기
workflows = db.query(WorkflowExecution).filter(
    WorkflowExecution.status == "generating_character"
).all()

# 2. 각 워크플로우에 대해 캐릭터 생성
for workflow in workflows:
    # 프로젝트 정보 가져오기
    project = get_project_by_id(db, workflow.project_id)
    
    # AI로 이미지/음성 생성
    image_url = generate_character_image(
        project.character_mood, 
        project.character_style
    )
    voice_url = generate_character_voice(project.voice_tone)
    
    # CompanyCharacter 생성
    character = create_company_character(
        db=db,
        company_id=project.company_id,
        character_name=f"{project.character_style} 캐릭터",
        character_mood=project.character_mood,
        character_style=project.character_style,
        voice_tone=project.voice_tone,
        image_url=image_url,
        voice_url=voice_url,
        approval_status='pending'
    )
    
    # 프로젝트에 캐릭터 연결
    update_project_character(db, project.project_id, character.character_id)
    
    # 워크플로우 상태 업데이트
    update_workflow_status(
        db, 
        workflow.execution_id, 
        "pending_approval", 
        "캐릭터 생성 완료, 승인 대기", 
        30
    )
```

### 팀원이 구현할 부분 2: 영상 생성

```python
# 1. DB에서 status="processing" 워크플로우 찾기
workflows = db.query(WorkflowExecution).filter(
    WorkflowExecution.status == "processing"
).all()

# 2. 각 워크플로우에 대해 영상 생성
for workflow in workflows:
    # 프로젝트 정보 가져오기
    project = get_project_by_id(db, workflow.project_id)
    
    # 캐릭터 정보 가져오기
    character = get_character_by_id(db, project.character_id)
    
    # 영상 생성
    video_url = generate_video(
        character_image=character.image_url,
        character_voice=character.voice_url,
        product_images=project.item_images,
        product_name=project.item_name,
        product_highlight=project.item_highlight
    )
    
    # 프로젝트 업데이트
    project.final_video_url = video_url
    project.status = 'completed'
    project.completed_at = datetime.utcnow()
    db.commit()
    
    # 워크플로우 상태 업데이트
    update_workflow_status(
        db, 
        workflow.execution_id, 
        "completed", 
        "영상 생성 완료", 
        100
    )
```

---

## 제한사항

- 캐릭터 생성 시간 소요 (AI 처리)
- 팀원의 AI 시스템 필요
- DB 폴링 방식 (실시간성 낮음)
- 캐릭터 재생성 시 새 character_id 생성 (이력 관리 필요)

---

## 다음 단계

- [ ] 캐릭터 버전 관리 (수정 이력)
- [ ] 프로젝트 템플릿 기능
- [ ] 캐릭터 태그 및 검색 기능
- [ ] 워크플로우 재실행 기능
- [ ] 실시간 알림 (WebSocket)
- [ ] 캐릭터 공유 기능 (회사 간)
- [ ] 비용 추적 및 리포트
- [ ] 영상 편집 기능

---

## 프론트엔드 연동 가이드

### 1. 기존 캐릭터로 영상 생성

```javascript
// 1. 캐릭터 목록 조회
const token = localStorage.getItem('access_token');
const response = await fetch('http://localhost:8000/api/videos/characters', {
  headers: { 'Authorization': `Bearer ${token}` }
});
const characters = await response.json();

// 2. 영상 생성 요청
const formData = new FormData();
formData.append('product_name', '제품명');
formData.append('product_category', '카테고리');
formData.append('product_highlight', '강조문구');
formData.append('character_id', characters[0].character_id);
formData.append('item_url', 'https://example.com/product');
formData.append('product_images', productImageFile);

const response = await fetch('http://localhost:8000/api/videos/generate', {
  method: 'POST',
  headers: { 'Authorization': `Bearer ${token}` },
  body: formData
});

const result = await response.json();
// result = {execution_id: "uuid", project_id: 123, status: "processing", ...}
```

### 2. 새 캐릭터 생성 후 영상 생성

```javascript
// 1. 영상 생성 요청 (새 캐릭터)
const formData = new FormData();
formData.append('product_name', '제품명');
formData.append('product_category', '카테고리');
formData.append('product_highlight', '강조문구');
formData.append('character_mood', '밝고 활기찬');
formData.append('character_style', '20대 여성');
formData.append('voice_tone', '친근한');
formData.append('character_name', '밝은 여성 캐릭터');
formData.append('item_url', 'https://example.com/product');
formData.append('product_images', productImageFile);

const response = await fetch('http://localhost:8000/api/videos/generate', {
  method: 'POST',
  headers: { 'Authorization': `Bearer ${token}` },
  body: formData
});

const result = await response.json();
// result = {execution_id: "uuid", project_id: 123, status: "generating_character", ...}

// 2. 캐릭터 생성 완료 대기 (폴링 또는 WebSocket)
// character_id는 워크플로우 상태에서 확인 필요

// 3. 캐릭터 미리보기 조회
const charResponse = await fetch(
  `http://localhost:8000/api/videos/character/${characterId}`,
  { headers: { 'Authorization': `Bearer ${token}` } }
);
const character = await charResponse.json();

// 4. 캐릭터 승인
const approvalResponse = await fetch(
  `http://localhost:8000/api/videos/character/${characterId}/approve`,
  {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${token}`,
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({ approved: true })
  }
);
```

### 3. 프로젝트 목록 조회 (필터링)

```javascript
// 완료된 프로젝트만 조회
const params = new URLSearchParams({
  status: 'completed',
  limit: 20,
  sort_by: 'completed_at',
  order: 'desc'
});

const response = await fetch(
  `http://localhost:8000/api/videos/my-projects?${params}`,
  { headers: { 'Authorization': `Bearer ${token}` } }
);

const data = await response.json();
// data = {total_count: 50, offset: 0, limit: 20, workflows: [...]}
```

---

## 작업 완료일

2026.01.22
