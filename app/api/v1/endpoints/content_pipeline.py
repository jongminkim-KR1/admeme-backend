"""
Content Pipeline API 엔드포인트
광고 기반 단계별 컨텐츠 생성 워크플로우
"""
import asyncio
import logging
from fastapi import APIRouter, HTTPException, Depends, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime
import httpx

from app.schemas.video import (
    AdCharacterGenerateRequest,
    AdCharacterGenerateResponse,
    AdVoiceGenerateRequest,
    AdVoiceGenerateResponse,
    ScenarioGenerateRequest,
    ScenarioGenerateResponse,
    SceneResponse,
    AdVideoGenerateResponse,
    CharacterPreviewByAdResponse,
    VoicePreviewByAdResponse,
    ScenarioResponse,
    VideoPreviewByAdResponse,
    ItemApprovalRequest,
    ItemApprovalResponse,
    CharacterRevisionRequest,
    VoiceRevisionRequest,
    ScenarioReviseRequest,
    VideoSceneReviseRequest,
    AssetsApproveResponse,
    ContentApproveResponse,
    ContentGenerateRequest,
    ContentReviseRequest,
    ContentGenerateResponse,
)
from app.crud import video as video_crud
from app.core.security import get_current_user
from app.db.session import get_db, SessionLocal
from app.core.config import settings
from app.services.s3_service import get_presigned_url

if settings.AI_PIPELINE_MOCK_MODE:
    from app.services.ai_pipeline_mock import AIPipelineMockClient as AIPipelineClient
elif settings.AI_PIPELINE_DIRECT_MODE:
    from app.services.ai_pipeline_direct import AIPipelineDirectClient as AIPipelineClient
else:
    from app.services.ai_pipeline_client import AIPipelineClient

logger = logging.getLogger(__name__)
router = APIRouter()


