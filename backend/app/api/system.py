"""健康检查与手动触发同步。"""
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.sync import sync_all

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.post("/admin/sync")
def trigger_sync(db: Session = Depends(get_db)):
    """手动触发一次全量同步（演示用；生产环境由定时任务执行）。"""
    return {"results": sync_all(db)}


@router.post("/admin/reparse")
def reparse_notices(db: Session = Depends(get_db)):
    """按最新规则重跑抽取，只补「截止日为空」的通知。

    不调用 LLM（省钱且可重复），也不覆盖已有值——已经抽到的一律不动。
    用于规则改进后把存量数据补一遍，避免只有新抓的通知享受新规则。
    """
    import json

    from sqlalchemy import select

    from app.models import Notice
    from app.services.ai_client import _sanitize_deadline, rule_extract

    scanned = filled = 0
    samples: list[dict[str, Any]] = []
    for notice in db.execute(select(Notice)).scalars():
        scanned += 1
        if notice.deadline_date or not (notice.body_text or "").strip():
            continue
        parsed = _sanitize_deadline(
            rule_extract(notice.title or "", notice.body_text or "", notice.published_at),
            notice.published_at,
        )
        if not parsed.deadline_date:
            continue
        notice.deadline_date = parsed.deadline_date
        notice.deadline_time = parsed.deadline_time
        snippet = parsed.evidence.get("deadline_date")
        if snippet:
            try:
                evidence = json.loads(notice.evidence_json or "{}")
            except json.JSONDecodeError:
                evidence = {}
            evidence["deadline_date"] = snippet
            notice.evidence_json = json.dumps(evidence, ensure_ascii=False)
        filled += 1
        if len(samples) < 8:
            samples.append(
                {
                    "id": notice.id,
                    "deadline": notice.deadline_date,
                    "title": (notice.title or "")[:32],
                }
            )
    db.commit()
    return {"scanned": scanned, "filled": filled, "samples": samples}
