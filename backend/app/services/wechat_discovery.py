"""按公众号名 + 关键词，从公开搜索结果里发现该号的文章。

微信没有开放「公众号历史列表 / 新推文推送」接口，搜狗微信入口已失效，
第三方 RSS 桥需要微信登录授权。因此这里做的是**公开检索**：
  1. 用「公众号名 + 关键词」查 Bing RSS，拿到 mp.weixin.qq.com 图文链接；
  2. 逐篇抓取正文，用页面里的 #js_name 校验公众号名，避免串号；
  3. 再用关键词过滤，结果写入公众号账号源的清单。

这不是微信官方的实时订阅，只能发现已被搜索引擎公开收录的文章；
后台定时复查时会重跑这一步，所以新文章被收录后会自动进入系统。
"""
from __future__ import annotations

import base64
import binascii
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx

from app.crawlers.wechat import WechatCrawler, is_wechat_article
from app.crawlers.wechat_account import load_accounts, save_accounts
from app.services.deduplicate import normalize_url

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_WX_LINK = re.compile(r"https?://mp\.weixin\.qq\.com/s[^\s\"'<>]*")
_QUERY_TEMPLATES = (
    '"{name}" {keyword} mp.weixin.qq.com/s',
    '"{name}" {keyword} 公众号',
)

# 输入框推荐名单：只放已公开可核实的账号，不凭空生成候选。
# (公众号名, 类别) —— 类别仅用于输入框候选展示，不参与订阅逻辑。
RECOMMENDED_ACCOUNTS: tuple[tuple[str, str], ...] = (
    ("成都大学", "校园"),
    ("成都大学财务处", "校园"),
    ("成大球知道", "校园"),
    ("cdu学长科创工作室", "校园"),
    ("学信网", "升学考研"),
    ("研招网资讯", "升学考研"),
    ("四川省教育考试院", "升学考试"),
    ("四川教育发布", "教育政策"),
    ("四川人社", "考公考编"),
    ("成都发布", "就业招聘"),
    ("金牛人社", "就业招聘"),
    ("电子商务三创赛", "竞赛"),
    ("青知活动", "竞赛"),
)
RECOMMENDED_NAMES: tuple[str, ...] = tuple(name for name, _ in RECOMMENDED_ACCOUNTS)
RECOMMENDED_CATEGORY: dict[str, str] = dict(RECOMMENDED_ACCOUNTS)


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

    queries: list[str] = []
    for keyword in keywords or [""]:
        for template in _QUERY_TEMPLATES:
            queries.append(template.format(name=name, keyword=keyword).strip())
    urls: list[str] = []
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
        matched = next((k for k in keywords if k in haystack), "")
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


def suggest_accounts(query: str, subscribed: Iterable[str] = (), limit: int = 20) -> list[dict]:
    """公众号输入框候选：推荐名单 + 已收录账号 + 已订阅账号。"""
    q = (query or "").strip().casefold()
    known = load_accounts()
    subscribed_set = {s.strip().casefold() for s in subscribed if s and s.strip()}
    candidates: list[dict] = []
    seen: set[str] = set()

    def add(name: str, verified: bool, category: str = "") -> None:
        key = name.casefold()
        if key in seen:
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
            }
        )

    for name, category in RECOMMENDED_ACCOUNTS:
        add(name, True, category)
    for name, entry in known.items():
        if not name or not name.strip():
            continue
        clean = name.strip()
        add(clean, bool(entry.get("articles")), RECOMMENDED_CATEGORY.get(clean, "已收录"))
    for name in subscribed:
        if name and name.strip():
            clean = name.strip()
            add(
                clean,
                clean.casefold() in {n.casefold() for n in RECOMMENDED_NAMES},
                RECOMMENDED_CATEGORY.get(clean, "已订阅"),
            )
    return candidates[:limit]


def verify_account(name: str) -> dict:
    """添加前确认公众号存在：先查已核实名单，再用公开检索交叉校验。"""
    account = (name or "").strip()
    result = {"name": account, "exists": False, "matched": "", "source": "", "reason": ""}
    if not account:
        result["reason"] = "请填写公众号名称"
        return result

    key = account.casefold()
    recommended = next((n for n in RECOMMENDED_NAMES if n.casefold() == key), "")
    if recommended:
        result.update(exists=True, matched=recommended, source="推荐")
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
    except Exception:  # noqa: BLE001 —— 检索失败时不阻止输入，但明确标记为未核实
        result["reason"] = "暂时无法验证，请稍后重试"
        return result

    for article in articles:
        actual = (article.get("account") or "").strip()
        if actual and (key in actual.casefold() or actual.casefold() in key):
            result.update(exists=True, matched=actual, source="公开检索")
            return result

    result["reason"] = "未找到可核实的公开文章，请从推荐中选择或检查名称"
    return result


def refresh_account(name: str, keywords: list[str]) -> tuple[list[str], list[dict]]:
    """复查一个公众号：发现新文章并写入清单，返回 (新增链接, 全部候选)。"""
    data = load_accounts()
    entry = data.setdefault(name, {"keywords": [], "articles": []})
    effective = [k.strip() for k in (keywords or entry.get("keywords") or []) if k.strip()]
    entry["keywords"] = effective
    found = discover_articles(name, effective)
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
