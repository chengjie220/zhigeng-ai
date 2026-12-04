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
    # 关键词只在正文里命中时，给一小段上下文，让用户看见「为什么搜到这条」
    match_snippet: str = ""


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
    # 该来源下已采集的通知条数，删除确认时用来说明会连带删掉多少条
    notice_count: int = 0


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
