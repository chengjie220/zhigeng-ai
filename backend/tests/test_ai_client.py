"""去重与 AI/规则解析测试。"""
from app.services.ai_client import (
    ParsedNotice,
    extract_category_extra,
    extract_key_facts,
    parse_notice,
    rule_extract,
    validate_evidence,
)
from app.services.deduplicate import content_hash, normalize_url


def test_normalize_url():
    assert normalize_url("http://News.CDU.EDU.cn/info/1112/49981.htm/") == (
        "http://news.cdu.edu.cn/info/1112/49981.htm"
    )
    assert normalize_url("https://a.b/c?x=1#frag") == "https://a.b/c?x=1"


def test_content_hash_ignores_whitespace():
    assert content_hash("a  b\n c") == content_hash("a b c")


BODY = (
    "根据《关于举办成都大学第七届创新创业大赛的通知》的要求，现将校内选拔赛安排通知如下。"
    "参赛对象为在校本科生和研究生。请各参赛队伍于2026年12月10日18:00前提交报名材料。"
    "报名方式：通过创新创业学院官网提交报名表。"
    "参赛要求：须提交商业计划书一份，附项目介绍PPT。"
)


def test_rule_extract_fields():
    parsed = rule_extract("关于举办第七届创新创业大赛校内选拔赛的通知", BODY, "2026-11-20")
    assert parsed.category == "竞赛"
    assert parsed.deadline_date == "2026-12-10"
    assert parsed.deadline_time == "18:00"
    assert "在校本科生" in parsed.audience
    assert parsed.application_method and "创新创业学院官网" in parsed.application_method
    assert parsed.requirements
    assert "deadline_date" in parsed.evidence


def test_rule_extract_study_and_exam_category():
    """考研、考公类通知不再被兜底成「活动」，专属字段按原文提取。"""
    body = (
        "2027年全国硕士研究生招生考试报名公告。考试科目和考试时间如下。"
        "网上报名截止时间为2026年12月4日22:00。"
        "招录单位：成都大学研究生院。"
        "准考证于12月12日起可自行下载打印。"
    )
    parsed = rule_extract("2027年全国硕士研究生招生考试报名公告", body, "2026-11-22")
    assert parsed.category == "升学就业"
    assert parsed.deadline_date == "2026-12-04"
    assert parsed.extra.get("招录单位") == "成都大学研究生院"
    assert "考试时间" in parsed.extra
    assert "准考证" in parsed.extra["准考证打印"]


def test_rule_extract_civil_service_exam_category():
    parsed = rule_extract("关于2027年度公务员考试报名的通知", "本次招考面向应届毕业生。", "2026-11-22")
    assert parsed.category == "升学就业"


def test_rule_extract_categories_from_two_campus_sites():
    """教务处与学院官网真实栏目内容都能落到对应类别。"""
    cases = [
        ("关于启动第六届萤火虫计划项目的通知", "项目申请截止时间为2026年12月5日。", "创新创业"),
        ("第63期公考1V1公益咨询活动通知", "请扫描二维码在线预约。", "就业指导"),
        ("关于举办第69期分党校培训的通知", "培训面向入党积极分子。", "党团事务"),
        ("关于给予学生严重警告处分的决定", "经研究决定给予处分。", "奖惩处分"),
        ("成都大学智慧课程采购项目比选公告", "比选申请文件截止时间11月27日。", "招投标"),
        ("关于督促智慧树平台选修课学习的通知", "请于12月20日前完成学习。", "选课成绩"),
        ("关于开展2027届本科毕业设计选题工作的通知", "请于12月2日前提交选题。", "学籍毕业"),
    ]
    for title, body, expected in cases:
        parsed = rule_extract(title, body, "2026-11-20")
        assert parsed.category == expected, (title, parsed.category)


def test_rule_extract_keeps_unknown_content_out_of_generic_activity():
    parsed = rule_extract("图书馆关于调整阅览室开放时间的公告", "开放时间临时调整。", "2026-11-24")
    assert parsed.category == "其他通知"


def test_rule_extract_does_not_use_publish_date_as_deadline():
    body = "发布时间：2026年11月17日。本通知自发布之日起施行。"
    parsed = rule_extract("某通知", body, "2026-11-17")
    # 句子无截止提示 → 不应提取截止日期
    assert parsed.deadline_date is None


def test_validate_evidence_drops_unverifiable():
    """日期在正文里根本找不到 → 整个字段作废（防编造）。"""
    parsed = ParsedNotice(
        deadline_date="2025-01-01",
        evidence={"deadline_date": "这句在原文里根本不存在"},
    )
    result = validate_evidence(parsed, BODY)
    assert result.deadline_date is None
    assert result.evidence == {}


