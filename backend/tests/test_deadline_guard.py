"""截止时间抽取的误判防护。

线上出现过两类错：
1. 把活动回顾里的统计口径当截止——「截至10月30日，累计开展讲解活动70余场」；
2. 把活动结束日当报名截止——「图书馆于9月13日至10月30日开展…」，发布却在 11-03。

前者靠新增的统计口径规则挡住，后者靠「截止不得早于发布」的硬校验兜住。
两处都必须生效，因为线上可能走 LLM，也可能降级走规则。
"""
from datetime import date

from app.models import Notice
from app.services.ai_client import ParsedNotice, _sanitize_deadline, rule_extract
from app.services.reclassify import fix_invalid_deadlines

YEAR = date.today().year

# 真实正文（成都大学图书馆「2026级新生入馆讲解活动顺利完成」）
RECAP_BODY = (
    "为帮助2026级新生快速熟悉图书馆环境，了解馆藏资源与利用方式，"
    "图书馆于9月13日至10月30日持续开展新生入馆讲解活动。"
    "本次活动主馆与艺术学科分馆同步推进。截至10月30日，主馆共有20名讲解志愿者参与，"
    "累计开展讲解活动70余场次，覆盖11个学院的76个班级，累计服务新生2900余人。"
)

# 真实正文（图书馆系列讲座的报名页）
APPLY_BODY = (
    "讲座时间：2026年11月29日（周日）13：30-15：00\n"
    "报名方式：本次讲座席位有限，先报先得。\n"
    "扫码报名截止时间：11月27日12:00"
)


def test_recap_statistics_not_taken_as_deadline():
    """「截至…累计…」是统计口径，不该产出截止日期。"""
    parsed = rule_extract("2026级新生入馆讲解活动顺利完成", RECAP_BODY, "2026-11-03")
    assert parsed.deadline_date is None
    assert parsed.deadline_time is None
    assert "deadline_date" not in parsed.evidence


def test_real_application_deadline_kept():
    """真正的报名截止必须照常抽出来，规则别误伤。"""
    parsed = rule_extract("朱正红：AI for Science 新格局", APPLY_BODY, "2026-11-26")
    assert parsed.deadline_date == f"{YEAR}-11-27"
    assert parsed.deadline_time == "12:00"
    assert "截止" in parsed.evidence["deadline_date"]


def test_deadline_before_published_is_dropped():
    """截止早于发布，必为误判，连同依据一起清掉。"""
    parsed = ParsedNotice()
    parsed.deadline_date = "2026-10-30"
    parsed.deadline_time = "12:00"
    parsed.evidence["deadline_date"] = "截至10月30日，累计开展讲解活动70余场次"

    _sanitize_deadline(parsed, "2026-11-03")

    assert parsed.deadline_date is None
    assert parsed.deadline_time is None
    assert "deadline_date" not in parsed.evidence


def test_deadline_after_published_kept():
    parsed = ParsedNotice()
    parsed.deadline_date = "2026-11-27"
    parsed.deadline_time = "12:00"
    parsed.evidence["deadline_date"] = "扫码报名截止时间：11月27日12:00"

    _sanitize_deadline(parsed, "2026-11-26")

    assert parsed.deadline_date == "2026-11-27"
    assert parsed.deadline_time == "12:00"


def test_sanitize_tolerates_missing_published():
    """没有发布日期时不做判断，别把正常数据清掉。"""
    parsed = ParsedNotice()
    parsed.deadline_date = "2026-10-30"

    _sanitize_deadline(parsed, None)

    assert parsed.deadline_date == "2026-10-30"


def test_fix_invalid_deadlines_clears_bad_rows(db):
    """历史脏数据：清理后截止与依据都应为空。"""
    bad = Notice(
        source_id=1,
        title="2026级新生入馆讲解活动顺利完成",
        original_url="https://example.com/recap",
        content_hash="hash-recap",
        published_at="2026-11-03",
        deadline_date="2026-10-30",
        deadline_time="12:00",
        evidence_json='{"deadline_date": "截至10月30日，累计开展讲解活动70余场次"}',
    )
    good = Notice(
        source_id=1,
        title="报名截止正常的通知",
        original_url="https://example.com/normal",
        content_hash="hash-normal",
        published_at="2026-11-26",
        deadline_date="2026-11-27",
        deadline_time="12:00",
    )
    db.add_all([bad, good])
    db.commit()

    result = fix_invalid_deadlines(db)

    assert result["fixed"] == 1
    db.refresh(bad)
    db.refresh(good)
    assert bad.deadline_date is None
    assert bad.deadline_time is None
    assert not bad.evidence_json or "deadline_date" not in bad.evidence_json

    # 正常记录不能被动
    assert good.deadline_date == "2026-11-27"
