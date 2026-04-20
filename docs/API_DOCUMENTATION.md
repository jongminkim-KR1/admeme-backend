# Meme-fluencer Backend API Documentation

밈 기반 광고 영상 자동 생성 플랫폼 API 문서

## 개요

- **Base URL**: `http://localhost:8000/api/v1`
- **인증**: Bearer Token (JWT)
- **응답 형식**: JSON

---

## 목차

1. [인증 API](#1-인증-api)
2. [밈 목록 API](#2-밈-목록-api)
3. [영상 생성 API](#3-영상-생성-api)
4. [Content Pipeline API](#4-content-pipeline-api)
5. [상태 추적 API](#5-상태-추적-api)
6. [영상 다운로드 API](#6-영상-다운로드-api)
7. [시나리오 검수 API](#7-시나리오-검수-api)
8. [클라이언트 분석 API](#8-클라이언트-분석-api)
9. [Admin 관리 API](#9-admin-관리-api)
10. [Admin 성과 분석 API](#10-admin-성과-분석-api)
11. [Admin 사용자 관리 API](#11-admin-사용자-관리-api)
12. [Admin 비용 관리 API](#12-admin-비용-관리-api)
13. [Admin 품질 관리 API](#13-admin-품질-관리-api)
14. [Health Check API](#14-health-check-api)

---

## 1. 인증 API

**Prefix**: `/api/v1/auth`

### 1.1 회원가입

```
POST /auth/signup
```

**Request Body**:
```json
{
  "email": "user@example.com",
  "password": "password123",
  "company_name": "테스트회사",
  "member_name": "홍길동",
  "department": "마케팅팀",
  "role": "manager"
}
```

**Response** (200):
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "account_id": 1,
  "email": "user@example.com",
  "account_type": "client",
  "company_id": 1,
  "role": "manager"
}
```

### 1.2 로그인

```
POST /auth/login
```

**Request Body**:
```json
{
  "email": "user@example.com",
  "password": "password123"
}
```

**Response** (200):
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "account_id": 1,
  "email": "user@example.com",
  "account_type": "client",  // "client" | "admin"
  "company_id": 1,
  "role": "manager"
}
```

### 1.3 로그아웃

```
POST /auth/logout
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "message": "로그아웃 되었습니다"
}
```

### 1.4 토큰 갱신

```
POST /auth/refresh
```

**Request Body**:
```json
{
  "refresh_token": "eyJ..."
}
```

**Response** (200):
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "account_id": 1,
  "email": "user@example.com",
  "account_type": "client",
  "company_id": 1,
  "role": "manager"
}
```

### 1.5 현재 사용자 정보 조회

```
GET /auth/me
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "account_id": 1,
  "email": "user@example.com",
  "account_type": "client",
  "company_id": 1,
  "company_name": "테스트회사",
  "role": "manager",
  "member_name": "홍길동",
  "department": "마케팅팀",
  "is_active": true
}
```

### 1.6 회원정보 수정

```
PATCH /auth/me
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "member_name": "김철수",
  "department": "개발팀",
  "company_name": "새회사명",
  "current_password": "oldpassword",
  "password": "newpassword123"
}
```

### 1.7 비밀번호 재설정 요청

```
POST /auth/password-reset/request
```

**Request Body**:
```json
{
  "email": "user@example.com"
}
```

### 1.8 비밀번호 재설정 확인

```
POST /auth/password-reset/confirm
```

**Request Body**:
```json
{
  "reset_token": "abc123...",
  "new_password": "newpassword123"
}
```

---

## 2. 밈 목록 API

**Prefix**: `/api/v1/memes`

### 2.1 밈 목록 조회

```
GET /memes
Authorization: Bearer {access_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| status | string | 밈 상태 필터 (READY, COMPLETED) |
| meme_type | string | 밈 타입 (quotable, performable, hybrid) |
| search | string | 밈 이름 검색 |
| offset | int | 페이지 오프셋 (기본값: 0) |
| limit | int | 페이지 크기 (기본값: 50, 최대: 200) |

**Response** (200):
```json
{
  "total_count": 100,
  "memes": [
    {
      "meme_id": 1,
      "meme_name": "두둥탁",
      "description": "드라마틱한 반전을 위한 효과음",
      "meme_type": "quotable",
      "thumbnail_url": null,
      "status": "READY",
      "usage_count": 50,
      "avg_engagement_rate": 4.5
    }
  ]
}
```

### 2.2 밈 상세 정보 조회

```
GET /memes/{meme_id}
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "meme_id": 1,
  "meme_name": "두둥탁",
  "description": "드라마틱한 반전을 위한 효과음",
  "origin": { "source": "인터넷", "year": 2020 },
  "key_phrase": "두둥탁!",
  "sources": ["youtube", "tiktok"],
  "risk_info": null,
  "meme_type": "quotable",
  "status": "READY",
  "confidence": 0.95,
  "created_at": "2024-01-01T00:00:00"
}
```

---

## 3. 영상 생성 API

**Prefix**: `/api/v1/videos`

### 3.1 영상 제작 요청

```
POST /videos/generate
Authorization: Bearer {access_token}
Content-Type: multipart/form-data
```

**Form Data**:
| 필드 | 타입 | 필수 | 설명 |
|-----|------|-----|------|
| product_name | string | O | 제품명 |
| product_category | string | O | 제품 카테고리 |
| product_highlight | string | O | 제품 핵심 메시지 |
| character_id | int | X | 기존 캐릭터 ID |
| character_style_raw | string | X | 캐릭터 스타일 설명 |
| product_images | File[] | O | 제품 이미지 (최대 5개) |
| item_url | string | X | 제품 URL |
| meme_id | int | X | 사용할 밈 ID |
| reference_notes | string | X | 참고 사항 |

**Response** (200):
```json
{
  "execution_id": "550e8400-e29b-41d4-a716-446655440000",
  "ad_id": 123,
  "status": "created",
  "message": "영상 생성 요청이 접수되었습니다"
}
```

### 3.2 영상 상세 정보 조회

```
GET /videos/{ad_id}
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "ad_id": 123,
  "character_id": 456,
  "item_name": "테스트 제품",
  "item_category": "뷰티",
  "item_keymessage": "피부가 좋아져요",
  "item_url": "https://example.com/product",
  "item_images": ["https://s3.../image1.jpg"],
  "status": "processing",
  "created_at": "2024-01-01T00:00:00",
  "workflow": {
    "execution_id": "550e8400-...",
    "status": "processing",
    "current_stage": "character_generation",
    "progress_percentage": 30,
    "error_message": null
  },
  "scenario": {
    "script_id": 789,
    "title": "두둥탁 광고",
    "description": "...",
    "approval_status": "pending"
  },
  "video": {
    "video_id": 101,
    "s3_url": "https://s3.../video.mp4",
    "thumbnail_url": "https://s3.../thumb.jpg",
    "duration_seconds": 30,
    "status": "completed"
  }
}
```

### 3.3 캐릭터 이미지 생성

```
POST /videos/characters/generate
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "character_style_raw": "20대 여성, 밝고 친근한 느낌",
  "character_prompt": "A friendly young woman with bright smile",
  "aspect_ratio": "1:1"
}
```

**Response** (200):
```json
{
  "character_id": 456,
  "image_url": "https://s3.../character.png",
  "image_path": "/characters/456/image.png",
  "size_bytes": 1024000,
  "created_at": "2024-01-01T00:00:00",
  "message": "캐릭터 이미지가 생성되었습니다"
}
```

### 3.4 회사 캐릭터 목록 조회

```
GET /videos/characters
Authorization: Bearer {access_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| active_only | bool | 활성화된 캐릭터만 조회 (기본값: true) |

**Response** (200):
```json
[
  {
    "character_id": 456,
    "image_url": "https://s3.../character.png",
    "is_active": true,
    "created_at": "2024-01-01T00:00:00",
    "image_prompt": "A friendly young woman"
  }
]
```

### 3.5 캐릭터 미리보기

```
GET /videos/character/{character_id}
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "character_id": 456,
  "image_url": "https://s3.../character.png",
  "voice_url": "https://s3.../voice.mp3",
  "is_active": true,
  "created_at": "2024-01-01T00:00:00",
  "image_prompt": "A friendly young woman",
  "voice_design_prompt": "밝고 경쾌한 목소리"
}
```

### 3.6 캐릭터 승인/거부

```
POST /videos/character/{character_id}/approve
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "approved": true,
  "rejection_reason": null,
  "feedback": "캐릭터가 마음에 듭니다"
}
```

### 3.7 캐릭터 이미지 수정 요청

```
POST /videos/character/{character_id}/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "revision_notes": "표정을 더 밝게 해주세요",
  "character_prompt": "A very cheerful young woman with bright smile"
}
```

### 3.8 캐릭터 음성 생성

```
POST /videos/characters/{character_id}/voice/generate
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "sample_text": "안녕하세요, 오늘 소개할 제품은...",
  "voice_description": "밝고 경쾌한 목소리"
}
```

**Response** (200):
```json
{
  "character_id": 456,
  "voice_url": "https://s3.../voice.mp3",
  "voice_id": "eleven_xxx",
  "duration_seconds": 5.2,
  "size_bytes": 52000,
  "created_at": "2024-01-01T00:00:00",
  "message": "음성이 생성되었습니다"
}
```

### 3.9 캐릭터 음성 미리듣기

```
GET /videos/characters/{character_id}/voice
Authorization: Bearer {access_token}
```

### 3.10 캐릭터 음성 승인

```
POST /videos/characters/{character_id}/voice/approve
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "approved": true,
  "feedback": "목소리 좋습니다"
}
```

### 3.11 캐릭터 음성 수정 요청

```
POST /videos/characters/{character_id}/voice/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "revision_notes": "조금 더 낮은 톤으로",
  "sample_text": "새로운 샘플 텍스트"
}
```

---

## 4. Content Pipeline API

**Prefix**: `/api/v1/video`

단계별 콘텐츠 생성 및 승인 플로우를 위한 API입니다.

### 워크플로우

```
AdRequest 생성
    ↓
[캐릭터 생성] → [캐릭터+음성 검수] ←→ (수정요청)
    ↓ (둘 다 승인)
[시나리오 생성] → [시나리오+영상 검수] ←→ (수정요청)
    ↓ (둘 다 승인)
완료
```

### 4.1 캐릭터 생성

```
POST /video/{ad_id}/character/generate
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "character_prompt": "20대 여성, 밝고 친근한 느낌",
  "aspect_ratio": "9:16"
}
```

**Response** (200):
```json
{
  "character_id": 123,
  "image_url": "https://...",
  "status": "generated"
}
```

### 4.2 음성 생성

```
POST /video/{ad_id}/voice/generate
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "sample_text": "안녕하세요, 오늘 소개할 제품은...",
  "voice_description": "밝고 경쾌한 목소리"
}
```

### 4.3 캐릭터 미리보기

```
GET /video/{ad_id}/character/preview
Authorization: Bearer {access_token}
```

### 4.4 음성 미리보기

```
GET /video/{ad_id}/voice/preview
Authorization: Bearer {access_token}
```

### 4.5 캐릭터 승인

```
POST /video/{ad_id}/character/approve
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "approved": true,
  "feedback": "좋습니다"
}
```

### 4.6 음성 승인

```
POST /video/{ad_id}/voice/approve
Authorization: Bearer {access_token}
```

### 4.7 캐릭터 수정 요청

```
POST /video/{ad_id}/character/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "revision_notes": "표정을 더 밝게",
  "character_prompt": "새로운 프롬프트"
}
```

### 4.8 음성 수정 요청

```
POST /video/{ad_id}/voice/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "revision_notes": "톤을 더 낮게",
  "sample_text": "새로운 샘플 텍스트"
}
```

### 4.9 에셋 통합 승인 (캐릭터+음성)

```
POST /video/{ad_id}/assets/approve
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "status": "approved",
  "message": "에셋이 승인되었습니다",
  "can_proceed": true
}
```

### 4.10 시나리오 생성

```
POST /video/{ad_id}/scenario/generate
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "meme_id": 5
}
```

**Response** (200):
```json
{
  "script_id": 456,
  "title": "두둥탁 광고",
  "scenes": [
    { "scene_number": 1, "content": "...", "timestamp": "0:00" },
    { "scene_number": 2, "content": "...", "timestamp": "0:05" }
  ],
  "total_duration": 30.0,
  "status": "generated"
}
```

### 4.11 시나리오 조회

```
GET /video/{ad_id}/scenario
Authorization: Bearer {access_token}
```

### 4.12 시나리오 승인

```
POST /video/{ad_id}/scenario/approve
Authorization: Bearer {access_token}
```

### 4.13 시나리오 씬별 수정 요청

```
POST /video/{ad_id}/scenario/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "scene_revisions": [
    { "scene_number": 1, "scenario_notes": "대사를 더 짧게" },
    { "scene_number": 3, "scenario_notes": "제품 특징 강조" }
  ]
}
```

### 4.14 영상 생성

```
POST /video/{ad_id}/video/generate
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "video_id": 789,
  "status": "processing",
  "estimated_duration": 120
}
```

### 4.15 영상 미리보기

```
GET /video/{ad_id}/video/preview
Authorization: Bearer {access_token}
```

### 4.16 영상 승인

```
POST /video/{ad_id}/video/approve
Authorization: Bearer {access_token}
```

### 4.17 영상 씬별 수정 요청

```
POST /video/{ad_id}/video/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "scene_revisions": [
    { "scene_number": 1, "video_notes": "전환 효과 추가" },
    { "scene_number": 2, "video_notes": "자막 위치 조정" }
  ]
}
```

### 4.18 컨텐츠 통합 승인 (시나리오+영상)

```
POST /video/{ad_id}/content/approve
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "status": "completed",
  "message": "컨텐츠가 최종 승인되었습니다",
  "is_completed": true
}
```

---

## 5. 상태 추적 API

**Prefix**: `/api/v1/status`

### 5.1 내 프로젝트 목록

```
GET /status/my-projects
Authorization: Bearer {access_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| offset | int | 페이지 오프셋 |
| limit | int | 페이지 크기 |
| status | string | 상태 필터 |

**Response** (200):
```json
{
  "total_count": 10,
  "offset": 0,
  "limit": 10,
  "workflows": [
    {
      "execution_id": "550e8400-...",
      "ad_id": 123,
      "character_id": 456,
      "item_name": "테스트 제품",
      "status": "processing",
      "current_stage": "video_generation",
      "progress_percentage": 70,
      "error_message": null,
      "created_at": "2024-01-01T00:00:00",
      "completed_at": null
    }
  ]
}
```

### 5.2 워크플로우 상태 조회

```
GET /status/{execution_id}
Authorization: Bearer {access_token}
```

### 5.3 워크플로우 상세 조회

```
GET /status/{execution_id}/detail
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "execution_id": "550e8400-...",
  "ad_id": 123,
  "status": "processing",
  "current_stage": "video_generation",
  "progress_percentage": 70,
  "retry_count": 0,
  "created_at": "2024-01-01T00:00:00",
  "completed_at": null,
  "error_message": null,
  "stages": [
    {
      "stage_name": "character_generation",
      "stage_order": 1,
      "status": "completed",
      "started_at": "2024-01-01T00:00:00",
      "completed_at": "2024-01-01T00:05:00",
      "error_message": null
    }
  ]
}
```

---

## 6. 영상 다운로드 API

**Prefix**: `/api/v1/videos`

### 6.1 영상 다운로드 링크

```
GET /videos/{video_id}/download
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "video_id": 789,
  "download_url": "https://s3.../video.mp4?signed=...",
  "expires_at": "2024-01-08T00:00:00",
  "file_size_bytes": 10485760,
  "format": "mp4"
}
```

### 6.2 영상 미리보기 링크

```
GET /videos/{video_id}/preview
Authorization: Bearer {access_token}
```

### 6.3 영상 승인

```
POST /videos/{video_id}/approve
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "feedback": "영상 품질 좋습니다"
}
```

### 6.4 영상 거부

```
POST /videos/{video_id}/reject
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "reason": "품질이 기대에 미치지 못합니다",
  "feedback": "음성 싱크가 맞지 않습니다"
}
```

### 6.5 영상 수정 요청

```
POST /videos/{video_id}/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "revision_notes": "2번 씬의 자막 수정 필요",
  "feedback": "전체적으로 좋은데 자막만 수정해주세요"
}
```

---

## 7. 시나리오 검수 API

**Prefix**: `/api/v1/videos`

### 7.1 시나리오 조회

```
GET /videos/{job_id}/scenarios
Authorization: Bearer {access_token}
```

**Response** (200):
```json
{
  "job_id": "job_123",
  "scenario": {
    "script_id": 456,
    "ad_id": 123,
    "title": "두둥탁 광고",
    "description": "...",
    "scenes": [
      {
        "scene_number": 1,
        "scene_key": "intro",
        "text": "안녕하세요!",
        "duration": 5
      }
    ],
    "total_duration": 30,
    "approval_status": "pending",
    "generation_type": "auto",
    "review_result": null,
    "used_templates": [],
    "created_at": "2024-01-01T00:00:00"
  }
}
```

### 7.2 시나리오 승인

```
POST /videos/{job_id}/scenarios/{script_id}/approve
Authorization: Bearer {access_token}
```

### 7.3 시나리오 수정 요청

```
POST /videos/{job_id}/scenarios/{script_id}/revise
Authorization: Bearer {access_token}
```

**Request Body**:
```json
{
  "scene_revisions": [
    {
      "scene_number": 1,
      "revision_notes": "더 짧고 임팩트있게"
    }
  ]
}
```

---

## 8. 클라이언트 분석 API

**Prefix**: `/api/v1/analytics`

Client 전용 API입니다. 자신의 회사 데이터만 조회할 수 있습니다.

### 8.1 내 회사 대시보드

```
GET /analytics/dashboard
Authorization: Bearer {access_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| date_from | string | 시작 날짜 (ISO 8601) |
| date_to | string | 종료 날짜 (ISO 8601) |

**Response** (200):
```json
{
  "period": {
    "from": "2024-01-01",
    "to": "2024-01-31"
  },
  "summary": {
    "total_projects": 50,
    "completed_projects": 40,
    "processing_projects": 5,
    "total_videos": 40,
    "published_videos": 30,
    "total_views": 100000,
    "total_likes": 5000,
    "total_comments": 500,
    "avg_engagement_rate": 5.5,
    "total_cost_usd": 500.00,
    "completion_rate": 80.0
  },
  "status_distribution": {
    "completed": 40,
    "processing": 5,
    "failed": 2,
    "pending_approval": 3
  },
  "views_timeline": [
    { "date": "2024-01-01", "views": 1000 }
  ],
  "engagement_timeline": [
    { "date": "2024-01-01", "engagement_rate": 5.2 }
  ],
  "recent_videos": [
    {
      "video_id": 789,
      "title": "테스트 광고",
      "status": "completed",
      "created_at": "2024-01-01T00:00:00",
      "views": 1000,
      "likes": 50,
      "engagement_rate": 5.0
    }
  ]
}
```

### 8.2 영상별 성과 조회

```
GET /analytics/videos/{video_id}
Authorization: Bearer {access_token}
```

### 8.3 내 회사 요약 통계

```
GET /analytics/summary
Authorization: Bearer {access_token}
```

---

## 9. Admin 관리 API

**Prefix**: `/api/v1/admin`

Admin 권한이 필요합니다.

### 9.1 전체 영상 목록

```
GET /admin/videos/all
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| company_id | int | 회사 ID 필터 |
| status | string | 상태 필터 |
| offset | int | 페이지 오프셋 |
| limit | int | 페이지 크기 (최대 100) |

### 9.2 게시 대기 영상 목록

```
GET /admin/videos/pending
Authorization: Bearer {admin_token}
```

### 9.3 영상 상세 정보

```
GET /admin/videos/{video_id}
Authorization: Bearer {admin_token}
```

### 9.4 YouTube 게시 승인

```
POST /admin/videos/{video_id}/publish
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "channel_id": "UC...",
  "yt_title": "유튜브 제목",
  "yt_description": "유튜브 설명",
  "scheduled_at": "2024-01-15T12:00:00"
}
```

### 9.5 게시 보류

```
POST /admin/videos/{video_id}/hold
Authorization: Bearer {admin_token}
```

### 9.6 워크플로우 목록

```
GET /admin/workflows
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| status_filter | string | 상태 필터 (active, failed) |

### 9.7 워크플로우 로그

```
GET /admin/workflows/{execution_id}/logs
Authorization: Bearer {admin_token}
```

### 9.8 워크플로우 재시도

```
POST /admin/workflows/{execution_id}/retry
Authorization: Bearer {admin_token}
```

### 9.9 워크플로우 취소

```
POST /admin/workflows/{execution_id}/cancel
Authorization: Bearer {admin_token}
```

---

## 10. Admin 성과 분석 API

**Prefix**: `/api/v1/admin/analytics`

### 10.1 전체 대시보드

```
GET /admin/analytics/dashboard
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| date_from | string | 시작 날짜 |
| date_to | string | 종료 날짜 |

### 10.2 밈별 성과

```
GET /admin/analytics/memes
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| page | int | 페이지 번호 |
| limit | int | 페이지 크기 |
| sort_by | string | 정렬 기준 (views, engagement_rate) |
| sort_order | string | 정렬 순서 (asc, desc) |
| search | string | 검색어 |

### 10.3 카테고리별 성과

```
GET /admin/analytics/categories
Authorization: Bearer {admin_token}
```

### 10.4 시계열 트렌드

```
GET /admin/analytics/trends
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| period | string | 기간 (week, month, quarter, year) |
| granularity | string | 집계 단위 (day, week, month) |
| metric | string | 지표 (views, engagement_rate, video_count) |

### 10.5 회사별 성과

```
GET /admin/analytics/companies
Authorization: Bearer {admin_token}
```

### 10.6 데이터 내보내기

```
POST /admin/analytics/export
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "report_type": "dashboard",
  "date_from": "2024-01-01",
  "date_to": "2024-01-31",
  "format": "csv",
  "include_details": true,
  "filters": {}
}
```

### 10.7 내보내기 상태 확인

```
GET /admin/analytics/export/{export_id}
Authorization: Bearer {admin_token}
```

---

## 11. Admin 사용자 관리 API

**Prefix**: `/api/v1/admin/users`

### 11.1 전체 사용자 목록

```
GET /admin/users
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| account_type | string | 계정 유형 (client, admin) |
| status | string | 상태 (active, inactive, suspended) |
| company_id | int | 회사 ID |
| search | string | 이름/이메일 검색 |
| sort_by | string | 정렬 기준 |
| order | string | 정렬 순서 |

### 11.2 사용자 상세 정보

```
GET /admin/users/{account_id}
Authorization: Bearer {admin_token}
```

### 11.3 사용자 상태 변경

```
PATCH /admin/users/{account_id}/status
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "status": "suspended",
  "reason": "정책 위반",
  "notify_user": true
}
```

### 11.4 사용자 권한 변경

```
PATCH /admin/users/{account_id}/role
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "company_id": 1,
  "role": "manager",
  "reason": "승진"
}
```

### 11.5 사용자 활동 로그

```
GET /admin/users/{account_id}/activity-logs
Authorization: Bearer {admin_token}
```

### 11.6 사용자 삭제

```
DELETE /admin/users/{account_id}
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "confirmation": "DELETE",
  "reason": "계정 삭제 요청",
  "delete_videos": false
}
```

### 11.7 사용자 통계

```
GET /admin/users/statistics/summary
Authorization: Bearer {admin_token}
```

### 11.8 대량 사용자 작업

```
POST /admin/users/bulk-action
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "action": "deactivate",
  "account_ids": [1, 2, 3],
  "reason": "정책 변경"
}
```

---

## 12. Admin 비용 관리 API

**Prefix**: `/api/v1/admin/costs`

### 12.1 회사별 월별 비용

```
GET /admin/costs/companies
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|-----|------|
| year | int | O | 연도 |
| month | int | O | 월 (1-12) |
| company_id | int | X | 회사 ID 필터 |
| sort_by | string | X | 정렬 기준 |

