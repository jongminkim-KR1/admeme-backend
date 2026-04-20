"""
영상 생성 API 엔드포인트
"""
import logging
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, Request
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime
import httpx

from app.schemas.video import (
    VideoGenerateResponse,
    CharacterPreviewResponse,
    CharacterListResponse,
    ApprovalRequest,
    ApprovalResponse,
    ProjectListResponse,
    CharacterGenerateRequest,
    CharacterGenerateResponse,
    VoiceGenerateRequest,
    VoiceGenerateResponse,
    VoicePreviewResponse,
    VoiceApprovalRequest,
    VoiceReviseRequest,
    CharacterReviseRequest,
    CharacterRegenerateResponse
)

logger = logging.getLogger(__name__)
from app.crud import video as video_crud
from app.core.security import get_current_user
from app.services.s3_service import get_presigned_url
from app.db.session import get_db
from app.models.workflow import WorkflowExecution
from app.core.config import settings

# S3 서비스 import (Mock 모드 지원)
if settings.MOCK_MODE:
    from scripts.generation.s3_handler_mock import (
        upload_file_to_s3,
        validate_product_image
    )
else:
    from app.services.s3_service import (
        upload_file_to_s3,
        validate_product_image
    )

# AI 파이프라인 클라이언트 import (Mock/Direct/HTTP 모드 지원)
if settings.AI_PIPELINE_MOCK_MODE:
    from app.services.ai_pipeline_mock import AIPipelineMockClient as AIPipelineClient
elif settings.AI_PIPELINE_DIRECT_MODE:
    from app.services.ai_pipeline_direct import AIPipelineDirectClient as AIPipelineClient
else:
    from app.services.ai_pipeline_client import AIPipelineClient

router = APIRouter()


async def _rewrite_voice_description(original_prompt: str, revision_notes: str) -> str:
    """원본 영문 voice description + 한국어 피드백 → 새 영문 voice description 생성."""
    from openai import OpenAI
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": (
                "You rewrite an ElevenLabs voice description based on user feedback. "
                "Output ONLY the new English voice description (1-2 sentences). "
                "Fully replace conflicting attributes (e.g. if feedback says 'male voice', "
                "change gender/tone entirely instead of appending)."
            )},
            {"role": "user", "content": (
                f"Original description:\n{original_prompt}\n\n"
                f"User feedback (may be Korean):\n{revision_notes}\n\n"
                "Rewritten description:"
            )},
        ],
        temperature=0.3,
        max_tokens=150,
    )
    return response.choices[0].message.content.strip()


