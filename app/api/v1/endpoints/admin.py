"""
Admin 관리 API 엔드포인트
"""
from fastapi import APIRouter, HTTPException, Depends, Request, Query
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime

from app.schemas.admin import (
    VideoListResponse,
    PublishVideoRequest,
    PublishVideoResponse,
    WorkflowListResponse,
    WorkflowActionResponse
)
from app.crud import admin as admin_crud
from app.core.security import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.company import Company
from app.models.video import Video
from app.models.ad_request import AdRequest
from app.models.meme import Meme
from app.models.scenario import ScenarioScript
from app.services.s3_service import get_presigned_url

router = APIRouter()


async def check_admin_permission(request: Request):
    """Admin 권한 확인"""
    user_info = await get_current_user(request)
    
    if user_info.get("account_type") != 'admin':
        raise HTTPException(status_code=403, detail="Admin 권한이 필요합니다")
    
    return user_info


@router.get("/videos/all", response_model=VideoListResponse)
async def get_all_videos(
    request: Request,
    company_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """전체 영상 목록 조회"""
    await check_admin_permission(request)
    
    videos, total_count = admin_crud.get_all_videos_filtered(
        db=db,
        company_id=company_id,
        status=status,
        offset=offset,
        limit=limit
    )
    
    company_ids = {v.company_id for v in videos if v.company_id}
    companies = {c.company_id: c for c in db.query(Company).filter(Company.company_id.in_(company_ids)).all()} if company_ids else {}

    video_list = []
    for video in videos:
        company = companies.get(video.company_id)

        # file_size를 MB로 변환
        file_size_mb = None
        if video.file_size_bytes:
            file_size_mb = round(video.file_size_bytes / (1024 * 1024), 2)

        video_list.append({
            'video_id': video.video_id,
            'ad_id': video.ad_id,
            'company_id': video.company_id,
            'company_name': company.company_name if company else 'Unknown',
            'title': video.title,
            'status': video.status,
            'duration_seconds': video.duration_seconds,
            'file_size_mb': file_size_mb,
            'created_at': video.created_at.isoformat(),
            'completed_at': video.completed_at.isoformat() if video.completed_at else None
        })
    
    return VideoListResponse(
        total_count=total_count,
        offset=offset,
        limit=limit,
        videos=video_list
    )


@router.get("/videos/pending")
async def get_pending_videos(
    request: Request,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """게시 대기 영상 목록"""
    await check_admin_permission(request)
    
    videos, total_count = admin_crud.get_pending_videos(db, offset, limit)
    
    video_list = []
    for video in videos:
        video_list.append({
            'video_id': video.video_id,
            'ad_id': video.ad_id,
            'company_id': video.company_id,
            'title': video.title,
            'status': video.status,
            'video_url': get_presigned_url(video.s3_url) if video.s3_url else None,
            'created_at': video.created_at.isoformat()
        })
    
    return {
        'total_count': total_count,
        'offset': offset,
        'limit': limit,
        'videos': video_list
    }


@router.get("/videos/{video_id}")
async def get_video_detail(
    video_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    await check_admin_permission(request)

    # video_id 또는 ad_id로 조회 (프론트엔드 호환)
    video = db.query(Video).filter(Video.video_id == video_id).first()
    if not video:
        video = db.query(Video).filter(Video.ad_id == video_id).first()
    if not video:
        raise HTTPException(404, detail="영상을 찾을 수 없습니다")

    ad_request = db.query(AdRequest).filter(AdRequest.ad_id == video.ad_id).first()
    company = db.query(Company).filter(Company.company_id == video.company_id).first()

    return {
        'id': str(video.video_id),
        'video_id': video.video_id,
        'ad_id': video.ad_id,
        'title': video.title,
        'status': video.status,
        'companyName': company.company_name if company else None,
        'productCategory': ad_request.item_category if ad_request else None,
        'productHighlight': ad_request.item_keymessage if ad_request else None,
        'views': 0,
        'createdAt': video.created_at.isoformat(),
        'duration_seconds': video.duration_seconds,
        'videoUrl': get_presigned_url(video.s3_url) if video.s3_url else None,
        'thumbnail_url': video.thumbnail_url,
        'completed_at': video.completed_at.isoformat() if video.completed_at else None
    }


@router.post("/videos/{video_id}/publish", response_model=PublishVideoResponse)
async def publish_video(
    video_id: int,
    publish_request: PublishVideoRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """YouTube 게시 승인 및 즉시 업로드"""
    await check_admin_permission(request)
    
    video_info = admin_crud.get_video_with_company(db, video_id)
    if not video_info:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    video = video_info['video']
    
    # 영상 상태 확인 (completed 또는 client_approved 모두 허용)
    if video.status not in ['completed', 'client_approved']:
        raise HTTPException(status_code=400, detail="완료되거나 클라이언트 승인된 영상만 게시할 수 있습니다")
    
    # scheduled_at 파싱 (문자열이면 datetime으로 변환)
    scheduled_datetime = None
    if publish_request.scheduled_at:
        try:
            from dateutil import parser
            scheduled_datetime = parser.parse(publish_request.scheduled_at)
        except Exception:
            raise HTTPException(status_code=400, detail="잘못된 날짜 형식입니다")
    
    # AdminVideoPost 생성
    post = admin_crud.create_video_post(
        db=db,
        video_id=video_id,
        channel_id=publish_request.channel_id,
        yt_title=publish_request.yt_title,
        yt_description=publish_request.yt_description,
        scheduled_at=scheduled_datetime
    )
    
    # YouTube 즉시 업로드 (예약이 아닌 경우)
    youtube_video_id = None
    if not publish_request.scheduled_at:
        try:
            import os
            mock_mode = os.getenv("MOCK_MODE", "false").lower() == "true"
            
            if mock_mode:
                # Mock 업로드
                import time
                youtube_video_id = f"YT_{video_id}_{int(time.time())}"
                print(f"[MOCK] YouTube upload successful: {youtube_video_id}")
            else:
                # 실제 YouTube 업로드
                from app.services.youtube_uploader import upload_video
                import tempfile
                import boto3
                
                # 영상 파일 경로 확인
                video_url = video.s3_url
                if not video_url:
                    raise ValueError("영상 파일 경로가 없습니다")
                
                video_path = None
                temp_file = None
                
                try:
                    # S3 URL인 경우 임시 파일로 다운로드
                    if video_url.startswith('http') or video_url.startswith('s3://'):
                        print(f"Downloading video from S3: {video_url}")
                        
                        # S3 클라이언트 생성
                        s3_client = boto3.client(
                            's3',
                            aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
                            aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
                            region_name=os.getenv('AWS_REGION', 'ap-northeast-2')
                        )
                        
                        # S3 URL에서 bucket과 key 추출
                        bucket_name = os.getenv('S3_BUCKET_NAME', 'admeme-media-dev')
                        
                        if video_url.startswith('s3://'):
                            # s3://bucket-name/key 형식
                            parts = video_url.replace('s3://', '').split('/', 1)
                            if len(parts) == 2:
                                bucket_name = parts[0]
                                s3_key = parts[1]
                            else:
                                raise ValueError(f"S3 URL 형식이 잘못되었습니다: {video_url}")
                        elif '.amazonaws.com/' in video_url:
                            # https://s3.amazonaws.com/bucket-name/key 또는
                            # https://bucket.s3.region.amazonaws.com/key 형식
                            url_part = video_url.split('.amazonaws.com/')[-1]
                            # bucket-name/key 형식이면 bucket 제거
                            if url_part.startswith(f'{bucket_name}/'):
                                s3_key = url_part[len(bucket_name)+1:]
                            else:
                                s3_key = url_part
                        elif f'{bucket_name}/' in video_url:
                            s3_key = video_url.split(f'{bucket_name}/')[-1]
                        else:
                            raise ValueError(f"S3 URL 형식을 파싱할 수 없습니다: {video_url}")
                        
                        # 임시 파일 생성
                        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.mp4')
                        video_path = temp_file.name
                        temp_file.close()
                        
                        # S3에서 다운로드
                        print(f"Downloading from bucket={bucket_name}, key={s3_key}")
                        s3_client.download_file(bucket_name, s3_key, video_path)
                        print(f"Downloaded to: {video_path}")
                    else:
                        # 로컬 파일 경로
                        video_path = video_url
                        if not os.path.exists(video_path):
                            raise ValueError(f"영상 파일을 찾을 수 없습니다: {video_path}")
                    
                    # YouTube 업로드
                    print(f"Uploading video to YouTube: {video_path}")
                    youtube_video_id = upload_video(
                        video_path=video_path,
                        title=publish_request.yt_title or video.title,
                        description=publish_request.yt_description or video.description or "",
                        privacy_status="private"
                    )
                    print(f"YouTube upload successful: {youtube_video_id}")
                    
                finally:
                    # 임시 파일 삭제
                    if temp_file and os.path.exists(video_path):
                        try:
                            os.unlink(video_path)
                            print(f"Cleaned up temp file: {video_path}")
                        except Exception as e:
                            print(f"Failed to delete temp file: {e}")
            
            # DB 업데이트
            post.yt_video_id = youtube_video_id
            post.upload_status = 1  # 업로드 완료
            post.post_status = 'published'  # 게시 완료
            video.youtube_upload_status = 1
            
        except Exception as e:
            print(f"YouTube upload failed: {e}")
            post.upload_status = 2  # 업로드 실패
            video.youtube_upload_status = 2
    
    # 영상 상태 업데이트
    video.status = 'admin_approved'
    db.commit()
    db.refresh(post)  # post 객체 새로고침
    
    return PublishVideoResponse(
        video_id=video_id,
        post_id=post.post_id,
        status='uploaded' if youtube_video_id else 'scheduled',
        message=f'YouTube 업로드 완료: {youtube_video_id}' if youtube_video_id else 'YouTube 게시가 예약되었습니다'
    )



@router.post("/videos/{video_id}/hold", response_model=PublishVideoResponse)
async def hold_video(
    video_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """게시 보류"""
    await check_admin_permission(request)
    
    video_info = admin_crud.get_video_with_company(db, video_id)
    if not video_info:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    video = video_info['video']
    
    # 영상 상태를 admin_rejected로 변경
    video.status = 'admin_rejected'
    video.rejection_reason = '게시 보류'
    video.rejected_at = datetime.utcnow()
    db.commit()
    
    return PublishVideoResponse(
        video_id=video_id,
        post_id=0,  # hold는 post를 생성하지 않음
        status='admin_rejected',
        message='영상 게시가 보류되었습니다'
    )


@router.get("/workflows", response_model=WorkflowListResponse)
async def get_workflows(
    request: Request,
    status_filter: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """워크플로우 목록 조회"""
    await check_admin_permission(request)

    workflows, total_count = admin_crud.get_workflows_by_filter(
        db, status_filter=status_filter or 'all', offset=offset, limit=limit
    )
    
    ad_ids = {wf.ad_id for wf in workflows if wf.ad_id}
    company_ids = {wf.company_id for wf in workflows if wf.company_id}
    ad_requests = {ar.ad_id: ar for ar in db.query(AdRequest).filter(AdRequest.ad_id.in_(ad_ids)).all()} if ad_ids else {}
    companies = {c.company_id: c for c in db.query(Company).filter(Company.company_id.in_(company_ids)).all()} if company_ids else {}

    workflow_list = []
    for wf in workflows:
        ad_request = ad_requests.get(wf.ad_id)
        company = companies.get(wf.company_id)

        workflow_list.append({
            'execution_id': str(wf.execution_id),
            'ad_id': wf.ad_id,
            'company_id': wf.company_id,
            'title': ad_request.item_name if ad_request else None,
            'company_name': company.company_name if company else None,
            'status': wf.status,
            'current_stage': wf.current_stage,
            'progress_percentage': wf.progress_percentage,
            'retry_count': wf.retry_count,
            'created_at': wf.created_at.isoformat(),
            'completed_at': wf.completed_at.isoformat() if wf.completed_at else None,
            'error_message': wf.error_message
        })
    
    return WorkflowListResponse(
        total_count=total_count,
        offset=offset,
        limit=limit,
        workflows=workflow_list
    )


@router.get("/workflows/{execution_id}/logs")
async def get_workflow_logs(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 상세 로그"""
    await check_admin_permission(request)
    
    # execution_id를 UUID로 변환
    try:
        import uuid
        exec_uuid = uuid.UUID(execution_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="잘못된 execution_id 형식입니다")
    
    # 워크플로우 조회
    from app.models.workflow import WorkflowExecution, WorkflowStage
    
    workflow = db.query(WorkflowExecution).filter(
        WorkflowExecution.execution_id == exec_uuid
    ).first()
    
    if not workflow:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")
    
    # 워크플로우 단계 조회
    stages = db.query(WorkflowStage).filter(
        WorkflowStage.execution_id == exec_uuid
    ).order_by(WorkflowStage.stage_order).all()
    
    stage_list = []
    for stage in stages:
        stage_list.append({
            'stage_name': stage.stage_name,
            'stage_order': stage.stage_order,
            'status': stage.status,
            'started_at': stage.started_at.isoformat() if stage.started_at else None,
            'completed_at': stage.completed_at.isoformat() if stage.completed_at else None,
            'duration_seconds': stage.duration_seconds,
            'error_message': stage.error_message
        })
    
    # stages를 logs 형식으로 변환
    logs = []
    for stage in stages:
        # 시작 로그
        if stage.started_at:
            logs.append({
                'timestamp': stage.started_at.isoformat(),
                'level': 'info',
                'message': f"[{stage.stage_name}] 단계 시작"
            })
        # 완료 로그
        if stage.completed_at:
            logs.append({
                'timestamp': stage.completed_at.isoformat(),
                'level': 'info',
                'message': f"[{stage.stage_name}] 단계 완료"
            })
        # 에러 로그
        if stage.error_message:
            logs.append({
                'timestamp': (stage.completed_at or stage.started_at or workflow.created_at).isoformat(),
                'level': 'error',
                'message': f"[{stage.stage_name}] {stage.error_message}"
            })

    # logs를 timestamp 기준으로 정렬
    logs.sort(key=lambda x: x['timestamp'])

    return {
        'execution_id': str(workflow.execution_id),
        'ad_id': workflow.ad_id,
        'company_id': workflow.company_id,
        'status': workflow.status,
        'current_stage': workflow.current_stage,
        'progress_percentage': workflow.progress_percentage,
        'retry_count': workflow.retry_count,
        'total_cost_usd': float(workflow.total_cost_usd) if workflow.total_cost_usd else 0,
        'created_at': workflow.created_at.isoformat(),
        'completed_at': workflow.completed_at.isoformat() if workflow.completed_at else None,
        'error_message': workflow.error_message,
        'stages': stage_list,
        'logs': logs
    }


@router.get("/workflows/{execution_id}/detail")
async def get_workflow_detail(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 신청 내용 + 수정 이력"""
    await check_admin_permission(request)

    import uuid
    try:
        exec_uuid = uuid.UUID(execution_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="잘못된 execution_id 형식입니다")

    from app.models.workflow import WorkflowExecution

    workflow = db.query(WorkflowExecution).filter(
        WorkflowExecution.execution_id == exec_uuid
    ).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")

    # 신청 내용: AdRequest + Meme
    ad = db.query(AdRequest).filter(AdRequest.ad_id == workflow.ad_id).first()
    meme_name = None
    if ad and ad.meme_id:
        meme = db.query(Meme).filter(Meme.meme_id == ad.meme_id).first()
        if meme:
            meme_name = meme.meme_name

    ad_request_data = None
    if ad:
        ad_request_data = {
            "ad_id": ad.ad_id,
            "item_name": ad.item_name,
            "item_category": ad.item_category,
            "item_url": ad.item_url,
            "item_images": [get_presigned_url(img) for img in (ad.item_images or [])],
            "item_keymessage": ad.item_keymessage,
            "character_style_raw": ad.character_style_raw,
            "notes": ad.notes,
            "meme_name": meme_name,
            "status": ad.status,
            "created_at": ad.created_at.isoformat() if ad.created_at else None,
        }

    # 수정 이력: ScenarioScript + Video
    scenarios = db.query(ScenarioScript).filter(
        ScenarioScript.ad_id == workflow.ad_id
    ).order_by(ScenarioScript.created_at).all()

    scenario_list = []
    for s in scenarios:
        scenario_list.append({
            "script_id": s.script_id,
            "title": s.title,
            "generation_type": s.generation_type,
            "approval_status": s.approval_status,
            "quality_check_passed": s.quality_check_passed,
            "quality_issues": s.quality_issues or [],
            "review_result": s.review_result,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })

    videos = db.query(Video).filter(
        Video.ad_id == workflow.ad_id
    ).order_by(Video.created_at).all()

    video_list = []
    for v in videos:
        video_list.append({
            "video_id": v.video_id,
            "title": v.title,
            "status": v.status,
            "rejection_reason": v.rejection_reason,
            "rejected_at": v.rejected_at.isoformat() if v.rejected_at else None,
            "review_result": v.review_result,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        })

    return {
        "ad_request": ad_request_data,
        "revision_history": {
            "scenarios": scenario_list,
            "videos": video_list,
        },
    }


@router.post("/workflows/{execution_id}/retry", response_model=WorkflowActionResponse)
async def retry_workflow(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 재시도"""
    await check_admin_permission(request)
    
    workflow = admin_crud.retry_workflow(db, execution_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")
    
    return WorkflowActionResponse(
        execution_id=str(workflow.execution_id),
        status=workflow.status,
        message='워크플로우 재시도가 시작되었습니다'
    )


@router.post("/workflows/{execution_id}/cancel", response_model=WorkflowActionResponse)
async def cancel_workflow(
    execution_id: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """워크플로우 취소"""
    await check_admin_permission(request)
    
    workflow = admin_crud.cancel_workflow(db, execution_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="워크플로우를 찾을 수 없습니다")
    
    return WorkflowActionResponse(
        execution_id=str(workflow.execution_id),
        status=workflow.status,
        message='워크플로우가 취소되었습니다'
    )


@router.get("/videos/{video_id}/analytics")
async def get_video_analytics(
    video_id: int,
    request: Request,
    snapshot_type: Optional[str] = Query(None, description="daily, monthly, realtime"),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """영상 성능 지표 조회"""
    await check_admin_permission(request)
    
    # 영상 존재 확인
    video = db.query(Video).filter(Video.video_id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    # 성능 지표 조회
    metrics = admin_crud.get_video_performance_metrics(
        db=db,
        video_id=video_id,
        snapshot_type=snapshot_type,
        limit=limit
    )
    
    metric_list = []
    for metric in metrics:
        metric_list.append({
            'metric_id': metric.metric_id,
            'captured_at': metric.captured_at.isoformat(),
            'snapshot_type': metric.snapshot_type,
            'views': metric.views,
            'likes': metric.likes,
            'dislikes': metric.dislikes,
            'comments': metric.comments,
            'shares': metric.shares,
            'watch_time_seconds': metric.watch_time_seconds,
            'average_view_duration': metric.average_view_duration,
            'audience_retention_rate': metric.audience_retention_rate,
            'engagement_rate': metric.engagement_rate,
            'subscribers_gained': metric.subscribers_gained
        })
    
    return {
        'video_id': video_id,
        'yt_video_id': video.yt_video_id if hasattr(video, 'yt_video_id') else None,
        'total_metrics': len(metric_list),
        'metrics': metric_list
    }


@router.post("/videos/{video_id}/analytics/collect")
async def collect_video_analytics(
    video_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """영상 성능 지표 수집 (YouTube API에서 조회)"""
    await check_admin_permission(request)
    
    # 영상 존재 확인
    video = db.query(Video).filter(Video.video_id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    # YouTube 게시 정보 조회
    from app.models.youtube import AdminVideoPost, AdminYoutubeChannel
    
    post = db.query(AdminVideoPost).filter(
        AdminVideoPost.video_id == video_id
    ).first()
    
    if not post or not post.yt_video_id:
        raise HTTPException(status_code=400, detail="YouTube에 게시되지 않은 영상입니다")
    
    # YouTube 채널 정보 조회
    channel = db.query(AdminYoutubeChannel).filter(
        AdminYoutubeChannel.channel_id == post.channel_id
    ).first()
    
    if not channel:
        raise HTTPException(status_code=404, detail="YouTube 채널을 찾을 수 없습니다")
    
    try:
        # YouTube 서비스 초기화
        from app.services.youtube_service import YouTubeService
        
        youtube_service = YouTubeService(
            access_token=channel.access_token,
            refresh_token=channel.refresh_token,
            token_expiry=channel.token_expires_at
        )
        
        # 기본 통계 조회
        analytics_result = youtube_service.get_video_analytics(post.yt_video_id)
        
        if not analytics_result['success']:
            raise HTTPException(
                status_code=500,
                detail=f"YouTube 통계 조회 실패: {analytics_result['error']}"
            )
        
        # 성능 지표 저장
        metric = admin_crud.save_performance_metrics(
            db=db,
            video_id=video_id,
            post_id=post.post_id,
            snapshot_type='daily',
            views=analytics_result.get('views', 0),
            likes=analytics_result.get('likes', 0),
            dislikes=analytics_result.get('dislikes', 0),
            comments=analytics_result.get('comments', 0),
            shares=analytics_result.get('favorites', 0)
        )
        
        return {
            'success': True,
            'metric_id': metric.metric_id,
            'message': '성능 지표가 수집되었습니다',
            'data': {
                'views': metric.views,
                'likes': metric.likes,
                'comments': metric.comments,
                'captured_at': metric.captured_at.isoformat()
            }
        }
    
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"성능 지표 수집 중 오류: {str(e)}"
        )
