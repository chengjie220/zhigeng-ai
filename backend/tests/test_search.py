"""搜索行为：多词 AND、正文命中、已截止兜底、相关性排序。

历史背景（12-04 用户反馈「关键词搜索不行」）：
- 旧实现只查 title/summary/category，正文 body_text 完全没进检索，
  「挑战杯」在库里 3 条全在正文 → 搜出 0 条；
- 旧实现把整串关键词当一个子串，「竞赛 培训」直接 0 条；
- 旧实现对搜索也套了「截止超一周收起」，导致半年前的挑战杯通知彻底搜不到。
"""
from datetime import date, timedelta

from app.models import Notice, Source


def _seed(db):
    src = Source(name="测试来源", url="https://example.edu.cn/list", parser_key="generic", enabled=True)
    db.add(src)
    db.commit()
    db.refresh(src)

    today = date.today()
    rows = [
        # 标题直接命中，未截止
        dict(
            title="【学科竞赛】蓝桥杯报名通知",
            summary="面向全校学生的软件竞赛",
            body_text="报名方式见附件。",
            category="竞赛",
            published_at=(today - timedelta(days=2)).isoformat(),
            deadline_date=(today + timedelta(days=10)).isoformat(),
        ),
        # 标题不含「挑战杯」，只在正文出现；已截止 40 天（旧逻辑会被收起）
        dict(
            title="关于跨校参赛的公示",
            summary="公示参赛名单",
            body_text="根据“挑战杯”四川省大学生创业计划竞赛工作方案，现将名单公示如下。",
            category="公示",
            published_at=(today - timedelta(days=60)).isoformat(),
            deadline_date=(today - timedelta(days=40)).isoformat(),
        ),
        # 只有「培训」二字在正文
        dict(
            title="图书馆数据库讲座",
            summary="提升检索能力",
            body_text="本次培训时间：12月8日，地点：图书馆三楼。",
            category="讲座",
            published_at=(today - timedelta(days=1)).isoformat(),
            deadline_date=None,
        ),
        # 不相关
        dict(
            title="校园共享单车服务商变更",
            summary="温馨提示",
            body_text="自12月起由新服务商运营。",
            category="公示",
            published_at=(today - timedelta(days=3)).isoformat(),
            deadline_date=None,
        ),
    ]
    for i, r in enumerate(rows):
        db.add(
            Notice(
                source_id=src.id,
                ai_status="done",
                original_url=f"https://example.edu.cn/x{i}",
                content_hash=f"seed-{i}",
                **r,
            )
        )
    db.commit()


def test_body_text_is_searchable(client, db):
    """正文命中也算命中：标题里没有「挑战杯」，但正文有。"""
    _seed(db)
    res = client.get("/api/v1/notices", params={"q": "挑战杯"}).json()
    assert res["total"] == 1
    item = res["items"][0]
    assert "挑战杯" in item["match_snippet"]
    assert "挑战杯" not in item["title"]


def test_title_hit_has_no_snippet(client, db):
    """标题已经命中就不必再贴正文片段，避免重复信息。"""
    _seed(db)
    res = client.get("/api/v1/notices", params={"q": "蓝桥杯"}).json()
    assert res["total"] == 1
    assert res["items"][0]["match_snippet"] == ""


def test_multi_terms_are_and(client, db):
    """「竞赛 培训」要同时命中两个词；任一不满足就不算。"""
    _seed(db)
    both = client.get("/api/v1/notices", params={"q": "竞赛 培训"}).json()
    assert both["total"] == 0  # 蓝桥杯有竞赛无培训；讲座有培训无竞赛

    # 「竞赛」命中 2 条：蓝桥杯（标题+摘要）与跨校参赛公示（正文里的「创业计划竞赛」）
    either = client.get("/api/v1/notices", params={"q": "竞赛"}).json()
    assert either["total"] == 2

    # 同一个词出现在正文与标题，AND 后仍应命中
    ok = client.get("/api/v1/notices", params={"q": "图书馆 培训"}).json()
    assert ok["total"] == 1


def test_expired_results_are_visible_in_search(client, db):
    """搜索不再被「截止超一周收起」过滤：半年前的挑战杯也要搜得到。"""
    _seed(db)
    res = client.get("/api/v1/notices", params={"q": "挑战杯"}).json()
    assert res["total"] == 1
    # 但列表默认视图（无关键词）仍然收起它
    plain = client.get("/api/v1/notices").json()
    titles = [i["title"] for i in plain["items"]]
    assert "关于跨校参赛的公示" not in titles


def test_search_ranks_title_hit_first(client, db):
    """标题命中排在只有正文命中的前面。"""
    _seed(db)
    db.add(
        Notice(
            source_id=1,
            title="正文才提到竞赛的通知",
            summary="说明",
            body_text="本活动属于竞赛类，欢迎参加。",
            category="活动",
            published_at=(date.today() - timedelta(days=1)).isoformat(),
            ai_status="done",
            original_url="https://example.edu.cn/y",
            content_hash="seed-extra",
        )
    )
    db.commit()
    res = client.get("/api/v1/notices", params={"q": "竞赛"}).json()
    # 3 条：标题命中 1 条（蓝桥杯、新增那条）+ 正文命中 2 条
    assert res["total"] == 3
    assert "竞赛" in res["items"][0]["title"]


def test_search_ignores_blank_terms(client, db):
    """只有空格/标点时等同于没搜索，不能返回 0 条。"""
    _seed(db)
    res = client.get("/api/v1/notices", params={"q": "   "}).json()
    assert res["total"] == client.get("/api/v1/notices").json()["total"]