def _run_async(coro):
    """Run async coroutine in sync background task context."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()

GENERATING_STATUSES = frozenset({
    'generating_character', 'generating_scenario', 'generating_video',
    'generating_voice', 'content_generating',
})

SCENE_KEY_MAP = {1: "scene_1", 2: "scene_2", 3: "scene_3", 4: "scene_4"}


def _bg_safe_rollback(db, ad_id: int, fallback_status: str, label: str):
    """백그라운드 에러 시 rollback + 상태 복구"""
    db.rollback()
    try:
        video_crud.update_ad_status(db, ad_id, fallback_status)
    except Exception as inner:
        logger.error(f"상태 복구 실패 ({label}, ad_id={ad_id}): {inner}", exc_info=True)
        db.rollback()
        # 원래 상태 복구도 실패하면 최소한 'failed'로 전환 시도
        try:
            video_crud.update_ad_status(db, ad_id, 'failed')
        except Exception:
            db.rollback()
            logger.critical(f"failed 전환도 실패, 수동 복구 필요 ({label}, ad_id={ad_id})")


def _bg_run_video_generation(db, ai_client, ad_id: int, ad_request, character, scenario, scenes_data: list, title: str):
    """백그라운드 영상 생성 공통 로직. video 객체를 반환."""
    video = video_crud.get_video_by_ad(db, ad_id)
    if not video:
        video = video_crud.create_video_for_ad(
            db=db, ad_id=ad_id, company_id=ad_request.company_id,
            account_id=ad_request.account_id, title=title,
            script_id=scenario.script_id
        )
    else:
        video_crud.update_video_status(db, video.video_id, 'processing')

    video_crud.update_workflow_progress(db, ad_id, 55, 'video_generation')

    product_image_url = get_presigned_url(ad_request.item_images[0]) if ad_request.item_images else None
    character_image_presigned = get_presigned_url(character.image_url) if character.image_url else None

    video_result = _run_async(ai_client.generate_video(
        ad_id=ad_id, script_id=scenario.script_id,
        company_id=ad_request.company_id,
        character_id=ad_request.character_id,
        scenes=scenes_data, character_image_url=character_image_presigned,
        voice_id=character.elevenlabs_voice_id, title=title,
        product_image_url=product_image_url,
    ))

    video_url = video_result.get('video_url')
    if video_url:
        video_crud.update_video_status(db, video.video_id, 'completed', s3_url=video_url)
        video_crud.update_ad_status(db, ad_id, 'pending_approval', 'scenario_review')
        video_crud.update_workflow_progress(db, ad_id, 75, 'scenario_review')
        logger.info(f"영상 생성 완료 (ad_id={ad_id}, video_id={video.video_id})")
    else:
        video_crud.update_video_status(db, video.video_id, 'failed', error_message="video_url is empty")
        video_crud.update_ad_status(db, ad_id, 'failed')
        logger.error(f"영상 생성 결과에 video_url 없음 (ad_id={ad_id})")

    return video


def _check_not_generating(ad_request):
    """이미 생성 중이면 409 반환"""
    if ad_request.status in GENERATING_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"이미 생성이 진행 중입니다 (현재 상태: {ad_request.status})"
        )


def _lock_ad_request(db: Session, ad_id: int):
    """행 잠금으로 동시 상태 변경 방지 (SELECT FOR UPDATE)"""
    db.execute(text("SELECT 1 FROM ad_requests WHERE ad_id = :id FOR UPDATE"), {"id": ad_id})


def _bg_generate_character(ad_id: int, char_prompt: str, aspect_ratio: str, company_id: int, original_status: str):
    """백그라운드에서 캐릭터 이미지 생성"""
    db = SessionLocal()
    try:
        ai_client = AIPipelineClient()
        result = _run_async(ai_client.generate_character_image(
            character_prompt=char_prompt,
            character_name=f"Ad_{ad_id}_Character",
            company_id=company_id,
            aspect_ratio=aspect_ratio,
        ))

        image_url = result.get('image_url')
        if not image_url:
            error_msg = result.get('error', 'image_url 없음')
            video_crud.update_ad_status(db, ad_id, 'failed')
            logger.error(f"캐릭터 이미지 생성 실패 (ad_id={ad_id}): {error_msg}")
            return

        voice_design_prompt = result.get('voice_design_prompt')
        image_prompt = result.get('image_prompt') or char_prompt

        character = video_crud.create_company_character(
            db=db,
            company_id=company_id,
            image_url=image_url,
            image_prompt=image_prompt,
            image_model=result.get('model', 'imagen-3.0'),
            voice_design_prompt=voice_design_prompt,
        )

        ad_request = video_crud.get_ad_request_by_id(db, ad_id)
        if ad_request:
            ad_request.character_id = character.character_id
            db.commit()

        video_crud.update_ad_status(db, ad_id, 'pending_approval', 'character_review')
        video_crud.update_workflow_progress(db, ad_id, 20, 'character_review')
        logger.info(f"캐릭터 생성 완료 (ad_id={ad_id}, character_id={character.character_id})")
    except Exception as e:
        logger.error(f"백그라운드 캐릭터 생성 실패 (ad_id={ad_id}): {e}", exc_info=True)
        _bg_safe_rollback(db, ad_id, original_status, "character")
    finally:
        db.close()


def _bg_generate_scenario(ad_id: int, meme_id: int, product_name: str, product_category: str, product_highlight: str, original_status: str):
    """백그라운드에서 시나리오 생성 → 영상 생성까지 자동 연결"""
    db = SessionLocal()
    try:
        ai_client = AIPipelineClient()

        # 1. 시나리오 생성
        result = _run_async(ai_client.generate_scenario(
            product_name=product_name,
            product_category=product_category,
            product_highlight=product_highlight,
            meme_id=meme_id,
            ad_id=ad_id,
        ))

        scenes_data = result.get('scenes', [])
        title = result.get('title', f"{product_name} 광고")
        total_duration = result.get('total_duration', 30.0)

        scenario = video_crud.create_scenario(
            db=db, ad_id=ad_id, meme_id=meme_id,
            title=title, scenes=scenes_data, total_duration=total_duration
        )

        video_crud.update_ad_status(db, ad_id, 'generating_video', 'scenario_generation')
        video_crud.update_workflow_progress(db, ad_id, 50, 'scenario_generation')
        logger.info(f"시나리오 생성 완료, 영상 생성 시작 (ad_id={ad_id})")

        # 2. 영상 생성 자동 연결
        ad_request = video_crud.get_ad_request_by_id(db, ad_id)
        character = video_crud.get_character_by_id(db, ad_request.character_id)
        if not character or not character.elevenlabs_voice_id:
            logger.error(f"영상 생성 불가: 캐릭터/음성 없음 (ad_id={ad_id})")
            video_crud.update_ad_status(db, ad_id, 'pending_approval', 'scenario_generation')
            return

        _bg_run_video_generation(db, ai_client, ad_id, ad_request, character, scenario, scenes_data, title)

    except Exception as e:
        logger.error(f"백그라운드 시나리오+영상 생성 실패 (ad_id={ad_id}): {e}", exc_info=True)
        _bg_safe_rollback(db, ad_id, original_status, "scenario")
    finally:
        db.close()


def _bg_generate_video(
    ad_id: int, video_id: int, script_id: int, company_id: int,
    character_id: int, scenes: list, character_image_url: str, voice_id: str, title: str, original_status: str,
    product_image_url: str = None,
):
    """백그라운드에서 영상 생성 (단독)"""
    db = SessionLocal()
    try:
        ad_request = video_crud.get_ad_request_by_id(db, ad_id)
        character = video_crud.get_character_by_id(db, character_id)
        scenario = video_crud.get_scenario_by_ad(db, ad_id)
        if not ad_request or not character or not scenario:
            logger.error(f"영상 생성 불가: 데이터 누락 (ad_id={ad_id})")
            video_crud.update_ad_status(db, ad_id, 'failed')
            return

        ai_client = AIPipelineClient()
        _bg_run_video_generation(db, ai_client, ad_id, ad_request, character, scenario, scenes, title)
    except Exception as e:
        logger.error(f"백그라운드 영상 생성 실패 (ad_id={ad_id}): {e}", exc_info=True)
        _bg_safe_rollback(db, ad_id, original_status, "video")
    finally:
        db.close()


def _bg_generate_content(ad_id: int, meme_id: int, product_name: str, product_category: str, product_highlight: str, original_status: str):
    """백그라운드에서 시나리오+TTS+영상 통합 생성"""
    db = SessionLocal()
    try:
        ai_client = AIPipelineClient()

        # 1. 시나리오 생성
        video_crud.update_workflow_progress(db, ad_id, 40, 'scenario_generation')
        result = _run_async(ai_client.generate_scenario(
            product_name=product_name,
            product_category=product_category,
            product_highlight=product_highlight,
            meme_id=meme_id,
            ad_id=ad_id,
        ))

        scenes_data = result.get('scenes', [])
        title = result.get('title', f"{product_name} 광고")
        total_duration = result.get('total_duration', 30.0)

        scenario = video_crud.create_scenario(
            db=db, ad_id=ad_id, meme_id=meme_id,
            title=title, scenes=scenes_data, total_duration=total_duration
        )

        video_crud.update_workflow_progress(db, ad_id, 50, 'scenario_generation')
        logger.info(f"[content/generate] 시나리오 생성 완료 (ad_id={ad_id})")

        # 2. 영상 생성
        ad_request = video_crud.get_ad_request_by_id(db, ad_id)
        character = video_crud.get_character_by_id(db, ad_request.character_id)
        if not character or not character.elevenlabs_voice_id:
            logger.error(f"영상 생성 불가: 캐릭터/음성 없음 (ad_id={ad_id})")
            video_crud.update_ad_status(db, ad_id, 'failed')
            return

        _bg_run_video_generation(db, ai_client, ad_id, ad_request, character, scenario, scenes_data, title)

    except Exception as e:
        logger.error(f"[content/generate] 통합 생성 실패 (ad_id={ad_id}): {e}", exc_info=True)
        _bg_safe_rollback(db, ad_id, original_status, "content_generate")
    finally:
        db.close()


def _bg_revise_content(ad_id: int, original_status: str):
    """백그라운드에서 시나리오+TTS+영상 통합 재생성"""
    db = SessionLocal()
    try:
        ai_client = AIPipelineClient()

        # 1. 시나리오 재생성 (DB에 저장된 피드백 기반)
        video_crud.update_workflow_progress(db, ad_id, 40, 'scenario_generation')
        ad_request = video_crud.get_ad_request_by_id(db, ad_id)
        scenario = video_crud.get_scenario_by_ad(db, ad_id)
        if not scenario:
            logger.error(f"[content/revise] 시나리오 없음 (ad_id={ad_id})")
            video_crud.update_ad_status(db, ad_id, 'failed')
            return

        # scene_revisions는 이미 DB(scenario_scripts.review_result)에 저장됨
        # Direct 모드: run_scenario_regenerate_step(ad_id)가 DB에서 직접 읽음
        # HTTP 모드: ad_id를 전달하여 서버 측에서 DB 읽기
        result = _run_async(ai_client.revise_scenario(
            script_id=scenario.script_id,
            scene_revisions=[],
            company_id=ad_request.company_id,
            ad_id=ad_id
        ))

        new_scenes = result.get('scenes', scenario.scenes)
        new_script_id = result.get('script_id', scenario.script_id)

        if new_script_id != scenario.script_id:
            video_crud.update_scenario_approval(db, new_script_id, 'pending')
        else:
            video_crud.update_scenario_scenes(db, scenario.script_id, new_scenes)
            video_crud.update_scenario_approval(db, scenario.script_id, 'pending')

        video_crud.update_workflow_progress(db, ad_id, 50, 'scenario_generation')
        logger.info(f"[content/revise] 시나리오 재생성 완료 (ad_id={ad_id})")

        # 2. 영상 재생성
        character = video_crud.get_character_by_id(db, ad_request.character_id)
        if not character or not character.elevenlabs_voice_id:
            logger.error(f"[content/revise] 캐릭터/음성 없음 (ad_id={ad_id})")
            video_crud.update_ad_status(db, ad_id, 'failed')
            return

        # script_id가 바뀌었으면 시나리오 다시 조회
        revised_scenario = scenario
        if new_script_id != scenario.script_id:
            revised_scenario = video_crud.get_scenario_by_id(db, new_script_id) or scenario

        api_scenes = new_scenes if isinstance(new_scenes, list) else []
        _bg_run_video_generation(
            db, ai_client, ad_id, ad_request, character, revised_scenario,
            api_scenes, result.get('title', scenario.title)
        )

    except Exception as e:
        logger.error(f"[content/revise] 통합 재생성 실패 (ad_id={ad_id}): {e}", exc_info=True)
        _bg_safe_rollback(db, ad_id, original_status, "content_revise")
    finally:
        db.close()


def _get_ad_request_with_auth(db: Session, ad_id: int, user_info: dict):
    """광고 요청 조회 및 권한 확인"""
    ad_request = video_crud.get_ad_request_by_id(db, ad_id)
    if not ad_request:
        raise HTTPException(status_code=404, detail="광고 요청을 찾을 수 없습니다")

    if user_info.get("account_type") != 'admin':
        if ad_request.company_id != user_info.get("company_id"):
            raise HTTPException(status_code=403, detail="접근 권한이 없습니다")

    return ad_request


# === 생성 API ===

@router.post("/{ad_id}/character/generate")
async def generate_ad_character(
    ad_id: int,
    request: Request,
    char_request: AdCharacterGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """광고용 캐릭터 이미지 생성 (백그라운드)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)
    _check_not_generating(ad_request)

    original_status = ad_request.status
    video_crud.update_ad_status(db, ad_id, 'generating_character', 'character_generation')
    video_crud.update_workflow_progress(db, ad_id, 10, 'character_generation')

    background_tasks.add_task(
        _bg_generate_character,
        ad_id=ad_id,
        char_prompt=char_request.character_prompt,
        aspect_ratio=char_request.aspect_ratio or "9:16",
        company_id=ad_request.company_id,
        original_status=original_status,
    )

    return {"ad_id": ad_id, "status": "generating_character"}


