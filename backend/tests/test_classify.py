"""分类：标题优先，正文只取开头一段；历史错标能被纠正。

这两个问题都来自真实数据：
- 学院站侧栏带「创新创业学院」，全文匹配把采购公告判成创新创业；
- 「活动」类没有规则，非遗文化周落到「其他通知」，而库里活动类塞满维修采购公告。
"""
from app.crawlers.base import ArticleContent, ListEntry
from app.models import Notice, Source
from app.services.ai_client import classify_category, extract_category_extra
from app.services.reclassify import reclassify_notices, title_category

# 真实页面正文：导航里先出现学院名，采购信息在后面
_NAV_POLLUTED = (
    "创新创业学院\n\n学院作为采购人拟对成都大学技术转移学院长廊维修项目进行比选，"
    "欢迎符合条件的供应商参与。"
)


def test_站点名不再污染分类():
    verdict = classify_category("成都大学技术转移学院长廊维修项目采购公告", _NAV_POLLUTED)
    assert verdict == "招投标"


def test_标题里带学院名也按采购判定():
    """「创新创业学院……项目采购公告」是招投标，不能被标题里的学院名带跑。"""
    verdict = classify_category("成都大学创新创业学院2026年拔尖人才特训营项目采购公告")
    assert verdict == "招投标"


def test_活动类能识别文化周与运动会():
    assert classify_category("关于举办成都大学2026年校园非遗文化周的通知") == "活动"
    assert classify_category("关于举办成都大学第七届趣味运动会的通知") == "活动"


def test_竞赛优先于活动():
    """「举办」是活动类的弱信号，不能把竞赛抢走。"""
    assert classify_category("关于举办2026年新锐设计竞赛的通知") == "竞赛"


def test_讲座优先于就业指导():
    assert classify_category("就业指导讲座通知") == "讲座"


def test_科创只是账号名时不判成创新创业():
    """公众号叫「cdu学长科创工作室」，每条标题都带「科创」，不能整号归到创新创业。"""
    assert classify_category("【CDU学长科创工作室】科创室2025年招新通知") == "活动"
    assert classify_category("薪火相传十一载！计算机学院学长科创工作室换届大会圆满举行") == "活动"
    assert classify_category("科创室算法方向招新｜从零开始，学会用算法解决问题") == "活动"


def test_真正的双创事务仍归创新创业():
    """收紧的是「科创」二字，不是双创业务本身。"""
    assert classify_category("关于开展2026年大学生创新创业训练计划项目申报的通知") == "创新创业"
    assert classify_category("关于2026年科创项目结题验收的通知") == "创新创业"


def test_人物报道单独成类():
    """公众号会发保研、优秀学生的人物稿；这类写「人」的内容要单独一类，不能混进竞赛。"""
    assert classify_category("科创先锋｜行胜于言，追求卓越——何智恒") == "人物风采"
    assert classify_category("保研北大！她用四年时间把热爱做成专业") == "人物风采"
    assert classify_category("【人物】李思远：从竞赛小白到国赛一等奖") == "人物风采"
    assert classify_category("国家奖学金获得者风采展示") == "人物风采"


def test_人物稿规则不抢通知与活动():
    """「评选」「分享会」「返校」在场时仍是原类别，否则人物规则会把整批通知吃掉。"""
    assert classify_category("关于评选2025年优秀学生标兵的通知") == "竞赛"
    assert classify_category("2025年推免工作通知") == "升学就业"
    assert classify_category("优秀校友成长故事分享会") == "讲座"
    assert classify_category("优秀校友返校参加校庆活动") == "活动"


def test_人物稿抽出姓名去向与荣誉():
    extra = extract_category_extra(
        "人物风采", "科创先锋｜行胜于言——何智恒", "他保研至浙江大学，曾获国家奖学金。"
    )
    assert extra == {"人物": "何智恒", "去向": "浙江大学", "荣誉": "国家奖学金"}


def test_人物稿认栏目式标题与推免去向写法():
    """真实数据里标题是「计橙风采|黄月：……」，去向写在「推免去向：西安电子科技大学」。"""
    extra = extract_category_extra(
        "人物风采",
        "计橙风采|黄月：认真对待当下，直博西电人工智能安全",
        "推免去向：西安电子科技大学（直博）\n学姐来自成都大学计算机学院。",
    )
    assert extra["人物"] == "黄月"
    assert extra["去向"] == "西安电子科技大学"


def test_无信号时落到其他通知():
    assert classify_category("关于校内路灯检修的说明", "近期将分段检修。") == "其他通知"


def test_标题没信号时看正文开头():
    body = "为丰富同学们的课余生活，学校将举办系列活动。\n\n具体安排另行通知。"
    assert classify_category("关于2026年秋季学期有关事项的通知", body) == "活动"


def test_正文后段的词不参与分类():
    """正文 200 字之后出现的关键词不该决定类别，否则页脚能左右分类。"""
    body = (
        "为做好本学期相关工作，现将有关事项通知如下："
        + "请各单位按时报送材料，逾期不再受理。" * 8
        + "本次竞赛相关工作由教务处负责解释。"
    )
    assert classify_category("关于做好本学期有关工作的通知", body) == "其他通知"


