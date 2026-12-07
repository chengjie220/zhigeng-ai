"""信息源查询、探测、添加与移除 API。"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from urllib.parse import urlparse

from app.crawlers.wechat import is_wechat_article
from app.database import get_db
from app.models import Notice, Source
from app.schemas import SourceCreateRequest, SourceItem, SourceProbeResult
from app.services.source_discovery import probe_url

router = APIRouter()

# 库里存的是 naive UTC，直接格式化会让用户看到早 8 小时的时间（以为是上午采的）
CST = timezone(timedelta(hours=8))


def _fmt_sync_time(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M")


def _to_item(s: Source, notice_count: int = 0) -> SourceItem:
    return SourceItem(
        id=s.id,
        name=s.name,
        url=s.url,
        content_types=s.content_types or "",
        last_synced_at=_fmt_sync_time(s.last_synced_at),
        enabled=s.enabled,
        is_custom=bool(s.is_custom),
        notice_count=notice_count,
    )


@router.get("/sources", response_model=list[SourceItem])
def list_sources(db: Session = Depends(get_db)):
    sources = db.execute(select(Source).order_by(Source.id)).scalars().all()
    # 一次分组统计各来源的通知数：卡片上要显示「N 条」，删除确认也要用到
    counts = dict(
        db.execute(
            select(Notice.source_id, func.count(Notice.id)).group_by(Notice.source_id)
        ).all()
    )
    return [_to_item(s, counts.get(s.id, 0)) for s in sources]


@router.get("/sources/probe", response_model=SourceProbeResult)
def probe_source(url: str):
    """探测网址是否像通知列表页，给添加决策提供依据。"""
    return SourceProbeResult(**probe_url(url))


@router.post("/sources", response_model=SourceItem, status_code=201)
def create_source(payload: SourceCreateRequest, db: Session = Depends(get_db)):
    """添加信息源：按网址收录一个通知列表页或单篇公告。"""
    name, url = payload.name.strip(), payload.url.strip()

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="网址必须以 http:// 或 https:// 开头")
    if not name:
        raise HTTPException(status_code=400, detail="请填写信息源名称")

    existing = db.execute(select(Source).where(Source.url == url)).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="该网址已在信息源列表中")

    # 公众号图文链接走单篇适配器，不能当列表页用通用抓取
    wechat_article = is_wechat_article(url)
    parser_key = "wechat" if wechat_article else "generic"
    default_content_types = "微信公众号文章" if wechat_article else "自定义来源"
    source = Source(
        name=name[:128],
        url=url[:512],
        parser_key=parser_key,
        content_types=(payload.content_types or default_content_types)[:128],
        enabled=True,
        is_custom=True,
        monitor=False,
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return _to_item(source)


@router.delete("/sources/{source_id}")
def delete_source(source_id: int, db: Session = Depends(get_db)):
    """移除信息源，连同它已采集的通知一起删掉。

    只删来源不删通知的话，列表里会留下永远不再更新的孤儿通知，
    点进详情还可能打不开原文，所以这里按「来源 + 通知」整体删除，
    并把实际删掉的条数返回给前端做提示。
    """
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="信息源不存在")

    name = source.name
    removed = db.execute(
        select(func.count(Notice.id)).where(Notice.source_id == source_id)
    ).scalar_one()
    db.execute(delete(Notice).where(Notice.source_id == source_id))
    db.delete(source)
    db.commit()
    return {"deleted": True, "id": source_id, "name": name, "notices": removed}


@router.post("/sources/{source_id}/sync")
def sync_single_source(
    source_id: int, max_articles: int = 30, db: Session = Depends(get_db)
):
    """立即同步单个信息源，不用等下一轮定时任务。

    max_articles 供「刚加完来源」时先抓最近十几条，让用户几秒内看到内容；
    剩余条目与后续更新交给定时同步补齐。
    """
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="信息源不存在")
    # 延迟导入，避免 API 与同步编排互相引用
    from app.services.sync import sync_source

    return sync_source(db, source, max_articles=max(1, min(int(max_articles), 50)))