@router.post("/{ad_id}/voice/generate", response_model=AdVoiceGenerateResponse)
async def generate_ad_voice(
    ad_id: int,
    request: Request,
    voice_request: AdVoiceGenerateRequest,
    db: Session = Depends(get_db)
):
    """광고용 음성 생성"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=400, detail="캐릭터를 먼저 생성해주세요")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    try:
        ai_client = AIPipelineClient()
        # voice_description 우선순위: 요청값 > 캐릭터 저장값 > 기본값
        voice_description = (
            voice_request.voice_description
            or character.voice_design_prompt
            or "neutral voice"
        )
        result = await ai_client.generate_voice(
            text=voice_request.sample_text,
            voice_description=voice_description,
            character_id=character.character_id,
            company_id=ad_request.company_id
        )

        voice_url = result.get('voice_url')
        voice_id = result.get('voice_id')

        character.elevenlabs_voice_id = voice_id
        character.voice_sample_url = voice_url
        if voice_request.voice_description:
            character.voice_design_prompt = voice_request.voice_description
        character.updated_at = datetime.utcnow()
        db.commit()

        video_crud.update_workflow_progress(db, ad_id, 30, 'character_generation')

        return AdVoiceGenerateResponse(
            character_id=character.character_id,
            voice_url=voice_url,
            voice_id=voice_id,
            status="generated"
        )

    except httpx.HTTPError as e:
        logger.error(f"AI 파이프라인 통신 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=502, detail="AI 서비스와 통신할 수 없습니다. 잠시 후 다시 시도해주세요.")
    except Exception as e:
        logger.error(f"음성 생성 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=500, detail="음성 생성 중 오류가 발생했습니다. 다시 시도해주세요.")


@router.post("/{ad_id}/scenario/generate")
async def generate_ad_scenario(
    ad_id: int,
    request: Request,
    scenario_request: ScenarioGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """광고용 시나리오 생성 (백그라운드)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)
    _check_not_generating(ad_request)

    if ad_request.status == 'completed':
        raise HTTPException(status_code=400, detail="이미 완료된 광고입니다")

    char_approved, voice_approved = video_crud.check_assets_approval(db, ad_id)
    if not (char_approved and voice_approved):
        raise HTTPException(status_code=400, detail="캐릭터와 음성이 먼저 승인되어야 합니다")

    meme_id = scenario_request.meme_id or ad_request.meme_id
    if not meme_id:
        raise HTTPException(status_code=400, detail="밈을 선택해주세요")

    original_status = ad_request.status
    video_crud.update_ad_status(db, ad_id, 'generating_scenario', 'scenario_generation')
    video_crud.update_workflow_progress(db, ad_id, 40, 'scenario_generation')

    background_tasks.add_task(
        _bg_generate_scenario,
        ad_id=ad_id,
        meme_id=meme_id,
        product_name=ad_request.item_name or "Unknown Product",
        product_category=ad_request.item_category or "기타",
        product_highlight=ad_request.item_keymessage or "",
        original_status=original_status,
    )

    return {"ad_id": ad_id, "status": "generating_scenario"}


