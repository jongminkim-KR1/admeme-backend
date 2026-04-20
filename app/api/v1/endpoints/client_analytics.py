"""
클라이언트용 성과 분석 API 엔드포인트
"""
from fastapi import APIRouter, HTTPException, Depends, Request
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime, timedelta

from app.core.security import get_current_user
from app.db.session import get_db
from app.crud import video as video_crud

router = APIRouter()


@router.get("/dashboard")
async def get_my_dashboard(
    request: Request,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """내 회사 성과 대시보드"""
    user_info = await get_current_user(request)
    
    # Client만 접근 가능
    if user_info["account_type"] != "client":
        raise HTTPException(status_code=403, detail="Client만 접근 가능합니다")
    
    company_id = user_info["company_id"]
    
    # 날짜 범위 설정
    if date_from:
        date_from_dt = datetime.fromisoformat(date_from)
    else:
        date_from_dt = datetime.utcnow() - timedelta(days=30)
    
    if date_to:
        date_to_dt = datetime.fromisoformat(date_to)
    else:
        date_to_dt = datetime.utcnow()
    
    # 1. 전체 통계
    from app.models.workflow import WorkflowExecution
    from app.models.video import Video
    from app.models.youtube import AdminVideoPost
    from sqlalchemy import func
    
    # 총 프로젝트 수
    total_projects = db.query(WorkflowExecution).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.created_at >= date_from_dt,
        WorkflowExecution.created_at <= date_to_dt
    ).count()
    
    # 완료된 프로젝트 수
    completed_projects = db.query(WorkflowExecution).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.status == 'completed',
        WorkflowExecution.created_at >= date_from_dt,
        WorkflowExecution.created_at <= date_to_dt
    ).count()
    
    # 진행 중인 프로젝트 수
    processing_projects = db.query(WorkflowExecution).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.status.in_(['processing', 'pending_approval', 'generating_character']),
        WorkflowExecution.created_at >= date_from_dt,
        WorkflowExecution.created_at <= date_to_dt
    ).count()
    
    # 총 영상 수
    total_videos = db.query(Video).filter(
        Video.company_id == company_id,
        Video.created_at >= date_from_dt,
        Video.created_at <= date_to_dt
    ).count()
    
    # 게시된 영상 수
    published_videos = db.query(Video).join(AdminVideoPost).filter(
        Video.company_id == company_id,
        AdminVideoPost.post_status == 'published',
        Video.created_at >= date_from_dt,
        Video.created_at <= date_to_dt
    ).count()
    
    # 총 비용
    total_cost = db.query(func.sum(WorkflowExecution.total_cost_usd)).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.created_at >= date_from_dt,
        WorkflowExecution.created_at <= date_to_dt
    ).scalar() or 0
    
    # 총 조회수 (모든 영상의 최신 조회수 합계)
    from app.models.analytics import PerformanceMetric
    from sqlalchemy import distinct
    
    # 각 영상의 최신 조회수만 가져오기
    subquery = db.query(
        PerformanceMetric.video_id,
        func.max(PerformanceMetric.captured_at).label('latest_captured_at')
    ).join(Video).filter(
        Video.company_id == company_id
    ).group_by(PerformanceMetric.video_id).subquery()
    
    latest_metrics = db.query(PerformanceMetric).join(
        subquery,
        (PerformanceMetric.video_id == subquery.c.video_id) &
        (PerformanceMetric.captured_at == subquery.c.latest_captured_at)
    ).all()
    
    total_views = sum(metric.views for metric in latest_metrics)
    total_likes = sum(metric.likes for metric in latest_metrics)
    total_comments = sum(metric.comments for metric in latest_metrics)
    
    # 평균 반응률
    avg_engagement_rate = 0
    if latest_metrics:
        engagement_rates = [float(m.engagement_rate) for m in latest_metrics if m.engagement_rate]
        avg_engagement_rate = sum(engagement_rates) / len(engagement_rates) if engagement_rates else 0
    
    # 조회수 추이 (일별)
    from sqlalchemy import cast, Date
    
    daily_views = db.query(
        cast(PerformanceMetric.captured_at, Date).label('date'),
        func.sum(PerformanceMetric.views).label('total_views')
    ).join(Video).filter(
        Video.company_id == company_id,
        PerformanceMetric.captured_at >= date_from_dt,
        PerformanceMetric.captured_at <= date_to_dt,
        PerformanceMetric.snapshot_type == 'daily'
    ).group_by(cast(PerformanceMetric.captured_at, Date)).order_by('date').all()
    
    views_timeline = [
        {'date': str(date), 'views': int(views)}
        for date, views in daily_views
    ]
    
    # 반응률 추이 (일별 평균)
    daily_engagement = db.query(
        cast(PerformanceMetric.captured_at, Date).label('date'),
        func.avg(PerformanceMetric.engagement_rate).label('avg_engagement')
    ).join(Video).filter(
        Video.company_id == company_id,
        PerformanceMetric.captured_at >= date_from_dt,
        PerformanceMetric.captured_at <= date_to_dt,
        PerformanceMetric.snapshot_type == 'daily',
        PerformanceMetric.engagement_rate.isnot(None)
    ).group_by(cast(PerformanceMetric.captured_at, Date)).order_by('date').all()
    
    engagement_timeline = [
        {'date': str(date), 'engagement_rate': float(rate) if rate else 0}
        for date, rate in daily_engagement
    ]
    
    # 2. 최근 영상 목록 (최대 5개)
    recent_videos = db.query(Video).filter(
        Video.company_id == company_id
    ).order_by(Video.created_at.desc()).limit(5).all()
    
    video_list = []
    for video in recent_videos:
        # 성과 데이터 조회
        from app.models.analytics import PerformanceMetric
        latest_metric = db.query(PerformanceMetric).filter(
            PerformanceMetric.video_id == video.video_id
        ).order_by(PerformanceMetric.captured_at.desc()).first()
        
        video_list.append({
            'video_id': video.video_id,
            'ad_id': video.ad_id,
            'title': video.title,
            'status': video.status,
            'created_at': video.created_at.isoformat(),
            'views': latest_metric.views if latest_metric else 0,
            'likes': latest_metric.likes if latest_metric else 0,
            'engagement_rate': float(latest_metric.engagement_rate) if latest_metric and latest_metric.engagement_rate else 0
        })
    
    # 3. 상태별 프로젝트 분포
    status_distribution = db.query(
        WorkflowExecution.status,
        func.count(WorkflowExecution.execution_id).label('count')
    ).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.created_at >= date_from_dt,
        WorkflowExecution.created_at <= date_to_dt
    ).group_by(WorkflowExecution.status).all()
    
    status_dist = {status: count for status, count in status_distribution}
    
    return {
        'period': {
            'from': date_from_dt.date().isoformat(),
            'to': date_to_dt.date().isoformat()
        },
        'summary': {
            'total_projects': total_projects,
            'completed_projects': completed_projects,
            'processing_projects': processing_projects,
            'total_videos': total_videos,
            'published_videos': published_videos,
            'total_views': total_views,
            'total_likes': total_likes,
            'total_comments': total_comments,
            'avg_engagement_rate': round(avg_engagement_rate, 2),
            'total_cost_usd': float(total_cost),
            'completion_rate': round(completed_projects / total_projects * 100, 1) if total_projects > 0 else 0
        },
        'status_distribution': status_dist,
        'views_timeline': views_timeline,
        'engagement_timeline': engagement_timeline,
        'recent_videos': video_list
    }


