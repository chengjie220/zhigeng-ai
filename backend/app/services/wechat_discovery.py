"""按公众号名 + 关键词，从公开搜索结果里发现该号的文章。

微信没有开放「公众号历史列表 / 新推文推送」接口，搜狗微信入口已失效，
第三方 RSS 桥需要微信登录授权。因此这里做的是**公开检索**：
  1. 主通道用百度移动版按「公众号名（+ 关键词）」搜，Bing RSS 只作兜底；
  2. 逐篇抓取正文，用页面里的 #js_name 校验公众号名，避免串号；
  3. 再用关键词过滤（人物报道始终放行），结果写入公众号账号源的清单。

这不是微信官方的实时订阅，只能发现已被搜索引擎公开收录的文章；
后台定时复查时会重跑这一步，所以新文章被收录后会自动进入系统。
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from datetime import date, timedelta
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx

from app.crawlers.wechat import WechatCrawler, is_wechat_article
from app.crawlers.wechat_account import load_accounts, save_accounts
from app.services.deduplicate import normalize_url
from app.services.wechat_catalog import load_catalog, upsert_account
from app.services.wechat_live import (
    live_blocked,
    remember_account,
    search_accounts,
    search_article_urls,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_WX_LINK = re.compile(r"https?://mp\.weixin\.qq\.com/s[^\s\"'<>]*")
_QUERY_TEMPLATES = (
    '"{name}" {keyword} mp.weixin.qq.com/s',
    '"{name}" {keyword} 公众号',
)
# 用户关键词之外始终收的一类内容：人物报道（保研经验、优秀学生、校友故事）。
# 订阅时勾的关键词多是「竞赛/公示」，若不额外放行，这个号的保研人物稿永远进不来。
_PERSON_CUE = re.compile(
    r"人物|专访|风采|榜样|标兵|先锋|优秀毕业生|保研|十佳大学生|优秀校友|成长故事|获得者"
)


def interest_hit(haystack: str, keywords: list[str]) -> str:
    """命中用户关键词就返回该关键词；否则看是否属于始终收的人物报道。"""
    for keyword in keywords:
        if keyword in haystack:
            return keyword
    found = _PERSON_CUE.search(haystack or "")
    return found.group(0) if found else ""

# 输入框候选来自 backend/data/wechat_catalog.json：种子目录 + 实时检索/验证自动扩充，
# 不再在代码里维护写死的推荐名单（见 app/services/wechat_catalog.py）。


def _decode_bing_link(link: str) -> str:
    """Bing 有时返回 /ck/a?u=a1<base64>，解出真实地址。"""
    parts = urlparse(link)
    if "bing.com" not in parts.netloc or "/ck/a" not in parts.path:
        return unquote(link)
    encoded = parse_qs(parts.query).get("u", [""])[0]
    if encoded.startswith("a1"):
        encoded = encoded[2:]
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        return base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
    except (binascii.Error, ValueError):
        return ""


def extract_wechat_urls(rss_xml: str) -> list[str]:
    """从 Bing RSS 的 link / description 中抽出公众号图文链接。"""
    urls: list[str] = []
    raw: list[str] = []
    try:
        items = ET.fromstring(rss_xml).findall(".//item")
    except ET.ParseError:
        items = []
    for item in items:
        raw.append((item.findtext("link") or "").strip())
        raw.append((item.findtext("description") or "").strip())
    # 有些结果不在标准字段里，整段扫一遍作为兜底
    raw.append(rss_xml)
    for text in raw:
        candidates = [text] + _WX_LINK.findall(text)
        for candidate in candidates:
            decoded = _decode_bing_link(candidate)
            for value in (candidate, decoded):
                if "mp.weixin.qq.com/s" not in value:
                    continue
                match = _WX_LINK.search(value)
                url = (match.group(0) if match else value).rstrip(".,);")
                if is_wechat_article(url):
                    urls.append(normalize_url(url))
    # 保序去重
    return list(dict.fromkeys(urls))


def _bing_rss(query: str) -> str:
    url = "https://www.bing.com/search?format=rss&q=" + quote(query)
    # 本机代理对部分站点返回 502，先直连，失败再跟随环境代理
    for trust_env in (False, True):
        try:
            resp = httpx.get(
                url,
                timeout=18,
                headers={"User-Agent": _UA},
                follow_redirects=True,
                trust_env=trust_env,
            )
            if resp.status_code == 200 and "<rss" in resp.text:
                return resp.text
        except Exception:  # noqa: BLE001 —— 搜索失败不算错误，继续下一轮
            continue
    return ""


def discover_articles(name: str, keywords: list[str], limit: int = 6) -> list[dict]:
    """返回候选文章：url / title / published_at / account / matched / known。"""
    name = (name or "").strip()
    if not name:
        return []
    keywords = [k.strip() for k in (keywords or []) if k.strip()][:4]
    entry = load_accounts().get(name, {})
    known_urls = {normalize_url(u) for u in entry.get("articles", [])}

    urls: list[str] = []
    # 主通道：百度移动版按账号名搜（Bing 已不索引公众号图文，只留作兜底）
    try:
        urls.extend(search_article_urls(name, keywords, limit=limit))
    except Exception:  # noqa: BLE001 —— 检索失败按「没找到」处理
        pass

    queries: list[str] = []
    for keyword in keywords or [""]:
        for template in _QUERY_TEMPLATES:
            queries.append(template.format(name=name, keyword=keyword).strip())
    for query in queries[:6]:
        if len(urls) >= limit * 2:
            break
        urls.extend(extract_wechat_urls(_bing_rss(query)))
    # 已收录文章始终保留，即使搜索引擎暂时摘掉了结果
    urls.extend(sorted(known_urls))
    urls = list(dict.fromkeys(urls))

    crawler = WechatCrawler()
    results: list[dict] = []
    for url in urls[: max(limit * 2, 8)]:
        if len(results) >= limit:
            break
        known = url in known_urls
        try:
            article = crawler.fetch_article(url)
        except Exception:  # noqa: BLE001 —— 单篇失败不影响其他候选
            continue
        account = (article.account or "").strip()
        if not known:
            # 校验公众号名，避免把同名关键词下的其他号文章收进来
            if not account or (name not in account and account not in name):
                continue
        haystack = f"{article.title}\n{article.body_text[:2000]}"
        matched = interest_hit(haystack, keywords)
        if keywords and not matched:
            continue
        results.append(
            {
                "url": url,
                "title": article.title,
                "published_at": article.published_at or "",
                "account": account,
                "matched": matched,
                "known": known,
            }
        )
    return results


def suggest_accounts(
    query: str,
    subscribed: Iterable[str] = (),
    limit: int = 20,
    live: bool = False,
) -> list[dict]:
    """公众号输入框候选。

    live=True 时先做一次实时联网检索（关键词 → 公众号图文 → 真实账号名），
    结果会写入目录；检索被限流或失败时自动退化为目录 + 已收录 + 已订阅。
    """
    q = (query or "").strip().casefold()
    catalog = load_catalog()
    known = load_accounts()
    subscribed_set = {s.strip().casefold() for s in subscribed if s and s.strip()}
    candidates: list[dict] = []
    seen: set[str] = set()

    def add(name: str, verified: bool, category: str, source: str, hint: str = "") -> None:
        key = name.casefold()
        if not name or key in seen:
            return
        if q and q not in key and q not in category.casefold():
            return
        seen.add(key)
        candidates.append(
            {
                "name": name,
                "verified": verified,
                "subscribed": key in subscribed_set,
                "category": category,
                "source": source,
                "hint": hint,
            }
        )

    if live and q:
        try:
            for hit in search_accounts(query, limit=6):
                add(hit["name"], True, hit.get("category") or "实时", "live", hit.get("hint", ""))
                try:
                    # 实时检索到的号写进目录，下次即使检索被限流也能给出候选
                    upsert_account(hit["name"], source="联网检索")
                except Exception:  # noqa: BLE001 —— 目录写入失败不影响本次候选
                    pass
        except Exception:  # noqa: BLE001 —— 联网失败不影响本地候选
            pass

    # 命中次数高的优先，目录会随真实检索不断扩充
    ordered = sorted(
        catalog.items(),
        key=lambda kv: (-int(kv[1].get("hits") or 0), kv[0]),
    )
    for name, meta in ordered:
        add(name.strip(), True, meta.get("category") or "已核实", "catalog")
    for name, entry in known.items():
        if not name or not name.strip():
            continue
        clean = name.strip()
        add(clean, bool(entry.get("articles")), "已收录", "crawled")
    for name in subscribed:
        if name and name.strip():
            add(name.strip(), True, "已订阅", "subscribed")
    return candidates[:limit]


def verify_account(name: str) -> dict:
    """添加前确认公众号存在：先查目录，再用公开检索实时交叉校验。"""
    account = (name or "").strip()
    result = {"name": account, "exists": False, "matched": "", "source": "", "reason": ""}
    if not account:
        result["reason"] = "请填写公众号名称"
        return result

    key = account.casefold()
    catalog = load_catalog()
    matched = next((n for n in catalog if n.strip().casefold() == key), "")
    if matched:
        result.update(exists=True, matched=matched, source="目录")
        return result

    known = load_accounts()
    matched = next(
        (n for n, entry in known.items() if n.strip().casefold() == key and entry.get("articles")),
        "",
    )
    if matched:
        result.update(exists=True, matched=matched, source="已收录")
        return result

    try:
        articles = discover_articles(account, [], limit=2)
    except Exception:  # noqa: BLE001 —— 搜索引擎失败时改用实时检索兜底
        articles = []

    for article in articles:
        actual = (article.get("account") or "").strip()
        if actual and (key in actual.casefold() or actual.casefold() in key):
            # 验证通过的号写进目录，下次直接从候选里出现，不用再联网碰运气
            try:
                remember_account(actual)
            except Exception:  # noqa: BLE001 —— 目录写入失败不影响本次结果
                pass
            result.update(exists=True, matched=actual, source="公开检索")
            return result

    # Bing 不返回公众号图文时，用实时检索再试一次
    try:
        hits = search_accounts(account, limit=5)
    except Exception:  # noqa: BLE001
        hits = []
    for hit in hits:
        actual = (hit.get("name") or "").strip()
        if actual and (key in actual.casefold() or actual.casefold() in key):
            if actual != account:
                try:
                    remember_account(actual)
                except Exception:  # noqa: BLE001
                    pass
            result.update(exists=True, matched=actual, source="实时检索")
            return result

    if live_blocked():
        result["reason"] = "检索接口正在限流，可粘贴该号任意一篇推文链接来确认"
        return result
    result["reason"] = "没检索到这个号，可粘贴该号的一篇推文链接再试"
    return result


def refresh_account(name: str, keywords: list[str]) -> tuple[list[str], list[dict]]:
    """复查一个公众号：发现新文章并写入清单，返回 (新增链接, 全部候选)。"""
    data = load_accounts()
    entry = data.setdefault(name, {"keywords": [], "articles": []})
    effective = [k.strip() for k in (keywords or entry.get("keywords") or []) if k.strip()]
    entry["keywords"] = effective
    found = discover_articles(name, effective)
    # 只收最近的文章：公众号历史旧文会被检索出来，全量入库会让信息流像是"去年的"
    try:
        max_age = max(1, int(os.getenv("WECHAT_MAX_AGE_DAYS", "180")))
    except ValueError:
        max_age = 180
    cutoff = date.today() - timedelta(days=max_age)
    fresh: list[dict] = []
    for item in found:
        published = (item.get("published_at") or "")[:10]
        try:
            if published and date.fromisoformat(published) < cutoff:
                continue
        except ValueError:
            pass
        fresh.append(item)
    # 新的排前面，避免旧文占满推送额度
    fresh.sort(key=lambda a: a.get("published_at") or "", reverse=True)
    found = fresh
    known = set(entry.get("articles", []))
    added: list[str] = []
    for item in found:
        url = item["url"]
        if url not in known:
            entry.setdefault("articles", []).append(url)
            known.add(url)
            added.append(url)
    data[name] = entry
    save_accounts(data)
    return added, found
