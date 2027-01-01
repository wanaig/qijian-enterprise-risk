"""Map only this query's linked evidence into the four report views."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode, urlsplit

import detail_sources
import engine_index as engines
import free_sources as free
import insight
import inspection
import public_posts as posts
import research as r
import social_search as social

SITES = {
    "国家企业信用公示": ("gsxt.gov.cn", "工商登记"),
    "启信宝": ("qixin.com", "股权结构"),
    "水滴信用": ("shuidi.cn", "股权结构"),
    "企查猫": ("qichamao.com", "工商登记"),
    "全国股转系统": ("neeq.com.cn", "股权结构"),
    "中国政府采购网": ("ccgp.gov.cn", "招标采购"),
    "中国执行信息公开网": ("zxgk.court.gov.cn", "诉讼执行"),
    "市场监管总局": ("samr.gov.cn", "监管与税务"),
    "信用中国": ("creditchina.gov.cn", "监管与税务"),
    "国家知识产权局": ("cnipa.gov.cn", "知识产权"),
}


def find(name, label):
    if label == "Crossref":
        url = "https://api.crossref.org/works?" + urlencode(
            {"query.affiliation": name, "rows": 8, "select": "title,author,DOI"}
        )
        results = []
        for row in json.loads(posts._read(url, accept="application/json"))["message"][
            "items"
        ]:
            if (
                any(
                    r.key(a.get("name")) == r.key(name)
                    for author in row.get("author", [])
                    for a in author.get("affiliation", [])
                )
                and row.get("title")
                and re.fullmatch(r"10\.\d+/[\w./-]+", row["DOI"])
            ):
                results.append(
                    free.hit(
                        row["title"][0],
                        "https://doi.org/" + row["DOI"],
                        "作者机构：" + name,
                    )
                )
        return results
    domain, _ = SITES[label]
    query = "site:" + domain + " " + name
    attempts = []
    readable = False
    for engine in (True, "naver"):
        label_engine = engines.NAMES[engine]
        try:
            raw = engines.search(query, engine)
        except social.FAILURES as exc:
            attempts.append(label_engine + " " + engines.reason(exc))
            continue
        scoped = [
            h
            for h in raw
            if social.platform_hit(h.get("href", ""), domain)
            and not r.search_navigation(h["href"])
        ]
        hits = [
            h
            for h in scoped
            if r.key(name) in r.key(h.get("title", "") + " " + h.get("body", ""))
        ]
        if hits:
            return hits, label_engine + " 全称匹配"
        readable |= bool(scoped)
        attempts.append(label_engine + (" 目标站未匹配" if scoped else " 无目标站页面"))
    status = "，".join(attempts)
    if not readable:
        raise posts.Unavailable(status)
    return [], status


def supplements(name):
    def one(label):
        try:
            if label == "Crossref":
                return label, find(name, label), ""
            rows, status = find(name, label)
            return label, rows, "", status
        except social.FAILURES as exc:
            return label, [], posts.reason(exc)

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(one, [*SITES, "Crossref"]))


def product(h, name):
    if not re.fullmatch(r"https://a\.4399\.cn/mobile/\d+\.html", h["href"]):
        return
    from bs4 import BeautifulSoup

    doc = BeautifulSoup(posts._read(h["href"]), "html.parser", from_encoding="utf-8")
    text = r.clean(doc.get_text(" ", strip=True))
    match = re.search(
        r"厂商\s*"
        + re.escape(name)
        + r"\s+版本号\s+([\w.-]+)\s+更新时间\s+(\d{4}-\d\d-\d\d)",
        text,
    )
    if match and doc.title:
        return doc.title.get_text(strip=True).split("下载")[0][:70] + " · " + match[2]


def build(report, extra, details=()):
    if not report.get("depth"):
        return
    n = report["depth"][0]
    name = report["name"]
    now = int(time.time())
    rows = {}
    facts = {}
    seen = set()
    topics = n["themes"]

    def identity(h):
        return h.get("href"), h.get("caseNo") or h.get("recordKey", "")

    def theme(label, h):
        bucket = topics.setdefault(label, dict(ts=now, items=[], limited=False))[
            "items"
        ]
        if not any(identity(x) == identity(h) for x in bucket):
            bucket.append(h)

    def fact(label, value, h):
        if value:
            facts.setdefault(
                (label, value),
                dict(label=label, value=value, href=h["href"], source=h["host"]),
            )

    def table(label, h, detail):
        rows.setdefault(label, []).append(
            [h["title"][:145], detail[:195], h["host"], h["href"]]
        )

    records = []
    direct = []
    conflict = "代码不一致" in report.get("assessment", {}).get("summary", "")
    known = {r.key(o["name"]): o for o in n.get("owners", [])}
    for audit, hits, members in details:
        report["audit"].append(audit)
        if conflict:
            continue
        direct.extend(hits)
        for m in members:
            key = r.key(m["name"])
            if key not in known:
                n["owners"].append(m)
                known[key] = m
            elif "待核" in known[key]["role"] or (
                m["ratio"] and not known[key]["ratio"] and "股东" in known[key]["role"]
            ):
                known[key].update(m)
    for c in report.pop("registryCases", []):
        direct.append(
            detail_sources.evidence(
                "司法案件",
                name + " · " + c["caseNo"],
                c["href"],
                c["body"],
                engine=c["engine"],
                platform=c["engine"],
                caseNo=c["caseNo"],
                role=c["role"],
            )
        )
    report["detailItems"] = direct
    numbers = set()
    review_keys = set()

    sources = [
        *direct,
        *(
            dict(h, exact=True, engine="湖南省科技厅")
            for h in report.get("officialListings", [])
        ),
        *report["items"],
        *report["wideSearch"]["items"],
        *report["platformIndex"].get("items", []),
        *report.get("publicPosts", {}).get("items", []),
        *report["platformIndex"].get("extra", []),
    ]
    report["additionalEvidence"] = []
    for label, hits, error, *info in extra:
        report["audit"].append(
            dict(
                label=label + (" · 机构检索" if label == "Crossref" else " · 定向索引"),
                ok=not error,
                status=error
                or (info[0] if info else ("全称匹配" if hits else "未匹配")),
                count=len(hits),
            )
        )
        for h in hits:
            report["additionalEvidence"].append(dict(h, exact=True, engine=label))
            sources.append(
                dict(
                    h,
                    exact=True,
                    engine=label,
                    fieldTopic=SITES.get(label, ("", "科研成果"))[1],
                )
            )
    urls = [h["href"] for h in sources if h.get("exact") and h.get("href")]
    try:
        root, products = catalog(name, urls)
        if root:
            report["audit"].append(
                dict(
                    label="TapTap · 厂商产品页",
                    ok=True,
                    count=len(products),
                    status="已核对全称" if products else "未确认厂商产品",
                )
            )
        if products:
            h = free.hit(
                name + " · 厂商产品目录",
                root,
                "公开厂商页列出 " + "、".join(products),
                engine="TapTap",
                exact=True,
            )
            report["additionalEvidence"].append(h)
            theme("产品资质", h)
            fact("厂商目录", "、".join(products), h)
            table("厂商产品", h, h["body"])
    except social.FAILURES as exc:
        report["audit"].append(
            dict(
                label="TapTap · 厂商产品页", ok=False, count=0, status=posts.reason(exc)
            )
        )
    for item in sources:
        url = item.get("href", "")
        if not item.get("exact") or not r.safe_url(url) or identity(item) in seen:
            continue
        seen.add(identity(item))
        h = dict(item)
        h.setdefault("engine", h.get("platform", "公开检索"))
        h.setdefault("kind", "公开线索")
        h.setdefault("host", urlsplit(url).hostname)
        body = h.get("body") or ""
        text = h["title"] + " " + body
        number = r.key(h.get("caseNo") or h.get("docket"))
        if number:
            if number in numbers:
                continue
            numbers.add(number)
            records.append(dict(h, detailType="司法案件"))
            theme("诉讼执行", h)
            table("诉讼执行", h, body)
            continue
        if h["kind"] in ("法院公告提及", "劳动争议资料"):
            theme("诉讼执行" if h["kind"] == "法院公告提及" else "劳动争议", h)
            table(h["kind"], h, body)
            records.append(dict(h, detailType=h["kind"]))
            continue
        feedback = (
            h["kind"]
            if h["kind"] in ("员工点评", "面试经历")
            else inspection.feedback_type(h)
        )
        if (
            feedback in ("员工点评", "员工自述线索", "面试经历")
            and body
            and not h.get("filingReply")
        ):
            key = r.key(body)
            if key in review_keys:
                continue
            review_keys.add(key)
            records.append(dict(h, detailType=feedback))
            theme("面试经历" if feedback == "面试经历" else "员工评价", h)
            table(feedback, h, body)
            continue
        if h.get("post") or "投诉与曝光" in h.get("tags", []):
            if h.get("filingReply"):
                reply = dict(
                    h, body=h["filingReply"], href=h.get("filingUrl") or h["href"]
                )
                reply["host"] = urlsplit(reply["href"]).hostname
                fact("住建备案回复", h["filingReply"], reply)
                theme("备案与公示", reply)
            theme("投诉与回应", h)
            table("投诉与回应", h, body)
            continue
        if h.get("fieldTopic"):
            if h["fieldTopic"] not in (
                "股权结构",
                "诉讼执行",
                "监管与税务",
                "招标采购",
                "知识产权",
            ) or re.search(
                {
                    "股权结构": "股东|持股|股权|出资人|实控人",
                    "诉讼执行": "案号|执行标的|被执行人|判决书",
                    "监管与税务": "处罚|经营异常|欠税|违法|税务",
                    "招标采购": "中标|招标|采购公告",
                    "知识产权": "专利|商标|著作权",
                }.get(h["fieldTopic"], "^$"),
                text,
            ):
                theme(h["fieldTopic"], h)
            if h["fieldTopic"] == "科研成果":
                table("科研成果", h, body)
        if (
            h["host"].endswith(".gov.cn")
            and "科技型中小企业" in h["title"]
            and r.key(name) in r.key(body)
        ):

            def batch(title):
                return re.search(
                    r"(20[0-9]{2}年第[0-9]+批)",
                    title.translate(str.maketrans("一二三四五六七八九", "123456789")),
                )

            b = batch(h["title"])
            if (
                not h.get("admission")
                and "拟入库" not in h["title"]
                and b
                and any(
                    b[1]
                    in d["title"].translate(
                        str.maketrans("一二三四五六七八九", "123456789")
                    )
                    for d in report.get("officialListings", [])
                )
            ):
                continue
            theme("备案与公示", h)
            table("政府公示", h, body)
            fact(
                "政府名单",
                h["title"]
                + (" · 入库编号 " + h["admission"] if h.get("admission") else ""),
                h,
            )
            area = re.search(
                re.escape(name)
                + r"[\s.·：:]+([\u4e00-\u9fff]{2,10}/[\u4e00-\u9fff]{2,10}/[\u4e00-\u9fff]{2,10})",
                body,
            )
            if area:
                fact("公示地区", area[1], h)
        if h["host"] == "a.4399.cn" and len(rows.get("厂商产品", [])) < 5:
            try:
                info = product(h, name)
            except social.FAILURES:
                info = None
            if info:
                fact("厂商产品", info, h)
                theme("产品资质", h)
                table("厂商产品", h, info)
        for tag, label in [
            ("诉讼与执行", "诉讼执行"),
            ("监管与税务", "监管与税务"),
            ("经营与债务", "融资与经营"),
            ("欠薪与用工", "劳动争议"),
        ]:
            if tag in h.get("tags", []):
                theme(label, h)
                table(label, h, body)
        if re.search("股东信息|持股比例|股权结构|实际控制人", body) and r.key(
            name
        ) in r.key(body):
            theme("股权结构", h)
        if re.search("中标公告|成交公告|中标结果", text):
            theme("招标采购", h)
        if re.search("股东变更|法定代表人变更|注册资本变更", text):
            theme("工商变更", h)
    for label, data in rows.items():
        key = "公开资料 · " + label
        n["tables"][key] = insight.table(
            "标题|内容摘要|来源|原文",
            data,
            "公开来源",
            data[0][3],
            "同案号合并，用户自述和公告提及未经独立核实。",
        )
    insight.extract_leads(n)
    holders = [
        m
        for m in n.get("owners", [])
        if "股东" in m["role"] and "待核" not in m["role"]
    ]
    report["detailSummary"] = dict(
        owners=len(holders),
        ratios=sum(bool(m["ratio"]) for m in holders),
        cases=len(numbers),
        reviews=sum(h["detailType"] in ("员工点评", "员工自述线索") for h in records),
        interviews=sum(h["detailType"] == "面试经历" for h in records),
    )
    report["detailRecords"] = records
    report["moduleFacts"] = list(facts.values())
    report["total"] = len(report["audit"])
    report["searched"] = sum(bool(a["ok"]) for a in report["audit"])


def finalize(report):
    """Build a consistent view exclusively from evidence belonging to this report."""
    if (
        not report.get("autoQuery")
        or not report.get("depth")
        or report.get("archiveDate")
    ):
        return report
    node = report["depth"][0]
    items = report["items"]
    name = report["name"]
    links = set()
    titles = set()
    next_id = max((h["id"] for h in items), default=0) + 1
    batches = set()

    def admission_batch(h):
        if (
            not (urlsplit(h["href"]).hostname or "").endswith(".gov.cn")
            or "科技型中小企业" not in h["title"]
            or "拟入库" in h["title"]
            or not h.get("exact", False)
        ):
            return None
        batch = re.search(
            r"20[0-9]{2}年第[0-9]+批",
            h["title"].translate(str.maketrans("一二三四五六七八九", "123456789")),
        )
        return batch[0] if batch and "湖南省" in h["title"] else None

    def remember(h):
        if batch := admission_batch(h):
            batches.add(batch)
        link, title = inspection._identity(h)
        links.add((link, r.key(h.get("caseNo") or h.get("docket"))))
        if len(title) >= 14:
            titles.add(title)

    for h in items:
        remember(h)
        for alt in h.get("also", []):
            remember(dict(h, href=alt))

    def add(h, origin, official=False):
        nonlocal next_id
        url = h.get("href", "")
        if not r.safe_url(url) or not h.get("title"):
            return
        body = h.get("body") or ""
        text = r.key(h["title"] + " " + body)
        if (
            not (official or h.get("exact"))
            or r.key(name) not in text
            or re.search(re.escape(r.key(name)) + r"[一-龥]{0,12}分公司", text)
        ):
            return
        link, title = inspection._identity(h)
        num = r.key(h.get("caseNo") or h.get("docket"))
        if (link, num) in links or (not num and title in titles):
            return
        item = dict(
            id=next_id,
            href=url,
            title=h["title"][:240],
            body=body[:520],
            exact=True,
            origin=origin,
            host=urlsplit(url).hostname,
            engine=h.get("engine") or origin,
            kind="官方披露" if official else "公开线索",
            topic="企业资料",
            context=h.get("context") or "本次查询的公开资料",
            tags=[],
            signal="",
            indirect=True,
        )
        if h.get("post") and item["host"] in ("wz.rednet.cn", "people.rednet.cn"):
            item.update(
                post=True,
                hasOutcome=bool(h.get("hasOutcome")),
                tags=["投诉与曝光"],
                topic="投诉与曝光",
                context="公开留言，未经独立核实，未认定责任",
            )
            title_key = "公开资料 · 投诉与回应"
            table = node["tables"].setdefault(
                title_key,
                insight.table(
                    "标题|内容摘要|来源|原文",
                    [],
                    "公开来源",
                    url,
                    "网友自述未经核实，可能涉及同一事件。",
                ),
            )
            if not any(row[3] == url for row in table["rows"]):
                table["rows"].append(
                    [item["title"][:145], item["body"][:195], item["host"], url]
                )
            theme = node["themes"].setdefault(
                "投诉与回应",
                dict(ts=report.get("ts", int(time.time())), items=[], limited=False),
            )
            if not any(row["href"] == url for row in theme["items"]):
                theme["items"].append(item)
        elif not official and origin not in ("企业登记", "专项检索", "企业公开明细"):
            free.tag(item)
        if num:
            item["docket"] = num
        remember(item)
        items.append(item)
        next_id += 1

    for h in report.get("officialListings", []):
        if admission_batch(dict(h, exact=True)) not in batches:
            add(h, "政府名单原文", True)
    p = report.get("profile") or {}
    if p.get("fields", {}).get("经营范围"):
        p["fields"].pop("经营范围摘要", None)
        p.get("fieldSources", {}).pop("经营范围摘要", None)
    if p.get("fields") and r.key(p.get("name")) == r.key(name) and p.get("url"):
        add(
            dict(
                title=name + " · 企业登记",
                body="，".join(
                    f"{k} {v}"
                    for k, v in p["fields"].items()
                    if k
                    in (
                        "登记状态",
                        "成立日期",
                        "注册资本",
                        "统一社会信用代码",
                        "法定代表人",
                        "注册地址",
                    )
                ),
                href=p["url"],
                exact=True,
                engine=p.get("source"),
            ),
            "企业登记",
        )
    for h in report.get("detailItems", []):
        add(h, "企业公开明细")
    for key, label in [
        ("wideSearch", "多平台公开检索"),
        ("publicPosts", "公开帖子"),
        ("platformIndex", "平台公开索引"),
        ("focusTrail", "专项检索"),
        ("searchTrail", "模型联网检索"),
        ("freeTrail", "公开补查"),
        ("repairTrail", "自动补查"),
    ]:
        for h in (report.get(key) or {}).get("items", []):
            add(h, label)
    for h in (report.get("platformIndex") or {}).get("extra", []):
        add(h, "全网补查")
    for h in report.get("additionalEvidence", []):
        add(h, "定向检索")
    inspection.summarize(report)
    report["coverage"] = sorted({h.get("topic", "企业资料") for h in items})
    report["total"] = len(report["audit"])
    report["searched"] = sum(bool(a["ok"]) for a in report["audit"])
    report["digest"]["tables"] = len(node["tables"])
    return report


def catalog(name, urls):
    from bs4 import BeautifulSoup

    for url in urls:
        match = re.fullmatch(
            r"https://www\.taptap\.cn/developer/(\d+)(?:/review)?/?", url
        )
        if not match:
            continue
        root = "https://www.taptap.cn/developer/" + match[1]
        d = BeautifulSoup(posts._read(root), "html.parser", from_encoding="utf8")
        heading = d.select_one("h1")
        if not heading or r.key(heading.get_text(strip=True)) != r.key(name):
            return root, []
        products = {}
        for a in d.select('.developer-games-section a[href^="/app/"]'):
            meta = a.select_one('meta[itemprop="name"][content]')
            if not meta or not re.fullmatch(r"/app/\d+", a["href"]):
                continue
            title = r.clean(meta["content"])
            if title:
                products[a["href"]] = title[:75]
        return root, list(products.values())[:20]
    return "", []
