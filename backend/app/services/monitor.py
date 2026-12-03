"""公众号账号源定时复查：发现新推文 → 入库 → 写站内推送事件。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notice, PushEvent, Source
from app.services.sync import sync_source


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
    names: list[str] = []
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
    return {"checked": checked, "new": new, "sources": names}