@router.get("/{ad_id}")
async def get_video_detail(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """영상 상세 정보 조회"""
    user_info = await get_current_user(request)
    
    # AdRequest 조회
    ad_request = video_crud.get_ad_request_by_id(db, ad_id)
    if not ad_request:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    # 권한 확인 (Admin이 아닌 경우)
    if user_info.get("account_type") != 'admin':
        if ad_request.company_id != user_info.get("company_id"):
            raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    # Workflow 조회
    workflow = db.query(WorkflowExecution).filter(
        WorkflowExecution.ad_id == ad_id
    ).first()
    
    # 시나리오 조회
    from app.models.scenario import ScenarioScript
    scenario = db.query(ScenarioScript).filter(
        ScenarioScript.ad_id == ad_id
    ).first()
    
    # 영상 조회
    from app.models.video import Video
    video = db.query(Video).filter(
        Video.ad_id == ad_id
    ).first()

    # 캐릭터 조회
    character = None
    if ad_request.character_id:
        character = video_crud.get_character_by_id(db, ad_request.character_id)

    return {
        "ad_id": ad_request.ad_id,
        "character_id": ad_request.character_id,
        "character_image_url": get_presigned_url(character.image_url) if character else None,
        "voice_sample_url": get_presigned_url(character.voice_sample_url) if character else None,
        "company_name": ad_request.company.company_name if ad_request.company else None,
        "item_name": ad_request.item_name,
        "item_category": ad_request.item_category,
        "item_keymessage": ad_request.item_keymessage,
        "item_url": ad_request.item_url,
        "item_images": [get_presigned_url(img) for img in (ad_request.item_images or [])],
        "character_style_raw": ad_request.character_style_raw,
        "character_image_prompt": character.image_prompt if character else None,
        "character_voice_prompt": character.voice_design_prompt if character else None,
        "character_revision_history": (character.review_result or {}).get('history', []) if character else [],
        "status": ad_request.status,
        "created_at": ad_request.created_at.isoformat(),
        "workflow": {
            "execution_id": str(workflow.execution_id) if workflow else None,
            "status": workflow.status if workflow else None,
            "current_stage": workflow.current_stage if workflow else None,
            "progress_percentage": workflow.progress_percentage if workflow else 0,
            "error_message": workflow.error_message if workflow else None
        } if workflow else None,
        "scenario": {
            "script_id": scenario.script_id if scenario else None,
            "title": scenario.title if scenario else None,
            "description": scenario.description if scenario else None,
            "approval_status": scenario.approval_status if scenario else None
        } if scenario else None,
        "video": {
            "video_id": video.video_id if video else None,
            "s3_url": get_presigned_url(video.s3_url) if video and video.s3_url else None,
            "thumbnail_url": video.thumbnail_url if video else None,
            "duration_seconds": video.duration_seconds if video else None,
            "status": video.status if video else None
        } if video else None
    }


@router.delete("/{ad_id}")
async def delete_video_project(
    ad_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """영상 프로젝트 삭제"""
    user_info = await get_current_user(request)

    ad_request = video_crud.get_ad_request_by_id(db, ad_id)
    if not ad_request:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")

    if user_info.get("account_type") != 'admin':
        if ad_request.company_id != user_info.get("company_id"):
            raise HTTPException(status_code=403, detail="접근 권한이 없습니다")

    video_crud.delete_ad_request(db, ad_id)
    return {"message": "영상이 삭제되었습니다"}


@router.post("/generate", response_model=VideoGenerateResponse)
async def generate_video(
    request: Request,
    product_name: str = Form(...),
    product_category: str = Form(...),
    product_highlight: str = Form(...),
    character_id: Optional[int] = Form(None),
    character_style: Optional[str] = Form(None),  # 프론트엔드: character_style
    character_style_raw: Optional[str] = Form(None),  # 레거시 호환
    product_image: Optional[UploadFile] = File(None),  # 프론트엔드: product_image (단수)
    product_images: Optional[List[UploadFile]] = File(None),  # 레거시 호환 (복수)
    product_url: Optional[str] = Form(None),  # 프론트엔드: product_url
    item_url: Optional[str] = Form(None),  # 레거시 호환
    meme_id: Optional[int] = Form(None),
    notes: Optional[str] = Form(None),  # 프론트엔드: notes
    reference_notes: Optional[str] = Form(None),  # 레거시 호환
    db: Session = Depends(get_db)
):
    """영상 제작 요청"""
    user_info = await get_current_user(request)

    # 필드 통합 (프론트엔드 vs 레거시)
    final_character_style = character_style or character_style_raw
    final_item_url = product_url or item_url
    final_notes = notes or reference_notes

    # 이미지 파일 수집 (단수/복수 모두 처리)
    all_images = []
    if product_image:
        all_images.append(product_image)
    if product_images:
        all_images.extend(product_images)

    # 제품 이미지 S3 업로드
    image_urls = []
    for img in all_images:
        # 파일 읽기
        file_content = await img.read()
        file_size = len(file_content)
        
        # 파일 검증
        is_valid, error_msg = validate_product_image(img.filename, file_size)
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)
        
        # S3 업로드
        try:
            s3_url = upload_file_to_s3(
                file_content=file_content,
                file_type="product_image",
                company_id=user_info["company_id"],
                filename=img.filename,
                content_type=img.content_type
            )
            image_urls.append(s3_url)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"이미지 업로드 실패: {str(e)}"
            )
    
    # 0을 None으로 변환 (외래키 제약 조건 위반 방지)
    character_id_value = character_id if character_id and character_id > 0 else None
    meme_id_value = meme_id if meme_id and meme_id > 0 else None
    
    # AdRequest 생성
    ad_request = video_crud.create_ad_request(
        db=db,
        company_id=user_info["company_id"],
        account_id=user_info["account_id"],
        item_name=product_name,
        item_category=product_category,
        item_keymessage=product_highlight,
        item_url=final_item_url,
        item_images=image_urls,
        character_id=character_id_value,
        character_style_raw=final_character_style,
        meme_id=meme_id_value,
        notes=final_notes
    )
    
    # WorkflowExecution 생성
    workflow = video_crud.create_workflow(
        db=db,
        ad_id=ad_request.ad_id,
        company_id=user_info["company_id"],
        account_id=user_info["account_id"],
        meme_id=meme_id_value
    )
    
    # 워크플로우 단계 초기화
    video_crud.initialize_workflow_stages(db, workflow.execution_id)

    # === 자동 캐릭터/음성 생성 시작 ===
    if final_character_style:
        try:
            video_crud.update_ad_status(db, ad_request.ad_id, 'generating_character', 'character_generation')
            video_crud.update_workflow_progress(db, ad_request.ad_id, 10, 'character_generation')

            ai_client = AIPipelineClient()

            # 1. 캐릭터 이미지 생성
            char_result = await ai_client.generate_character_image(
                character_prompt=final_character_style,
                character_name=f"Ad_{ad_request.ad_id}_Character",
                company_id=user_info["company_id"],
                aspect_ratio="9:16"
            )

            image_url = char_result.get('image_url')
            if not image_url:
                video_crud.update_ad_status(db, ad_request.ad_id, 'failed')
                raise HTTPException(status_code=500, detail="캐릭터 이미지 생성 결과에 image_url 없음")

            voice_design_prompt = char_result.get('voice_design_prompt') or final_character_style

            # 캐릭터 DB 저장
            character = video_crud.create_company_character(
                db=db,
                company_id=user_info["company_id"],
                image_url=image_url,
                image_prompt=char_result.get('image_prompt') or final_character_style,
                image_model=char_result.get('model', 'gemini'),
                voice_design_prompt=voice_design_prompt,
            )

            ad_request.character_id = character.character_id
            db.commit()

            video_crud.update_workflow_progress(db, ad_request.ad_id, 20, 'voice_generation')

            # 2. 음성 디자인 생성
            # ElevenLabs 요구사항: voice_description 최소 20자, text 최소 100자
            sample_text = (
                "안녕하세요, 저는 이 광고의 캐릭터입니다. "
                "오늘 여러분께 정말 좋은 제품을 소개해 드리려고 해요. "
                "이 제품은 여러분의 일상을 더욱 편리하고 즐겁게 만들어 줄 거예요. 지금 바로 확인해 보세요!"
            )
            if len(voice_design_prompt) < 20:
                voice_design_prompt = voice_design_prompt + ", 자연스럽고 친근한 목소리"
            voice_result = await ai_client.generate_voice(
                text=sample_text,
                voice_description=voice_design_prompt,
                character_id=character.character_id,
                company_id=user_info["company_id"]
            )

            voice_id = voice_result.get('voice_id')
            voice_sample_url = voice_result.get('voice_url')
            if not voice_id:
                video_crud.update_ad_status(db, ad_request.ad_id, 'failed')
                raise HTTPException(status_code=500, detail="음성 디자인 생성 결과에 voice_id 없음")

            character.elevenlabs_voice_id = voice_id
            if voice_sample_url:
                character.voice_sample_url = voice_sample_url
            db.commit()

            # 상태를 검수 대기로 변경
            video_crud.update_ad_status(db, ad_request.ad_id, 'pending_approval', 'character_review')
            video_crud.update_workflow_progress(db, ad_request.ad_id, 30, 'character_review')

            return VideoGenerateResponse(
                execution_id=str(workflow.execution_id),
                ad_id=ad_request.ad_id,
                status='pending_approval',
                message="캐릭터와 음성이 생성되었습니다. 검수를 진행해주세요."
            )

        except Exception as e:
            logger.error(f"자동 캐릭터/음성 생성 실패 (ad_id={ad_request.ad_id}): {str(e)}")
            video_crud.update_ad_status(db, ad_request.ad_id, 'failed')
            raise HTTPException(
                status_code=500,
                detail=f"캐릭터/음성 생성 실패: {str(e)}"
            )

    return VideoGenerateResponse(
        execution_id=str(workflow.execution_id),
        ad_id=ad_request.ad_id,
        status=workflow.status,
        message="영상 생성 요청이 접수되었습니다"
    )


