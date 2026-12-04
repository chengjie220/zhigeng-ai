"""信息源查询、发现、添加与移除 API。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from urllib.parse import urlparse

from app.crawlers.wechat import is_wechat_article
from app.crawlers.wechat_account import (
    account_name_from,
    account_url,
    load_accounts,
    save_accounts,
)
from app.database import get_db
from app.models import Notice, Source
from app.schemas import (
    SourceArticlesRequest,
    SourceCreateRequest,
    SourceItem,
    SourceProbeResult,
    SourceSearchResult,
    WechatAccountCheckResult,
    WechatAccountSuggestion,
    WechatArticleCandidate,
    WechatDiscoverResult,
    WechatResolveResult,
)
from app.services.source_discovery import probe_url, search_sites
from app.services.wechat_discovery import (
    discover_articles,
    suggest_accounts,
    verify_account,
)
from app.services.wechat_live import remember_account, resolve_article

router = APIRouter()


def _to_item(s: Source, notice_count: int = 0) -> SourceItem:
    return SourceItem(
        id=s.id,
        name=s.name,
        url=s.url,
        content_types=s.content_types or "",
        last_synced_at=s.last_synced_at.strftime("%Y-%m-%d %H:%M") if s.last_synced_at else None,
        enabled=s.enabled,
        is_custom=bool(s.is_custom),
        monitor=bool(s.monitor),
        notice_count=notice_count,
        keywords=(
            load_accounts().get(account_name_from(s.url), {}).get("keywords", [])
            if s.parser_key == "wechat_account"
            else []
        ),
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


@router.get("/sources/search", response_model=list[SourceSearchResult])
def search_source_candidates(q: str):
    """像搜索引擎一样按关键词找校园网站候选（只读，不写入数据库）。"""
    if not q or not q.strip():
        return []
    return [SourceSearchResult(**item) for item in search_sites(q)]


@router.get("/sources/probe", response_model=SourceProbeResult)
def probe_source(url: str):
    """探测网址是否像通知列表页，给添加决策提供依据。"""
    return SourceProbeResult(**probe_url(url))


@router.get("/sources/wechat/suggest", response_model=list[WechatAccountSuggestion])
def suggest_wechat_accounts(q: str = "", live: bool = False, db: Session = Depends(get_db)):
    """公众号输入框候选；live=true 时先实时联网检索关键词相关的公众号。"""
    subscribed = [
        account_name_from(s.url)
        for s in db.execute(
            select(Source).where(Source.parser_key == "wechat_account")
        ).scalars().all()
    ]
    return [
        WechatAccountSuggestion(**item)
        for item in suggest_accounts(q, subscribed, live=live)
    ]


@router.get("/sources/wechat/check", response_model=WechatAccountCheckResult)
def check_wechat_account(name: str):
    """添加前确认公众号是否存在，避免订阅拼错或不存在的名字。"""
    return WechatAccountCheckResult(**verify_account(name))


@router.get("/sources/wechat/resolve", response_model=WechatResolveResult)
def resolve_wechat_url(url: str):
    """粘贴该号任意一篇推文链接，实时读出真实公众号名（不依赖搜索引擎）。"""
    return WechatResolveResult(**resolve_article(url))


@router.get("/sources/wechat/discover", response_model=WechatDiscoverResult)
def discover_wechat_account(name: str, keywords: str = ""):
    """按公众号名 + 关键词公开检索文章（只读，不写数据库）。"""
    account = (name or "").strip()
    if not account:
        raise HTTPException(status_code=400, detail="请填写公众号名称")
    words = [k.strip() for k in keywords.replace("，", ",").split(",") if k.strip()]
    try:
        articles = discover_articles(account, words)
    except Exception as exc:  # noqa: BLE001
        return WechatDiscoverResult(
            account=account,
            keywords=words,
            ok=False,
            reason=f"检索失败：{exc}"[:200],
        )
    return WechatDiscoverResult(
        account=account,
        keywords=words,
        ok=True,
        reason=(
            f"公开检索到 {len(articles)} 篇匹配文章。微信不开放历史列表，"
            "后台会定时复查新收录的推文。"
        ),
        articles=[WechatArticleCandidate(**a) for a in articles],
    )


@router.post("/sources", response_model=SourceItem, status_code=201)
def create_source(payload: SourceCreateRequest, db: Session = Depends(get_db)):
    """添加信息源：普通网站按网址，公众号按名称 + 关键词订阅。"""
    name, url = payload.name.strip(), payload.url.strip()
    account = (payload.account_name or "").strip() or account_name_from(url)

    if account:
        # 公众号订阅模式：不用填单篇文章链接，但必须先确认账号存在
        if not payload.verified:
            checked = verify_account(account)
            if not checked["exists"]:
                raise HTTPException(
                    status_code=400,
                    detail=checked["reason"] or "未核实到这个公众号",
                )
        name = name or account
        keywords = [k.strip() for k in payload.keywords if k and k.strip()]
        account_link = account_url(account)
        existing = db.execute(
            select(Source).where(Source.url == account_link)
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="该公众号已在信息源列表中")
        accounts = load_accounts()
        entry = accounts.setdefault(account, {"articles": [], "keywords": []})
        entry["keywords"] = keywords
        # 粘贴链接添加时，把这篇推文作为该号的第一篇文章，订阅后立刻有内容
        seed = (payload.seed_url or "").strip()
        if seed and is_wechat_article(seed):
            entry["articles"] = [seed] + [
                u for u in entry.get("articles", []) if u != seed
            ]
        accounts[account] = entry
        save_accounts(accounts)
        # 订阅成功的号写进目录，后续输入框直接作为候选出现
        try:
            remember_account(account)
        except Exception:  # noqa: BLE001 —— 目录写入失败不影响订阅
            pass
        source = Source(
            name=name[:128],
            url=account_link[:512],
            parser_key="wechat_account",
            content_types=(payload.content_types or "公众号 · 定时复查新推文")[:128],
            enabled=True,
            is_custom=True,
            monitor=payload.monitor,
        )
        db.add(source)
        db.commit()
        db.refresh(source)
        return _to_item(source)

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
        monitor=payload.monitor,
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
    is_wechat_account = source.parser_key == "wechat_account"
    account = account_name_from(source.url) if is_wechat_account else ""

    removed = db.execute(
        select(func.count(Notice.id)).where(Notice.source_id == source_id)
    ).scalar_one()
    db.execute(delete(Notice).where(Notice.source_id == source_id))
    db.delete(source)
    db.commit()

    # 公众号还要从账号清单里摘掉，否则候选列表 / 定时复查仍会带上它
    if account:
        accounts = load_accounts()
        if account in accounts:
            accounts.pop(account)
            save_accounts(accounts)

    return {"deleted": True, "id": source_id, "name": name, "notices": removed}


@router.post("/sources/{source_id}/sync")
def sync_single_source(source_id: int, db: Session = Depends(get_db)):
    """立即同步单个信息源：刚添加的公众号不用等下一轮定时任务。"""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="信息源不存在")
    # 延迟导入，避免 API 与同步编排互相引用
    from app.services.sync import sync_source

    return sync_source(db, source)


@router.post("/sources/{source_id}/articles")
def add_source_articles(
    source_id: int, payload: SourceArticlesRequest, db: Session = Depends(get_db)
):
    """给公众号订阅补录文章链接。

    微信不开放公众号历史列表，公开检索又常被限流，所以「自动发现」只能捞到零星几篇；
    用户从微信里复制几篇推文链接进来，是最确定的一条路。
    """
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="信息源不存在")
    account = account_name_from(source.url)
    if not account:
        raise HTTPException(status_code=400, detail="只有公众号订阅可以补录文章")

    urls: list[str] = []
    for raw in payload.urls:
        url = (raw or "").strip()
        if not url:
            continue
        if not is_wechat_article(url):
            raise HTTPException(status_code=400, detail=f"不是公众号文章链接：{url[:60]}")
        if url not in urls:
            urls.append(url)
    if not urls:
        raise HTTPException(status_code=400, detail="没有可导入的文章链接")

    accounts = load_accounts()
    entry = accounts.setdefault(account, {"articles": [], "keywords": []})
    fresh = [u for u in urls if u not in entry.get("articles", [])]
    entry["articles"] = fresh + list(entry.get("articles", []))
    accounts[account] = entry
    save_accounts(accounts)

    from app.services.sync import sync_source

    stats = sync_source(db, source)
    return {"accepted": len(urls), "queued": len(fresh), **stats}
