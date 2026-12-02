"""按当前分类规则纠正历史数据。

同步前跑一遍：只改「标题本身就能判定、且与现有类别不符」的记录。
只信标题是有意的——正文里的弱信号（侧栏里的学院名、正文里的「活动」二字）
不足以推翻已有分类，否则会用低质量规则覆盖 LLM 给出的高质量结果。
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notice
from app.services.ai_client import _CATEGORY_RULES, extract_category_extra, parse_cn_date


def title_category(title: str) -> str | None:
    """只按标题判类别；标题没有任何命中时返回 None，表示不干预。"""
    for name, pattern in _CATEGORY_RULES:
        if pattern.search(title or ""):
            return name
    return None


def reclassify_notices(db: Session) -> dict:
    """把标题与类别明显不符的通知改到正确类别，并同步换掉该类专属字段。"""
    changed: list[dict] = []
    for notice in db.execute(select(Notice)).scalars():
        verdict = title_category(notice.title or "")
        if not verdict or verdict == notice.category:
            continue
        previous = notice.category
        notice.category = verdict
        # 类别换了，专属字段必须跟着换，否则简报里会出现别类的字段
        extra = extract_category_extra(verdict, notice.title or "", notice.body_text or "")
        notice.extra_json = json.dumps(extra, ensure_ascii=False) if extra else None
        # 公示类的「公示期截止」才是该看的日期
        if verdict == "公示" and not notice.deadline_date:
            period_end = extra.get("公示期截止")
            if isinstance(period_end, str) and parse_cn_date(period_end):
                notice.deadline_date = period_end
        changed.append(
            {"id": notice.id, "title": notice.title, "from": previous, "to": verdict}
        )
    if changed:
        db.commit()
    return {"changed": len(changed), "items": changed}


def fix_invalid_deadlines(db: Session) -> dict:
    """清空「截止日期早于发布日期」的记录——这类必是抽取误判。

    历史成因有两种：把活动结束日当报名截止（「图书馆于9月13日至10月30日开展…」），
    或把统计口径里的日期当截止（「截至10月30日，累计开展70余场」）。
    清掉比留着好：一个错的截止会把通知顶到「快截止」榜前列，比没有截止更误导。
    """
    fixed: list[dict] = []
    for notice in db.execute(
        select(Notice).where(Notice.deadline_date.is_not(None))
    ).scalars():
        published = (notice.published_at or "")[:10]
        if len(published) != 10 or len(notice.deadline_date or "") != 10:
            continue
        if notice.deadline_date >= published:
            continue
        fixed.append(
            {
                "id": notice.id,
                "title": notice.title,
                "deadline": notice.deadline_date,
                "published": published,
            }
        )
        notice.deadline_date = None
        notice.deadline_time = None
        if notice.evidence_json:
            try:
                ev = json.loads(notice.evidence_json)
            except json.JSONDecodeError:
                ev = None
            if isinstance(ev, dict) and ev.pop("deadline_date", None) is not None:
                notice.evidence_json = json.dumps(ev, ensure_ascii=False) if ev else None
    if fixed:
        db.commit()
    return {"fixed": len(fixed), "items": fixed}