def test_validate_evidence_repairs_snippet_when_date_is_real():
    """日期确实写在正文里，只是证据片段被模型改写 → 保留日期，证据换成原句。"""
    parsed = ParsedNotice(
        deadline_date="2026-12-10",
        evidence={"deadline_date": "12月10日截止"},
    )
    result = validate_evidence(parsed, BODY)
    assert result.deadline_date == "2026-12-10"
    assert "2026年12月10日" in result.evidence["deadline_date"]


def test_rule_extract_reads_application_period():
    """「申请时间：即日起至X」这种不写「截止」二字的表述也要认。"""
    body = "七、申请与录取流程\n申请时间：即日起至2027年7月20日\n申请平台：https://x.edu.cn"
    parsed = rule_extract("2027年硕士研究生自主招生简章", body, "2026-12-07")
    assert parsed.deadline_date == "2027-07-20"


def test_rule_extract_skips_candidate_older_than_publish():
    """先命中的是往年日期时不能就地放弃，要继续往后找真正的那句。"""
    body = "沿用去年的口径：2026年1月21日之前提交。\n本次申请时间：即日起至2027年7月20日。"
    parsed = rule_extract("招生简章", body, "2026-12-07")
    assert parsed.deadline_date == "2027-07-20"


def test_rule_extract_reads_fill_in_period_with_omitted_month():
    """「填报时间为12月9日8:00—11日17:00」：末端省略月份，应取 11 日 17:00。"""
    body = "一、征集志愿填报时间\n本次征集志愿填报时间为\n2026年12月9日8:00—11日17:00。"
    parsed = rule_extract("关于2026年成招征集志愿的通知", body, "2026-12-07")
    assert parsed.deadline_date == "2026-12-11"
    assert parsed.deadline_time == "17:00"


def test_fill_in_period_crossing_month_rolls_over():
    """12月30日—3日 应落到次年 1 月 3 日，而不是当年 12 月 3 日。"""
    parsed = rule_extract("补考报名通知", "填报时间为2026年12月30日—3日。", "2026-12-01")
    assert parsed.deadline_date == "2027-01-03"


def test_exam_category_keeps_fill_in_sentence():
    """考试安排类要把「填报时间」作为专属字段，且是带日期的整句。"""
    body = "一、征集志愿填报时间\n本次征集志愿填报时间为2026年12月9日8:00—11日17:00。"
    extra = extract_category_extra("考试安排", "征集志愿通知", body)
    assert "填报时间" in extra
    assert "12月9日" in extra["填报时间"]


def test_parse_notice_falls_back_to_rules_without_key():
    result = parse_notice("创新创业大赛通知", BODY, "2026-11-20", "测试来源")
    assert result.status == "ok"
    assert result.model == "rule-fallback"
    assert result.parsed.deadline_date == "2026-12-10"


# ---------------- 通用关键信息：不按分类限制字段 ----------------

def test_key_facts_cover_any_category():
    """「其他通知」没有专属字段表，但原文写了什么就该收什么。"""
    body = (
        "关于2026年暑期后勤服务安排的通知\n"
        "服务时间：2026年7月10日—8月20日\n"
        "服务地点：学生一食堂\n"
        "联系人：后勤处张老师\n"
        "电话：028-84616000\n"
    )
    parsed = rule_extract("关于2026年暑期后勤服务安排的通知", body, "2026-06-20")
    assert parsed.category == "其他通知"
    assert parsed.extra["服务时间"] == "2026年7月10日—8月20日"
    assert parsed.extra["服务地点"] == "学生一食堂"
    assert parsed.extra["联系人"] == "后勤处张老师"
    assert parsed.extra["电话"] == "028-84616000"


def test_key_facts_skip_page_noise():
    """来源/审核/上下篇导航不是正文信息，不能进字段表。"""
    body = (
        "来源：党委宣传部\n"
        "审核：张三\n"
        "上一条：关于开展消防演练的通知\n"
        "发布时间：2026年11月30日\n"
        "讲座主题：人工智能与教育\n"
        "讲座地点：图书馆报告厅\n"
    )
    parsed = rule_extract("讲座通知", body, "2026-11-30")
    assert parsed.extra["讲座主题"] == "人工智能与教育"
    assert parsed.extra["地点"] == "图书馆报告厅"
    # 发布日不能被当成讲座时间
    assert "2026年11月30日" not in str(parsed.extra.get("时间", ""))
    for key in ("来源", "审核", "上一条", "发布时间"):
        assert key not in parsed.extra


def test_key_facts_give_deadline_without_cue_word():
    """原文没写「截止」，只写「材料提交：12月20日」，也要能当截止。"""
    body = "请各学院于12月组织申报。\n材料提交：2026年12月20日\n联系人：李老师"
    parsed = rule_extract("项目申报通知", body, "2026-12-01")
    assert parsed.deadline_date == "2026-12-20"
    assert parsed.extra["材料提交"] == "2026年12月20日"


