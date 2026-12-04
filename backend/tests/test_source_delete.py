"""移除信息源：连带清理通知、返回删除条数、摘掉公众号账号清单。"""
from app.api import sources as sources_api
from app.database import SessionLocal
from app.models import Notice, Source


def _add_source(**kw) -> int:
    db = SessionLocal()
    s = Source(
        name=kw.get("name", "测试来源"),
        url=kw.get("url", "https://example.com/list"),
        parser_key=kw.get("parser_key", "generic"),
        content_types=kw.get("content_types", "自定义来源"),
        enabled=True,
        is_custom=True,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    sid = s.id
    db.close()
    return sid


def _add_notice(source_id: int, url: str = "https://example.com/n/1") -> int:
    db = SessionLocal()
    n = Notice(
        source_id=source_id,
        title="测试通知",
        original_url=url,
        published_at="2026-12-01",
        body_text="正文",
        content_hash="hash-" + url[-4:],
        ai_status="done",
    )
    db.add(n)
    db.commit()
    db.refresh(n)
    nid = n.id
    db.close()
    return nid


def test_delete_source_removes_its_notices_only(client):
    sid = _add_source()
    doomed = _add_notice(sid, "https://example.com/n/doomed")
    # 内置来源（id=1）下面还有一条，不该被牵连
    kept = _add_notice(1, "https://example.com/n/kept")

    resp = client.delete(f"/api/v1/sources/{sid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["deleted"] is True
    assert body["id"] == sid
    assert body["notices"] == 1

    ids = [s["id"] for s in client.get("/api/v1/sources").json()]
    assert sid not in ids

    assert client.get(f"/api/v1/notices/{doomed}").status_code == 404
    assert client.get(f"/api/v1/notices/{kept}").status_code == 200


def test_delete_missing_source_returns_404(client):
    assert client.delete("/api/v1/sources/99999").status_code == 404


def test_source_list_reports_notice_count(client):
    sid = _add_source(name="有条目的来源")
    _add_notice(sid, "https://example.com/n/a")
    _add_notice(sid, "https://example.com/n/b")

    items = client.get("/api/v1/sources").json()
    target = next(s for s in items if s["id"] == sid)
    assert target["notice_count"] == 2


def test_delete_wechat_account_source_clears_catalog(client, monkeypatch):
    account = "测试公众号"
    catalog = {account: {"articles": ["https://mp.weixin.qq.com/s/abc"], "keywords": ["竞赛"]}}
    monkeypatch.setattr(sources_api, "load_accounts", lambda: dict(catalog))
    saved = {}
    monkeypatch.setattr(
        sources_api, "save_accounts", lambda data: saved.update({"data": data})
    )

    sid = _add_source(
        name=account,
        url=f"wechat-account://{account}",
        parser_key="wechat_account",
        content_types="公众号 · 定时复查新推文",
    )
    resp = client.delete(f"/api/v1/sources/{sid}")
    assert resp.status_code == 200
    # 账号清单里要摘掉，否则候选列表与定时复查还会带上它
    assert account not in saved["data"]
