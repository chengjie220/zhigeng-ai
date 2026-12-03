"""站内推送：前端铃铛轮询、标记已读、手动触发一次公众号复查。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PushEvent
from app.schemas import PushCheckResult, PushEventItem
from app.services.monitor import check_accounts

router = APIRouter()


class ReadRequest(BaseModel):
    ids: list[int] | None = None


def _to_item(event: PushEvent) -> PushEventItem:
    return PushEventItem(
        id=event.id,
        notice_id=event.notice_id,
        source_id=event.source_id,
        title=event.title,
        category=event.category or "",
        message=event.message or "",
        created_at=event.created_at.strftime("%m-%d %H:%M"),
        is_read=bool(event.is_read),
    )


@router.get("/pushes", response_model=list[PushEventItem])
def list_pushes(limit: int = 30, db: Session = Depends(get_db)):
    events = db.execute(
        select(PushEvent).order_by(PushEvent.is_read, PushEvent.id.desc()).limit(min(limit, 100))
    ).scalars().all()
    return [_to_item(e) for e in events]


@router.post("/pushes/read", response_model=dict)
def mark_read(payload: ReadRequest, db: Session = Depends(get_db)):
    query = select(PushEvent).where(PushEvent.is_read.is_(False))
    if payload.ids:
        query = query.where(PushEvent.id.in_(payload.ids))
    for event in db.execute(query).scalars().all():
        event.is_read = True
    db.commit()
    return {"ok": True}


@router.post("/pushes/check", response_model=PushCheckResult)
def check_now(db: Session = Depends(get_db)):
    """手动触发一次公众号复查，方便演示「实时监测」。"""
    return PushCheckResult(**check_accounts(db))
