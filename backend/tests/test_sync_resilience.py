"""sync_all 的容错：分类纠正分支出错不能拖垮整轮采集。

线上出过一次事故：reclassify_notices 抛异常没有兜住，导致 /admin/sync 直接 500，
后台定时同步也每轮失败，新加的信息源永远采不到数据。
"""
from app.services import sync as sync_module


def test_reclassify_failure_does_not_break_collection(db, monkeypatch):
    """reclassify 抛异常时，仍应逐来源走完并返回结果。"""
    def boom(_db):
        raise RuntimeError("reclassify 崩了")

    monkeypatch.setattr(sync_module, "reclassify_notices", boom)

    # 采集本身也打桩，避免测试真的去抓网
    def fake_sync_source(_db, source, max_articles=30):
        return {"found": 0, "added": 0, "updated": 0, "error": None}

    monkeypatch.setattr(sync_module, "sync_source", fake_sync_source)

    results = sync_module.sync_all(db)

    assert results, "应当返回结果列表"
    first = results[0]
    assert first["source"] == "reclassify"
    assert first["changed"] == 0
    assert "reclassify 崩了" in first["error"]

    # 后续来源照常采集（种子里有 4 个源）
    # reclassify 与 deadline-guard 是流程内的维护步骤，不计入来源行
    internal = {"reclassify", "deadline-guard"}
    source_rows = [r for r in results if r["source"] not in internal]
    assert len(source_rows) == 4
    assert all(r["error"] is None for r in source_rows)


def test_deadline_guard_failure_does_not_break_collection(db, monkeypatch):
    """截止清洗出错同样不能停摆采集。"""
    def boom(_db):
        raise RuntimeError("清洗崩了")

    monkeypatch.setattr(sync_module, "fix_invalid_deadlines", boom)
    monkeypatch.setattr(
        sync_module,
        "sync_source",
        lambda _db, source, max_articles=30: {"found": 0, "added": 0, "updated": 0, "error": None},
    )

    results = sync_module.sync_all(db)

    guard = [r for r in results if r["source"] == "deadline-guard"][0]
    assert guard["fixed"] == 0
    assert "清洗崩了" in guard["error"]
    assert len([r for r in results if r["source"] == "成都大学官网 · 通知公告"]) == 1


def test_reclassify_success_keeps_original_shape(db, monkeypatch):
    """正常路径不能因为加保护而改变返回结构。"""
    monkeypatch.setattr(
        sync_module, "reclassify_notices", lambda _db: {"changed": 2, "items": []}
    )
    monkeypatch.setattr(
        sync_module,
        "sync_source",
        lambda _db, source, max_articles=30: {"found": 1, "added": 1, "updated": 0, "error": None},
    )

    results = sync_module.sync_all(db)
    assert results[0]["source"] == "reclassify"
    assert results[0]["changed"] == 2
    assert "error" not in results[0]
