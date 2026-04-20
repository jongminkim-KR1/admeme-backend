"""
FastAPI 메인 애플리케이션
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.core.config import settings
from app.api.v1.endpoints import auth, video, status, final, admin, scenario, analytics, users, costs, quality, client_analytics, health, memes, content_pipeline, sse

app = FastAPI(
    title=settings.APP_NAME,
    description="밈 기반 광고 영상 자동 생성 플랫폼",
    version=settings.APP_VERSION,
    swagger_ui_parameters={"persistAuthorization": True}
)

# OpenAPI 스키마 커스터마이징 (Bearer 토큰 인증 추가)
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    
    openapi_schema = get_openapi(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="밈 기반 광고 영상 자동 생성 플랫폼",
        routes=app.routes,
    )
    
    openapi_schema["components"]["securitySchemes"] = {
        "BearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
    }
    
    # 모든 엔드포인트에 보안 적용 (로그인/회원가입 제외)
    for path in openapi_schema["paths"]:
        for method in openapi_schema["paths"][path]:
            if path not in ["/api/v1/auth/login", "/api/v1/auth/signup", "/", "/health"]:
                openapi_schema["paths"][path][method]["security"] = [{"BearerAuth": []}]
    
    app.openapi_schema = openapi_schema
    return app.openapi_schema

app.openapi = custom_openapi

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# 라우터 등록
app.include_router(health.router, prefix="/api/v1/health", tags=["Health Check"])
app.include_router(auth.router, prefix="/api/v1/auth", tags=["인증"])
app.include_router(memes.router, prefix="/api/v1/memes", tags=["밈 목록"])
app.include_router(video.router, prefix="/api/v1/videos", tags=["영상 생성"])
app.include_router(content_pipeline.router, prefix="/api/v1/video", tags=["Content Pipeline"])
app.include_router(status.router, prefix="/api/v1/status", tags=["상태 추적"])
app.include_router(final.router, prefix="/api/v1/videos", tags=["영상 다운로드"])
app.include_router(scenario.router, prefix="/api/v1/videos", tags=["시나리오 검수"])
app.include_router(client_analytics.router, prefix="/api/v1/analytics", tags=["성과 분석 (Client)"])
app.include_router(admin.router, prefix="/api/v1/admin", tags=["Admin 관리"])
app.include_router(analytics.router, prefix="/api/v1/admin/analytics", tags=["성과 분석 (Admin)"])
app.include_router(users.router, prefix="/api/v1/admin/users", tags=["사용자 관리"])
app.include_router(costs.router, prefix="/api/v1/admin/costs", tags=["비용 관리"])
app.include_router(quality.router, prefix="/api/v1/admin/quality", tags=["품질 관리"])
app.include_router(sse.router, prefix="/api/v1/sse", tags=["SSE"])


@app.get("/")
def root():
    """API 루트 엔드포인트"""
    return {
        "message": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "description": "밈 기반 광고 영상 자동 생성 플랫폼",
        "docs": "/docs",
        "api": {
            "v1": "/api/v1"
        },
        "features": {
            "인증": "회원가입, 로그인, 토큰 관리",
            "영상 생성": "캐릭터 생성, 영상 제작 요청",
            "시나리오 검수": "시나리오 승인/수정 요청",
            "영상 다운로드": "영상 다운로드 및 승인/거부",
            "Admin 관리": "전체 영상 관리, 워크플로우 모니터링"
        }
    }


@app.get("/health")
def health_check():
    """헬스 체크 엔드포인트"""
    return {"status": "healthy", "version": settings.APP_VERSION}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
