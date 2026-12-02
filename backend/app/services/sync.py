"""同步编排：采集 → 去重 → 入库 → AI/规则解析。"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawlers.base import get_crawler
from app.models import AiRun, CrawlRun, Notice, NoticeVersion, Source
from app.services.ai_client import parse_notice
from app.services.attachment_text import read_attachment_text
from app.services.deduplicate import content_hash, normalize_url
from app.services.reclassify import fix_invalid_deadlines, reclassify_notices

# 附件兜底：正文太短或截止日期没抽到时，去读一次附件正文再抽
ATTACHMENT_BODY_MIN = 80  # 正文短于这个长度就算「正文为空/不全」
ATTACHMENT_BUDGET = 3  # 每个来源每轮最多读 3 个附件，避免同步被下载拖慢
ATTACHMENT_MARK = "【附件内容】"


def _dump(value) -> str | None:
    return json.dumps(value, ensure_ascii=False) if value else None


def _needs_attachment(body: str, parsed) -> bool:
    """正文为空，或最有价值的截止日期没抽到，就值得去附件里找一次。"""
    if len((body or "").strip()) < ATTACHMENT_BODY_MIN:
        return True
    return parsed is not None and parsed.deadline_date is None


def _attachment_text(article) -> str:
    """按顺序尝试附件，拿到第一份有文字的正文就返回。"""
    for item in (article.attachments or [])[:2]:
        url = str(item.get("url") or "")
        if not url.startswith(("http://", "https://")):
            continue
        result = read_attachment_text(url, str(item.get("name") or "附件"))
        content = (result.get("content") or "").strip()
        if content:
            return content
    return ""


def _parse_article(article, title: str, published_at: str | None, source_name: str, budget: dict):
    """解析通知；正文不足且附件可读时，把附件正文并入后再抽一次。

    返回 (入库用的正文, 解析结果)。正文里会标出「【附件内容】」分隔，
    这样字段证据与详情页展示指向同一份文本，回文校验不会失效。
    """
    body = article.body_text or ""
    result = parse_notice(title, body, published_at, source_name)
    if budget["left"] <= 0 or not _needs_attachment(body, result.parsed):
        return body, result
    if not article.attachments:
        return body, result

    budget["left"] -= 1
    attachment = _attachment_text(article)
    if not attachment:
        return body, result

    merged = (
        f"{body}\n\n{ATTACHMENT_MARK}\n{attachment}"
        if body.strip()
        else f"{ATTACHMENT_MARK}\n{attachment}"
    )
    return merged, parse_notice(title, merged, published_at, source_name)


def apply_parsed(notice: Notice, parsed, db: Session, model: str, status: str, duration_ms: int, error: str | None) -> None:
    notice.category = parsed.category
    notice.summary = parsed.summary
    notice.deadline_date = parsed.deadline_date
    notice.deadline_time = parsed.deadline_time
    notice.audience_json = _dump(parsed.audience)
    notice.requirements_json = _dump(parsed.requirements)
    notice.application_method = parsed.application_method
    notice.evidence_json = _dump(parsed.evidence)
    notice.extra_json = _dump(getattr(parsed, "extra", None))
    notice.ai_status = "done" if status == "ok" else "failed"
    notice.updated_at = datetime.now(timezone.utc)
    db.add(
        AiRun(
            notice_id=notice.id,
            model=model,
            status=status,
            duration_ms=duration_ms,
            error=error,
        )
    )


def sync_source(db: Session, source: Source, max_articles: int = 30) -> dict:
    """同步单个来源。返回统计；异常记入 crawl_runs，保留已有数据。"""
    run = CrawlRun(source_id=source.id, status="running")
    db.add(run)
    db.commit()

    stats = {"found": 0, "added": 0, "updated": 0, "error": None}
    budget = {"left": ATTACHMENT_BUDGET}
    try:
        crawler = get_crawler(source.parser_key)
        # 自定义来源的列表地址来自数据库，不写死在适配器里
        if hasattr(crawler, "configure"):
            crawler.configure(source.url)
        entries = crawler.fetch_list()
        stats["found"] = len(entries)

        for entry in entries[:max_articles]:
            url = normalize_url(entry.url)
            existing = db.execute(
                select(Notice).where(Notice.original_url == url)
            ).scalar_one_or_none()

            article = crawler.fetch_article(entry.url)
            article_body = article.body_text or ""
            # 哈希只算网页正文：附件正文会变，拿它算哈希会让每次同步都误判「内容已更新」
            new_hash = content_hash(article_body)

            if existing is None:
                title = article.title or entry.title
                published_at = article.published_at or entry.published_at
                body, result = _parse_article(article, title, published_at, source.name, budget)
                notice = Notice(
                    source_id=source.id,
                    title=title,
                    original_url=url,
                    published_at=published_at,
                    body_text=body,
                    content_hash=new_hash,
                    attachments_json=_dump(article.attachments),
                    ai_status="pending",
                )
                db.add(notice)
                db.flush()
                db.add(NoticeVersion(notice_id=notice.id, content_hash=notice.content_hash))
                apply_parsed(
                    notice, result.parsed, db, result.model, result.status,
                    result.duration_ms, result.error,
                )
                stats["added"] += 1
            elif new_hash != existing.content_hash:
                # 内容哈希变化才重新抓取解析
                existing.title = article.title or existing.title
                existing.published_at = article.published_at or existing.published_at
                existing.attachments_json = _dump(article.attachments)
                body, result = _parse_article(
                    article, existing.title, existing.published_at, source.name, budget
                )
                existing.body_text = body
                existing.content_hash = new_hash
                db.add(NoticeVersion(notice_id=existing.id, content_hash=new_hash))
                apply_parsed(
                    existing, result.parsed, db, result.model, result.status,
                    result.duration_ms, result.error,
                )
                stats["updated"] += 1

        source.last_synced_at = datetime.now(timezone.utc)
        run.status = "ok"
    except Exception as exc:  # noqa: BLE001 —— 单来源失败不影响其他来源与已有数据
        db.rollback()
        run = db.get(CrawlRun, run.id)
        run.status = "failed"
        run.error = str(exc)[:500]
        stats["error"] = str(exc)[:500]

    run.found = stats["found"]
    run.added = stats["added"]
    db.commit()
    return stats


def sync_all(db: Session, max_articles: int = 30) -> list[dict]:
    """先按当前规则纠正历史分类，再逐来源同步。"""
    results: list[dict] = []

    # 分类纠正是锦上添花：它失败不能让整轮采集停摆。
    # 之前这里没有保护，一旦 reclassify 抛异常，/admin/sync 直接 500，
    # 定时同步也会每轮都失败，新来源永远采不到数据。
    try:
        corrected = reclassify_notices(db)
        results.append({"source": "reclassify", **corrected})
    except Exception as exc:  # noqa: BLE001 —— 单独兜住，回滚后继续采集
        db.rollback()
        results.append(
            {"source": "reclassify", "changed": 0, "items": [], "error": str(exc)[:300]}
        )

    # 截止早于发布的记录必是抽取误判，顺手清掉，同样不能拖垮采集
    try:
        cleaned = fix_invalid_deadlines(db)
        results.append({"source": "deadline-guard", **cleaned})
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        results.append(
            {"source": "deadline-guard", "fixed": 0, "items": [], "error": str(exc)[:300]}
        )

    for source in db.execute(select(Source).where(Source.enabled.is_(True))).scalars():
        stats = sync_source(db, source, max_articles=max_articles)
        results.append({"source": source.name, **stats})
    return results