@router.post("/{ad_id}/video/generate")
async def generate_ad_video(
    ad_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """광고용 영상 생성 (백그라운드)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)
    _check_not_generating(ad_request)

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=400, detail="시나리오를 먼저 생성해주세요")

    if not ad_request.character_id:
        raise HTTPException(status_code=400, detail="캐릭터를 먼저 생성해주세요")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    if not character.elevenlabs_voice_id:
        raise HTTPException(status_code=400, detail="음성을 먼저 생성해주세요")

    original_status = ad_request.status
    video_crud.update_ad_status(db, ad_id, 'generating_video', 'video_generation')
    video_crud.update_workflow_progress(db, ad_id, 55, 'video_generation')

    video = video_crud.create_video_for_ad(
        db=db,
        ad_id=ad_id,
        company_id=ad_request.company_id,
        account_id=user_info["account_id"],
        title=scenario.title,
        script_id=scenario.script_id
    )

    product_image_url = get_presigned_url(ad_request.item_images[0]) if ad_request.item_images else None
    character_image_presigned = get_presigned_url(character.image_url) if character.image_url else None

    background_tasks.add_task(
        _bg_generate_video,
        ad_id=ad_id,
        video_id=video.video_id,
        script_id=scenario.script_id,
        company_id=ad_request.company_id,
        character_id=ad_request.character_id,
        scenes=scenario.scenes,
        character_image_url=character_image_presigned,
        voice_id=character.elevenlabs_voice_id,
        title=scenario.title,
        original_status=original_status,
        product_image_url=product_image_url,
    )

    return {"ad_id": ad_id, "video_id": video.video_id, "status": "generating_video"}


# === 미리보기 API ===

@router.get("/{ad_id}/character/preview", response_model=CharacterPreviewByAdResponse)
async def preview_ad_character(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """광고별 캐릭터 미리보기"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    image_url = get_presigned_url(character.image_url) or character.image_url

    return CharacterPreviewByAdResponse(
        character_id=character.character_id,
        image_url=image_url,
        is_approved=character.is_active,
        created_at=character.created_at.isoformat()
    )


@router.get("/{ad_id}/voice/preview", response_model=VoicePreviewByAdResponse)
async def preview_ad_voice(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """광고별 음성 미리보기"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    voice_url = get_presigned_url(character.voice_sample_url) or character.voice_sample_url
    is_approved = bool(character.elevenlabs_voice_id)

    return VoicePreviewByAdResponse(
        character_id=character.character_id,
        voice_url=voice_url,
        is_approved=is_approved,
        created_at=character.updated_at.isoformat() if character.updated_at else character.created_at.isoformat()
    )


@router.get("/{ad_id}/scenario", response_model=ScenarioResponse)
async def get_ad_scenario(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """광고별 시나리오 조회"""
    user_info = await get_current_user(request)
    _get_ad_request_with_auth(db, ad_id, user_info)

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="시나리오가 아직 생성되지 않았습니다")

    scenes_data = scenario.scenes or []
    
    # scenes_data가 딕셔너리인 경우 리스트로 변환
    if isinstance(scenes_data, dict):
        scenes_list = []
        for key in sorted(scenes_data.keys()):
            if key.startswith('scene'):
                scenes_list.append(scenes_data[key])
        scenes_data = scenes_list
    
    scenes = []
    for i, scene in enumerate(scenes_data):
        # scene이 딕셔너리인지 확인
        if isinstance(scene, dict):
            scenes.append(SceneResponse(
                scene_number=i + 1,
                content=scene.get('content', '') or scene.get('dialogue', ''),
                timestamp=scene.get('timestamp')
            ))
        else:
            # scene이 문자열이거나 다른 타입인 경우 스킵
            continue

    return ScenarioResponse(
        script_id=scenario.script_id,
        title=scenario.title,
        description=scenario.description,
        scenes=scenes,
        total_duration=scenario.total_duration,
        approval_status=scenario.approval_status
    )


@router.get("/{ad_id}/video/preview", response_model=VideoPreviewByAdResponse)
async def preview_ad_video(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """광고별 영상 미리보기"""
    user_info = await get_current_user(request)
    _get_ad_request_with_auth(db, ad_id, user_info)

    video = video_crud.get_video_by_ad(db, ad_id)
    if not video:
        raise HTTPException(status_code=404, detail="영상이 아직 생성되지 않았습니다")

    return VideoPreviewByAdResponse(
        video_id=video.video_id,
        preview_url=get_presigned_url(video.s3_url) if video.s3_url else None,
        thumbnail_url=video.thumbnail_url,
        duration_seconds=video.duration_seconds,
        status=video.status
    )


# === 승인/거부 API ===

@router.post("/{ad_id}/character/approve", response_model=ItemApprovalResponse)
async def approve_ad_character(
    ad_id: int,
    request: Request,
    approval: ItemApprovalRequest,
    db: Session = Depends(get_db)
):
    """광고용 캐릭터 개별 승인"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    if approval.approved:
        video_crud.activate_character(db, character.character_id)
        return ItemApprovalResponse(status="approved", message="캐릭터가 승인되었습니다")
    else:
        video_crud.deactivate_character(db, character.character_id)
        return ItemApprovalResponse(status="rejected", message="캐릭터가 거부되었습니다")


@router.post("/{ad_id}/character/revise", response_model=AdCharacterGenerateResponse)
async def revise_ad_character(
    ad_id: int,
    request: Request,
    revision: CharacterRevisionRequest,
    db: Session = Depends(get_db)
):
    """광고용 캐릭터 수정 요청"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    try:
        ai_client = AIPipelineClient()

        # AI 검수 포함 재생성
        result = await ai_client.regenerate_character_image(
            character_id=character.character_id,
            original_image_url=character.image_url,
            revision_notes=revision.revision_notes,
            character_prompt=revision.character_prompt or character.image_prompt or "",
            company_id=ad_request.company_id,
            aspect_ratio="9:16"
        )
        image_url = result.get('image_url')
        if revision.character_prompt:
            character.image_prompt = revision.character_prompt

        character.image_url = image_url
        character.is_active = False
        character.updated_at = datetime.utcnow()
        db.commit()

        return AdCharacterGenerateResponse(
            character_id=character.character_id,
            image_url=image_url,
            status="regenerated"
        )

    except httpx.HTTPError as e:
        logger.error(f"AI 파이프라인 통신 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=502, detail="AI 서비스와 통신할 수 없습니다. 잠시 후 다시 시도해주세요.")
    except Exception as e:
        logger.error(f"캐릭터 수정 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=500, detail="캐릭터 수정 중 오류가 발생했습니다. 다시 시도해주세요.")


@router.post("/{ad_id}/voice/approve", response_model=ItemApprovalResponse)
async def approve_ad_voice(
    ad_id: int,
    request: Request,
    approval: ItemApprovalRequest,
    db: Session = Depends(get_db)
):
    """광고용 음성 개별 승인"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    if not character.elevenlabs_voice_id:
        raise HTTPException(status_code=400, detail="음성이 아직 생성되지 않았습니다")

    if approval.approved:
        return ItemApprovalResponse(status="approved", message="음성이 승인되었습니다")
    else:
        character.elevenlabs_voice_id = None
        character.voice_sample_url = None
        character.updated_at = datetime.utcnow()
        db.commit()
        return ItemApprovalResponse(status="rejected", message="음성이 거부되었습니다. 재생성이 필요합니다.")


@router.post("/{ad_id}/voice/revise", response_model=AdVoiceGenerateResponse)
async def revise_ad_voice(
    ad_id: int,
    request: Request,
    revision: VoiceRevisionRequest,
    db: Session = Depends(get_db)
):
    """광고용 음성 수정 요청"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    if not ad_request.character_id:
        raise HTTPException(status_code=404, detail="캐릭터가 아직 생성되지 않았습니다")

    character = video_crud.get_character_by_id(db, ad_request.character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    try:
        ai_client = AIPipelineClient()
        sample_text = revision.sample_text or "안녕하세요, 저는 활기차고 밝은 캐릭터입니다. 오늘도 좋은 하루 보내세요! 여러분과 함께하는 이 시간이 정말 즐겁습니다. 매일매일 새로운 이야기를 들려드릴게요. 앞으로도 많은 응원 부탁드립니다. 감사합니다!"

        result = await ai_client.generate_voice(
            text=sample_text,
            voice_description=revision.revision_notes,
            character_id=character.character_id,
            company_id=ad_request.company_id
        )

        voice_url = result.get('voice_url')
        voice_id = result.get('voice_id')

        character.elevenlabs_voice_id = voice_id
        character.voice_sample_url = voice_url
        character.voice_design_prompt = revision.revision_notes
        character.updated_at = datetime.utcnow()
        db.commit()

        return AdVoiceGenerateResponse(
            character_id=character.character_id,
            voice_url=voice_url,
            voice_id=voice_id,
            status="regenerated"
        )

    except httpx.HTTPError as e:
        logger.error(f"AI 파이프라인 통신 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=502, detail="AI 서비스와 통신할 수 없습니다. 잠시 후 다시 시도해주세요.")
    except Exception as e:
        logger.error(f"음성 수정 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=500, detail="음성 수정 중 오류가 발생했습니다. 다시 시도해주세요.")


@router.post("/{ad_id}/assets/approve", response_model=AssetsApproveResponse)
async def approve_ad_assets(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """캐릭터+음성 통합 승인 → 다음 단계 진행"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    # 이미 진행 중이거나 완료된 상태에서 호출 방지
    blocked_statuses = GENERATING_STATUSES | {'completed', 'content_generating'}
    if ad_request.status in blocked_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"현재 상태에서는 에셋 승인을 할 수 없습니다 (현재: {ad_request.status})"
        )

    char_approved, voice_approved = video_crud.check_assets_approval(db, ad_id)

    if not char_approved:
        return AssetsApproveResponse(
            status="pending",
            message="캐릭터가 아직 승인되지 않았습니다",
            can_proceed=False
        )

    if not voice_approved:
        return AssetsApproveResponse(
            status="pending",
            message="음성이 아직 승인되지 않았습니다",
            can_proceed=False
        )

    video_crud.update_ad_status(db, ad_id, 'processing', 'scenario_generation')
    video_crud.update_workflow_progress(db, ad_id, 35, 'scenario_generation')

    return AssetsApproveResponse(
        status="approved",
        message="에셋이 모두 승인되었습니다. 시나리오 생성을 진행할 수 있습니다.",
        can_proceed=True
    )


@router.post("/{ad_id}/scenario/approve", response_model=ItemApprovalResponse)
async def approve_ad_scenario(
    ad_id: int,
    request: Request,
    approval: ItemApprovalRequest,
    db: Session = Depends(get_db)
):
    """광고용 시나리오 승인"""
    user_info = await get_current_user(request)
    _get_ad_request_with_auth(db, ad_id, user_info)

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="시나리오가 아직 생성되지 않았습니다")

    if approval.approved:
        video_crud.update_scenario_approval(db, scenario.script_id, 'approved', user_info["account_id"])
        return ItemApprovalResponse(status="approved", message="시나리오가 승인되었습니다")
    else:
        video_crud.update_scenario_approval(db, scenario.script_id, 'rejected')
        return ItemApprovalResponse(status="rejected", message="시나리오가 거부되었습니다")


