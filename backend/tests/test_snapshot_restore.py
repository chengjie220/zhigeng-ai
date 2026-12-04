"""空库兜底：快照能把来源与通知导回空库，且不会重复导入。"""
import json

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Notice
from app.services.snapshot import SNAPSHOT, restore_if_empty


def _expected_count() -> int:
    payload = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return len(payload.get("notices") or [])


def test_restore_fills_empty_db(db):
    assert SNAPSHOT.is_file(), "缺少 data/snapshot.json，先跑 scripts/export_snapshot.py"
    expected = _expected_count()
    assert expected > 0

    session = SessionLocal()
    try:
        session.query(Notice).delete()
        session.commit()

        added = restore_if_empty(session)
        assert added == expected
        total = session.execute(select(func.count(Notice.id))).scalar_one()
        assert total == expected
    finally:
        session.close()


def test_restore_is_noop_when_data_exists(db):
    session = SessionLocal()
    try:
        first = restore_if_empty(session)
        assert first > 0
        # 第二次：库里已有数据，直接返回 0，不重复插入
        assert restore_if_empty(session) == 0
    finally:
        session.close()
