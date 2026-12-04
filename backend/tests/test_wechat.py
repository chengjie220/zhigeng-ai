"""微信公众号单篇适配器测试（离线 HTML 片段，不依赖网络）。"""
from app.crawlers.wechat import WechatCrawler, is_wechat_article

SHORT_URL = "https://mp.weixin.qq.com/s/PfT5iRTzFeqUS_0jLzReSg"
LONG_URL = (
    "https://mp.weixin.qq.com/s?__biz=MjM5MDE1NDU5MA==&mid=2652842589"
    "&idx=1&sn=57fd0d3f8ad4129f743e01ab725fa6e8"
)

PAGE = """<html><head>
<meta property="og:title" content="2026年成都大学附属小学公开招聘教师公告">
<script>var ct = "1796085000";</script>
</head><body>
<h1 id="activity-name">2026年成都大学附属小学公开招聘教师公告</h1>
<span id="js_name">成都大学附属小学</span>
<div id="js_content">
<p>报名时间：2026年12月1日9:00——2026年12月5日17:00。</p>
<p>招聘岗位：语文教师1名、英语教师1名、数学教师1名。</p>
<p>咨询电话：15008220302 杨老师</p>
<p>往期推荐</p>
<p>这是一段不该被采进正文的推广文案</p>
</div></body></html>"""


def test_url_detection():
    assert is_wechat_article(SHORT_URL)
    assert is_wechat_article(LONG_URL)
    assert not is_wechat_article("https://www.cdu.edu.cn/index/tzgg.htm")
    assert not is_wechat_article("")


def test_article_parsing(monkeypatch):
    crawler = WechatCrawler()
    monkeypatch.setattr(crawler, "fetch", lambda url: PAGE)
    article = crawler.fetch_article(SHORT_URL)
    assert article.title == "2026年成都大学附属小学公开招聘教师公告"
    assert article.published_at == "2026-12-01"
    assert "来源公众号：成都大学附属小学" in article.body_text
    assert "2026年12月5日17:00" in article.body_text
    assert "往期推荐" not in article.body_text
    assert "推广文案" not in article.body_text


def test_single_article_list(monkeypatch):
    crawler = WechatCrawler()
    crawler.configure(SHORT_URL)
    monkeypatch.setattr(crawler, "fetch", lambda url: PAGE)
    entries = crawler.fetch_list()
    assert len(entries) == 1
    assert entries[0].url == SHORT_URL
    assert entries[0].published_at == "2026-12-01"


# ---------------- 账号订阅的文章发现 ----------------

def test_人物报道不受订阅关键词限制():
    """订阅时勾的是「竞赛/公示」，但人物稿必须收，否则这个号的保研专访永远进不来。"""
    from app.services.wechat_discovery import interest_hit

    assert interest_hit("计橙风采|黄月：认真对待当下，直博西电", ["竞赛", "公示"]) == "风采"
    assert interest_hit("关于2026年新锐设计竞赛报名的通知", ["竞赛", "公示"]) == "竞赛"
    assert interest_hit("关于校内路灯检修的说明", ["竞赛", "公示"]) == ""


def test_账号同步收人物稿但挡掉无关文章(monkeypatch):
    from app.services import wechat_discovery as wd

    class FakeArticle:
        def __init__(self, title: str) -> None:
            self.title = title
            self.account = "成都大学计算机学院"
            self.published_at = "2026-12-01"
            self.body_text = title

    pages = {
        "https://mp.weixin.qq.com/s/a": FakeArticle("计橙风采|黄月：认真对待当下，直博西电"),
        "https://mp.weixin.qq.com/s/b": FakeArticle("关于校园共享单车服务商变更的温馨提示"),
    }
    monkeypatch.setattr(
        wd, "search_article_urls", lambda name, keywords, limit=8: list(pages)
    )
    monkeypatch.setattr(wd, "_bing_rss", lambda query: "")
    monkeypatch.setattr(
        wd, "load_accounts", lambda: {"成都大学计算机学院": {"keywords": [], "articles": []}}
    )
    monkeypatch.setattr(wd.WechatCrawler, "fetch_article", lambda self, url: pages[url])

    found = wd.discover_articles("成都大学计算机学院", ["竞赛", "公示"])

    assert [item["title"] for item in found] == ["计橙风采|黄月：认真对待当下，直博西电"]
    assert found[0]["matched"] == "风采"