@router.post("/{ad_id}/scenario/revise", response_model=ScenarioGenerateResponse)
async def revise_ad_scenario(
    ad_id: int,
    request: Request,
    revision: ScenarioReviseRequest,
    db: Session = Depends(get_db)
):
    """광고용 시나리오 씬별 수정 요청"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="시나리오가 아직 생성되지 않았습니다")

    try:
        scene_revisions = [
            {"scene_number": r.scene_number, "scenario_notes": r.scenario_notes}
            for r in revision.scene_revisions
        ]

        # scene_number → scene_key 변환 (AI pipeline과 동일한 네이밍)
        scene_key_map = SCENE_KEY_MAP
        scene_feedback = {}
        for rev in scene_revisions:
            key = scene_key_map.get(rev["scene_number"], f"scene_{rev['scene_number']}")
            if rev.get("scenario_notes"):
                scene_feedback[key] = rev["scenario_notes"]

        # 피드백을 DB에 먼저 저장 (run_scenario_regenerate_step이 DB에서 읽음)
        video_crud.update_scenario_scenes(
            db,
            scenario.script_id,
            scenario.scenes,
            {
                "feedback_type": "human_feedback",
                "scene_feedback": scene_feedback,
                "overall_comment": revision.general_notes or "",
            }
        )

        ai_client = AIPipelineClient()
        result = await ai_client.revise_scenario(
            script_id=scenario.script_id,
            scene_revisions=scene_revisions,
            company_id=ad_request.company_id,
            ad_id=ad_id
        )

        new_scenes = result.get('scenes', scenario.scenes)
        new_script_id = result.get('script_id', scenario.script_id)

        # 새 스크립트가 생성된 경우 새 데이터로 조회, 아니면 기존 씬 업데이트
        if new_script_id != scenario.script_id:
            video_crud.update_scenario_approval(db, new_script_id, 'pending')
        else:
            video_crud.update_scenario_scenes(db, scenario.script_id, new_scenes)
            video_crud.update_scenario_approval(db, scenario.script_id, 'pending')

        scenes = [
            SceneResponse(
                scene_number=i + 1,
                content=scene.get('content', '') or scene.get('dialogue', ''),
                timestamp=scene.get('timestamp')
            )
            for i, scene in enumerate(new_scenes)
        ]

        return ScenarioGenerateResponse(
            script_id=new_script_id,
            title=result.get('title', scenario.title),
            scenes=scenes,
            total_duration=result.get('total_duration', scenario.total_duration),
            status="revised"
        )

    except httpx.HTTPError as e:
        logger.error(f"AI 파이프라인 통신 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=502, detail="AI 서비스와 통신할 수 없습니다. 잠시 후 다시 시도해주세요.")
    except Exception as e:
        logger.error(f"시나리오 수정 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=500, detail="시나리오 수정 중 오류가 발생했습니다. 다시 시도해주세요.")


@router.post("/{ad_id}/video/approve", response_model=ItemApprovalResponse)
async def approve_ad_video(
    ad_id: int,
    request: Request,
    approval: ItemApprovalRequest,
    db: Session = Depends(get_db)
):
    """광고용 영상 승인"""
    user_info = await get_current_user(request)
    _get_ad_request_with_auth(db, ad_id, user_info)

    video = video_crud.get_video_by_ad(db, ad_id)
    if not video:
        raise HTTPException(status_code=404, detail="영상이 아직 생성되지 않았습니다")

    if video.status == 'processing':
        raise HTTPException(status_code=400, detail="영상 생성이 아직 진행 중입니다")

    if approval.approved:
        video_crud.update_video_status(db, video.video_id, 'client_approved')
        video_crud.update_workflow_progress(db, ad_id, 80, 'video_generation')
        return ItemApprovalResponse(status="approved", message="영상이 승인되었습니다")
    else:
        video_crud.update_video_status(db, video.video_id, 'client_rejected')
        return ItemApprovalResponse(status="rejected", message="영상이 거부되었습니다")


@router.post("/{ad_id}/video/revise", response_model=AdVideoGenerateResponse)
async def revise_ad_video(
    ad_id: int,
    request: Request,
    revision: VideoSceneReviseRequest,
    db: Session = Depends(get_db)
):
    """광고용 영상 씬별 수정 요청"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    video = video_crud.get_video_by_ad(db, ad_id)
    if not video:
        raise HTTPException(status_code=404, detail="영상이 아직 생성되지 않았습니다")

    if video.status == 'processing':
        raise HTTPException(status_code=409, detail="영상 수정이 이미 진행 중입니다")

    try:
        ai_client = AIPipelineClient()
        scene_revisions = [
            {"scene_number": r.scene_number, "video_notes": r.video_notes}
            for r in revision.scene_revisions
        ]

        video_crud.update_video_revision(
            db,
            video.video_id,
            {"scene_revisions": scene_revisions}
        )
        video_crud.update_video_status(db, video.video_id, 'processing')
        video_crud.update_ad_status(db, ad_id, 'generating_video', 'video_generation')

        result = await ai_client.revise_video(
            video_id=video.video_id,
            scene_revisions=scene_revisions,
            company_id=ad_request.company_id
        )

        estimated_duration = result.get('estimated_duration', 120)

        return AdVideoGenerateResponse(
            video_id=video.video_id,
            status="processing",
            estimated_duration=estimated_duration
        )

    except httpx.HTTPError as e:
        logger.error(f"AI 파이프라인 통신 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=502, detail="AI 서비스와 통신할 수 없습니다. 잠시 후 다시 시도해주세요.")
    except Exception as e:
        logger.error(f"영상 수정 오류 (ad_id={ad_id}): {str(e)}")
        raise HTTPException(status_code=500, detail="영상 수정 중 오류가 발생했습니다. 다시 시도해주세요.")


@router.post("/{ad_id}/content/generate", response_model=ContentGenerateResponse)
async def generate_ad_content(
    ad_id: int,
    request: Request,
    content_request: ContentGenerateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """시나리오+TTS+영상 통합 생성 (백그라운드)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)
    _check_not_generating(ad_request)

    if ad_request.status == 'completed':
        raise HTTPException(status_code=400, detail="이미 완료된 광고입니다")

    char_approved, voice_approved = video_crud.check_assets_approval(db, ad_id)
    if not (char_approved and voice_approved):
        raise HTTPException(status_code=400, detail="캐릭터와 음성이 먼저 승인되어야 합니다")

    meme_id = content_request.meme_id or ad_request.meme_id
    if not meme_id:
        raise HTTPException(status_code=400, detail="밈을 선택해주세요")

    original_status = ad_request.status
    video_crud.update_ad_status(db, ad_id, 'content_generating', 'scenario_generation')
    video_crud.update_workflow_progress(db, ad_id, 40, 'scenario_generation')

    background_tasks.add_task(
        _bg_generate_content,
        ad_id=ad_id,
        meme_id=meme_id,
        product_name=ad_request.item_name or "Unknown Product",
        product_category=ad_request.item_category or "기타",
        product_highlight=ad_request.item_keymessage or "",
        original_status=original_status,
    )

    return ContentGenerateResponse(ad_id=ad_id, status="content_generating")


@router.post("/{ad_id}/content/revise", response_model=ContentGenerateResponse)
async def revise_ad_content(
    ad_id: int,
    request: Request,
    revision: ContentReviseRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """시나리오+TTS+영상 통합 재생성 (백그라운드)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)
    _check_not_generating(ad_request)

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="시나리오가 아직 생성되지 않았습니다")

    # scene_number → scene_key 변환 후 피드백 DB 저장
    scene_key_map = SCENE_KEY_MAP
    scene_feedback = {}
    for rev in revision.scene_revisions:
        key = scene_key_map.get(rev.scene_number, f"scene_{rev.scene_number}")
        notes = []
        if rev.scenario_notes:
            notes.append(f"시나리오: {rev.scenario_notes}")
        if rev.video_notes:
            notes.append(f"영상: {rev.video_notes}")
        if notes:
            scene_feedback[key] = " / ".join(notes)

    video_crud.update_scenario_scenes(
        db,
        scenario.script_id,
        scenario.scenes,
        {
            "feedback_type": "human_feedback",
            "scene_feedback": scene_feedback,
            "overall_comment": revision.general_notes or "",
        }
    )

    original_status = ad_request.status
    video_crud.update_ad_status(db, ad_id, 'content_generating', 'scenario_generation')
    video_crud.update_workflow_progress(db, ad_id, 40, 'scenario_generation')

    background_tasks.add_task(
        _bg_revise_content,
        ad_id=ad_id,
        original_status=original_status,
    )

    return ContentGenerateResponse(ad_id=ad_id, status="content_generating")


