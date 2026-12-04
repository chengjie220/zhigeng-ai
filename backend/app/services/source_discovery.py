"""信息源发现：联网关键词搜索 + 网址探测。

只读取公开页面；搜索结果由搜索引擎提供，本系统不做任何内容改写。
探测结果只作为「能不能采」的参考，最终由用户确认后再写入 sources 表。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup

from app.config import get_settings
from app.crawlers.base import USER_AGENT
from app.services.extract import parse_cn_date

_DOMAIN = re.compile(r"https?://([^/]+)")
_MAX_RESULTS = 8

# 已核实、能直接采集的校内站点。搜索引擎在无 cookie 的沙箱里会把 site: 语法降级，
# 返回百科、旅游攻略这类结果，所以搜「成都大学」时先把这些给出来，不让用户看垃圾。
BUILTIN_SITES: list[dict[str, str]] = [
    {
        "name": "成都大学官网 · 通知公告",
        "url": "https://www.cdu.edu.cn/index/tzgg.htm",
        "content_types": "校级通知、活动",
    },
    {
        "name": "创新创业学院 · 双创通知",
        "url": "https://cxcyxy.cdu.edu.cn/xwtz/sctz.htm",
        "content_types": "竞赛、创新创业",
    },
    {
        "name": "创新创业学院 · 学科竞赛",
        "url": "https://cxcyxy.cdu.edu.cn/jyjx/xkjs.htm",
        "content_types": "学科竞赛",
    },
    {
        "name": "共青团成都大学委员会 · 通知公告",
        "url": "https://tuanwei.cdu.edu.cn/index/tzgg.htm",
        "content_types": "实践、志愿服务",
    },
    {
        "name": "成都大学图书馆",
        "url": "https://lib.cdu.edu.cn/",
        "content_types": "讲座、资源通知",
    },
]

# 命中这些词才认为用户在找本校站点
_SCHOOL_HINTS = ("成都大学", "成大", "cdu")


def _domain_of(url: str) -> str:
    try:
        return urlparse(url).netloc
    except ValueError:
        return ""


def _is_campus_host(host: str) -> bool:
    """只认教育网域名，百科／知乎／地图这类一律丢掉。"""
    host = (host or "").lower().split(":")[0]
    return host.endswith(".edu.cn") or host.endswith(".edu")


def _school_matched(keyword: str) -> bool:
    kw = keyword.strip().lower()
    return any(hint in kw for hint in _SCHOOL_HINTS)


def _builtin_results(keyword: str) -> list[dict[str, str]]:
    """本校站点候选。

    搜校名（成都大学／成大／cdu）时给全部；搜「图书馆」「竞赛」这类词时，
    只给名称或类型里真的沾边的几条，避免答非所问。
    """
    kw = keyword.strip()
    if not kw:
        return []
    if _school_matched(kw):
        picked = list(BUILTIN_SITES)
    else:
        picked = [s for s in BUILTIN_SITES if kw in s["name"] or kw in s["content_types"]]
    if not picked:
        return []
    picked.sort(key=lambda s: 0 if kw in s["name"] else 1)
    return [
        {
            "title": s["name"],
            "url": s["url"],
            "snippet": f"已收录，可直接添加｜{s['content_types']}",
            "domain": _domain_of(s["url"]),
        }
        for s in picked
    ]


def search_sites(keyword: str) -> list[dict[str, str]]:
    """用 Bing 搜索关键词，返回可作为信息源的校园网站候选。

    引擎在沙箱环境常把 `site:edu.cn` 降级成普通词，返回百科与旅游攻略；
    因此这里只保留教育网域名，并按需补上已核实的校内站点。
    """
    query = f"{keyword.strip()} 通知公告 site:edu.cn"
    settings = get_settings()
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    builtin = _builtin_results(keyword)
    for item in builtin:
        seen.add(item["url"])
        results.append(item)

    for endpoint in ("https://cn.bing.com/search", "https://www.bing.com/search"):
        try:
            from app.services.http_util import get as http_get

            resp = http_get(endpoint, settings.crawl_timeout, params={"q": query})
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            for li in soup.select("li.b_algo"):
                a = li.select_one("h2 a[href]")
                if not a:
                    continue
                url = a["href"].strip()
                if not url.startswith("http") or url in seen:
                    continue
                # 只收教育网结果：非校园域的条目对「加信息源」没有意义
                if not _is_campus_host(_domain_of(url)):
                    continue
                title = a.get_text(" ", strip=True)
                snippet_node = li.select_one(".b_caption p") or li.select_one("p")
                snippet = snippet_node.get_text(" ", strip=True) if snippet_node else ""
                if not title:
                    continue
                seen.add(url)
                results.append(
                    {
                        "title": title[:120],
                        "url": url[:500],
                        "snippet": snippet[:200],
                        "domain": _domain_of(url),
                    }
                )
                if len(results) >= _MAX_RESULTS:
                    break
        except (httpx.HTTPError, ValueError):
            continue
        if len(results) >= _MAX_RESULTS:
            break
    return results[:_MAX_RESULTS]


def probe_url(url: str) -> dict:
    """探测一个网址是否像通知列表页，并给出站点名与样例标题。"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {
            "ok": False,
            "name": "",
            "reason": "请填写以 http:// 或 https:// 开头的完整网址",
            "sample_count": 0,
            "samples": [],
        }

    # 公众号图文不是列表页：直接读出这一篇的标题，让用户确认后再添加
    from app.crawlers.wechat import WechatCrawler, is_wechat_article

    if is_wechat_article(url):
        try:
            crawler = WechatCrawler()
            crawler.configure(url)
            article = crawler.fetch_article(url)
            return {
                "ok": True,
                "name": article.title or "微信公众号文章",
                "reason": "识别到微信公众号文章，将作为单篇来源采集；公众号历史列表不支持公开抓取",
                "sample_count": 1,
                "samples": [article.title] if article.title else [],
            }
        except Exception as exc:
            return {
                "ok": False,
                "name": "微信公众号文章",
                "reason": f"公众号文章读取失败：{str(exc)[:120]}",
                "sample_count": 0,
                "samples": [],
            }

    settings = get_settings()
    try:
        from app.services.http_util import get as http_get

        resp = http_get(url, settings.crawl_timeout)
        resp.raise_for_status()
        html = resp.text
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "name": "",
            "reason": f"无法访问该网址：{str(exc)[:120]}",
            "sample_count": 0,
            "samples": [],
        }

    soup = BeautifulSoup(html, "lxml")
    raw_title = soup.title.get_text(strip=True) if soup.title else ""
    name = re.sub(r"[-_|].*$", "", raw_title).strip()[:80] or parsed.netloc

    samples: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "javascript:", "mailto:")):
            continue
        title = (a.get("title") or a.get_text(" ", strip=True)).strip()
        if len(title) < 8:
            continue
        parent_text = a.parent.get_text(" ", strip=True) if a.parent else ""
        if not (parse_cn_date(parent_text) or re.search(r"/(?:info|content|20\d{4})/", href)):
            continue
        if title not in samples:
            samples.append(title[:120])
        if len(samples) >= 5:
            break

    ok = len(samples) >= 2
    reason = (
        f"识别到 {len(samples)} 条疑似通知标题，可以作为列表页添加"
        if ok
        else "没有识别到足够的通知标题，可能不是列表页；仍可添加后手动确认采集效果"
    )
    return {
        "ok": ok,
        "name": name,
        "reason": reason,
        "sample_count": len(samples),
        "samples": samples,
    }
