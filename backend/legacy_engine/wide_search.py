"""Independent public sources. A returned URL, a name mention and a finding are different."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin, urlsplit

import engine_index as engines
import public_posts as posts
import research as r
import search_limits
import social_search as social
from bs4 import BeautifulSoup

VOC = "华声在线·投诉直通车"
DB = "豆瓣小组"
BILI = "哔哩哔哩"
WY = "网易新闻"
QQ = "腾讯应用宝"
IOS = "App Store 中国区"
V2 = "V2EX·SOV2EX"
GH = "GitHub 公开讨论"
LISTS = {"996.ICU": "996icu/996.ICU", "955.WLB": "formulahendry/955.WLB"}
DIRECT = {
    VOC: "https://ts.voc.com.cn/question/search/index.html?kwd={}",
    DB: "https://www.douban.com/group/search?cat=1013&sort=relevance&q={}",
    BILI: "https://search.bilibili.com/all?keyword={}",
    WY: "https://www.163.com/search?keyword={}",
    QQ: "https://sj.qq.com/search?q={}",
    IOS: "https://itunes.apple.com/search?country=cn&entity=software&limit=40&term={}",
    V2: "https://www.sov2ex.com/api/search?q={}",
    GH: "https://api.github.com/search/issues?q=%22{}%22&per_page=30",
    **{
        k: "https://raw.githubusercontent.com/"
        + repo
        + "/master/"
        + ("blacklist/" if k == "996.ICU" else "")
        + "README.md"
        for k, repo in LISTS.items()
    },
}
INDEX = {
    "看准网": "kanzhun.com",
    "牛客网": "nowcoder.com",
    "职朋": "job592.com",
    "BOSS直聘": "zhipin.com",
    "百度贴吧": "tieba.baidu.com",
    "微博": "weibo.com",
    "微信公众平台": "mp.weixin.qq.com",
    "人民网领导留言板": "liuyan.people.com.cn",
    "中国质量新闻网": "cqn.com.cn",
    "消费保": "xf315.com",
    "中国消费者报": "ccn.com.cn",
    "澎湃新闻": "thepaper.cn",
    "搜狐": "sohu.com",
    "新浪财经": "finance.sina.com.cn",
    "腾讯新闻": "news.qq.com",
    "今日头条": "toutiao.com",
    "抖音": "douyin.com",
    "TapTap": "taptap.cn",
    "猎聘": "liepin.com",
    "前程无忧": "51job.com",
    "智联招聘": "zhaopin.com",
    "拉勾": "lagou.com",
    "天眼查": "tianyancha.com",
    "爱企查": "aiqicha.baidu.com",
}
GATES = {
    urlsplit(v).hostname: search_limits.Provider(0.85, 14) for v in DIRECT.values()
}


def read(url):
    host = urlsplit(url).hostname
    if (
        host not in GATES
        or urlsplit(url).netloc != host
        or not url.startswith("https://")
    ):
        raise ValueError()
    accept = {
        "raw.githubusercontent.com": "text/plain",
        "itunes.apple.com": "application/json,text/javascript,text/json",
        "api.github.com": "application/json",
        "www.sov2ex.com": "application/json",
    }.get(host, "text/html,application/xhtml+xml")
    return GATES[host].run(url, lambda: posts._read(url, accept=accept), r.Blocked)


def page(raw):
    doc = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    title = doc.title.get_text(strip=True) if doc.title else ""
    if re.search(
        "安全验证|验证码|访问异常|人机验证|^登录|^请登录|captcha|just a moment|access denied",
        title,
        re.I,
    ):
        raise posts.Unavailable("验证或登录限制")
    return doc


def flatten(val, depth=0):
    if depth > 18:
        return
    if isinstance(val, dict):
        if "developer" in val and "pkg_name" in val:
            yield val
            return
        val = val.values()
    elif not isinstance(val, list):
        return
    for child in val:
        yield from flatten(child, depth + 1)


def listing(label, raw):
    repo = LISTS[label]
    text = raw.decode("utf8")
    for num, line in enumerate(text.splitlines(), 1):
        if label == "996.ICU":
            parts = line.split("|")
            if (
                len(parts) < 6
                or not line.startswith("|")
                or parts[2] in ("公司名字", "公司名称")
                or not re.search(r"\w", parts[2])
            ):
                continue
            company = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", parts[2])
            detail = " · ".join([parts[1], parts[3], parts[4]])
            sub = "blacklist/"
        else:
            if not line.startswith("* ") or " - " not in line or len(line) > 105:
                continue
            company, detail = line[2:].split(" - ", 1)
            sub = ""
        yield (
            f"https://github.com/{repo}/blob/master/{sub}README.md#L{num}",
            company,
            detail,
        )


def api_rows(label, raw):
    data = json.loads(raw)
    if label == GH:
        for h in data["items"]:
            if re.fullmatch(
                r"https://github\.com/[\w.-]+/[\w.-]+/(issues|pull)/\d+", h["html_url"]
            ):
                yield h["html_url"], h["title"], h.get("body") or ""
    elif label == IOS:
        for h in data["results"]:
            if str(h["trackId"]).isdigit():
                yield (
                    "https://apps.apple.com/cn/app/id" + str(h["trackId"]),
                    h["trackName"],
                    "开发者："
                    + (h.get("artistName") or "")
                    + " · 提供者："
                    + (h.get("sellerName") or ""),
                )
    else:
        for h in data["hits"]:
            src = h["_source"]
            if str(src["id"]).isdigit():
                replies = " ".join(
                    h.get("highlight", {}).get("reply_list.content", [])[:4]
                )
                yield (
                    "https://www.v2ex.com/t/" + str(src["id"]),
                    src["title"],
                    (src.get("content") or "") + " " + re.sub("</?em>", "", replies),
                )


def parse(label, raw):
    if label in LISTS:
        rows = list(listing(label, raw))
        if not rows:
            raise posts.Unavailable("未识别名单")
        return rows
    if label in (IOS, GH, V2):
        return list(api_rows(label, raw))
    doc = page(raw)
    if label == QQ:
        block = doc.select_one("script#__NEXT_DATA__")
        if not block:
            raise posts.Unavailable("未读到应用列表")
        data = json.loads(block.string)["props"]["pageProps"]["dynamicCardResponse"][
            "data"
        ]
        packages = {a["href"] for a in doc.select('a[href^="/appdetail/"]')}
        rows = [
            (
                "https://sj.qq.com/appdetail/" + h["pkg_name"],
                h["name"],
                "开发者：" + h["developer"],
            )
            for h in flatten(data)
            if re.fullmatch(r"[\w.]+", h["pkg_name"])
            and "/appdetail/" + h["pkg_name"] in packages
            and h.get("developer")
        ]
        if not rows and "没有找到" not in doc.get_text():
            raise posts.Unavailable("未读到应用开发者")
        return rows
    selector, host, path = {
        VOC: ("dl.ts_list1 h3 a[href]", "ts.voc.com.cn", r"/question/view/\d+\.html"),
        DB: (".td-subject a[href]", "www.douban.com", r"/group/topic/\d+/?"),
        BILI: (
            'a[href*="/video/"]:has(h3[title])',
            "www.bilibili.com",
            r"/video/(?:BV\w+|av\d+)/?",
        ),
        WY: (
            ".keyword_new h3 a[href]",
            "www.163.com",
            r"/(?:[\w-]+/)*article/\w+\.html",
        ),
    }[label]
    rows = []
    for a in doc.select(selector)[:80]:
        u = urlsplit(urljoin("https://" + host, a["href"]))
        if u.netloc != host or not re.fullmatch(path, u.path):
            continue
        title = a.get("title") or a.get_text("", strip=True)
        rows.append(("https://" + host + u.path, title, ""))
    if not rows and not re.search(
        "没有找到|未找到|没有更多内容|暂无相关|没有相关|搜索结果为空|没有符合|暂无数据|没有搜到|没有找到相关|未搜索到",
        doc.get_text("", strip=True),
    ):
        raise posts.Unavailable("未识别结果列表")
    return rows


def queries(report):
    name = report["name"]
    options = social.candidates(report)
    aliases = [a["name"] for a in options]

    def first(*kinds):
        return next((a["name"] for a in options if a["kind"] in kinds), "")

    core = first("字号")
    short = first("简称")
    brand = first("补充名称", "品牌名", "曾用名")
    return aliases, core or short or name, short or name, brand


def evidence(label, link, title, body, name, aliases):
    if not title or not r.safe_url(link):
        return
    h = posts.analyze(label, link, title, body, name, aliases)
    term = h["anchor"]
    if not term:
        return
    if h["exact"] and not any(r.key(name) in r.key(t) for t in (h["title"], h["body"])):
        return
    if not h["exact"]:
        if re.search(
            re.escape(r.key(term)) + r"[\u4e00-\u9fff]{0,12}分公司",
            r.key(title) + "。" + r.key(body),
        ):
            return
        if label in LISTS:
            if social.normalized(term) not in [
                social.normalized(a) for a in re.split(r"[\s()（）/、]+", title)
            ]:
                return
        elif (
            label == VOC
            and "涉及单位" in body
            and social._match(body.split("。", 1)[0], term)
        ):
            pass  # Named by the poster, possibly alongside other entities. Lead only.
        elif not social._named(
            [dict(title=title, body=h["body"], href=link)], name, aliases, label
        ):
            return
    if label in LISTS:
        kind = "社区工时名单，可能过时，各部门情况可能不同"
    elif label in (IOS, QQ, "TapTap"):
        kind = "产品与开发者资料，不代表员工评价"
    elif label == VOC:
        kind = "网友投诉，可能涉及多个主体，非认定结论"
    elif label in INDEX:
        kind = "搜索引擎返回的摘要，未核实原文和责任"
    else:
        kind = "公开搜索内容，发帖者身份和内容未经核实"
    if label == VOC and "涉及单位" in body and h["anchor"] in body.split("。", 1)[0]:
        h["body"] = posts.clean(body.split("。", 1)[0])[:250]
    h.update(
        origin="多平台公开检索",
        context=kind,
        via="定向索引"
        if label in INDEX
        else "公开名单"
        if label in LISTS
        else "公开搜索",
        rule="全称出现" if h["exact"] else "仅名称线索",
    )
    return h


def inspect(report):
    name = report["name"]
    aliases, core, short, brand = queries(report)
    deadline = time.monotonic() + 36

    def run(label):
        indexed = label in INDEX
        method = "定向索引" if indexed else "公开名单" if label in LISTS else "公开搜索"
        a = dict(
            engine=label,
            method=method,
            queries=[],
            errors=[],
            returned=0,
            unique=0,
            read=0,
            ok=False,
            exact=0,
            leads=0,
        )
        results = {}

        def ingest(link, title, body):
            if (
                link
                and title
                and (link not in results or len(body) > len(results[link][1]))
            ):
                results[link] = (title, body)

        if indexed:
            n = list(INDEX).index(label)
            engine = "naver" if n % 4 == 3 else True
            a["via"] = engines.NAMES[engine]
            terms = [
                short
                if label
                in {"牛客网", "百度贴吧", "微博", "微信公众平台", "今日头条", "抖音"}
                else name
            ]
        elif label in LISTS:
            terms = ["本地比对"]
        else:
            terms = list(
                dict.fromkeys(
                    ([core, name] if label == VOC else [name, short])
                    + (
                        [brand]
                        if brand and label in (VOC, DB, BILI, WY, V2, GH)
                        else []
                    )
                )
            )
        for term in terms:
            if time.monotonic() > deadline:
                a["errors"].append("本轮时间上限")
                break
            a["queries"].append(term)
            try:
                if indexed:
                    domain = INDEX[label]
                    raw = engines.search(f"site:{domain} {term}", engine)
                    rows = [
                        (h["href"], h["title"], h.get("body", ""))
                        for h in raw
                        if social.platform_hit(h.get("href", ""), domain)
                        and not r.search_navigation(h["href"])
                    ]
                    a["offsite"] = len(raw) - len(rows)
                else:
                    rows = parse(
                        label, read(DIRECT[label].format(quote(term, safe="")))
                    )
                a["returned"] += len(rows)
                for row in rows:
                    ingest(*row)
                a["ok"] = True
            except social.FAILURES as exc:
                a["errors"].append(
                    engines.reason(exc) if indexed else posts.reason(exc)
                )
                break
        if label == VOC:
            links = sorted(
                results,
                key=lambda u: (
                    not any(social._match(results[u][0], t) for t in [name, *aliases])
                ),
            )
            for link in links[:8]:
                if time.monotonic() > deadline:
                    a["errors"].append("正文时间上限")
                    break
                try:
                    doc = page(read(link))
                    body = doc.select_one("#que_content")
                    if not body:
                        raise posts.Unavailable("正文不可读")
                    orgs = " ".join(
                        p.get_text(strip=True)
                        for p in doc.select(".meta-info p")
                        if "涉及单位" in p.get_text() or "时间" in p.get_text()
                    )
                    ingest(
                        link,
                        results[link][0],
                        orgs + "。" + body.get_text(" ", strip=True),
                    )
                    a["read"] += 1
                except social.FAILURES as exc:
                    a["errors"].append("正文" + posts.reason(exc))
                    break
        a["unique"] = len(results)
        hits = []
        for link, (title, body) in results.items():
            h = evidence(label, link, title, body, name, aliases)
            if h:
                hits.append(h)
        return a, hits

    def guarded(label):
        try:
            return run(label)
        except social.FAILURES + (RecursionError,):
            return dict(
                engine=label,
                method="定向索引" if label in INDEX else "公开搜索",
                queries=[],
                errors=["返回结构异常"],
                returned=0,
                unique=0,
                read=0,
                ok=False,
                exact=0,
                leads=0,
            ), []

    with ThreadPoolExecutor(max_workers=8) as pool:
        import search_limits

        def limited(label):
            token = search_limits.deadline.set(deadline)
            try:
                return guarded(label)
            finally:
                search_limits.deadline.reset(token)

        groups = list(pool.map(limited, [*DIRECT, *INDEX]))
    audit = []
    items = []
    leads = []
    seen = {h.get("href") for h in report.get("items", [])}
    for slot in (
        "platformIndex",
        "publicPosts",
        "searchTrail",
        "freeTrail",
        "repairTrail",
    ):
        seen.update(h.get("href") for h in report.get(slot, {}).get("items", []))
    for a, hits in groups:
        audit.append(a)
        for h in hits:
            if h["href"] in seen:
                continue
            seen.add(h["href"])
            if h["exact"]:
                a["exact"] += 1
                items.append(dict(h, id=8001 + len(items)))
            else:
                a["leads"] += 1
                leads.append(h)
    return dict(
        ts=int(time.time()),
        version=1,
        audit=audit,
        items=items[:80],
        leads=leads[:60],
        exact=len(items),
        possible=len(leads),
        returned=sum(a["returned"] for a in audit),
        unique=sum(a["unique"] for a in audit),
        usable=sum(bool(a["unique"]) for a in audit),
        direct=len(DIRECT),
        indexed=len(INDEX),
    )
