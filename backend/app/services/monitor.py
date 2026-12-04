"""公众号账号源定时复查：发现新推文 → 入库 → 写站内推送事件。"""
from __future__ import annotations

import os
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notice, PushEvent, Source
from app.services.sync import sync_source

# 只有这个天数内发布的文章才算「新推文」，避免把公众号的历史旧文当新消息推
DEFAULT_PUSH_MAX_AGE_DAYS = 14


def _push_max_age_days() -> int:
    try:
        return max(1, int(os.getenv("WECHAT_PUSH_MAX_AGE_DAYS", str(DEFAULT_PUSH_MAX_AGE_DAYS))))
    except ValueError:
        return DEFAULT_PUSH_MAX_AGE_DAYS


def _is_recent(published_at: str | None, days: int) -> bool:
    """没有日期时按新文处理；有日期则只认最近 days 天。"""
    if not published_at:
        return True
    try:
        day = date.fromisoformat(published_at[:10])
    except ValueError:
        return True
    return day >= date.today() - timedelta(days=days)


def check_accounts(db: Session) -> dict:
    """复查所有开启监测的公众号源，返回检查数量与新推文数量。"""
    sources = db.execute(
        select(Source).where(
            Source.parser_key == "wechat_account",
            Source.enabled.is_(True),
            Source.monitor.is_(True),
        )
    ).scalars().all()

    checked = 0
    new = 0
    skipped = 0
    names: list[str] = []
    max_age = _push_max_age_days()
    for source in sources:
        checked += 1
        names.append(source.name)
        before = set(
            db.execute(
                select(Notice.id).where(Notice.source_id == source.id)
            ).scalars().all()
        )
        try:
            sync_source(db, source)
        except Exception as exc:  # noqa: BLE001 —— 单个号失败不影响其他号
            print(f"[wechat-monitor] {source.name}: {exc}")
            db.rollback()
            continue
        after = db.execute(
            select(Notice).where(Notice.source_id == source.id)
        ).scalars().all()
        for notice in after:
            if notice.id in before:
                continue
            # 历史文章照样入库，但不推成「新推文」，否则铃铛里全是去年的旧文
            if not _is_recent(notice.published_at, max_age):
                skipped += 1
                continue
            db.add(
                PushEvent(
                    source_id=source.id,
                    notice_id=notice.id,
                    title=notice.title,
                    category=notice.category or "",
                    message=f"{source.name} 发布了新推文",
                )
            )
            new += 1
        db.commit()
    return {"checked": checked, "new": new, "skipped": skipped, "sources": names}
