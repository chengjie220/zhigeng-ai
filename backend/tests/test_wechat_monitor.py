"""公众号订阅与站内推送的回归测试（不依赖真实网络）。"""
import pytest

import app.crawlers.wechat_account as wa
import app.services.wechat_discovery as wd
from app.crawlers.wechat_account import account_name_from, account_url
from app.models import PushEvent
from app.services.wechat_discovery import extract_wechat_urls


@pytest.fixture(autouse=True)
def isolated_account_file(tmp_path):
    """测试只写临时清单，不能污染 backend/data/wechat_accounts.json。"""
    original = wa.ACCOUNTS_FILE
    wa.ACCOUNTS_FILE = tmp_path / "wechat_accounts.json"
    wa.ACCOUNTS_FILE.write_text("{}", encoding="utf-8")
    yield
    wa.ACCOUNTS_FILE = original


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
    assert checked["source"] == "推荐"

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

    checked = client.get("/api/v1/sources/wechat/check", params={"name": "不存在的公众号"}).json()
    assert checked["exists"] is False


def test_create_wechat_account_requires_verification(client, monkeypatch):
    monkeypatch.setattr(wd, "discover_articles", lambda *a, **k: [])
    resp = client.post(
        "/api/v1/sources",
        json={"name": "", "url": "", "account_name": "未核实公众号"},
    )
    assert resp.status_code == 400
    assert "未找到" in resp.json()["detail"]
