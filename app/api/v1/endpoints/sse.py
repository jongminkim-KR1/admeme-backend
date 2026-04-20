"""
SSE(Server-Sent Events) 엔드포인트 — 실시간 생성 상태 스트리밍
"""
import asyncio
import json

from fastapi import APIRouter, Query, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.security import verify_token
from app.crud import video as video_crud
from app.db.session import SessionLocal

router = APIRouter()

POLL_INTERVAL = 2  # seconds


def _snapshot(db: Session, company_id: int) -> dict[int, dict]:
    """현재 회사의 모든 ad_request + workflow 상태를 스냅샷으로 반환."""
    ad_requests = video_crud.get_ad_requests_by_company(db, company_id, offset=0, limit=200)
    result: dict[int, dict] = {}
    for ad in ad_requests:
        wf = video_crud.get_workflow_by_ad(db, ad.ad_id)
        result[ad.ad_id] = {
            "ad_id": ad.ad_id,
            "status": wf.status if wf else ad.status,
            "current_stage": wf.current_stage if wf else None,
            "progress": wf.progress_percentage if wf else 0,
        }
    return result


async def _event_generator(company_id: int):
    prev: dict[int, dict] = {}

    while True:
        db = SessionLocal()
        try:
            current = _snapshot(db, company_id)
        finally:
            db.close()

        # diff: 변경된 항목만 전송
        for ad_id, data in current.items():
            if prev.get(ad_id) != data:
                yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

        prev = current
        await asyncio.sleep(POLL_INTERVAL)


@router.get("/generation-status")
async def generation_status_stream(token: str = Query(...)):
    """SSE 스트림 — 생성 상태 실시간 푸시.

    EventSource API는 커스텀 헤더를 지원하지 않으므로 query param으로 JWT를 전달합니다.
    """
    try:
        payload = verify_token(token, "access")
    except HTTPException:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다")

    company_id = payload.get("company_id")
    if not company_id:
        raise HTTPException(status_code=403, detail="회사 정보가 없습니다")

    return StreamingResponse(
        _event_generator(company_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
