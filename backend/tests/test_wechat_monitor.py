"""公众号订阅与站内推送的回归测试（不依赖真实网络）。"""
import pytest

import app.crawlers.wechat_account as wa
import app.services.wechat_catalog as wc
import app.services.wechat_discovery as wd
import app.services.wechat_live as wl
from app.crawlers.wechat_account import account_name_from, account_url
from app.models import PushEvent
from app.services.wechat_discovery import extract_wechat_urls


@pytest.fixture(autouse=True)
def isolated_account_file(tmp_path):
    """测试只写临时清单，不能污染 backend/data 下的真实数据。"""
    original = wa.ACCOUNTS_FILE
    original_catalog = wc.CATALOG_FILE
    wa.ACCOUNTS_FILE = tmp_path / "wechat_accounts.json"
    wa.ACCOUNTS_FILE.write_text("{}", encoding="utf-8")
    wc.CATALOG_FILE = tmp_path / "wechat_catalog.json"
    wl.clear_cache()
    yield
    wa.ACCOUNTS_FILE = original
    wc.CATALOG_FILE = original_catalog
    wl.clear_cache()


def test_account_url_roundtrip():
    url = account_url("cdu学长科创工作室")
    assert url == "wechat-account://cdu学长科创工作室"
    assert account_name_from(url) == "cdu学长科创工作室"
    assert account_name_from("https://example.com") == ""


def test_extract_wechat_urls_from_rss():
    rss = """<?xml version="1.0"?><rss><channel>
      <item><title>甲</title><link>https://mp.weixin.qq.com/s/AAA?x=1</link></item>
      <item><title>乙</title><link>https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9tcC53ZWl4aW4ucXEuY29tL3MvQkJC</link></item>
      <item><title>非公众号</title><link>https://www.cdu.edu.cn/</link></item>
    </channel></rss>"""
    urls = extract_wechat_urls(rss)
    assert any("/s/AAA" in u for u in urls)
    assert any("/s/BBB" in u for u in urls)
    assert all("cdu.edu.cn" not in u for u in urls)


