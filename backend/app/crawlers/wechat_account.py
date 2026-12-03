"""公众号「账号源」适配器：按公众号名订阅，把该号文章聚成一个信息源。

微信不开放公众号历史列表，账号文章由公开检索发现并写入
backend/data/wechat_accounts.json；每次同步（含后台定时复查）都会先重新检索，
把新发现的文章追加进清单，再逐篇抓取。前端看到的是一张公众号卡片。
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from app.crawlers.base import ArticleContent, BaseCrawler, ListEntry, register
from app.crawlers.wechat import WechatCrawler

ACCOUNTS_FILE = Path(__file__).resolve().parents[2] / "data" / "wechat_accounts.json"
SCHEME = "wechat-account"


def account_url(name: str) -> str:
    return f"{SCHEME}://{name}"


def account_name_from(url: str) -> str:
    parsed = urlparse(url or "")
    if parsed.scheme == SCHEME:
        return parsed.netloc
    return ""


def load_accounts() -> dict:
    try:
        return json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_accounts(data: dict) -> None:
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


@register("wechat_account")
class WechatAccountCrawler(BaseCrawler):
    parser_key = "wechat_account"

    def __init__(self) -> None:
        super().__init__()
        self.account = ""
        self._article = WechatCrawler()

    def configure(self, url: str) -> None:
        self.account = account_name_from(url)

    def fetch_list(self) -> list[ListEntry]:
        if not self.account:
            return []
        # 延迟导入避免与发现服务形成循环依赖
        from app.services.wechat_discovery import refresh_account

        keywords = load_accounts().get(self.account, {}).get("keywords", [])
        try:
            refresh_account(self.account, keywords)
        except Exception:  # noqa: BLE001 —— 检索失败时仍同步已收录文章
            pass
        account = load_accounts().get(self.account, {})
        entries: list[ListEntry] = []
        for url in account.get("articles", []):
            try:
                article = self._article.fetch_article(url)
            except Exception:
                continue
            entries.append(
                ListEntry(title=article.title, url=url, published_at=article.published_at)
            )
        return entries

    def fetch_article(self, url: str) -> ArticleContent:
        return self._article.fetch_article(url)
