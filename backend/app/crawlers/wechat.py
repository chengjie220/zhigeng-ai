"""微信公众号单篇图文采集适配器。

微信没有公开的历史文章列表接口，搜狗微信入口已失效，后台列表需要登录态与
易失效的 token。因此这里接入的是「用户粘贴一篇公众号文章链接」：
  - 短链  https://mp.weixin.qq.com/s/XXXXXXXX
  - 长链  https://mp.weixin.qq.com/s?__biz=...&mid=...&idx=...&sn=...

标题取 #activity-name，公众号名取 #js_name，发布时间取页面脚本里的 var ct
（Unix 秒），正文取 #js_content。文章末尾的「往期推荐 / 扫码关注」等运营文案
会截断，避免污染 AI 抽取。
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.crawlers.base import ArticleContent, BaseCrawler, ListEntry, register
from app.services.extract import extract_attachments

WECHAT_HOSTS = ("mp.weixin.qq.com",)
_CT_RE = re.compile(r'var\s+ct\s*=\s*"?(\d{10})"?')
_TRAILING_RE = re.compile(
    r"^(往期推荐|往期回顾|推荐阅读|点击上方|长按识别|长按二维码|扫描二维码|"
    r"扫码关注|识别二维码|阅读原文|点击查看|更多推荐|精彩回顾|相关阅读)"
)
_NAV_LINE_RE = re.compile(r"^(首页|返回|分享|收藏|点赞|在看|举报)\s*[:：]?$")


def is_wechat_article(url: str) -> bool:
    """判断是否是可直接抓取的微信公众号图文链接。"""
    parsed = urlparse(url or "")
    if parsed.netloc not in WECHAT_HOSTS:
        return False
    return parsed.path.startswith("/s") and bool(parsed.path.strip("/") or parsed.query)


def _clean_wechat_body(node) -> str:
    """从 #js_content 提取正文，并截掉尾部运营文案。"""
    if node is None:
        return ""
    for tag in node(["script", "style", "noscript"]):
        tag.decompose()
    lines: list[str] = []
    for raw in node.get_text("\n", strip=True).splitlines():
        line = raw.strip()
        if not line or _NAV_LINE_RE.match(line):
            continue
        if _TRAILING_RE.match(line):
            break
        lines.append(line)
    return "\n".join(lines)


@register("wechat")
class WechatCrawler(BaseCrawler):
    parser_key = "wechat"

    def __init__(self) -> None:
        super().__init__()
        self.article_url = ""
        self._cached: ArticleContent | None = None
        self._cached_url = ""

    def configure(self, url: str) -> None:
        self.article_url = url
        self._cached = None
        self._cached_url = ""

    def fetch_list(self) -> list[ListEntry]:
        if not is_wechat_article(self.article_url):
            return []
        article = self.fetch_article(self.article_url)
        return [ListEntry(title=article.title, url=self.article_url, published_at=article.published_at)]

    def fetch_article(self, url: str) -> ArticleContent:
        if self._cached and self._cached_url == url:
            return self._cached
        html = self.fetch(url)
        soup = BeautifulSoup(html, "lxml")

        title_node = soup.select_one("#activity-name") or soup.select_one("meta[property='og:title']")
        title = ""
        if title_node:
            title = (title_node.get("content") or title_node.get_text(" ", strip=True) or "").strip()
        if not title:
            # 页面里取不到 #activity-name，多半是被删、被拦或需要验证。
            # 早期版本会退化成用链接尾部当标题，结果入库一条「s?__biz=...」的脏数据，
            # 这里改成直接抛错，由上层（账号适配器）跳过这一篇。
            raise ValueError("公众号文章没取到标题，可能已删除或需要验证")

        account_node = soup.select_one("#js_name")
        account = account_node.get_text(" ", strip=True) if account_node else ""

        published = None
        ct_match = _CT_RE.search(html)
        if ct_match:
            try:
                published = datetime.fromtimestamp(
                    int(ct_match.group(1)), tz=timezone(timedelta(hours=8))
                ).strftime("%Y-%m-%d")
            except (ValueError, OSError, OverflowError):
                published = None

        body = _clean_wechat_body(soup.select_one("#js_content"))
        result = ArticleContent(
            title=title[:200],
            body_text=body,
            published_at=published,
            attachments=extract_attachments(html, url),
            account=account,
        )
        # 公众号名放进正文首行，让 AI 抽取与详情页都能看到来源线索
        if account:
            result.body_text = f"来源公众号：{account}\n{body}"
        self._cached = result
        self._cached_url = url
        return result
