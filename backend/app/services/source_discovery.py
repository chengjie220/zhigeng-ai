"""信息源探测：判断一个网址能不能当通知列表页来采集。

只读取公开页面；探测结果只作为「能不能采」的参考，最终由用户确认后再写入 sources 表。

历史说明：这里原本还有「联网关键词搜索校园网站」，靠 Bing 的 `site:edu.cn`。
实际运行时搜索引擎会把该语法降级（无 cookie 的沙箱环境尤其明显），返回百科与
旅游攻略；换 RSS、带 cookie、换 UA 都无效，DuckDuckGo 又被出口代理挡死。
这条路不可靠，已整体下线，添加信息源改为「粘贴网址 + 探测」。
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import get_settings
from app.services.extract import parse_cn_date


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
