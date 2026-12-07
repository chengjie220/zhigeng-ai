"""AI 结构化提取：LLM（OpenAI 兼容）为主，规则提取为降级方案。

原则（与赛事规则一致）：
- 没有明确依据的字段返回 null，不编造；
- 重要字段的证据片段必须能在原文中匹配，否则该字段作废（前端显示待核实）；
- 不把发布日期当成报名截止日期；原文没有时分时不补 23:59；
- LLM 调用失败时降级到规则提取，两者都失败才标记 failed。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import get_settings
from app.services.extract import parse_cn_date

PROMPT_VERSION = "v7"

SYSTEM_PROMPT = (
    "你是高校通知信息抽取器。只从给定正文中提取信息，禁止编造。"
    "输出一个 JSON 对象，字段："
    "category(优先从竞赛/创新创业/升学就业/就业指导/实践/活动/讲座/人物风采/考试安排/选课成绩/学籍毕业/党团事务/公示/招投标/奖惩处分 十五类中选最贴切的一类；"
    "考研、考公、考编、招聘归升学就业；保研经验、优秀学生、校友故事这类写人的报道归人物风采。若都不贴切，用原文里的核心事务名作为新类别，例如『馆务公告』『后勤服务』，不要硬塞进『活动』)、summary(不超过100字的摘要)、"
    "audience(字符串数组，如[\"在校本科生\"])、"
    "deadline_date(报名/填报/申请/申报的截止日期，或公示期截止日；写成「填报时间为12月9日8:00—11日17:00」这类区间时取结束日，格式YYYY-MM-DD，没有则null)、"
    "deadline_time(截止具体时分，格式HH:MM，原文没写则null)、"
    "requirements(报名要求字符串数组)、application_method(报名方式，没有则null)、"
    "extra(对象：按分类提取专属字段，键必须是原文用词——"
    "竞赛可含『级别』『团队规模』；公示可含『公示对象』『异议反馈』『公示单位』；"
    "讲座可含『时间』『地点』『主讲人』『主办单位』；"
    "活动可含『时间地点』『主办单位』；实践可含『实践地点』『服务时长』；"
    "升学就业可含『考试时间』『招录单位』『准考证打印』；考试安排可含『考试时间』『考试地点』『填报时间』『准考证打印』；选课成绩可含『办理事项』『平台入口』『考核时间』；学籍毕业可含『办理事项』『所需材料』；招投标可含『采购标的』『中选候选人』『异议反馈』；人物风采可含『人物』『去向』『荣誉』。"
    "只填原文明确写出的，没写就不要放进 extra。"
    "上面只是常见举例，不是封闭清单：原文用「标签：值」写明的其它信息（如培训时间、服务期限、名额、费用、平台入口、群号）"
    "也要一并收进 extra，键名照抄原文用词，总数不超过 10 个)、"
    "evidence(对象：为deadline_date/application_method/audience各给一句能佐证的原文片段)。"
    "注意：发布时间不是截止日期；evidence里的片段必须逐字来自原文。"
)


class ParsedNotice(BaseModel):
    category: str | None = None
    summary: str | None = None
    audience: list[str] = Field(default_factory=list)
    deadline_date: str | None = None
    deadline_time: str | None = None
    requirements: list[str] = Field(default_factory=list)
    application_method: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)


# ---------------- 证据校验 ----------------

def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _loose(text: str) -> str:
    """只留汉字与字母数字：全角标点、括号、换行差异不该让证据作废。"""
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")


def _date_present(iso: str, body: str) -> bool:
    """正文里是否真的出现过这个日期（容忍三种写法）。"""
    if not iso or len(iso) != 10:
        return False
    parts = iso.split("-")
    if len(parts) != 3:
        return False
    y, m, d = parts
    try:
        mi, di = int(m), int(d)
    except ValueError:
        return False
    n = _normalize(body)
    return any(
        s in n
        for s in (
            f"{y}年{mi}月{di}日",
            f"{y}年{m}月{d}日",
            f"{y}-{m}-{d}",
            f"{y}/{m}/{d}",
            f"{y}.{m}.{d}",
        )
    )


def _date_evidence(iso: str, body: str) -> str | None:
    """正文确实写明了这个日期、且那句话带截止线索时，用原句当证据。

    模型给的 evidence 常因排版（全角标点、换行）对不上原文，但日期本身是对的。
    这种情况下把证据换成正文原句，而不是把日期一起丢掉。
    """
    if not iso or not _date_present(iso, body):
        return None
    for sentence in _sentences(body):
        if not _DEADLINE_CUE.search(sentence):
            continue
        if _deadline_date_in(sentence) == iso:
            return sentence[:160]
    return None


def validate_evidence(parsed: ParsedNotice, body: str) -> ParsedNotice:
    """证据片段必须能在原文中找到；找不到则字段作废。

    两处放宽，都是为了「有依据的字段别白丢」：
    1) 先比去空白文本，再比只留汉字字母数字的文本——公众号排版的全角标点、
       强制换行、括号差异很常见，不该因此判为编造；
    2) deadline 证据对不上时，只要那个日期确实出现在正文里，就保留日期、
       只是不附证据，而不是把整个截止日丢掉。
    """
    norm_body = _normalize(body)
    loose_body = _loose(body)
    clean_evidence: dict[str, str] = {}
    for field, snippet in parsed.evidence.items():
        if snippet and (
            _normalize(snippet) in norm_body
            or (len(_loose(snippet)) >= 8 and _loose(snippet) in loose_body)
        ):
            clean_evidence[field] = snippet.strip()
            continue
        # 证据不可验证 → 该字段作废；但截止日若能独立佐证则保留
        if field == "deadline_date":
            repaired = _date_evidence(parsed.deadline_date or "", body)
            if repaired:
                clean_evidence["deadline_date"] = repaired
                continue
            parsed.deadline_date = None
            parsed.deadline_time = None
        elif field == "application_method":
            parsed.application_method = None
        elif field == "audience":
            parsed.audience = []
    parsed.evidence = clean_evidence

    # 分类专属字段同样要求逐字来自原文，避免 LLM 编造级别、主讲人等
    clean_extra: dict[str, Any] = {}
    for key, value in parsed.extra.items():
        if isinstance(value, str) and value.strip() and (
            _normalize(value) in norm_body
            or (len(_loose(value)) >= 4 and _loose(value) in loose_body)
        ):
            clean_extra[key] = value.strip()
        elif isinstance(value, list):
            kept = [v for v in value if isinstance(v, str) and _normalize(v) in norm_body]
            if kept:
                clean_extra[key] = kept
    parsed.extra = clean_extra
    return parsed


# ---------------- 规则降级提取 ----------------

_SENT_SPLIT = re.compile(r"[。！？；\n]")
# 版面元信息行：日期/来源/审核/分享到 之类，抄进摘要、字段或材料全是噪音。
# 原来只挡「来源/审核」，考试院这类页面开头是「日期：2026/12/7 10:26:37 | 来源：…」，
# 整行被当成摘要。
_META_LINE = re.compile(
    r"^\s*(?:日期|发布时间|更新时间|时间|来源|分享到|分享|编辑|责任编辑|审核|校对|"
    r"排版|供稿|供稿单位|撰稿|摄影|阅读|点击|浏览|字号|打印|关闭|上一篇|下一篇|"
    r"上一条|下一条|附件|相关阅读|当前位置|您现在的位置|栏目|标签|作者|文：|来稿)\s*[:：]?"
)
_META_INLINE = re.compile(
    r"(?:日期|发布时间|更新时间)\s*[:：]\s*20\d{2}[/\-.]\d{1,2}[/\-.]\d{1,2}[^|｜\n]{0,8}[|｜]\s*来源"
)
# 「标签：值」——公众号和考试院公告大量用这种结构，且常被换行拆开
_LABEL_ONLY = re.compile(r"^[\u4e00-\u9fa5A-Za-z（）()·/]{2,16}\s*[:：]\s*$")
_LABEL_VALUE = re.compile(r"^([\u4e00-\u9fa5A-Za-z（）()·/]{2,16})\s*[:：]\s*(.+)$")
_URL = re.compile(r"https?://[^\s，。；、）)】]+")


def _is_meta(sentence: str) -> bool:
    """页眉页脚式的元信息：不能当摘要、依据或材料。"""
    text = (sentence or "").strip()
    if not text:
        return True
    if _META_INLINE.search(text):
        return True
    return bool(_META_LINE.match(text))


def _clip(text: str, limit: int) -> str:
    """截断到 limit 字，尽量在标点处收尾。

    结果必须是原文子串——证据校验要把值丢回正文里逐字找，自己拼省略号会让整条作废。
    """
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("，", "、", "；", "：", "。"):
        idx = cut.rfind(sep)
        if idx >= limit * 0.6:
            return cut[:idx]
    return cut


def _is_date_only(sentence: str) -> bool:
    """整句只有日期/时分（如「2026年12月9日8:00—11日17:00」），不能当摘要。"""
    rest = _DATE_TOKEN.sub("", sentence or "")
    rest = _TIME.sub("", rest)
    rest = re.sub(r"[\s:：.．\-—－–~～至到、，。；()（）年月日]", "", rest)
    return len(rest) < 6


def _date_window(text: str) -> str:
    """取一句里的日期区间，保留原文写法：2026年12月5日至12月6日。"""
    tokens = list(_DATE_TOKEN.finditer(text or ""))
    if not tokens:
        return ""
    start, end = tokens[0].start(), tokens[-1].end()
    if len(tokens) == 1:
        after = _TIME.search(text[end : end + 6])
        if after:
            end = end + after.end()
    return text[start:end].strip()


def _labeled_values(sentences: list[str]) -> list[tuple[str, str]]:
    """把「标签：值」句拆成 (标签, 值)，供按标签名取值。"""
    out: list[tuple[str, str]] = []
    for s in sentences:
        m = _LABEL_VALUE.match(s)
        if m and not _is_meta(s):
            out.append((m.group(1).strip(), m.group(2).strip()))
    return out


def _label_value(
    sentences: list[str],
    pattern: re.Pattern[str],
    mode: str = "window",
    limit: int = 100,
) -> str | None:
    """按标签名取值：mode=window 取里面的日期区间，mode=text 取标签后的整段。"""
    for label, value in _labeled_values(sentences):
        if not pattern.match(label):
            continue
        if mode == "window":
            window = _date_window(value)
            if window:
                return window
        if value:
            return _clip(value, limit)
    return None


def _method_snippet(sentence: str, limit: int = 160) -> str:
    """报名方式取一句，但以网址为中心：从「登录/通过」起，带上网址后的一小段操作说明。"""
    m = _URL.search(sentence)
    if not m:
        return _clip(sentence, limit)
    start = 0
    for kw in ("登录", "通过", "请于", "网址", "平台", "系统"):
        idx = sentence.rfind(kw, 0, m.start())
        if idx > 0:
            start = idx
            break
    end = min(len(sentence), m.end() + 40)
    return _clip(sentence[start:end], limit)
# 截止提示词：除了「截止/请于」这类直白写法，还要认「申请时间：即日起至7月20日」
# 这种只写流程名、不写「截止」二字的表述（招生简章、申报通知里极常见）。
# 「申请时间」必须带上「时间/日期/期限」才收，否则「申请条件：2026年应届」会被误当截止。
_DEADLINE_CUE = re.compile(
    r"截止|截至|请于|之前|前提交|前完成|前报送|前报名|前填报|"
    r"(?:报名|申请|申报|提交|报送|受理|征集|填报|上传|推荐|遴选)\s*(?:时间|日期|期限|起止)|"
    r"报名时间|填报时间|即日起|自即日起|起至"
)
# 「截至10月30日，主馆共有20名讲解志愿者参与，累计开展讲解活动70余场次」——
# 这里的「截至」是统计口径，不是报名截止。只认「截至」后面紧跟统计词的那种，
# 避免误伤「报名截止时间截至10月30日」这类真正的截止表述。
_STAT_CUE = re.compile(
    r"截至[^。！？]{0,14}?(累计|共计|共有|已达|达到|完成|服务|开展|覆盖|参与|余人|余场)"
)
_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)")
# 一个句子里可能出现的多个日期：用于「报名时间：A——B」取区间末端 B
_DATE_TOKEN = re.compile(r"20\d{2}\s*[年./-]\s*\d{1,2}\s*[月./-]\s*\d{1,2}\s*日?")
# 中文正文里「至/到」两侧一般不带空格，连接号也常写成半角「-」，
# 只认带空格的「至」会把「10月12日至11月30日」判成单日期，取到起始日。
_RANGE_CUE = re.compile(r"——|—|–|～|~|至|到|--|-(?=20\d{2}|\d{1,2}\s*月|\d{1,2}\s*日)")
# 区间末端省略月份：「2026年12月9日8:00—11日17:00」里的「11日」
_END_DAY = re.compile(r"[—\-–~～至到]\s*(\d{1,2})\s*日")
# 摘要优先选有通知实义的句子，跳过公众号/校园宣传页的校训、理念短文
_SUMMARY_CUE = re.compile(
    r"报名|招聘|公告|通知|开展|组织|申报|评选|公示|截止|录取|招录|考试|讲座|活动|遴选|选拔|"
    r"比选|招募|征集|培训|比赛|大赛|竞赛|论坛|座谈|宣讲|评审|举办|面向"
)
# 通知开头常见的「现将…」「将于…」，比关键词更能代表整篇在说什么
_SUMMARY_LEAD = re.compile(r"将于|现将|现将有关|通知如下|公告如下|有关事项|为确保|组织开展|决定")
# 称呼语不算摘要内容
_SALUTATION = re.compile(
    r"^(?:各学院|各部门|各单位|各二级学院|全校师生|全校同学|各位同学|同学们|"
    r"各位老师|老师们|各部门负责人)\s*[:：]\s*"
)
_CATEGORY_RULES = [
    ("公示", re.compile(r"公示|拟获奖|拟推荐|名单公示|异议")),
    # 「XX项目采购公告」是招投标，哪怕标题里带着「创新创业学院」——
    # 采购/比选/招标是最硬的信号，必须排在竞赛与创新创业之前
    ("招投标", re.compile(r"比选|招标|采购|中标|磋商|询价|中选候选人")),
    # 人物报道：写「人」不写「事」——保研经验、优秀学生、校友故事都归这里。
    # 排在竞赛之前，才能接住「【人物】李思远：从竞赛小白到国赛一等奖」这种标题；
    # 否定断言负责挡住组织事务词，否则「优秀学生标兵评选通知」会被抢成人物稿，
    # 「校友分享会」「校友返校活动」也会从讲座、活动类里掉出来。
    ("人物风采", re.compile(
        r"^(?!.*(?:报名|评选|评比|申报|申请|招聘|招标|采购|比选|公示|返校|校庆|"
        r"分享会|讲座|报告会|论坛|沙龙|培训))"
        r".*(?:人物|专访|风采|榜样|标兵|先锋(?!岗)|优秀毕业生|保研|十佳大学生|"
        r"优秀校友|校友故事|成长故事|获得者|青春榜样|青春之星|追梦人|奋斗者)"
    )),
    ("竞赛", re.compile(r"竞赛|比赛|大赛|选拔赛|挑战赛|评比|评选")),
    # 党课带「培训」二字，须先于讲座命中
    ("党团事务", re.compile(r"党校|党课|入党积极分子|发展对象|党支部|团委|团员|主题团日")),
    ("讲座", re.compile(r"讲座|报告会|论坛|培训|分享会|沙龙")),
    # 招聘会是可参加的活动，先于升学就业命中；考研仍归升学就业
    ("就业指导", re.compile(r"就业指导|公考|留学|简历|访企拓岗|企业参访|招聘会|梦想企航")),
    # 考研先于「考试安排」命中，避免研究生招生考试被误判成普通考试
    ("升学就业", re.compile(
        r"考研|研究生招生|硕士研究生|推免|考公|公务员|国考|省考|选调生|"
        r"事业单位|事业编|招考|招录|招聘|校招|报名确认|"
        # 高考/征集志愿/录取也是升学，不补进来会被下面的「志愿」判成实践
        r"高考|征集志愿|志愿填报|录取|招生章程|自主招生"
    )),
    ("考试安排", re.compile(r"四六级|口语考试|考试|期中|期末|准考证|考室|候考")),
    ("选课成绩", re.compile(r"选课|成绩|课表|选修课|通识|慕课|智慧树|尔雅|重修|学分")),
    ("学籍毕业", re.compile(
        r"学籍|转专业|休学|复学|毕业设计|毕业论文|在读证明|学历|学位|保留入学资格"
    )),
    # 「科创」单独出现时多数是账号名/组织名（如「学长科创工作室」），不是双创项目信号。
    # 必须带上项目/申报/立项/结题这类词才算创新创业，避免一个号的每条推文都被归到同一类。
    ("创新创业", re.compile(
        r"创新创业|大学生创新训练|大创|科创(?:项目|基金|赛事|比赛|申报|立项|结题|成果)|"
        r"启智计划|萤火虫计划|项目申报|结题验收"
    )),
    ("奖惩处分", re.compile(r"处分|违纪|警告|表彰|奖励|评优|荣誉称号")),
    # 单独的「志愿」会把「征集志愿填报」抢走，必须带否定断言
    ("实践", re.compile(r"志愿服务|志愿(?!填报|征集)|社会实践|三下乡|支教|服务队|实习|实践活动|劳动教育")),
    # 学生组织自己的活动：招新、换届、总结/动员大会。
    # 这类标题常带「科创」「工作室」，必须在创新创业之后但先于泛化的「活动」接住，
    # 否则会落到「其他通知」进「新发现」组。
    ("活动", re.compile(
        r"招新|纳新|换届|社团|学生会|研究生会|工作室|宣讲会|见面会|总结大会|动员大会"
    )),
    # 「活动」必须排在最后兜底：标题带「举办」的竞赛/讲座/培训已被前面接走，
    # 否则非遗文化周、运动会这类校园活动会落到「其他通知」进「新发现」组
    ("活动", re.compile(
        r"活动|文化周|艺术节|运动会|社团|招新|演出|晚会|展览|读书节|游园|开放日|举办"
    )),
]
_AUDIENCE_RULES = [
    # 考试类通知的对象是考生，必须排在「教师」前面：
    # 「教师资格考试」标题里带「教师」二字，先命中会把考生写成教师
    ("考生", re.compile(r"考生|应试人员|参考人员")),
    ("应届毕业生", re.compile(r"应届毕业生|应届生")),
    ("在校本科生", re.compile(r"本科生")),
    ("在校研究生", re.compile(r"研究生")),
    ("全校学生", re.compile(r"全校学生|全体学生|在校学生|在校生")),
    ("全校师生", re.compile(r"全校师生|全体师生|师生")),
    # 「教师资格」「招聘教师」里的「教师」是考试名/岗位，不是对象；
    # 也不收裸「老师」——联系人「白老师」不是受众
    ("教师", re.compile(r"(?<![招聘资])教师(?!资格|招聘|招考|考试|岗位|编制|节)|教职工|各位老师|全体老师")),
    ("应聘人员", re.compile(r"应聘人员|求职者|应聘者|报考人员")),
]
# 强线索：句子里直接说了「怎么报名」
_METHOD_STRONG = re.compile(
    r"报名方式|报名渠道|提交至|报送至|发送至|现场报名|扫码报名|报名邮箱|报名系统|"
    r"通过.{0,12}报名"
)
# 泛线索：考试院/公众号常写「登录××平台、网址」，但这些词也满页都是
_METHOD_CUE = re.compile(r"登录|网址|网站|平台|系统|入口|填报|上传")
# 材料清单的线索：「提交/携带/材料/复印件」，以及资格审查里常见的「须提供」。
# 单用「要求」「条件」会把「二、供应商资格和资质要求：」这种小标题当成材料。
_REQUIRE_CUE = re.compile(
    r"须提供|需提供|应提交|提交|携带|材料|复印件|加盖|上传|填报|"
    r"证件|原件|证明|报名表|申请表|照片|身份证"
)
# 纪律条款、违规处理不是报名材料，命中就整句丢弃
_REQUIRE_SKIP = re.compile(r"纪律|违规|违纪|处分|处理办法|处罚|禁止|虚假")
# 材料类句子的强特征：带这些词的才算「要准备的东西」
_MATERIAL_CUE = re.compile(
    r"材料|复印件|证件|证书|证明|附件|报名表|申请表|表格|加盖|原件|扫描件|照片|"
    r"身份证|作品|论文|报告|计划书|简历|推荐信"
)
# 章节小标题不参与摘要与材料抽取
_HEADING = re.compile(r"^[一二三四五六七八九十]{1,3}\s*[、.．]|^\d{1,2}\s*[、.．]|^（[一二三四五六七八九十\d]{1,3}）")
# 编号条目（不论长短）都不当摘要：它们只讲一个点，拼不成概述
_SUMMARY_SKIP = re.compile(
    r"^(?:[一二三四五六七八九十]{1,3}\s*[、.．]|\d{1,2}\s*[、.．)）]|（[一二三四五六七八九十\d]{1,3}）)"
)

MAX_SUMMARY = 100


def _sentences(body: str) -> list[str]:
    """切句，并把被换行拆开的「标签：值」重新接上。

    公众号与考试院公告常写成：
        准考证下载打印时间：
        2026年11月30日至12月6日
    只按换行切，会得到一句「有标签没值」和一句「只有日期」，任何字段都取不到。
    「考生须按规定持」+「有效身份证件原件」这类断句同理。
    """
    parts = [p.strip() for p in _SENT_SPLIT.split(body or "") if p and p.strip()]
    merged: list[str] = []
    for part in parts:
        prev = merged[-1] if merged else ""
        if prev and not _is_meta(prev) and (
            _LABEL_ONLY.match(prev)
            or (len(prev) <= 24 and prev.endswith(("持", "须持", "携带", "凭", "需提交")))
        ):
            merged[-1] = f"{prev}{part}"
        else:
            merged.append(part)
    return merged


def _deadline_date_in(text: str) -> str | None:
    """截止句写了日期区间时取末端，否则取第一个日期。

    公众号常把「报名时间：」和「2026年12月1日——12月5日」拆成两行，
    且开始日不等于截止日；直接 parse_cn_date 会把开始日当成截止。
    还有一种写法：末端省略月份，如「2026年12月9日8:00—11日17:00」，
    此时「11日」不会被日期正则捕获，需要单独按区间末端补月份。
    """
    tokens = [m.group(0) for m in _DATE_TOKEN.finditer(text)]
    if len(tokens) >= 2 and _RANGE_CUE.search(text):
        # 区间末端常省略年份（2026年11月30日至12月6日），沿用起始日期的年份
        head = re.search(r"(20\d{2})\s*[年./-]", text)
        return parse_cn_date(tokens[-1], default_year=int(head.group(1)) if head else None)
    if len(tokens) == 1 and _RANGE_CUE.search(text):
        end_day = _END_DAY.search(text)
        base = parse_cn_date(tokens[0])
        if end_day and base and len(base) == 10:
            year, month, start_day = base.split("-")
            day = int(end_day.group(1))
            if 1 <= day <= 31:
                mo = int(month)
                # 末端日小于起始日说明跨月：「12月30日—3日」是次年 1 月 3 日
                if day < int(start_day):
                    mo += 1
                    if mo > 12:
                        mo, year = 1, str(int(year) + 1)
                return f"{year}-{mo:02d}-{day:02d}"
    if not tokens:
        return None
    return parse_cn_date(tokens[0])


def _first_group(pattern: re.Pattern[str], text: str) -> str | None:
    m = pattern.search(text)
    if not m:
        return None
    # 有的规则只写了整体匹配（如「国家级|省级|…」），没有捕获组；
    # 此时取 group(0)，避免 group(1) 抛 IndexError 中断整轮同步或分类纠正。
    value = m.group(1) if m.lastindex else m.group(0)
    return value.strip() if value else None


def _sentence_with(sentences: list[str], cue: re.Pattern[str], limit: int = 80) -> str | None:
    """取第一句命中线索的句子；跳过来源/审核/发布时间这类版面元信息。

    否则「讲座时间」会匹配到「发布时间：2026年11月30日」，把发布日当成活动时间。
    """
    for s in sentences:
        if _is_meta(s):
            continue
        if cue.search(s):
            return s[:limit]
    return None


_DATE_TOKEN = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)


def _latest_date(text: str) -> str | None:
    """取区间里最晚的那天。

    「公示期为2026年11月20日至2026年11月26日」的截止日是 26 号，
    直接取第一个日期会把起始日当成截止日。区间后半段省略年份时沿用前一个年份。
    """
    year: int | None = None
    days: list[tuple[tuple[int, int], str]] = []
    for match in _DATE_TOKEN.finditer(text or ""):
        if match.group(1):
            year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        elif year is not None:
            month, day = int(match.group(4)), int(match.group(5))
        else:
            continue
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        days.append(((month, day), f"{year:04d}-{month:02d}-{day:02d}"))
    if days:
        return max(days)[1]
    return parse_cn_date(text)


# ---------------- 分类 ----------------
# 正文只取开头这一段参与分类。学院站的侧栏/页脚常带「创新创业学院」「竞赛」等字样，
# 拿全文匹配会把一条采购公告判成「创新创业」。
CLASSIFY_HEAD_CHARS = 80
_CLASSIFY_NOISE = (
    "来源", "文：", "来稿", "发布时间", "审核", "编辑", "浏览次数",
    "通知公告", "首页", "学院概况", "版权所有",
)


def _classify_head(body: str) -> str:
    """取正文开头一小段：跳过来源/审核等元信息行，截断到 80 字。"""
    for sentence in _sentences(body):
        if len(sentence) < 6 or sentence.startswith(_CLASSIFY_NOISE):
            continue
        return sentence[:CLASSIFY_HEAD_CHARS]
    return (body or "").strip()[:CLASSIFY_HEAD_CHARS]


def classify_category(title: str, body: str = "") -> str:
    """判定类别：标题优先，标题没有信号时再看正文开头 80 字。

    标题是编辑写的，不带侧栏噪声；正文只在开头范围内参与，避免页脚污染。
    """
    title = title or ""
    for name, pattern in _CATEGORY_RULES:
        if pattern.search(title):
            return name
    head = _classify_head(body)
    for name, pattern in _CATEGORY_RULES:
        if pattern.search(head):
            return name
    # 新网站的未知内容不能硬塞进「活动」，前端会按内容重新归类到「新发现」组
    return "其他通知"


_NAME_ONLY = re.compile(r"^[\u4e00-\u9fa5·]{2,4}$")
# 长横线优先，避免「——何智恒」被单横线切成「—何智恒」
_TITLE_SEPS = ("——", "—", "--", "｜", "|")


def person_name_in_title(title: str) -> str | None:
    """从标题末段或冒号前取人名；取到的不是 2-4 个汉字就放弃，不做猜测。"""
    title = (title or "").strip()
    for sep in _TITLE_SEPS:
        if sep in title:
            tail = title.rsplit(sep, 1)[-1]
            # 「计橙风采|黄月：认真对待当下」这种把姓名写在冒号前
            for candidate in (tail, tail.split("：")[0].split(":")[0]):
                candidate = candidate.strip(" 　：:，,。.！!？?、")
                if _NAME_ONLY.match(candidate):
                    return candidate
    head = re.sub(r"^【[^】]*】", "", title).split("：")[0].split(":")[0].strip()
    return head if _NAME_ONLY.match(head) else None


def extract_category_extra(category: str, title: str, body: str) -> dict[str, str]:
    """按分类提取专属字段。所有值都来自原文正则命中，不做推断。"""
    text = f"{title}\n{body}"
    sentences = _sentences(body)
    extra: dict[str, str] = {}

    if category == "公示":
        period = _sentence_with(sentences, re.compile(r"公示期|公示时间"), 100)
        if period:
            day = _latest_date(period)
            extra["公示期"] = period[:60]
            if day:
                extra["公示期截止"] = day
        obj = _sentence_with(sentences, re.compile(r"拟获奖|拟推荐|名单予以公示|公示对象"), 80)
        if obj:
            extra["公示对象"] = obj
        feedback = _sentence_with(sentences, re.compile(r"异议|反馈|申诉"), 100)
        if feedback:
            extra["异议反馈"] = feedback
        unit = _sentence_with(sentences, re.compile(r"公示单位|负责本次公示|受理"), 80)
        if unit:
            extra["公示单位"] = unit

    elif category == "竞赛":
        level = _first_group(re.compile(r"国家级|省级|市级|校级|院级"), text)
        if level:
            extra["级别"] = level
        team = _first_group(re.compile(r"(?:每队|团队|队伍)[^，。；\n]{0,12}?(\d+)\s*人"), text)
        if team:
            extra["团队规模"] = f"每队不超过 {team} 人"

    elif category == "讲座":
        speaker = _sentence_with(sentences, re.compile(r"主讲|邀请|教授|博士|学者|报告人"), 80)
        if speaker:
            extra["主讲人"] = speaker
        place = _first_group(re.compile(r"地点\s*[:：]?\s*([^，。；\n]{2,30})"), text)
        if place:
            extra["地点"] = place
        # 「(?<!发布)时间」：别把「发布时间：2026年11月30日」当成讲座时间
        when = _first_group(re.compile(r"(?<!发布)时间\s*[:：]?\s*([^，。；\n]{2,30})"), text)
        if when:
            extra["时间"] = when
        host = _first_group(re.compile(r"主办(?:单位)?\s*[:：]?\s*([^，。；\n]{2,30})"), text)
        if host:
            extra["主办单位"] = host

    elif category == "活动":
        place = _sentence_with(sentences, re.compile(r"地点|场地|举办地"), 80)
        if place:
            extra["时间地点"] = place
        host = _first_group(re.compile(r"主办(?:单位)?\s*[:：]?\s*([^，。；\n]{2,30})"), text)
        if host:
            extra["主办单位"] = host

    elif category == "升学就业":
        # 报名/填报窗口比单个截止日更好用（起止都能看到）
        window = _label_value(
            sentences,
            re.compile(r"^(?:网上报名|报名|填报|征集志愿填报|申报|确认)时间$"),
            mode="window",
        )
        if window:
            extra["报名时间"] = window
        exam_time = _label_value(
            sentences, re.compile(r"^(?:考试|笔试|初试|面试)时间$"), mode="window"
        ) or _sentence_with(sentences, re.compile(r"考试时间|笔试时间|初试时间|面试时间"), 90)
        if exam_time:
            extra["考试时间"] = exam_time
        unit = _first_group(
            re.compile(r"(?:招录|招生|招聘)单位\s*[:：]?\s*([^，。；\n]{2,30})"), text
        )
        if unit:
            extra["招录单位"] = unit
        admission = _sentence_with(sentences, re.compile(r"准考证|报名确认"), 100)
        if admission:
            extra["准考证打印"] = admission

    elif category == "创新创业":
        name = _sentence_with(sentences, re.compile(r"项目名称|项目名称为|项目："), 90)
        if name:
            extra["项目名称"] = name
        level = _first_group(re.compile(r"国家级|省级|市级|校级|院级"), text)
        if level:
            extra["项目级别"] = level

    elif category == "就业指导":
        when = _sentence_with(sentences, re.compile(r"活动时间|于\d+月\d+日"), 90)
        if when:
            extra["活动时间"] = when
        place = _sentence_with(sentences, re.compile(r"活动地点|地点|教室|报告厅"), 90)
        if place:
            extra["活动地点"] = place

    elif category == "党团事务":
        task = _sentence_with(sentences, re.compile(r"培训|党课|学习|发展对象|积极分子"), 100)
        if task:
            extra["办理事项"] = task
        who = _sentence_with(sentences, re.compile(r"对象|面向|参加人员"), 90)
        if who:
            extra["参与对象"] = who
        when = _sentence_with(sentences, re.compile(r"时间|地点"), 90)
        if when:
            extra["时间地点"] = when

    elif category == "人物风采":
        # 姓名写在标题里最靠得住（「……——何智恒」），正文里重名/职务太多，不猜
        name = person_name_in_title(title)
        if name:
            extra["人物"] = name
        # 去向有两种写法：正文里「推免去向：西安电子科技大学」或「保研至浙江大学」
        school = r"([\u4e00-\u9fa5A-Za-z]{2,14}(?:大学|学院|研究院|研究所))"
        for pattern in (
            re.compile(rf"(?:保研|推免|保送|考取|录取|直博)(?:至|到|入|往)?\s*{school}"),
            re.compile(rf"(?:去向|目标院校|录取院校|升学单位)\s*[:：]\s*{school}"),
        ):
            where = _first_group(pattern, text)
            if where:
                extra["去向"] = where
                break
        honor = _first_group(
            re.compile(
                r"(国家奖学金|国家励志奖学金|校长奖学金|校级?奖学金|"
                r"优秀毕业生|优秀学生干部|十佳大学生|三好学生|优秀共产党员)"
            ),
            text,
        )
        if honor:
            extra["荣誉"] = honor
        college = _first_group(re.compile(r"([\u4e00-\u9fa5]{2,10}学院)"), text)
        if college:
            extra["学院"] = college

    elif category == "奖惩处分":
        who = _sentence_with(sentences, re.compile(r"学生|同学|给予"), 90)
        if who:
            extra["处理对象"] = who
        decision = _sentence_with(sentences, re.compile(r"处分|警告|表彰|奖励|称号"), 100)
        if decision:
            extra["处理决定"] = decision
        unit = _first_group(re.compile(r"发布单位\s*[:：]?\s*([^，。；\n]{2,30})"), text)
        if unit:
            extra["发布单位"] = unit

    elif category == "考试安排":
        # 公告最规范的写法是「标签：值」（面试时间：…），先按标签取，取不到再看整句
        exam_time = _label_value(
            sentences,
            re.compile(r"^(?:考试|面试|笔试|机考|考核|测试)时间$|^考试日期$|^考试安排$"),
            mode="window",
        )
        if not exam_time:
            for s in sentences:
                if re.search(r"将于|定于|举行|开考", s) and _date_window(s):
                    exam_time = _date_window(s)
                    break
        if exam_time:
            extra["考试时间"] = exam_time
        # 征集志愿、补考报名这类，主体动作是「填报」而不是「考试」；
        # 优先取带具体日期的那句，别把「一、征集志愿填报时间」这种小标题当内容。
        fill_time = _label_value(
            sentences, re.compile(r"^(?:征集志愿|志愿|补考|报名)?填报(?:时间|日期)$"), mode="window"
        )
        if not fill_time:
            for i, s in enumerate(sentences):
                if "填报" not in s:
                    continue
                merged = s
                if not _DATE_TOKEN.search(merged) and i + 1 < len(sentences):
                    merged = f"{s}{sentences[i + 1]}"
                if _DATE_TOKEN.search(merged):
                    fill_time = merged[:100]
                    break
        if fill_time:
            extra["填报时间"] = fill_time
        place = _label_value(
            sentences,
            re.compile(r"^(?:考试|面试|笔试|机考)地点$|^考点$|^考场$|^考试地址$"),
            mode="text",
            limit=90,
        )
        if not place:
            # 「以准考证为准」这类句子里的「考点」不是地点，必须带「地点/设为/教学楼」
            for s in sentences:
                if re.search(r"(?:考试|面试|笔试)地点|考点(?:设|为|：|:)|考场(?:设|为|：|:)|教学楼", s):
                    place = _clip(s, 90)
                    break
        if place:
            extra["考试地点"] = place
        admission = _label_value(
            sentences, re.compile(r"^准考证(?:下载)?(?:打印)?(?:时间)?$"), mode="window"
        )
        if not admission:
            for s in sentences:
                if "准考证" in s and _date_window(s):
                    admission = _date_window(s)
                    break
        if not admission:
            admission = _sentence_with(sentences, re.compile(r"准考证|打印"), 100)
        if admission:
            extra["准考证打印"] = admission
        score = _label_value(
            sentences, re.compile(r"^(?:成绩|结果)(?:查询|公布)(?:时间|日期)?$"), mode="window"
        )
        if score:
            extra["成绩查询"] = score

    elif category == "选课成绩":
        task = _sentence_with(sentences, re.compile(r"务必|选修课学习|完成课程|成绩"), 100)
        if task:
            extra["办理事项"] = task
        platform = _first_group(
            re.compile(r"(?:登录|网址|平台|入口)\s*[:：]?\s*(https?://[^\s，。；]+|[\u4e00-\u9fa5A-Za-z0-9]{2,20}平台)"),
            text,
        )
        if platform:
            extra["平台入口"] = platform
        check = _sentence_with(sentences, re.compile(r"考核时间|考试时间为"), 90)
        if check:
            extra["考核时间"] = check

    elif category == "学籍毕业":
        task = _sentence_with(sentences, re.compile(r"办理|申请|转专业|休学|复学|毕业设计|毕业论文|证明"), 100)
        if task:
            extra["办理事项"] = task
        material = _sentence_with(sentences, re.compile(r"材料|提交|携带|附件"), 100)
        if material:
            extra["所需材料"] = material

    elif category == "招投标":
        # 必须带冒号：「采购公告」这类标题词不能被当成标的
        subject = _first_group(
            re.compile(r"(?:项目名称|采购标的|采购项目名称|项目)\s*[:：]\s*([^，。；\n]{4,40})"), text
        )
        if subject:
            extra["采购标的"] = subject
        winner = _sentence_with(sentences, re.compile(r"中选候选人|中标人|成交供应商"), 100)
        if winner:
            extra["中选候选人"] = winner
        feedback = _sentence_with(sentences, re.compile(r"异议|质疑|反馈"), 100)
        if feedback:
            extra["异议反馈"] = feedback

    elif category == "实践":
        place = _first_group(re.compile(r"地点\s*[:：]?\s*([^，。；\n]{2,40})"), text)
        if not place:
            place = _first_group(re.compile(r"(社区|乡村|支教地|实践地)"), text)
        if place:
            extra["实践地点"] = place
        duration = _sentence_with(sentences, re.compile(r"服务时长|服务周期|不少于\s*\d+\s*天"), 80)
        if duration:
            extra["服务时长"] = duration

    return extra


# ---------------- 通用关键信息（与分类无关） ----------------
# 字段清单不该决定「能不能抽」：一条讲座通知照样会写报名方式，一条招投标公告
# 照样会写服务期限，一条「其他通知」也可能写清时间地点联系人。所以除了分类专属
# 字段之外，再按版面结构抽一层——「标签：值」行、以及时间名词后面跟日期——
# 不预设某一类该有哪些字段，原文写了什么就收什么。
_FACT_LINE = re.compile(
    r"^[\s　]*(?:[一二三四五六七八九十]{1,3}\s*[、.．]|\d{1,2}\s*[、.．]|（[一二三四五六七八九十\d]{1,3}）)?"
    r"\s*([\u4e00-\u9fa5A-Za-z（）()·]{2,12})\s*[:：]\s*(.+)$"
)
# 只收「字段名」形态的标签：以这些词结尾才算，避免把「温馨提示」「主要课程」
# 这类段落小标题当成字段
_FACT_LABEL_OK = re.compile(
    r"(时间|日期|地点|对象|方式|材料|单位|期限|要求|条件|范围|联系人|电话|手机|邮箱|"
    r"主题|形式|题型|名额|规模|人数|费用|网址|平台|入口|邀请码|流程|奖项|组别|赛道|"
    r"内容|待遇|时长|学分|场次|展期|会期|议程|嘉宾|主讲人|报告人|指导教师|负责人|"
    r"咨询|报名|投稿|缴费|预约|安排|提交|报送|截止|申报|申请|上传|确认)$"
)
# 页面噪声：来源/审核/上下篇导航/附件下载，这些不是正文信息
_FACT_LABEL_NO = re.compile(
    r"^(来源|来稿|审核|编辑|发布|浏览|上一篇|下一篇|上一条|下一条|附件|点击|返回|分享|"
    r"一审|二审|三审|打印|关闭|首页|http|https|www|校园网IP)"
)
_FACT_VALUE_NO = re.compile(r"^(首页|上一条|下一条|版权所有|Copyright|http://|https://)")
# 行内还有第二个「标签：」时，值只取到那里
_INLINE_LABEL = re.compile(r"[\s　]+[\u4e00-\u9fa5]{2,8}\s*[:：]")
# 没有冒号的写法：「报名时间为12月1日至5日」
_FACT_TIME_NOUN = re.compile(
    r"((?:报名|申请|申报|填报|提交|报送|投稿|截稿|笔试|面试|考试|考核|活动|讲座|培训|"
    r"会议|举办|开班|开展|展出|展览|展映|公示|评审|答辩|颁奖|报到|注册|缴费|打印|"
    r"征集|预约|体验|服务|比选|开标|评标|摇号|资格审核|报名确认)"
    r"[\u4e00-\u9fa5]{0,4}?(?:时间|日期|期限|起止|期间))"
)
# 通用信息里哪些标签的日期可以当「截止」用（活动时间、考试时间不算）
_FACT_DEADLINE_LABEL = re.compile(
    r"(截止|提交|报送|报名|申请|申报|填报|投稿|截稿|上传|确认|缴费|注册|预约)"
)
MAX_FACTS = 8
MAX_FACT_VALUE = 60


def _clean_fact_value(raw: str) -> str | None:
    """整理字段值：去空白、去掉行内第二个标签、过长时按标点截断。

    截断一律不补省略号——补了会让「值必须逐字出现在正文」的校验失败。
    """
    value = re.sub(r"\s+", " ", raw or "").strip(" 　:：,，")
    inline = _INLINE_LABEL.search(value)
    if inline and inline.start() >= 2:
        value = value[: inline.start()].strip(" 　:：,，")
    if len(value) < 2 or _FACT_VALUE_NO.match(value):
        return None
    if len(value) > MAX_FACT_VALUE:
        cut = max(value.rfind(p, 0, MAX_FACT_VALUE) for p in "，,。；; ")
        value = value[: cut if cut >= 10 else MAX_FACT_VALUE].strip(" 　:：,，。；;")
    return value or None


def _time_fact_value(sentence: str, start: int) -> str | None:
    """从时间名词后面截出日期本身，别把地点、联系人一起吞进来。"""
    rest = sentence[start:]
    match = _DATE_TOKEN.search(rest)
    if not match:
        return None
    frag = rest[match.start() :]
    for sep in ("，", ",", "。", "；", ";"):
        cut = frag.find(sep)
        if 0 <= cut < 40:
            frag = frag[:cut]
            break
    return _clean_fact_value(frag)


def extract_key_facts(body: str) -> list[dict[str, str]]:
    """不分类别地收原文里的键值信息。返回 [{label, value, evidence}]，按原文顺序。"""
    facts: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: str, value: str | None, evidence: str) -> None:
        label = re.sub(r"^(?:本项目|本次|此次|该|本)", "", (label or "").strip(" 　:：·"))
        if not label or not value or label in seen:
            return
        if len(label) < 2 or not _FACT_LABEL_OK.search(label) or _FACT_LABEL_NO.match(label):
            return
        seen.add(label)
        facts.append({"label": label, "value": value, "evidence": evidence[:160]})

    # 逐句扫：切句时已经把「标签：」「值」这种被换行拆开的接回去了
    for sentence in _sentences(body):
        if _is_meta(sentence):
            continue
        m = _FACT_LINE.match(sentence)
        if m:
            add(m.group(1), _clean_fact_value(m.group(2)), sentence)
        # 时间名词直接跟日期，没有冒号
        for tm in _FACT_TIME_NOUN.finditer(sentence):
            add(tm.group(1), _time_fact_value(sentence, tm.end()), sentence)

    return facts[: MAX_FACTS * 2]


def _fact_duplicated(extra: dict[str, Any], label: str, value: str) -> bool:
    """已有字段和这条通用信息说的是同一件事时不要再加一行。

    两种判重：键名互为子串（时间 / 讲座时间），或值互相包含
    （「准考证打印」与「准考证下载打印时间」是同一天，键名却对不上）。
    """
    nv = _normalize(value)
    if not nv:
        return True
    for key, existing in extra.items():
        if not isinstance(existing, str) or not existing:
            continue
        ne = _normalize(existing)
        if not ne:
            continue
        if ne in nv or nv in ne:
            return True
        if (key in label or label in key) and (ne in nv or nv in ne):
            return True
    return False


def merge_key_facts(extra: dict[str, Any], facts: list[dict[str, str]]) -> int:
    """把通用信息并入 extra：分类专属字段优先，这里只补空缺，最多 8 条。"""
    added = 0
    for fact in facts:
        if added >= MAX_FACTS:
            break
        label, value = fact["label"], fact["value"]
        if label in extra or _fact_duplicated(extra, label, value):
            continue
        extra[label] = value
        added += 1
    return added


def _deadline_from_facts(
    facts: list[dict[str, str]], published_at: str | None
) -> tuple[str, str | None, str] | None:
    """没有「截止/请于」这类字眼，但原文写了「材料提交：12月20日」时也算截止。

    只认报名/提交/报送这类动作标签；「活动时间」「考试时间」不充截止。
    取最靠近的那个日期——一条通知里可能有多个办事节点，先到的才是要提醒的。
    """
    pub = (published_at or "")[:10]
    best: tuple[str, str | None, str] | None = None
    for fact in facts:
        if not _FACT_DEADLINE_LABEL.search(fact["label"]):
            continue
        date = _deadline_date_in(fact["value"])
        if not date or len(date) != 10:
            continue
        if len(pub) == 10 and date < pub:
            continue
        if best is not None and date >= best[0]:
            continue
        times = _TIME.findall(fact["value"])
        time_text = f"{int(times[-1][0]):02d}:{times[-1][1]}" if times else None
        best = (date, time_text, fact["evidence"] or fact["value"])
    return best


def rule_extract(title: str, body: str, published_at: str | None) -> ParsedNotice:
    parsed = ParsedNotice()
    sentences = _sentences(body)
    facts = extract_key_facts(body)

    # category：标题优先，正文只看开头一小段
    parsed.category = classify_category(title, body)

    # 分类专属字段：每一类看的东西不一样
    parsed.extra = extract_category_extra(parsed.category, title, body)
    if parsed.category == "公示" and not parsed.deadline_date:
        # 公示期的截止日才是该看的日期， published_at 不能冒充
        period_end = parsed.extra.get("公示期截止")
        if isinstance(period_end, str):
            parsed.deadline_date = period_end
            parsed.evidence["deadline_date"] = str(parsed.extra.get("公示期", ""))

    # summary：优先取「现将/将于…」这类引导句，其次取带通知实义的一句
    loose_title = _loose(title)
    candidates = [
        s for s in sentences
        if len(s) >= 8
        and not _is_meta(s)
        and not (parse_cn_date(s) and len(s) < 25)
        and not _is_date_only(s)
        # 正文开头常把标题再贴一遍，不能当摘要
        and not (loose_title and _loose(s) in loose_title)
        # 「四、报名时间、比选时间及相关要求」「1.报名时间：…」这类标题与条目
        # 都不是摘要，条目里只有单点信息，读起来像清单
        and not _SUMMARY_SKIP.match(s)
    ]
    # 引导句优先，但「现将有关事项通知如下」这种过场句只有十几个字，
    # 单独当摘要等于什么都没说——要求够长或带日期才算
    chosen = next(
        (
            s
            for s in candidates
            if _SUMMARY_LEAD.search(s) and (len(s) >= 20 or _DATE_TOKEN.search(s))
        ),
        None,
    )
    if not chosen:
        chosen = next((s for s in candidates if _SUMMARY_CUE.search(s)), None)
    if not chosen:
        chosen = next((s for s in candidates if len(s) >= 15), None) or (
            candidates[0] if candidates else None
        )
    if chosen:
        # 开头常是「各学院：」「全校同学：」这类称呼，摘要里去掉更像概述
        chosen = _SALUTATION.sub("", chosen)
        clipped = _clip(chosen, MAX_SUMMARY)
        parsed.summary = f"{clipped}…" if len(clipped) < len(chosen) else clipped
    if not parsed.summary:
        parsed.summary = (title[:MAX_SUMMARY] + "…") if len(title) > MAX_SUMMARY else title

    # deadline：只在含截止提示的句子里找日期，且与发布日期区分
    for idx, s in enumerate(sentences):
        if _is_meta(s) or "发布时间" in s:
            continue
        if not _DEADLINE_CUE.search(s):
            continue
        # 「截至…累计/共有/服务…」是活动回顾的统计口径，不是截止日期
        if _STAT_CUE.search(s):
            continue
        # 公众号排版常把「报名时间：」和下一行日期拆开，合并后再取
        d = _deadline_date_in(s)
        if not d and idx + 1 < len(sentences):
            nxt = sentences[idx + 1]
            if _DATE_TOKEN.match(nxt) or s.rstrip().endswith(("：", ":")):
                s = f"{s}{nxt}"
                d = _deadline_date_in(s)
        if not d:
            continue
        if published_at and d == published_at and "发布" in s:
            continue
        # 早于发布日的日期多半是往年提法（「2026年1月21日之前」这类旧文引用），
        # 不能当本次截止。以前这里直接 break，导致第一个假候选把后面真正的那句
        # 挡掉了——改成跳过继续找。
        if published_at and len(d) == 10 and d < published_at[:10]:
            continue
        parsed.deadline_date = d
        times = _TIME.findall(s)
        if times:
            # 日期取区间末端，时间也要跟着取末端，避免 9:00——17:00 只报 9:00
            hh, mm = times[-1]
            parsed.deadline_time = f"{int(hh):02d}:{mm}"
        parsed.evidence["deadline_date"] = s
        break

    # 通用信息兜底：原文没写「截止」二字，但写了「材料提交：12月20日」这类
    if not parsed.deadline_date:
        hit = _deadline_from_facts(facts, published_at)
        if hit:
            parsed.deadline_date, parsed.deadline_time, snippet = hit
            parsed.evidence["deadline_date"] = snippet

    # audience
    audience_text = f"{title}\n{body}"
    for label, pattern in _AUDIENCE_RULES:
        if pattern.search(audience_text):
            parsed.audience.append(label)
    if parsed.audience:
        # 证据取包含对象关键词的最长句子，跳过来源/审核等元信息行
        best = ""
        for s in sentences:
            if _is_meta(s):
                continue
            if any(p.search(s) for _, p in _AUDIENCE_RULES) and len(s) > len(best):
                best = s
        if best:
            parsed.evidence["audience"] = best

    # application_method：带网址的那句最具体，其次「报名方式：」小标题下面的正文，
    # 再其次强线索句。只在最后才用「填报/上传/平台」这类泛线索——
    # 「2.填报信息时请仔细核对」不是报名方式，但很容易被泛线索抓进来。
    method = ""
    for s in sentences:
        if _is_meta(s) or len(s) < 8 or (_HEADING.match(s) and len(s) < 15):
            continue
        # 只要句子里有网址，再加上「登录/平台/填报」这类词，就足够具体
        if _URL.search(s) and (_METHOD_STRONG.search(s) or _METHOD_CUE.search(s)):
            method = _method_snippet(s)
            break
    if not method:
        for idx, s in enumerate(sentences):
            if _is_meta(s):
                continue
            if _HEADING.match(s) and len(s) < 15 and _METHOD_STRONG.search(s):
                nxt = sentences[idx + 1] if idx + 1 < len(sentences) else ""
                if len(nxt) >= 12 and not _is_meta(nxt):
                    method = _method_snippet(nxt)
                    break
    if not method:
        for s in sentences:
            if _is_meta(s) or len(s) < 12 or (_HEADING.match(s) and len(s) < 15):
                continue
            if _METHOD_STRONG.search(s):
                method = _method_snippet(s)
                break
    if not method:
        for s in sentences:
            if _is_meta(s) or len(s) < 12 or "报名" not in s:
                continue
            if _HEADING.match(s) and len(s) < 15:
                continue
            if _METHOD_CUE.search(s):
                method = _method_snippet(s)
                break
    if method:
        parsed.application_method = method
        parsed.evidence["application_method"] = method

    # requirements：先挑真正讲材料的句子（材料/复印件/证件/附件/表），
    # 「每次付款前乙方应提交发票」「违反考试纪律」这类不是要准备的东西
    # 只收真正点了「材料类名词」的句子：宁可留空写「待核实」，
    # 也不把「登录平台填报」「乙方应提交发票」这类流程/合同条款当成学生要准备的材料
    for s in sentences:
        if len(s) < 8 or _is_meta(s) or _REQUIRE_SKIP.search(s):
            continue
        if _HEADING.match(s) and len(s) < 24:
            continue
        if not (_REQUIRE_CUE.search(s) and _MATERIAL_CUE.search(s)):
            continue
        item = _clip(s, 120)
        if item and item not in parsed.requirements:
            parsed.requirements.append(item)
        if len(parsed.requirements) >= 5:
            break

    # 考试类通知没有「报名」环节：能执行的截止日就是准考证打印的最后一天
    if parsed.category == "考试安排" and not parsed.deadline_date:
        window = parsed.extra.get("准考证打印")
        if isinstance(window, str):
            end = _latest_date(window)
            if end:
                parsed.deadline_date = end
                parsed.evidence["deadline_date"] = window

    # 通用关键信息：分类专属字段优先，这里只补空缺
    merge_key_facts(parsed.extra, facts)

    return parsed


# ---------------- LLM 提取 ----------------

def _llm_messages(title: str, body: str, published_at: str | None, source_name: str) -> list[dict[str, str]]:
    user = (
        f"来源：{source_name}\n发布时间：{published_at or '未知'}\n"
        f"标题：{title}\n正文：\n{(body or '')[:6000]}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def llm_chat(messages: list[dict[str, str]], system: str | None = None) -> str:
    """通用 OpenAI 兼容对话调用，返回文本回答。配置缺失/调用失败抛异常，由调用方降级。"""
    settings = get_settings()
    if not settings.ai_api_key:
        raise RuntimeError("AI_API_KEY 未配置")
    msgs = list(messages)
    if system:
        msgs = [{"role": "system", "content": system}] + msgs
    url = settings.ai_base_url.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": settings.ai_model,
        "messages": msgs,
        "temperature": 0.2,
    }
    with httpx.Client(timeout=60) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


def llm_extract(title: str, body: str, published_at: str | None, source_name: str) -> ParsedNotice:
    settings = get_settings()
    url = settings.ai_base_url.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": settings.ai_model,
        "messages": _llm_messages(title, body, published_at, source_name),
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    with httpx.Client(timeout=60) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
    data = json.loads(content)
    parsed = ParsedNotice.model_validate(data)
    return parsed


# ---------------- 统一入口 ----------------

class ParseResult(BaseModel):
    parsed: ParsedNotice
    model: str
    status: str  # ok / failed
    error: str | None = None
    duration_ms: int = 0


def _sanitize_deadline(parsed: ParsedNotice, published_at: str | None) -> ParsedNotice:
    """截止日期早于发布日期，必为抽取误判，直接丢弃。

    典型来源：把活动结束日当报名截止（「图书馆于9月13日至10月30日开展…」），
    或把统计口径里的日期当截止（「截至10月30日，累计开展70余场」）。
    这条校验对 LLM 与规则两条路径都生效——宁可没有截止，也不给一个错的。
    """
    d = parsed.deadline_date
    pub = (published_at or "")[:10]
    if d and len(d) == 10 and len(pub) == 10 and d < pub:
        parsed.deadline_date = None
        parsed.deadline_time = None
        parsed.evidence.pop("deadline_date", None)
    return parsed


def parse_notice(title: str, body: str, published_at: str | None, source_name: str) -> ParseResult:
    settings = get_settings()
    start = time.time()

    # 1) LLM（配置了 key 才尝试）
    if settings.ai_api_key:
        try:
            parsed = llm_extract(title, body, published_at, source_name)
            parsed = validate_evidence(parsed, body)
            parsed = _sanitize_deadline(parsed, published_at)
            # 模型漏读截止日（如「申请时间：即日起至2027年7月20日」这类只写流程名的
            # 表述）时，再用规则补一次。两条路径互补，不是二选一。
            if not parsed.deadline_date:
                try:
                    rule = _sanitize_deadline(rule_extract(title, body, published_at), published_at)
                    if rule.deadline_date:
                        parsed.deadline_date = rule.deadline_date
                        parsed.deadline_time = rule.deadline_time
                        snippet = rule.evidence.get("deadline_date")
                        if snippet:
                            parsed.evidence["deadline_date"] = snippet
                except Exception:  # noqa: BLE001 —— 补漏失败不影响 AI 结果
                    pass
            # 模型没填的通用信息（时间/地点/联系人/名额…）用规则补齐，
            # 避免「字段清单里没写这一类」就整条读不到
            try:
                merge_key_facts(parsed.extra, extract_key_facts(body))
            except Exception:  # noqa: BLE001
                pass
            return ParseResult(
                parsed=parsed,
                model=settings.ai_model,
                status="ok",
                duration_ms=int((time.time() - start) * 1000),
            )
        except (httpx.HTTPError, KeyError, json.JSONDecodeError, ValidationError) as exc:
            llm_error = str(exc)[:500]
        except Exception as exc:  # noqa: BLE001 —— AI 调用任何异常都不阻塞入库
            llm_error = str(exc)[:500]
    else:
        llm_error = "AI_API_KEY 未配置"

    # 2) 规则降级
    try:
        parsed = rule_extract(title, body, published_at)
        parsed = validate_evidence(parsed, body)
        parsed = _sanitize_deadline(parsed, published_at)
        return ParseResult(
            parsed=parsed,
            model="rule-fallback",
            status="ok",
            error=f"llm skipped: {llm_error}",
            duration_ms=int((time.time() - start) * 1000),
        )
    except Exception as exc:  # noqa: BLE001
        return ParseResult(
            parsed=ParsedNotice(),
            model="rule-fallback",
            status="failed",
            error=f"llm: {llm_error}; rule: {exc}"[:500],
            duration_ms=int((time.time() - start) * 1000),
        )
