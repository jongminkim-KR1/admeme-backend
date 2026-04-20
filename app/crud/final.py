"""
영상 다운로드 및 승인 관련 CRUD 로직
"""
from sqlalchemy.orm import Session
from datetime import datetime
from typing import Optional, Dict

from app.models.video import Video
from app.models.ad_request import AdRequest


def get_video_by_id(db: Session, video_id: int) -> Optional[Video]:
    """영상 조회"""
    return db.query(Video).filter(Video.video_id == video_id).first()


def get_video_with_ad_info(db: Session, video_id: int) -> Optional[Dict]:
    """영상과 광고 요청 정보 함께 조회"""
    video = get_video_by_id(db, video_id)
    if not video:
        return None
    
    ad_request = None
    if video.ad_id:
        ad_request = db.query(AdRequest).filter(AdRequest.ad_id == video.ad_id).first()
    
    return {
        'video': video,
        'ad_request': ad_request
    }


def get_video_for_download(db: Session, video_id: int) -> Optional[Video]:
    """다운로드용 영상 조회"""
    return get_video_by_id(db, video_id)


def get_video_for_approval(db: Session, video_id: int) -> Optional[Video]:
    """승인용 영상 조회"""
    return get_video_by_id(db, video_id)


def approve_video(
    db: Session,
    video_id: int,
    approved_by: int,
    feedback: Optional[str] = None
) -> Optional[Video]:
    """영상 승인 (클라이언트)"""
    video = get_video_by_id(db, video_id)
    if not video:
        return None
    
    video.status = 'client_approved'
    video.updated_at = datetime.utcnow()
    
    # TODO: feedback 저장 로직 추가
    
    db.commit()
    db.refresh(video)
    
    print(f"영상 승인: video_id={video_id}, approved_by={approved_by}")
    return video


def reject_video(
    db: Session,
    video_id: int,
    rejected_by: int,
    rejection_reason: str,
    feedback: Optional[str] = None
) -> Optional[Video]:
    """영상 거부 (클라이언트)"""
    video = get_video_by_id(db, video_id)
    if not video:
        return None
    
    video.status = 'client_rejected'
    video.rejection_reason = rejection_reason
    video.rejected_by_account_id = rejected_by
    video.rejected_at = datetime.utcnow()
    video.updated_at = datetime.utcnow()
    
    # TODO: feedback 저장 로직 추가
    
    db.commit()
    db.refresh(video)
    
    print(f"영상 거부: video_id={video_id}, rejected_by={rejected_by}")
    return video
