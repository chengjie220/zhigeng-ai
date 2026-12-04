"""空库兜底：把随包发布的快照导回数据库。

云端容器的 SQLite 文件不进入版本库，容器重建后库是空的；
只靠启动后采集，用户会先看到一段时间「一条都没有」。这里在启动时把
`data/snapshot.json` 放回去，保证打开页面立刻有内容，之后定时采集继续增量更新。
"""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Notice, Source

# app/services/snapshot.py → 上三级才是 backend 根目录
SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "snapshot.json"


def _load() -> dict:
    if not SNAPSHOT.is_file():
        return {}
    try:
        return json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def restore_if_empty(db: Session) -> int:
    """库里没有通知且有快照时，把来源与通知导回去，返回导入条数。

    按 original_url 去重：已经采到的条目不会被覆盖，快照只补空缺。
    """
    existing = db.execute(select(func.count(Notice.id))).scalar_one()
    if existing:
        return 0

    payload = _load()
    notices = payload.get("notices") or []
    if not notices:
        return 0

    # 来源按 url 对齐：内置来源通常已由 seed 建好，这里只补缺
    url_to_id: dict[str, int] = {}
    for item in payload.get("sources") or []:
        url = item.get("url")
        if not url:
            continue
        source = db.execute(select(Source).where(Source.url == url)).scalar_one_or_none()
        if source is None:
            source = Source(
                name=(item.get("name") or url)[:128],
                url=url[:512],
                parser_key=item.get("parser_key") or "generic",
                content_types=(item.get("content_types") or "")[:128],
                enabled=bool(item.get("enabled", True)),
                is_custom=bool(item.get("is_custom", False)),
            )
            db.add(source)
            db.flush()
        url_to_id[url] = source.id
    db.commit()

    seen: set[str] = set()
    added = 0
    for item in notices:
        url = item.get("original_url")
        if not url or url in seen:
            continue
        seen.add(url)
        source_id = url_to_id.get(item.get("source_url", ""))
        if source_id is None:
            continue
        exists = db.execute(
            select(Notice.id).where(Notice.original_url == url)
        ).scalar_one_or_none()
        if exists:
            continue
        db.add(
            Notice(
                source_id=source_id,
                title=(item.get("title") or "（无标题）")[:512],
                original_url=url[:1024],
                published_at=item.get("published_at"),
                body_text=item.get("body_text") or "",
                content_hash=item.get("content_hash") or "",
                category=item.get("category"),
                summary=item.get("summary"),
                deadline_date=item.get("deadline_date"),
                deadline_time=item.get("deadline_time"),
                audience_json=item.get("audience_json"),
                requirements_json=item.get("requirements_json"),
                application_method=item.get("application_method"),
                evidence_json=item.get("evidence_json"),
                attachments_json=item.get("attachments_json"),
                extra_json=item.get("extra_json"),
                ai_status=item.get("ai_status") or "done",
            )
        )
        added += 1
    db.commit()
    if added:
        print(f"[snapshot] 空库恢复 {added} 条通知")
    return added
