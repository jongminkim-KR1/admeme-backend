"""
성과 분석 관련 CRUD 로직
"""
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, and_
from datetime import datetime, timedelta
from typing import List, Tuple, Optional, Dict, Any
import uuid

from app.models.video import Video
from app.models.youtube import AdminVideoPost
from app.models.meme import Meme
from app.models.company import Company
from app.models.analytics import PerformanceMetric
from app.models.ad_request import AdRequest


def get_dashboard_data(
    db: Session,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None
) -> Dict[str, Any]:
    """전체 대시보드 데이터 조회"""

    if not date_to:
        date_to = datetime.utcnow()
    if not date_from:
        date_from = date_to - timedelta(days=30)

    # 기간 내 영상 수
    total_videos = db.query(func.count(Video.video_id)).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).scalar() or 0

    # 기간 내 회사 수
    total_companies = db.query(func.count(func.distinct(Video.company_id))).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).scalar() or 0

    # 이전 기간 영상 수 (증감률 계산)
    period_length = (date_to - date_from).days
    prev_from = date_from - timedelta(days=period_length)
    prev_to = date_from

    prev_videos = db.query(func.count(Video.video_id)).filter(
        Video.created_at >= prev_from,
        Video.created_at <= prev_to,
    ).scalar() or 0

    video_count_growth = 0
    if prev_videos > 0:
        video_count_growth = round(((total_videos - prev_videos) / prev_videos) * 100, 1)

    # 최근 생성 영상 Top 5
    top_videos = db.query(Video).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).order_by(Video.created_at.desc()).limit(5).all()

    top_performing_videos = []
    for v in top_videos:
        company_name = None
        if v.company_id:
            company = db.query(Company.company_name).filter(Company.company_id == v.company_id).first()
            company_name = company.company_name if company else None
        top_performing_videos.append({
            'video_id': v.video_id,
            'title': v.title,
            'company_name': company_name or f'회사 #{v.company_id or ""}',
            'views': 0,
            'engagement_rate': 0.0,
            'published_at': v.created_at.isoformat() if v.created_at else None,
        })

    # 가장 많이 사용된 카테고리 / 밈
    top_category_row = db.query(
        AdRequest.item_category,
        func.count(Video.video_id).label('cnt'),
    ).join(Video, Video.ad_id == AdRequest.ad_id).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
        AdRequest.item_category.isnot(None),
    ).group_by(AdRequest.item_category).order_by(desc('cnt')).first()

    top_meme_row = db.query(
        Meme.meme_name,
        func.count(Video.video_id).label('cnt'),
    ).join(AdRequest, AdRequest.meme_id == Meme.meme_id
    ).join(Video, Video.ad_id == AdRequest.ad_id).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).group_by(Meme.meme_name).order_by(desc('cnt')).first()

    return {
        'period': {
            'from': date_from.date().isoformat(),
            'to': date_to.date().isoformat()
        },
        'summary': {
            'total_videos': total_videos,
            'total_views': 0,
            'total_likes': 0,
            'total_comments': 0,
            'total_shares': 0,
            'average_engagement_rate': 0,
            'average_view_duration_seconds': 0,
            'total_companies': total_companies,
            'active_companies': total_companies,
        },
        'trends': {
            'views_growth': video_count_growth,
            'engagement_growth': 0,
            'video_count_growth': video_count_growth,
        },
        'top_performing_videos': top_performing_videos,
        'top_companies': [],
        'top_category': top_category_row[0] if top_category_row else None,
        'top_meme_type': top_meme_row[0] if top_meme_row else None,
    }


def get_meme_performance(
    db: Session,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    sort_by: str = 'views',
    limit: int = 20
) -> Dict[str, Any]:
    """밈별 성과 비교"""

    if not date_to:
        date_to = datetime.utcnow()
    if not date_from:
        date_from = date_to - timedelta(days=30)

    rows = db.query(
        Meme.meme_id,
        Meme.meme_name,
        Meme.meme_type,
        func.count(Video.video_id).label('video_count'),
    ).join(AdRequest, AdRequest.meme_id == Meme.meme_id
    ).join(Video, Video.ad_id == AdRequest.ad_id
    ).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).group_by(Meme.meme_id, Meme.meme_name, Meme.meme_type
    ).order_by(func.count(Video.video_id).desc()
    ).limit(limit).all()

    memes = []
    for row in rows:
        memes.append({
            'meme_id': row.meme_id,
            'meme_name': row.meme_name,
            'category': row.meme_type,
            'video_count': row.video_count,
            'total_views': 0,
            'average_views_per_video': 0,
            'average_engagement_rate': 0.0,
        })

    return {
        'period': {
            'from': date_from.date().isoformat(),
            'to': date_to.date().isoformat()
        },
        'memes': memes,
        'total_memes_used': len(memes),
    }


def get_meme_performance_paginated(
    db: Session,
    page: int = 1,
    limit: int = 20,
    sort_by: str = 'meme_name',
    sort_order: str = 'desc',
    search: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None
) -> Tuple[List[Dict], int]:
    """페이지네이션 밈 성과 조회. Returns (items, total_count)

    Note: 현재 Meme 테이블에 성과 지표(views, engagement_rate)가 없어
    meme_name 기준 정렬만 지원. 성과 지표 정렬은 PerformanceMetric join 필요.
    """

    query = db.query(Meme)

    if search:
        query = query.filter(Meme.meme_name.ilike(f"%{search}%"))

    total = query.count()

    # 정렬: 현재는 meme_name만 지원
    order_col = Meme.meme_name
    if sort_order == 'asc':
        query = query.order_by(order_col.asc())
    else:
        query = query.order_by(order_col.desc())

    offset = (page - 1) * limit
    memes = query.offset(offset).limit(limit).all()

    items = []
    for meme in memes:
        items.append({
            'meme_id': meme.meme_id,
            'meme_name': meme.meme_name,
            'category': meme.meme_type,
            'usage_count': 0,
            'total_views': 0,
            'average_views_per_video': 0,
            'average_engagement_rate': 0.0,
            'average_view_duration': 0.0,
            'top_performing_video': None
        })

    return items, total


