"""实时联网检索公众号：输入关键词 → 公开搜索 → 打开文章读真实账号名。

约束与取舍：
- 微信没有对外的「公众号搜索」接口（官方 searchbiz 需要登录态 token），
  搜狗微信入口已失效，Bing / 360 / 头条 均不再索引公众号图文（实测 0 条）。
- 目前唯一稳定可用的公开入口是百度移动版，它仍保留公众号图文结果；
  但限流较紧，连续请求会返回空页，因此这里做了会话预热、串行化、结果缓存与负缓存。
- 检索到的账号会写进公众号目录（wechat_catalog），下次即使检索被限流，
  也能从目录里给出候选——所以推荐名单会自己长大，不需要人工写死。
"""
from __future__ import annotations

import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.crawlers.wechat import WechatCrawler, is_wechat_article
from app.services.wechat_catalog import upsert_account

_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
_HEADERS = {
    "User-Agent": _MOBILE_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
# 百度结果里的公众号图文链接（有的带 &amp; 转义，需要反转义）
_WX_LINK = re.compile(r"https?://mp\.weixin\.qq\.com/s[^\"'<>\s]{0,220}")

_TTL_OK = 900.0  # 有结果的缓存时间（秒）
_TTL_EMPTY = 120.0  # 空结果的负缓存，避免被限流时反复打
_MIN_GAP = 1.2  # 两次真实检索的最小间隔
_BLOCK_COOLDOWN = 600.0  # 被百度安全验证拦截后的冷却时间

_cache: dict[str, tuple[float, list]] = {}
_lock = threading.Lock()
_last_call = [0.0]
_blocked_until = [0.0]
_client: httpx.Client | None = None


def live_blocked() -> bool:
    """当前是否处于搜索站点限流冷却期。"""
    return time.time() < _blocked_until[0]


def _get_client() -> httpx.Client:
    """复用一个移动端会话；首次访问首页拿 Cookie，能明显降低被拦截概率。"""
    global _client
    if _client is None:
        _client = httpx.Client(
            timeout=15.0,
            headers=_HEADERS,
            follow_redirects=True,
            trust_env=False,  # 本机代理对百度返回 502，先直连
        )
        try:
            _client.get("https://m.baidu.com/")
        except Exception:  # noqa: BLE001 —— 预热失败不影响后续尝试
            pass
    return _client


def _search_urls(keyword: str) -> list[str]:
    """用百度移动版搜「关键词 + 微信公众号」，抽出公众号图文链接。"""
    if live_blocked():
        return []
    try:
        client = _get_client()
        resp = client.get("https://m.baidu.com/s", params={"word": f"{keyword} 微信公众号"})
    except Exception:  # noqa: BLE001 —— 检索失败按「没找到」处理
        return []
    if "安全验证" in resp.text:
        # 触发人机校验：进入冷却，期间直接退化到本地目录，避免越打越死
        _blocked_until[0] = time.time() + _BLOCK_COOLDOWN
        return []
    if resp.status_code != 200 or len(resp.text) < 5000:
        return []
    urls = [html.unescape(m.group(0)).rstrip(".,);") for m in _WX_LINK.finditer(resp.text)]
    # 百度偶尔把同一篇的多个分享参数当成不同链接，按 path+query 去重
    return list(dict.fromkeys(urls))


def _account_of(url: str) -> dict | None:
    try:
        article = WechatCrawler().fetch_article(url)
    except Exception:  # noqa: BLE001 —— 单篇失败不影响其他候选
        return None
    account = (article.account or "").strip()
    if not account:
        return None
    return {"name": account, "hint": (article.title or "").strip()[:60], "url": url}


def _accounts_from(urls: list[str]) -> list[dict]:
    """并发打开文章页，按账号名去重，保留首次命中的文章标题作为线索。"""
    found: dict[str, dict] = {}
    if not urls:
        return []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for item in pool.map(_account_of, urls):
            if not item:
                continue
            name = item["name"]
            if name in found:
                continue
            found[name] = item
    return list(found.values())


def search_accounts(keyword: str, limit: int = 6) -> list[dict]:
    """实时检索关键词相关的公众号，返回 [{name, category, hint, url}]。"""
    kw = (keyword or "").strip()
    if len(kw) < 2:
        return []
    key = kw.casefold()
    now = time.time()
    cached = _cache.get(key)
    if cached and now - cached[0] < (_TTL_OK if cached[1] else _TTL_EMPTY):
        return cached[1][:limit]

    if not _lock.acquire(timeout=10):
        return []
    try:
        cached = _cache.get(key)
        if cached and time.time() - cached[0] < (_TTL_OK if cached[1] else _TTL_EMPTY):
            return cached[1][:limit]
        gap = time.time() - _last_call[0]
        if gap < _MIN_GAP:
            time.sleep(_MIN_GAP - gap)
        _last_call[0] = time.time()

        urls = _search_urls(kw)[:6]
        items = _accounts_from(urls)
        for item in items:
            item["category"] = "实时"
        _cache[key] = (time.time(), items)
        return items[:limit]
    finally:
        _lock.release()


def remember_account(name: str) -> None:
    """用户主动验证/订阅成功时调用，把账号记进目录。"""
    upsert_account(name, source="已核实")


def search_article_urls(
    account: str, keywords: list[str] | None = None, limit: int = 8
) -> list[str]:
    """按账号名检索这个号的近期文章链接，交给调用方打开校验。

    Bing/搜狗都不再索引公众号图文，账号订阅如果只走 Bing，就等于「订阅成功但永远没有新文章」，
    所以这里复用能用的那条通道：百度移动版。关键词只用来扩展查询，不做过滤——
    过滤放在调用方，那里能读到文章正文，判断更准。
    """
    name = (account or "").strip()
    if len(name) < 2:
        return []
    key = f"articles::{name}"
    now = time.time()
    cached = _cache.get(key)
    if cached and now - cached[0] < (_TTL_OK if cached[1] else _TTL_EMPTY):
        return list(cached[1])[:limit]

    urls: list[str] = []
    if not _lock.acquire(timeout=10):
        return []
    try:
        cached = _cache.get(key)
        if cached and time.time() - cached[0] < (_TTL_OK if cached[1] else _TTL_EMPTY):
            return list(cached[1])[:limit]
        queries = [name] + [f"{name} {k}" for k in list(keywords or [])[:2]]
        for query in queries:
            if live_blocked():
                break
            gap = time.time() - _last_call[0]
            if gap < _MIN_GAP:
                time.sleep(_MIN_GAP - gap)
            _last_call[0] = time.time()
            urls.extend(_search_urls(query))
            if len(urls) >= limit * 2:
                break
        urls = list(dict.fromkeys(urls))
        _cache[key] = (time.time(), urls)
    finally:
        _lock.release()
    return urls[:limit]


def resolve_article(url: str) -> dict:
    """不依赖搜索引擎的实时通道：打开一篇公众号文章，读出真实账号名。"""
    target = (url or "").strip()
    result = {"ok": False, "account": "", "title": "", "reason": ""}
    if not is_wechat_article(target):
        result["reason"] = "不是公众号文章链接"
        return result
    try:
        article = WechatCrawler().fetch_article(target)
    except Exception:  # noqa: BLE001 —— 打不开就明确告知，不做猜测
        result["reason"] = "文章打开失败，请检查链接"
        return result
    account = (article.account or "").strip()
    if not account:
        result["reason"] = "这篇文章没有暴露公众号名"
        return result
    # 文章能打开说明该号确实存在，直接记进目录
    upsert_account(account, source="文章链接")
    result.update(ok=True, account=account, title=(article.title or "").strip()[:80])
    return result


def clear_cache() -> None:
    """测试或手动刷新时清空检索缓存。"""
    _cache.clear()