### 12.2 전체 비용 통계

```
GET /admin/costs/statistics
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|-----|------|
| date_from | string | O | 시작 날짜 |
| date_to | string | O | 종료 날짜 |
| granularity | string | X | 집계 단위 (day, week, month) |

### 12.3 비용 상세 내역

```
GET /admin/costs/details
Authorization: Bearer {admin_token}
```

### 12.4 비용 최적화 제안

```
GET /admin/costs/optimization-suggestions
Authorization: Bearer {admin_token}
```

---

## 13. Admin 품질 관리 API

**Prefix**: `/api/v1/admin/quality`

### 13.1 품질 점수 낮은 영상 목록

```
GET /admin/quality/low-score-videos
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| threshold | int | 품질 점수 임계값 (기본값: 70) |
| date_from | string | 시작 날짜 |
| date_to | string | 종료 날짜 |
| sort_by | string | 정렬 기준 |

### 13.2 품질 검증 실패 목록

```
GET /admin/quality/validation-failures
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 설명 |
|---------|------|------|
| failure_type | string | 실패 유형 |
| status | string | 상태 |

### 13.3 품질 검증 재시도

```
POST /admin/quality/validation/{validation_id}/retry
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "force_reprocess": false,
  "skip_checks": [],
  "note": "재시도 사유"
}
```

### 13.4 품질 검증 수동 승인

```
POST /admin/quality/validation/{validation_id}/approve
Authorization: Bearer {admin_token}
```

**Request Body**:
```json
{
  "reason": "수동 승인 사유",
  "override_checks": ["audio_sync"]
}
```

### 13.5 품질 트렌드 분석

```
GET /admin/quality/trends
Authorization: Bearer {admin_token}
```

**Query Parameters**:
| 파라미터 | 타입 | 필수 | 설명 |
|---------|------|-----|------|
| date_from | string | O | 시작 날짜 |
| date_to | string | O | 종료 날짜 |
| granularity | string | X | 집계 단위 (day, week, month) |

---

## 14. Health Check API

**Prefix**: `/api/v1/health`

인증이 필요하지 않습니다.

### 14.1 기본 헬스 체크

```
GET /health
```

**Response** (200):
```json
{
  "status": "healthy",
  "version": "1.0.0",
  "mode": "production"
}
```

### 14.2 데이터베이스 연결 확인

```
GET /health/db
```

**Response** (200):
```json
{
  "status": "healthy",
  "database": "connected"
}
```

### 14.3 S3 연결 확인

```
GET /health/s3
```

**Response** (200):
```json
{
  "status": "healthy",
  "s3": "connected",
  "bucket": "meme-fluencer-assets",
  "region": "ap-northeast-2"
}
```

### 14.4 전체 시스템 상태

```
GET /health/all
```

**Response** (200):
```json
{
  "app": {
    "status": "healthy",
    "version": "1.0.0",
    "mode": "production"
  },
  "database": {
    "status": "healthy",
    "connection": "connected"
  },
  "s3": {
    "status": "healthy",
    "connection": "connected",
    "bucket": "meme-fluencer-assets",
    "region": "ap-northeast-2"
  },
  "overall_status": "healthy"
}
```

---

## 에러 응답

모든 API는 다음과 같은 형식으로 에러를 반환합니다:

```json
{
  "detail": "에러 메시지"
}
```

### HTTP 상태 코드

| 코드 | 설명 |
|------|------|
| 200 | 성공 |
| 400 | 잘못된 요청 |
| 401 | 인증 실패 |
| 403 | 권한 없음 |
| 404 | 리소스 없음 |
| 500 | 서버 내부 오류 |
| 502 | AI 파이프라인 통신 오류 |

---

## Mock 모드

개발 및 테스트를 위한 Mock 모드를 지원합니다.

**환경 변수**:
```bash
MOCK_MODE=true              # S3 Mock
AI_PIPELINE_MOCK_MODE=true  # AI 파이프라인 Mock
```

Mock 모드에서는 실제 외부 서비스 호출 없이 테스트 데이터를 반환합니다.

---

## 프론트엔드 통합 가이드

### 인증 플로우

```typescript
// 1. 로그인
const response = await fetch('/api/v1/auth/login', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ email, password })
});
const { access_token, refresh_token } = await response.json();