@router.get("/character/{character_id}", response_model=CharacterPreviewResponse)
async def get_character_preview(
    character_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """캐릭터 미리보기 조회"""
    user_info = await get_current_user(request)
    
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    # 권한 확인
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    return CharacterPreviewResponse(
        character_id=character.character_id,
        image_url=character.image_url,
        voice_url=None,  # TODO: 음성 생성 후 URL 추가
        is_active=character.is_active,
        created_at=character.created_at.isoformat(),
        image_prompt=character.image_prompt,
        voice_design_prompt=character.voice_design_prompt
    )


@router.post("/character/{character_id}/approve", response_model=ApprovalResponse)
async def approve_character(
    character_id: int,
    approval: ApprovalRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """캐릭터 승인/거부"""
    user_info = await get_current_user(request)
    
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    # 권한 확인
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    if approval.approved:
        video_crud.activate_character(db, character_id)
        status = "approved"
        message = "캐릭터가 승인되었습니다"
    else:
        video_crud.deactivate_character(db, character_id)
        status = "rejected"
        message = "캐릭터가 거부되었습니다"
    
    # 피드백이 있으면 저장 (TODO: feedback 테이블에 저장)
    if approval.feedback:
        # 향후 feedback 테이블 구현 시 저장
        pass
    
    return ApprovalResponse(
        character_id=character_id,
        status=status,
        message=message
    )


@router.post("/character/{character_id}/revise", response_model=CharacterRegenerateResponse)
async def revise_character_image(
    character_id: int,
    request: Request,
    revise_request: CharacterReviseRequest,
    db: Session = Depends(get_db)
):
    """캐릭터 이미지 수정 요청 (재생성)"""
    user_info = await get_current_user(request)
    
    # 캐릭터 조회 및 권한 확인
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    try:
        # 피드백 이력 누적 저장
        existing_review = character.review_result or {}
        history = existing_review.get('history', [])
        history.append({
            'feedback_type': 'image_revision',
            'revision_notes': revise_request.revision_notes,
            'requested_at': datetime.utcnow().isoformat()
        })
        character.review_result = {
            'history': history,
            'latest_feedback_type': 'image_revision',
            'latest_revision_notes': revise_request.revision_notes,
            'revision_count': len(history),
        }

        # AI 파이프라인에 이미지 재생성 요청
        ai_client = AIPipelineClient()

        # 원본 프롬프트 보존 (최초 1회만 저장)
        metadata = character.generation_metadata or {}
        if 'original_image_prompt' not in metadata:
            metadata['original_image_prompt'] = character.image_prompt
            character.generation_metadata = metadata

        # 새 프롬프트가 제공되면 사용, 아니면 원본 프롬프트 + 최신 피드백
        if revise_request.character_prompt:
            final_prompt = revise_request.character_prompt
        else:
            original_prompt = metadata.get('original_image_prompt') or character.image_prompt or "character image"
            final_prompt = f"{original_prompt}. Revision: {revise_request.revision_notes}"

        result = await ai_client.generate_character_image(
            character_prompt=final_prompt,
            character_name=f"Character_{character_id}",
            company_id=user_info["company_id"],
            aspect_ratio="1:1"
        )

        # AI 파이프라인 응답에서 이미지 URL 추출
        image_url = result.get('image_url')
        size_bytes = result.get('size_bytes', 0)
        created_at = result.get('created_at', datetime.utcnow().isoformat())

        # DB에 캐릭터 이미지 업데이트
        character.image_url = image_url
        character.image_prompt = final_prompt
        character.updated_at = datetime.utcnow()
        db.commit()
        
        return CharacterRegenerateResponse(
            character_id=character_id,
            image_url=image_url,
            size_bytes=size_bytes,
            created_at=created_at,
            message="캐릭터 이미지가 재생성되었습니다"
        )
        
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=502,
            detail=f"AI 파이프라인 통신 오류: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"이미지 재생성 중 오류가 발생했습니다: {str(e)}"
        )


@router.get("/characters", response_model=List[CharacterListResponse])
async def get_company_characters(
    request: Request,
    active_only: bool = True,
    db: Session = Depends(get_db)
):
    """회사 캐릭터 목록 조회"""
    user_info = await get_current_user(request)
    
    characters = video_crud.get_characters_by_company(
        db, 
        user_info["company_id"], 
        active_only=active_only
    )
    
    return [
        CharacterListResponse(
            character_id=char.character_id,
            image_url=char.image_url,
            is_active=char.is_active,
            created_at=char.created_at.isoformat(),
            image_prompt=char.image_prompt
        )
        for char in characters
    ]


@router.post("/characters/generate", response_model=CharacterGenerateResponse)
async def generate_character_image(
    request: Request,
    character_request: CharacterGenerateRequest,
    db: Session = Depends(get_db)
):
    """캐릭터 이미지 생성 (AI 파이프라인 호출)"""
    user_info = await get_current_user(request)
    
    try:
        # AI 파이프라인에 이미지 생성 요청
        ai_client = AIPipelineClient()
        result = await ai_client.generate_character_image(
            character_prompt=character_request.character_prompt,
            character_name=f"Character_{user_info['company_id']}",  # 임시 이름
            company_id=user_info["company_id"],
            aspect_ratio=character_request.aspect_ratio
        )
        
        # AI 파이프라인 응답에서 이미지 URL 추출
        image_url = result.get('image_url')
        image_path = result.get('image_path', image_url)
        size_bytes = result.get('size_bytes', 0)
        created_at = result.get('created_at', datetime.utcnow().isoformat())
        
        # DB에 캐릭터 저장
        character = video_crud.create_company_character(
            db=db,
            company_id=user_info["company_id"],
            image_url=image_url,
            image_prompt=character_request.character_prompt,
            image_model=result.get('model', 'imagen-3.0')
        )
        
        return CharacterGenerateResponse(
            character_id=character.character_id,
            image_url=image_url,
            image_path=image_path,
            size_bytes=size_bytes,
            created_at=created_at,
            message="캐릭터 이미지가 생성되었습니다"
        )
        
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=502,
            detail=f"AI 파이프라인 통신 오류: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"캐릭터 생성 중 오류가 발생했습니다: {str(e)}"
        )



