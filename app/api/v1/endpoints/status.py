"""
영상 상태 추적 API 엔드포인트
"""
from fastapi import APIRouter, HTTPException, Depends, Request
from sqlalchemy.orm import Session
from typing import Optional

from app.schemas.video import WorkflowStatusResponse, ProjectListResponse
from app.crud import status as status_crud
from app.crud import video as video_crud
from app.core.security import get_current_user
from app.db.session import get_db

router = APIRouter()


@router.get("/my-projects", response_model=ProjectListResponse)
async def get_my_projects(
    request: Request,
    offset: int = 0,
    limit: int = 10,
    status: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """내 프로젝트 목록 조회"""
    user_info = await get_current_user(request)
    
    workflows, total_count = video_crud.get_workflows_by_company_filtered(
        db=db,
        company_id=user_info["company_id"],
        status=status,
        offset=offset,
        limit=limit
    )
    
    workflow_list = []
    for wf in workflows:
        ad_request = video_crud.get_ad_request_by_id(db, wf.ad_id)
        workflow_list.append({
            'execution_id': str(wf.execution_id),
            'ad_id': wf.ad_id,
            'character_id': ad_request.character_id if ad_request else None,
            'item_name': ad_request.item_name if ad_request else None,
            'product_highlight': ad_request.item_keymessage if ad_request else None,
            'product_category': ad_request.item_category if ad_request else None,
            'product_image_url': ad_request.item_images[0] if ad_request and ad_request.item_images else None,
            'character_style': ad_request.character_style_raw if ad_request else None,
            'status': wf.status,
            'current_stage': wf.current_stage,
            'progress_percentage': wf.progress_percentage,
            'error_message': wf.error_message,
            'created_at': wf.created_at.isoformat(),
            'completed_at': wf.completed_at.isoformat() if wf.completed_at else None
        })
    
    return ProjectListResponse(
        total_count=total_count,
        offset=offset,
        limit=limit,
        workflows=workflow_list
    )


@router.get("/{execution_id}", response_model=WorkflowStatusResponse)
async def get_video_status(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 기본 상태 조회"""
    user_info = await get_current_user(request)
    
    workflow = status_crud.get_workflow_status(db, execution_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")
    
    # 권한 확인 (Admin이 아닌 경우)
    if user_info.get("account_type") != 'admin':
        if workflow.company_id != user_info.get("company_id"):
            raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    return WorkflowStatusResponse(
        execution_id=str(workflow.execution_id),
        ad_id=workflow.ad_id,
        status=workflow.status,
        current_stage=workflow.current_stage,
        progress_percentage=workflow.progress_percentage,
        created_at=workflow.created_at.isoformat(),
        completed_at=workflow.completed_at.isoformat() if workflow.completed_at else None,
        error_message=workflow.error_message
    )


@router.get("/{execution_id}/detail")
async def get_video_status_detail(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 상세 상태 조회"""
    user_info = await get_current_user(request)
    
    workflow_detail = status_crud.get_workflow_detail(db, execution_id)
    if not workflow_detail:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")
    
    workflow = workflow_detail['workflow']
    
    # 권한 확인 (Admin이 아닌 경우)
    if user_info.get("account_type") != 'admin':
        if workflow.company_id != user_info.get("company_id"):
            raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    stages = []
    for stage in workflow_detail['stages']:
        stages.append({
            'stage_name': stage.stage_name,
            'stage_order': stage.stage_order,
            'status': stage.status,
            'started_at': stage.started_at.isoformat() if stage.started_at else None,
            'completed_at': stage.completed_at.isoformat() if stage.completed_at else None,
            'error_message': stage.error_message
        })
    
    return {
        'execution_id': str(workflow.execution_id),
        'ad_id': workflow.ad_id,
        'status': workflow.status,
        'current_stage': workflow.current_stage,
        'progress_percentage': workflow.progress_percentage,
        'retry_count': workflow.retry_count,
        'created_at': workflow.created_at.isoformat(),
        'completed_at': workflow.completed_at.isoformat() if workflow.completed_at else None,
        'error_message': workflow.error_message,
        'stages': stages
    }