def test_create_wechat_account_source(client, db):
    resp = client.post(
        "/api/v1/sources",
        json={
            "name": "",
            "url": "",
            "account_name": "测试公众号",
            "keywords": ["竞赛", "公示"],
            "verified": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["url"] == account_url("测试公众号")
    assert body["keywords"] == ["竞赛", "公示"]
    assert body["monitor"] is True

    # 重复添加同一公众号应被拒绝
    again = client.post(
        "/api/v1/sources",
        json={"name": "", "url": "", "account_name": "测试公众号", "verified": True},
    )
    assert again.status_code == 409


def test_push_list_and_mark_read(client, db):
    db.add(
        PushEvent(
            source_id=1,
            notice_id=7,
            title="一条新推文",
            category="竞赛",
            message="测试公众号 发布了新推文",
        )
    )
    db.commit()

    events = client.get("/api/v1/pushes").json()
    assert len(events) == 1
    assert events[0]["notice_id"] == 7
    assert events[0]["is_read"] is False

    marked = client.post("/api/v1/pushes/read", json={"ids": [events[0]["id"]]})
    assert marked.status_code == 200
    assert client.get("/api/v1/pushes").json()[0]["is_read"] is True


def test_check_now_without_account_sources(client):
    result = client.post("/api/v1/pushes/check").json()
    assert result["checked"] == 0
    assert result["new"] == 0


def test_wechat_suggest_and_check(client, monkeypatch):
    # 验证链路里会用到实时检索，测试中一律置空，保证不碰真实网络
    monkeypatch.setattr(wd, "search_accounts", lambda *a, **k: [])
    suggestions = client.get("/api/v1/sources/wechat/suggest").json()
    names = [item["name"] for item in suggestions]
    assert "成都大学" in names
    assert "cdu学长科创工作室" in names
    assert "学信网" in names
    assert "电子商务三创赛" in names
    assert any(item["category"] == "升学考研" for item in suggestions)

    filtered = client.get("/api/v1/sources/wechat/suggest", params={"q": "财务"}).json()
    assert filtered[0]["name"] == "成都大学财务处"

    by_category = client.get("/api/v1/sources/wechat/suggest", params={"q": "竞赛"}).json()
    assert any(item["name"] == "电子商务三创赛" for item in by_category)

    checked = client.get("/api/v1/sources/wechat/check", params={"name": "成都大学"}).json()
    assert checked["exists"] is True
    assert checked["source"] == "目录"

    checked = client.get("/api/v1/sources/wechat/check", params={"name": "学信网"}).json()
    assert checked["exists"] is True

    def fake_discover(name: str, keywords: list[str], limit: int = 6):
        if name == "测试公众号":
            return [{"account": "测试公众号", "title": "示例文章"}]
        return []

    monkeypatch.setattr(wd, "discover_articles", fake_discover)
    checked = client.get("/api/v1/sources/wechat/check", params={"name": "测试公众号"}).json()
    assert checked["exists"] is True
    assert checked["source"] == "公开检索"

    # 验证通过的号自动进入目录，下次不用再联网也能作为候选出现
    names = [
        item["name"]
        for item in client.get(
            "/api/v1/sources/wechat/suggest", params={"q": "测试"}
        ).json()
    ]
    assert "测试公众号" in names

    checked = client.get("/api/v1/sources/wechat/check", params={"name": "不存在的公众号"}).json()
    assert checked["exists"] is False


def test_create_wechat_account_requires_verification(client, monkeypatch):
    monkeypatch.setattr(wd, "discover_articles", lambda *a, **k: [])
    monkeypatch.setattr(wd, "search_accounts", lambda *a, **k: [])
    resp = client.post(
        "/api/v1/sources",
        json={"name": "", "url": "", "account_name": "未核实公众号"},
    )
    assert resp.status_code == 400


def test_resolve_wechat_article(client, monkeypatch):
    import app.api.sources as sources_api

    monkeypatch.setattr(
        sources_api,
        "resolve_article",
        lambda url: {"ok": True, "account": "成都大学", "title": "推文", "reason": ""},
    )
    data = client.get(
        "/api/v1/sources/wechat/resolve", params={"url": "https://mp.weixin.qq.com/s/demo"}
    ).json()
    assert data["ok"] is True
    assert data["account"] == "成都大学"


def test_resolve_rejects_non_wechat_url(client):
    # 非公众号链接直接拒绝，不发网络请求
    bad = client.get(
        "/api/v1/sources/wechat/resolve", params={"url": "https://example.com/a"}
    ).json()
    assert bad["ok"] is False
    assert bad["reason"]


def test_seed_article_saved_when_adding_by_link(client):
    """粘贴链接添加时，这篇推文要跟着入库，否则订阅后是空卡片。"""
    seed = "https://mp.weixin.qq.com/s/seed-demo"
    resp = client.post(
        "/api/v1/sources",
        json={
            "name": "",
            "url": "",
            "account_name": "成都大学",
            "verified": True,
            "seed_url": seed,
        },
    )
    assert resp.status_code == 201, resp.text
    saved = wa.load_accounts()
    assert seed in saved["成都大学"]["articles"]


def test_push_skips_old_articles():
    """去年的旧文照样入库，但不能算成新推文。"""
    from datetime import date, timedelta

    from app.services.monitor import _is_recent

    assert _is_recent("2025-09-10", 14) is False
    assert _is_recent((date.today() - timedelta(days=3)).isoformat(), 14) is True
    assert _is_recent((date.today() - timedelta(days=60)).isoformat(), 14) is False
    # 没有日期时按新文处理
    assert _is_recent(None, 14) is True


def test_live_search_feeds_catalog(client, monkeypatch):
    """实时检索到的公众号应排在前面，并写入目录供下次直接使用。"""

    def fake_live(keyword: str, limit: int = 6):
        if "考研" in keyword:
            return [
                {
                    "name": "某考研研究所",
                    "category": "实时",
                    "hint": "2027 考研报名时间公布",
                    "url": "https://mp.weixin.qq.com/s/demo",
                }
            ]
        return []

    monkeypatch.setattr(wd, "search_accounts", fake_live)
    items = client.get(
        "/api/v1/sources/wechat/suggest", params={"q": "考研", "live": True}
    ).json()
    assert items[0]["name"] == "某考研研究所"
    assert items[0]["source"] == "live"
    assert items[0]["hint"]

    # 关闭实时检索后，目录里仍然有这个号（说明它已经自增长进目录）
    monkeypatch.setattr(wd, "search_accounts", lambda *a, **k: [])
    again = client.get("/api/v1/sources/wechat/suggest", params={"q": "考研"}).json()
    assert any(i["name"] == "某考研研究所" and i["source"] == "catalog" for i in again)


def test_live_search_failure_keeps_catalog(client, monkeypatch):
    """联网检索失败时不能报错，应退回本地目录候选。"""

    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(wd, "search_accounts", boom)
    items = client.get(
        "/api/v1/sources/wechat/suggest", params={"q": "成都", "live": True}
    ).json()
    assert any(item["name"] == "成都大学" for item in items)


def _account_source(client, name: str) -> int:
    resp = client.post(
        "/api/v1/sources",
        json={"name": "", "url": "", "account_name": name, "verified": True},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_补录文章链接会去重并立即同步(client, db, monkeypatch):
    """微信不开放历史列表，用户贴进来的链接必须立刻进清单并触发同步。"""
    from app.services import sync as sync_module

    source_id = _account_source(client, "补录测试号")
    called: dict[str, int] = {}

    def fake_sync(db_, source):
        called["id"] = source.id
        return {"found": 1, "added": 1, "updated": 0, "error": None}

    monkeypatch.setattr(sync_module, "sync_source", fake_sync)

    resp = client.post(
        f"/api/v1/sources/{source_id}/articles",
        json={
            "urls": [
                "https://mp.weixin.qq.com/s/AAA",
                "https://mp.weixin.qq.com/s/AAA",
                "https://mp.weixin.qq.com/s/BBB",
            ]
        },
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted"] == 2  # 同一条链接只收一次
    assert body["queued"] == 2
    assert called["id"] == source_id
    assert wa.load_accounts()["补录测试号"]["articles"] == [
        "https://mp.weixin.qq.com/s/AAA",
        "https://mp.weixin.qq.com/s/BBB",
    ]


def test_补录时非公众号链接直接拒绝(client, db):
    source_id = _account_source(client, "补录测试号2")

    resp = client.post(
        f"/api/v1/sources/{source_id}/articles",
        json={"urls": ["https://www.cdu.edu.cn/index/tzgg.htm"]},
    )

    assert resp.status_code == 400
