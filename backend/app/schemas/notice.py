"""API 响应 Schema —— 字段名与 frontend/src/types/notice.ts 严格一致。"""
from typing import Any

from pydantic import BaseModel


class NoticeItem(BaseModel):
    id: int
    title: str
    source_id: int
    source_name: str
    category: str
    published_at: str
    deadline_date: str | None = None
    deadline_time: str | None = None
    summary: str
    ai_status: str  # done / pending / failed
    original_url: str


class NoticeAttachment(BaseModel):
    name: str
    url: str


class NoticeDetail(NoticeItem):
    audience: list[str] = []
    requirements: list[str] = []
    application_method: str | None = None
    evidence: dict[str, str] = {}
    attachments: list[NoticeAttachment] = []
    body_text: str = ""
    extra: dict[str, Any] = {}


class NoticeListResp(BaseModel):
    items: list[NoticeItem]
    total: int
    page: int
    page_size: int


class SourceItem(BaseModel):
    id: int
    name: str
    url: str
    content_types: str
    last_synced_at: str | None = None
    enabled: bool
    is_custom: bool = False
    monitor: bool = True
    # 该来源下已采集的通知条数，删除确认时用来说明会连带删掉多少条
    notice_count: int = 0
    keywords: list[str] = []


class SourceSearchResult(BaseModel):
    title: str
    url: str
    snippet: str
    domain: str


class SourceProbeResult(BaseModel):
    ok: bool
    name: str
    reason: str
    sample_count: int
    samples: list[str]


class SourceCreateRequest(BaseModel):
    name: str
    url: str
    content_types: str = "自定义来源"
    # 公众号订阅模式：只填名字和关键词，不填单篇文章地址
    account_name: str = ""
    keywords: list[str] = []
    monitor: bool = True
    # 前端已通过 /sources/wechat/check 核实公众号存在
    verified: bool = False
    # 用户粘贴的那篇推文：作为这个号的第一篇文章入库，避免订阅后一片空白
    seed_url: str = ""


class SourceArticlesRequest(BaseModel):
    """给已有的公众号来源补录文章链接（微信不开放历史列表，只能手工补）。"""

    urls: list[str] = []


class WechatArticleCandidate(BaseModel):
    url: str
    title: str
    published_at: str = ""
    account: str = ""
    matched: str = ""
    known: bool = False


class WechatDiscoverResult(BaseModel):
    account: str
    keywords: list[str] = []
    ok: bool
    reason: str
    articles: list[WechatArticleCandidate] = []


class WechatAccountSuggestion(BaseModel):
    """公众号输入框的候选：名称、是否已核实、是否已订阅、来源（实时/目录）。"""

    name: str
    verified: bool = True
    subscribed: bool = False
    category: str = ""
    source: str = ""
    hint: str = ""


class WechatAccountCheckResult(BaseModel):
    """添加前的公众号存在性校验结果。"""

    name: str
    exists: bool
    matched: str = ""
    source: str = ""
    reason: str = ""


class WechatResolveResult(BaseModel):
    """从一篇公众号文章链接触发，读出真实账号名。"""

    ok: bool
    account: str = ""
    title: str = ""
    reason: str = ""


class PushEventItem(BaseModel):
    id: int
    notice_id: int | None = None
    source_id: int | None = None
    title: str
    category: str = ""
    message: str = ""
    created_at: str
    is_read: bool = False


class PushCheckResult(BaseModel):
    checked: int
    new: int
    skipped: int = 0
    sources: list[str] = []