@router.post("/characters/{character_id}/voice/generate", response_model=VoiceGenerateResponse)
async def generate_character_voice(
    character_id: int,
    request: Request,
    voice_request: VoiceGenerateRequest,
    db: Session = Depends(get_db)
):
    """캐릭터 음성 생성 (AI 파이프라인 호출)"""
    user_info = await get_current_user(request)
    
    # 캐릭터 조회 및 권한 확인
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    try:
        # AI 파이프라인에 음성 생성 요청
        ai_client = AIPipelineClient()
        result = await ai_client.generate_voice(
            text=voice_request.sample_text,
            voice_description=voice_request.voice_description or "neutral voice",
            character_id=character_id,
            company_id=user_info["company_id"]
        )
        
        # AI 파이프라인 응답에서 음성 URL 추출
        voice_url = result.get('voice_url')
        voice_id = result.get('voice_id')  # ElevenLabs voice_id
        duration_seconds = result.get('duration_seconds', 0)
        size_bytes = result.get('size_bytes', 0)
        created_at = result.get('created_at', datetime.utcnow().isoformat())
        
        # DB에 음성 정보 업데이트
        character.elevenlabs_voice_id = voice_id
        character.voice_design_prompt = voice_request.voice_description
        character.updated_at = datetime.utcnow()
        db.commit()
        
        return VoiceGenerateResponse(
            character_id=character_id,
            voice_url=voice_url,
            voice_id=voice_id,
            duration_seconds=duration_seconds,
            size_bytes=size_bytes,
            created_at=created_at,
            message="음성이 생성되었습니다"
        )
        
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=502,
            detail=f"AI 파이프라인 통신 오류: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"음성 생성 중 오류가 발생했습니다: {str(e)}"
        )