@router.get("/videos/{video_id}")
async def get_video_performance(
    video_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    """특정 영상 성과 조회"""
    user_info = await get_current_user(request)
    
    # Client만 접근 가능
    if user_info["account_type"] != "client":
        raise HTTPException(status_code=403, detail="Client만 접근 가능합니다")
    
    from app.models.video import Video
    from app.models.analytics import PerformanceMetric
    from sqlalchemy import func, extract
    
    # 영상 조회 및 권한 확인
    video = db.query(Video).filter(Video.video_id == video_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="영상을 찾을 수 없습니다")
    
    if video.company_id != user_info["company_id"]:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")
    
    # 성과 데이터 조회 (최신순)
    metrics = db.query(PerformanceMetric).filter(
        PerformanceMetric.video_id == video_id
    ).order_by(PerformanceMetric.captured_at.desc()).limit(30).all()
    
    # 최신 성과
    latest_metric = metrics[0] if metrics else None
    
    # 시계열 데이터
    timeline = []
    for metric in reversed(metrics):
        timeline.append({
            'captured_at': metric.captured_at.isoformat(),
            'views': metric.views,
            'likes': metric.likes,
            'comments': metric.comments,
            'shares': metric.shares,
            'engagement_rate': float(metric.engagement_rate) if metric.engagement_rate else 0
        })
    
    # 시간대별 조회수 집계 (captured_at의 시간대별로 그룹화)
    hourly_views = db.query(
        extract('hour', PerformanceMetric.captured_at).label('hour'),
        func.avg(PerformanceMetric.views).label('avg_views')
    ).filter(
        PerformanceMetric.video_id == video_id
    ).group_by(
        extract('hour', PerformanceMetric.captured_at)
    ).all()
    
    # 24시간 배열로 변환 (데이터 없는 시간대는 0)
    hourly_data = [0] * 24
    for hour, avg_views in hourly_views:
        if hour is not None and 0 <= hour < 24:
            hourly_data[int(hour)] = int(avg_views) if avg_views else 0
    
    hourly_views_list = [{'hour': h, 'views': hourly_data[h]} for h in range(24)]
    
    return {
        'video_id': video.video_id,
        'title': video.title,
        'status': video.status,
        'created_at': video.created_at.isoformat(),
        'duration_seconds': video.duration_seconds,
        'latest_performance': {
            'views': latest_metric.views if latest_metric else 0,
            'likes': latest_metric.likes if latest_metric else 0,
            'dislikes': latest_metric.dislikes if latest_metric else 0,
            'comments': latest_metric.comments if latest_metric else 0,
            'shares': latest_metric.shares if latest_metric else 0,
            'engagement_rate': float(latest_metric.engagement_rate) if latest_metric and latest_metric.engagement_rate else 0,
            'watch_time_seconds': latest_metric.watch_time_seconds if latest_metric else 0,
            'average_view_duration': float(latest_metric.average_view_duration) if latest_metric and latest_metric.average_view_duration else 0,
            'captured_at': latest_metric.captured_at.isoformat() if latest_metric else None
        },
        'timeline': timeline,
        'hourly_views': hourly_views_list
    }


@router.get("/summary")
async def get_my_summary(
    request: Request,
    db: Session = Depends(get_db)
):
    """내 회사 요약 통계 (간단 버전)"""
    user_info = await get_current_user(request)
    
    # Client만 접근 가능
    if user_info["account_type"] != "client":
        raise HTTPException(status_code=403, detail="Client만 접근 가능합니다")
    
    company_id = user_info["company_id"]
    
    from app.models.workflow import WorkflowExecution
    from app.models.video import Video
    from sqlalchemy import func
    
    # 전체 통계 (기간 제한 없음)
    total_projects = db.query(WorkflowExecution).filter(
        WorkflowExecution.company_id == company_id
    ).count()
    
    completed_projects = db.query(WorkflowExecution).filter(
        WorkflowExecution.company_id == company_id,
        WorkflowExecution.status == 'completed'
    ).count()
    
    total_videos = db.query(Video).filter(
        Video.company_id == company_id
    ).count()
    
    total_cost = db.query(func.sum(WorkflowExecution.total_cost_usd)).filter(
        WorkflowExecution.company_id == company_id
    ).scalar() or 0
    
    return {
        'total_projects': total_projects,
        'completed_projects': completed_projects,
        'total_videos': total_videos,
        'total_cost_usd': float(total_cost)
    }