@router.post("/{ad_id}/content/approve", response_model=ContentApproveResponse)
async def approve_ad_content(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """시나리오+영상 통합 승인 → 완료 (유일한 콘텐츠 완료 경로)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    # 동시 승인 요청 방지 (행 잠금)
    _lock_ad_request(db, ad_id)
    db.refresh(ad_request)

    if ad_request.status != 'pending_approval':
        raise HTTPException(status_code=400, detail=f"현재 상태에서는 승인할 수 없습니다 (현재: {ad_request.status})")

    scenario = video_crud.get_scenario_by_ad(db, ad_id)
    if not scenario:
        raise HTTPException(status_code=400, detail="시나리오가 아직 생성되지 않았습니다")

    video = video_crud.get_video_by_ad(db, ad_id)
    if not video:
        raise HTTPException(status_code=400, detail="영상이 아직 생성되지 않았습니다")

    if video.status != 'completed':
        raise HTTPException(status_code=400, detail="영상 생성이 완료되지 않았습니다")

    # 시나리오 승인
    video_crud.update_scenario_approval(db, scenario.script_id, 'approved', user_info["account_id"])
    # 영상 승인
    video_crud.update_video_status(db, video.video_id, 'client_approved')
    # 광고 완료
    video_crud.update_ad_status(db, ad_id, 'completed', 'completed')
    video_crud.update_workflow_progress(db, ad_id, 100, 'completed')

    return ContentApproveResponse(
        status="completed",
        message="시나리오와 영상이 최종 승인되었습니다.",
        is_completed=True
    )


# === 상태 조회 API ===

@router.get("/{ad_id}/status")
async def get_ad_status(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """광고 생성 상태 경량 조회 (폴링용)"""
    user_info = await get_current_user(request)
    ad_request = _get_ad_request_with_auth(db, ad_id, user_info)

    workflow = video_crud.get_workflow_by_ad(db, ad_id)

    return {
        "ad_id": ad_id,
        "status": ad_request.status,
        "current_stage": workflow.current_stage if workflow else None,
        "progress": workflow.progress_percentage if workflow else 0,
    }
