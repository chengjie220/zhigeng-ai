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
    """按最新规则重跑抽取，补「截止日为空」和「关键信息为空」的通知。

    不调用 LLM（省钱且可重复），也不覆盖已有值——已经抽到的一律不动。
    用于规则改进后把存量数据补一遍，避免只有新抓的通知享受新规则。
    """
    import json

    from sqlalchemy import select

    from app.models import Notice
    from app.services.ai_client import _sanitize_deadline, rule_extract

    scanned = filled = enriched = 0
    samples: list[dict[str, Any]] = []
    for notice in db.execute(select(Notice)).scalars():
        scanned += 1
        if not (notice.body_text or "").strip():
            continue
        parsed = _sanitize_deadline(
            rule_extract(notice.title or "", notice.body_text or "", notice.published_at),
            notice.published_at,
        )
        if not notice.deadline_date and parsed.deadline_date:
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
        # 关键信息：只补空缺的键，不动已有值
        try:
            extra = json.loads(notice.extra_json or "{}")
        except json.JSONDecodeError:
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        added = 0
        for key, value in parsed.extra.items():
            if key in extra or len(extra) >= 14:
                continue
            extra[key] = value
            added += 1
        if added:
            notice.extra_json = json.dumps(extra, ensure_ascii=False)
            enriched += 1
    db.commit()
    return {"scanned": scanned, "filled": filled, "enriched": enriched, "samples": samples}


@router.post("/admin/refetch")
def refetch_bodies(limit: int = 40, db: Session = Depends(get_db)):
    """按当前清洗规则重抓正文，再用规则重跑抽取（仍不调用 LLM）。

    为什么需要这一步：正文清洗把被 <span> 切碎的文字按碎片换行，随后又被
    「短行即噪声」的过滤丢掉，库里存的正文本身是残缺的（「报名时间：202」之后
    整段日期没了）。这种残缺只重跑规则救不回来，必须重新抓一次页面。
    """
    import json
    import re

    from sqlalchemy import select

    from app.crawlers.base import get_crawler
    from app.models import Notice, Source
    from app.services.ai_client import _sanitize_deadline, rule_extract
    from app.services.deduplicate import content_hash

    sources = {s.id: s for s in db.execute(select(Source)).scalars()}
    refreshed = filled = enriched = reworked = failed = 0
    samples: list[dict[str, Any]] = []
    for notice in db.execute(select(Notice).order_by(Notice.id)).scalars():
        if refreshed >= limit:
            break
        source = sources.get(notice.source_id)
        url = (notice.original_url or "").strip()
        if source is None or not url.startswith(("http://", "https://")):
            continue
        try:
            crawler = get_crawler(source.parser_key or "generic")
            article = crawler.fetch_article(url)
        except Exception:  # noqa: BLE001 —— 单篇失败不影响其余
            failed += 1
            continue
        body = (article.body_text or "").strip()
        old = (notice.body_text or "").strip()
        if len(re.sub(r"\s+", "", body)) < len(re.sub(r"\s+", "", old)):
            continue  # 新正文更短，可能容器没命中，保留旧的
        body_changed = bool(body) and body != old
        if body_changed:
            notice.body_text = body
            notice.content_hash = content_hash(body)
            refreshed += 1
        parsed = _sanitize_deadline(
            rule_extract(notice.title or article.title, notice.body_text or "", notice.published_at),
            notice.published_at,
        )
        if not notice.deadline_date and parsed.deadline_date:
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
            if len(samples) < 10:
                samples.append(
                    {
                        "id": notice.id,
                        "deadline": notice.deadline_date,
                        "title": (notice.title or "")[:30],
                    }
                )
        # 摘要/受众/材料都按正文生成，规则改了就要跟着重算——否则详情页会
        # 出现「正文里已经没有那句话了，摘要还留着」的自相矛盾。
        before = (
            notice.summary,
            notice.audience_json,
            notice.requirements_json,
            notice.application_method,
        )
        notice.summary = parsed.summary or notice.summary
        notice.audience_json = json.dumps(parsed.audience, ensure_ascii=False)
        notice.requirements_json = json.dumps(parsed.requirements, ensure_ascii=False)
        notice.application_method = parsed.application_method
        if before != (
            notice.summary,
            notice.audience_json,
            notice.requirements_json,
            notice.application_method,
        ):
            reworked += 1
        try:
            extra = json.loads(notice.extra_json or "{}")
        except json.JSONDecodeError:
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        added = 0
        for key, value in parsed.extra.items():
            if key in extra or len(extra) >= 14:
                continue
            extra[key] = value
            added += 1
        if added:
            notice.extra_json = json.dumps(extra, ensure_ascii=False)
            enriched += 1
        db.commit()
    db.commit()
    return {
        "refreshed": refreshed,
        "filled": filled,
        "enriched": enriched,
        "reworked": reworked,
        "failed": failed,
        "samples": samples,
    }