@router.get("/characters/{character_id}/voice", response_model=VoicePreviewResponse)
async def get_character_voice(
    character_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """캐릭터 음성 미리듣기"""
    user_info = await get_current_user(request)
    
    # 캐릭터 조회 및 권한 확인
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    # 음성 생성 이력 조회 (voice_generations 테이블)
    from app.models.asset import VoiceGeneration
    
    voice_gen = db.query(VoiceGeneration).filter(
        VoiceGeneration.character_id == character_id
    ).order_by(VoiceGeneration.created_at.desc()).first()
    
    if not voice_gen or not voice_gen.audio_url:
        raise HTTPException(status_code=404, detail="생성된 음성이 없습니다")
    
    return VoicePreviewResponse(
        character_id=character_id,
        voice_url=voice_gen.audio_url,
        voice_design_prompt=character.voice_design_prompt,
        duration_seconds=voice_gen.duration_seconds,
        created_at=voice_gen.created_at.isoformat()
    )


@router.post("/characters/{character_id}/voice/approve", response_model=ApprovalResponse)
async def approve_character_voice(
    character_id: int,
    request: Request,
    approval: VoiceApprovalRequest,
    db: Session = Depends(get_db)
):
    """캐릭터 음성 승인"""
    user_info = await get_current_user(request)
    
    # 캐릭터 조회 및 권한 확인
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")
    
    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    if approval.approved:
        # 캐릭터 활성화 (이미지 + 음성 모두 승인됨)
        character.is_active = True
        character.updated_at = datetime.utcnow()
        db.commit()
        
        return ApprovalResponse(
            character_id=character_id,
            status="approved",
            message="캐릭터 음성이 승인되었습니다. 캐릭터가 활성화되었습니다."
        )
    else:
        return ApprovalResponse(
            character_id=character_id,
            status="rejected",
            message="캐릭터 음성이 거부되었습니다."
        )


@router.post("/characters/{character_id}/voice/revise", response_model=VoiceGenerateResponse)
async def revise_character_voice(
    character_id: int,
    request: Request,
    revise_request: VoiceReviseRequest,
    db: Session = Depends(get_db)
):
    """캐릭터 음성 수정 요청"""
    user_info = await get_current_user(request)

    # 캐릭터 조회 및 권한 확인
    character = video_crud.get_character_by_id(db, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="캐릭터를 찾을 수 없습니다")

    if character.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")

    try:
        # 피드백 이력 누적 저장
        revision_notes = revise_request.get_revision_notes()
        existing_review = character.review_result or {}
        history = existing_review.get('history', [])
        history.append({
            'feedback_type': 'voice_revision',
            'revision_notes': revision_notes,
            'requested_at': datetime.utcnow().isoformat()
        })
        character.review_result = {
            'history': history,
            'latest_feedback_type': 'voice_revision',
            'latest_revision_notes': revision_notes,
            'revision_count': len(history),
        }

        # AI 파이프라인에 음성 재생성 요청
        ai_client = AIPipelineClient()

        # 원본 프롬프트 보존 (최초 1회만 저장, API 호출 전에 commit)
        metadata = character.generation_metadata or {}
        if 'original_voice_prompt' not in metadata:
            metadata['original_voice_prompt'] = character.voice_design_prompt
            character.generation_metadata = metadata
            db.commit()

        # 원본 영문 프롬프트 + 한국어 피드백 → LLM으로 새 영문 voice description 생성
        original_prompt = metadata.get('original_voice_prompt') or character.voice_design_prompt or ""
        voice_description = await _rewrite_voice_description(original_prompt, revision_notes)

        # 샘플 텍스트가 제공되지 않으면 기본 텍스트 사용 (ElevenLabs 최소 100자 요구)
        sample_text = revise_request.sample_text or "안녕하세요, 저는 활기차고 밝은 캐릭터입니다. 오늘도 좋은 하루 보내세요! 여러분과 함께하는 이 시간이 정말 즐겁습니다. 매일매일 새로운 이야기를 들려드릴게요. 앞으로도 많은 응원 부탁드립니다. 감사합니다!"

        result = await ai_client.generate_voice(
            text=sample_text,
            voice_description=voice_description,
            character_id=character_id,
            company_id=user_info["company_id"]
        )

        # AI 파이프라인 응답에서 음성 URL 추출
        voice_url = result.get('voice_url')
        voice_id = result.get('voice_id')
        duration_seconds = result.get('duration_seconds', 0)
        size_bytes = result.get('size_bytes', 0)
        created_at = result.get('created_at', datetime.utcnow().isoformat())

        # DB에 음성 정보 업데이트
        character.elevenlabs_voice_id = voice_id
        character.voice_design_prompt = voice_description
        if voice_url:
            character.voice_sample_url = voice_url
        character.updated_at = datetime.utcnow()
        db.commit()

        return VoiceGenerateResponse(
            character_id=character_id,
            voice_url=voice_url,
            voice_id=voice_id,
            duration_seconds=duration_seconds,
            size_bytes=size_bytes,
            created_at=created_at,
            message="음성이 재생성되었습니다"
        )

    except Exception as e:
        logger.error(f"음성 재생성 중 오류 (character_id={character_id}): {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"음성 재생성 중 오류가 발생했습니다: {str(e)}"
        )