// 2. API 호출 시 토큰 포함
const data = await fetch('/api/v1/videos', {
  headers: { 'Authorization': `Bearer ${access_token}` }
});

// 3. 토큰 만료 시 갱신
const refreshResponse = await fetch('/api/v1/auth/refresh', {
  method: 'POST',
  body: JSON.stringify({ refresh_token })
});
```

### Content Pipeline 사용 예시

```typescript
// 1. 캐릭터 생성
await api.post(`/video/${adId}/character/generate`, {
  character_prompt: "밝고 친근한 20대 여성",
  aspect_ratio: "9:16"
});

// 2. 음성 생성
await api.post(`/video/${adId}/voice/generate`, {
  sample_text: "안녕하세요!",
  voice_description: "밝고 경쾌한 목소리"
});

// 3. 캐릭터+음성 승인
await api.post(`/video/${adId}/assets/approve`);

// 4. 시나리오 생성
await api.post(`/video/${adId}/scenario/generate`, { meme_id: 5 });

// 5. 시나리오 승인
await api.post(`/video/${adId}/scenario/approve`, { approved: true });

// 6. 영상 생성
await api.post(`/video/${adId}/video/generate`);

// 7. 최종 승인
await api.post(`/video/${adId}/content/approve`);
```

---

**문서 작성일**: 2024-01-28
**버전**: 1.0.0