def get_category_performance(
    db: Session,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None
) -> Dict[str, Any]:
    """카테고리별 성과 분석"""

    if not date_to:
        date_to = datetime.utcnow()
    if not date_from:
        date_from = date_to - timedelta(days=30)

    rows = db.query(
        AdRequest.item_category,
        func.count(Video.video_id).label('video_count'),
    ).join(Video, Video.ad_id == AdRequest.ad_id
    ).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
        AdRequest.item_category.isnot(None),
    ).group_by(AdRequest.item_category
    ).order_by(func.count(Video.video_id).desc()).all()

    categories = []
    for row in rows:
        categories.append({
            'category': row.item_category or 'unknown',
            'video_count': row.video_count,
            'total_views': 0,
            'average_engagement_rate': 0.0,
            'top_memes': [],
        })

    return {
        'period': {
            'from': date_from.date().isoformat(),
            'to': date_to.date().isoformat()
        },
        'categories': categories,
    }


def get_category_performance_paginated(
    db: Session,
    page: int = 1,
    limit: int = 20,
    sort_by: str = 'video_count',
    sort_order: str = 'desc',
    search: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None
) -> Tuple[List[Dict], int]:
    """페이지네이션 제품 카테고리 성과 조회. Returns (items, total_count)"""

    # Video JOIN AdRequest로 실제 생성된 영상만 카운트
    query = db.query(
        AdRequest.item_category,
        func.count(Video.video_id).label('video_count')
    ).join(Video, Video.ad_id == AdRequest.ad_id
    ).filter(AdRequest.item_category.isnot(None))

    if search:
        query = query.filter(AdRequest.item_category.ilike(f"%{search}%"))

    query = query.group_by(AdRequest.item_category)

    # 전체 카테고리 수
    total = query.count()

    # 정렬
    if sort_order == 'asc':
        query = query.order_by(func.count(Video.video_id).asc())
    else:
        query = query.order_by(func.count(Video.video_id).desc())

    offset = (page - 1) * limit
    categories = query.offset(offset).limit(limit).all()

    items = []
    for cat in categories:
        items.append({
            'category': cat.item_category or 'unknown',
            'video_count': cat.video_count,
            'total_views': 0,
            'average_engagement_rate': 0.0,
            'top_memes': []
        })

    return items, total


def get_trend_data(
    db: Session,
    date_from: datetime,
    date_to: datetime,
    granularity: str = 'day',
    metric: str = 'views'
) -> Dict[str, Any]:
    """시계열 성과 추이 — 일별 영상 생성 수 반환"""

    trunc_func = func.date_trunc(granularity, Video.created_at)
    rows = db.query(
        trunc_func.label('period'),
        func.count(Video.video_id).label('value'),
    ).filter(
        Video.created_at >= date_from,
        Video.created_at <= date_to,
    ).group_by('period').order_by('period').all()

    data_points = []
    for row in rows:
        data_points.append({
            'date': row.period.date().isoformat() if row.period else None,
            'value': row.value,
            'video_count': row.value,
        })

    values = [dp['value'] for dp in data_points] if data_points else [0]
    total = sum(values)
    average = round(total / len(values), 1) if values else 0

    peak_dp = max(data_points, key=lambda x: x['value']) if data_points else {'date': date_from.date().isoformat(), 'value': 0}
    lowest_dp = min(data_points, key=lambda x: x['value']) if data_points else {'date': date_from.date().isoformat(), 'value': 0}

    return {
        'period': {
            'from': date_from.date().isoformat(),
            'to': date_to.date().isoformat()
        },
        'granularity': granularity,
        'metric': metric,
        'data_points': data_points,
        'summary': {
            'total': total,
            'average': average,
            'peak': peak_dp,
            'lowest': lowest_dp,
        }
    }


def create_export_job(
    db: Session,
    report_type: str,
    date_from: str,
    date_to: str,
    format: str,
    include_details: bool,
    filters: Optional[Dict] = None
) -> Dict[str, Any]:
    """데이터 내보내기 작업 생성"""
    
    export_id = f"exp_{uuid.uuid4().hex[:12]}"
    estimated_completion = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    
    return {
        'export_id': export_id,
        'status': 'processing',
        'estimated_completion': estimated_completion,
        'message': '데이터 내보내기가 시작되었습니다'
    }


def get_export_status(db: Session, export_id: str) -> Optional[Dict[str, Any]]:
    """내보내기 상태 조회"""
    
    return {
        'export_id': export_id,
        'status': 'processing',
        'download_url': None,
        'file_size_mb': None,
        'expires_at': None,
        'created_at': datetime.utcnow().isoformat(),
        'completed_at': None
    }


def get_company_performance(
    db: Session,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    sort_by: str = 'total_views',
    limit: int = 20
) -> Dict[str, Any]:
    """회사별 성과 비교"""
    
    if not date_to:
        date_to = datetime.utcnow()
    if not date_from:
        date_from = date_to - timedelta(days=30)
    
    return {
        'period': {
            'from': date_from.date().isoformat(),
            'to': date_to.date().isoformat()
        },
        'companies': [],
        'total_companies': 0
    }