def test_只按标题判定不改无把握的记录():
    """标题没有命中就不干预，避免用弱信号覆盖已有分类。"""
    assert title_category("关于做好本学期有关工作的通知") is None
    assert title_category("成都大学技术转移学院长廊维修项目采购公告") == "招投标"


def _seed(db, title: str, category: str, body: str = "正文") -> Notice:
    source = db.query(Source).filter(Source.id == 1).first()
    if source is None:
        source = Source(id=1, name="测试来源", url="https://example.com", parser_key="generic")
        db.add(source)
        db.commit()
    notice = Notice(
        source_id=source.id,
        title=title,
        original_url=f"https://example.com/{abs(hash(title)) % 100000}",
        published_at="2026-11-20",
        body_text=body,
        content_hash=f"h{abs(hash(title)) % 100000}",
        category=category,
        summary=body[:30],
        ai_status="done",
    )
    db.add(notice)
    db.commit()
    return notice


def test_历史错标被纠正(db):
    """活动类里塞着的维修采购公告要改回招投标，并换掉该类专属字段。"""
    wrong = _seed(db, "双创服务中心维修工程项目采购公告", "活动", "学院拟对维修工程进行采购。")
    right = _seed(db, "关于举办非遗文化周的通知", "活动", "现将活动安排通知如下。")
    unsure = _seed(db, "关于做好有关工作的通知", "实践", "请各单位报送材料。")

    result = reclassify_notices(db)

    assert result["changed"] == 1
    db.refresh(wrong)
    db.refresh(right)
    db.refresh(unsure)
    assert wrong.category == "招投标"
    assert right.category == "活动"
    assert unsure.category == "实践"  # 标题没信号，保持原样


def test_公示类换类后补上公示期截止(db):
    body = "现将拟获奖名单予以公示，公示期为2026年11月20日至2026年11月26日。"
    notice = _seed(db, "成都大学第二届评选结果公示", "竞赛", body)

    reclassify_notices(db)

    db.refresh(notice)
    assert notice.category == "公示"
    assert notice.deadline_date == "2026-11-26"


# ---------------- 附件兜底 ----------------

class _FakeCrawler:
    parser_key = "fake"

    def __init__(self, article: ArticleContent):
        self._article = article

    def configure(self, url: str) -> None:
        pass

    def fetch_list(self):
        return [ListEntry(title=self._article.title, url="https://example.com/n/1")]

    def fetch_article(self, url: str):
        return self._article


def _run_sync(monkeypatch, article, attachment_text=""):
    from app.services import sync as sync_module

    calls = {"attachment": 0}

    def fake_read(url, name):
        calls["attachment"] += 1
        return {"name": name, "content": attachment_text, "unsupported": ""}

    monkeypatch.setattr(sync_module, "get_crawler", lambda key: _FakeCrawler(article))
    monkeypatch.setattr(sync_module, "read_attachment_text", fake_read)
    return sync_module, calls


def test_正文为空时读附件再抽(db, monkeypatch):
    article = ArticleContent(
        title="关于2026年新锐设计竞赛报名的通知",
        body_text="",
        published_at="2026-11-20",
        attachments=[{"name": "报名说明.docx", "url": "https://example.com/a.docx"}],
    )
    sync_module, calls = _run_sync(monkeypatch, article, "报名截止时间：2026年12月20日。")
    source = _seed_source(db)

    stats = sync_module.sync_source(db, source)

    notice = db.query(Notice).filter(Notice.original_url.like("%example.com/n/1%")).first()
    assert stats["added"] == 1
    assert calls["attachment"] == 1
    assert "【附件内容】" in notice.body_text
    assert notice.deadline_date == "2026-12-20"


def test_正文完整且已抽到截止时不读附件(db, monkeypatch):
    """避免为了保险给每条通知都下一次附件，拖慢同步。"""
    article = ArticleContent(
        title="关于2026年新锐设计竞赛报名的通知",
        body_text=(
            "为提升同学们的创新能力，学校决定举办2026年新锐设计竞赛，"
            "报名截止时间2026年12月20日，请各学院组织学生报名。"
            "本次竞赛面向全校在校本科生，鼓励跨学院组队参加，每队不超过五人，"
            "作品须为原创，具体要求见附件说明。"
        ),
        published_at="2026-11-20",
        attachments=[{"name": "报名说明.docx", "url": "https://example.com/a.docx"}],
    )
    sync_module, calls = _run_sync(monkeypatch, article, "报名截止时间：2026年12月20日。")
    source = _seed_source(db)

    sync_module.sync_source(db, source)

    assert calls["attachment"] == 0


def _seed_source(db) -> Source:
    source = Source(
        id=9,
        name="附件测试来源",
        url="https://example.com/list",
        parser_key="fake",
        enabled=True,
    )
    db.add(source)
    db.commit()
    return source
