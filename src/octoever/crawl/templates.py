"""预置采集源模板市场 —— 只读目录，前端「从模板创建」回填表单。

模板 = 一份**结构预设**（类型/解析选择器/抓取反爬/调度/输出/字段清单），
不含真实种子 URL 与授权域名 —— 用户选中模板后填入目标站点即可保存，
新建/校验/审批全走正常链路（_validate_source / SSRF / 黑名单 / 合规检查）。

`source` 字段与前端 SourceFormModal 的 blank() 表单同构（fetch.cookies/headers/
proxies 为空字符串 → buildPayload 转空 dict），可直接 Object.assign 合并。
"""

from __future__ import annotations

TEMPLATES: list[dict] = [
    {
        "id": "gov_notice",
        "name": "通知公告（政务）",
        "category": "政务公开",
        "description": "政府门户「通知公告 / 政策文件」列表页 → 抽详情链接 → 抓正文落库。适合省/市/县政府网站。",
        "hint": "种子 URL 填目标政府站的公告列表页；授权域名填该站域名（如 zfj.xxx.gov.cn）。正文选不中时可改内容选择器为 //div[contains(@class,'content')]。",
        "source": {
            "type": "list_page",
            "parse": {"selector": ".main .list a, .zwgk-list li a, .notice-list li a, ul.list li a",
                      "content_selector": "#content, .article-content, .TRS_Editor, .detail, .zwgk-content",
                      "pagination": "a.next, .page-next"},
            "fetch": {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "daily", "hour": 8, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "skip"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": ["title", "url", "published_at", "content"],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
    {
        "id": "news",
        "name": "新闻资讯",
        "category": "新闻媒体",
        "description": "新闻站点列表页 → 抽文章链接 → 抓正文。适用于门户、行业媒体、单位官网的新闻/动态栏目。",
        "hint": "种子填新闻列表页 URL；授权域名填站点域名。若列表链接是多级嵌套，把条目选择器换成更精确的如 .news-list li a。",
        "source": {
            "type": "list_page",
            "parse": {"selector": ".news-list li a, .article-list a, ul.list li a, .news-item a",
                      "content_selector": "article, .article-content, .post-content, #content, .news-content",
                      "pagination": "a.next, .page-next"},
            "fetch": {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "daily", "hour": 8, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "skip"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": ["title", "url", "published_at", "content"],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
    {
        "id": "blog",
        "name": "博客 / 技术文章",
        "category": "内容站点",
        "description": "博客、技术专栏、文档站列表页 → 抽文章链接 → 抓正文。",
        "hint": "种子填博客列表页（如 /blog、/archives）；授权域名填博客域名。代码块的 Markdown 站可把内容选择器改为 .markdown-body。",
        "source": {
            "type": "list_page",
            "parse": {"selector": "article h2 a, .post-title a, h3.entry-title a, .post-list li a",
                      "content_selector": "article, .entry-content, .post-content, .markdown-body",
                      "pagination": "a.next, .page-next"},
            "fetch": {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "daily", "hour": 8, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "skip"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": ["title", "url", "published_at", "content"],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
    {
        "id": "api_json",
        "name": "API 数据接口",
        "category": "数据接口",
        "description": "返回 JSON 的开放数据接口（数组或对象），自动展开为扁平文本落库。",
        "hint": "种子填返回 JSON 的接口 URL；授权域名填接口域名。如需鉴权，在「自定义请求头」加 token（如 X-Api-Token / Authorization）。",
        "source": {
            "type": "api",
            "parse": {"selector": "", "content_selector": "", "pagination": ""},
            "fetch": {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "daily", "hour": 8, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "overwrite"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": [],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
    {
        "id": "sitemap",
        "name": "站点地图全站",
        "category": "全站抓取",
        "description": "通过 sitemap.xml 发现全站 URL 并抓正文，适合有站点地图的整站采集。",
        "hint": "种子填站点 sitemap 地址（如 https://site.com/sitemap.xml）；授权域名填站点域名。抓取量大时可调低限速。",
        "source": {
            "type": "sitemap",
            "parse": {"selector": "", "content_selector": "article, .main, #content, .entry-content", "pagination": ""},
            "fetch": {"rate_per_min": 60, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "daily", "hour": 2, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "overwrite"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": ["title", "url", "content"],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
    {
        "id": "single_page",
        "name": "单页正文",
        "category": "基础",
        "description": "抓取单个页面的正文内容，适合静态页面 / 报告页 / 临时采集。",
        "hint": "种子填目标单页 URL；授权域名填该页域名。内容选择器为空时整页兜底，若只要正文请填选择器。",
        "source": {
            "type": "single_page",
            "parse": {"selector": "", "content_selector": "article, .main, #content, .entry-content", "pagination": ""},
            "fetch": {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxies": "", "cookies": "", "headers": "", "render": "", "login_url": "", "login_form": ""},
            "schedule": {"type": "manual", "hour": 8, "cron": ""},
            "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "skip"},
            "respect_robots": True,
            "user_agent": "OctoEverDataBot/1.0",
            "fields": ["title", "url", "content"],
            "incremental": True,
            "to_rag": False,
            "raw_retention_days": 7,
            "drift": {"enabled": True, "threshold": 50, "consecutive": 3, "channels": []},
        },
    },
]

CATEGORIES: list[str] = []
for _t in TEMPLATES:
    if _t["category"] not in CATEGORIES:
        CATEGORIES.append(_t["category"])


def get_template(template_id: str) -> dict | None:
    """按 id 取模板（不存在返回 None）。"""
    for t in TEMPLATES:
        if t["id"] == template_id:
            return t
    return None