def test_key_facts_do_not_override_category_field():
    """分类专属字段已给出「时间」时，不再重复加一条同值的「讲座时间」。"""
    body = "讲座时间：2026年12月10日19:00\n时间：2026年12月10日19:00\n地点：图书馆报告厅"
    parsed = rule_extract("讲座通知", body, "2026-12-01")
    assert parsed.extra["时间"] == "2026年12月10日19:00"
    assert "讲座时间" not in parsed.extra


def test_range_without_spaces_takes_end_date():
    """「10月12日至11月30日」中间没有空格，也要取末端。"""
    parsed = rule_extract("任选课申报", "申报时间：2026年10月12日至11月30日（详见附件）。", "2026-10-10")
    assert parsed.deadline_date == "2026-11-30"


def test_range_with_hyphen_takes_end_date():
    """「10月13日-2026年10月15日」用的是半角连字符。"""
    parsed = rule_extract("采购公告", "1.报名时间：2026年10月13日-2026年10月15日\n2.比选时间另行通知", "2026-10-08")
    assert parsed.deadline_date == "2026-10-15"


def test_time_24_00_is_not_read_as_04_00():
    """「24:00」不能被截成 04:00；读不出合法时分就留空。"""
    parsed = rule_extract("征集通知", "作品征集截止时间为2026年9月30日24:00。", "2026-07-08")
    assert parsed.deadline_date == "2026-09-30"
    assert parsed.deadline_time is None


# ---------------- 标签取值、元信息过滤、对象纠偏 ----------------

def test_summary_skips_header_meta_and_title():
    """页眉「日期：… | 来源：…」不能当摘要，也不能退化成标题。"""
    body = (
        "日期：2026/12/7 10:26:37 | 来源：四川省教育考试院\n"
        "2026年下半年中小学教师资格考试（面试）将于12月5日至6日举行，"
        "为确保本次面试顺利实施，现将有关事宜公告如下。"
    )
    parsed = rule_extract(
        "四川省2026年下半年中小学教师资格考试（面试）考前公告", body, "2026-11-29"
    )
    assert "来源" not in (parsed.summary or "")
    assert parsed.summary != "四川省2026年下半年中小学教师资格考试（面试）考前公告"
    assert "将于12月5日至6日举行" in (parsed.summary or "")


def test_exam_audience_is_candidate_not_teacher():
    """「教师资格考试」里的「教师」是考试名，对象是考生。"""
    parsed = rule_extract(
        "四川省2026年下半年中小学教师资格考试（面试）考前公告",
        "考生须于12月5日至6日参加面试。",
        "2026-11-29",
    )
    assert parsed.audience == ["考生"]


def test_exam_fields_from_labels_and_print_deadline():
    """标签与值被换行拆开时也要取到；考试类没有报名环节，截止取准考证打印末日。"""
    body = (
        "一、时间安排\n准考证下载打印时间：\n2026年11月30日至12月6日。\n"
        "面试时间：\n2026年12月5日至12月6日（具体时间及考点信息以准考证为准）。\n"
        "成绩查询时间：\n2027年1月8日。"
    )
    parsed = rule_extract(
        "四川省2026年下半年中小学教师资格考试（面试）考前公告", body, "2026-11-29"
    )
    assert parsed.category == "考试安排"
    assert parsed.extra["准考证打印"] == "2026年11月30日至12月6日"
    assert parsed.extra["考试时间"] == "2026年12月5日至12月6日"
    assert parsed.extra["成绩查询"] == "2027年1月8日"
    assert parsed.deadline_date == "2026-12-06"


def test_volunteer_filling_uses_range_end_and_platform():
    """「征集志愿」属升学就业，不是志愿服务；报名方式要带上网址。"""
    body = (
        "本次征集志愿填报时间为2026年12月9日8:00—11日17:00。"
        "符合条件的考生应在规定时间内登录四川省教育考试考生综合服务平台"
        "（网址：https://ks.sceea.cn），选择“成人高考”点击“征集志愿填报”。"
    )
    parsed = rule_extract("关于做好2026年成人高考征集志愿填报工作的通知", body, "2026-12-07")
    assert parsed.category == "升学就业"
    assert parsed.deadline_date == "2026-12-11"
    assert parsed.deadline_time == "17:00"
    assert "ks.sceea.cn" in (parsed.application_method or "")
    assert parsed.requirements == []


def test_discipline_clause_is_not_material():
    body = (
        "考试过程中有违反考试纪律或提供虚假信息的，将按照《国家教育考试违规处理办法》处理。"
        "考生须持有效身份证件原件参加考试。"
    )
    parsed = rule_extract("某考试公告", body, "2026-11-29")
    assert all("纪律" not in item for item in parsed.requirements)
    assert any("身份证件" in item for item in parsed.requirements)
