"""Company-level public disclosures. No personal lookups."""

import json
import re
import time
from concurrent.futures import as_completed
from urllib.parse import parse_qs, urlencode, urlsplit

import open_records as gleif
import requests
import research as r
from bs4 import BeautifulSoup

THEMES = {
    "员工评价": "员工评价 工作体验 面试 工资 加班",
    "股权结构": "股东信息 持股比例 实际控制人 股权结构",
    "投资与分支": "对外投资 控股子公司 分支机构",
    "工商变更": "股东变更 法人变更 曾用名 注册资本 实缴资本",
    "诉讼执行": "法院 判决书 被执行人 限制消费 开庭公告",
    "监管与税务": "行政处罚 经营异常 欠税公告 严重违法",
    "劳动争议": "劳动纠纷 劳动仲裁 违法解除 拖欠工资",
    "融资与经营": "融资 并购 股权质押 破产 重整",
    "知识产权": "发明专利 商标 软件著作权 申请人",
    "招标采购": "中标 采购 招标公告 政府采购",
    "产品资质": "行政许可 认证 资质证书 产品 备案",
}
F10 = "https://emweb.securities.eastmoney.com/PC_HSF10/"
DATACENTER = "https://datacenter-web.eastmoney.com/api/data/v1/get"
LABELS = {
    "ShareholderResearch": "股东研究",
    "CompanyManagement": "管理层",
    "CompanyBigNews": "重大事项",
    "OperationsRequired": "财务指标",
    "CompanySurvey": "公司概况",
}


def now():
    return int(time.time())


def txt(x, limit=240):
    return r.clean(x if x is not None else "")[:limit] if x != 0 else "0"


def day(x):
    return txt(x, 10)


def pct(x):
    if x is None or x == "":
        return ""
    s = txt(x, 22)
    return s + "%" if re.fullmatch(r"\d+(?:\.\d+)?", s) else s


def corporate(name):
    return bool(
        len(name) >= 5
        and len(name) <= 72
        and (
            r.CORP.search(name)
            or re.search(r"(?:合伙企业|公司|集团|基金管理中心|投资中心)\(.+?\)$", name)
        )
    ) and not re.search("证券投资基金|资产管理计划|集合计划|有限公司[-—]", name)


def member(name, role, ratio="", date="", src="", dest=None):
    name = txt(name, 135)
    return {
        "name": name,
        "role": txt(role),
        "ratio": ratio,
        "date": date,
        "src": src,
        "target": dest or (name if corporate(name) else ""),
    }


def table(headers, rows, source, url, note=""):
    return dict(
        cols=headers.split("|"),
        rows=rows,
        source=source,
        url=r.safe_url(url),
        note=note,
    )


def empty_node(name):
    return dict(
        name=name,
        code="",
        owners=[],
        investments=[],
        control=[],
        staff=[],
        tables={},
        themes={},
        missing=[],
        ts=now(),
    )


def structured(action, code):
    stem = action + "/" + ("PageAjax?code=" + code)
    data = json.loads(r.fetch(F10 + stem))
    if not isinstance(data, dict):
        raise ValueError()
    return data, F10 + stem


def affiliates(name, code):
    url = "https://basic.10jqka.com.cn/" + code + "/company.html"
    doc = BeautifulSoup(r.fetch(url).decode("gb18030", errors="ignore"), "html.parser")
    t = doc.select_one("#ckg_table")
    if not t or r.key(name) not in r.key(doc.get_text("", strip=True)):
        raise ValueError()
    stamp = t.select_one("caption .hl")
    date = day(stamp.get_text(strip=True)) if stamp else ""
    rows = []
    for tr in t.select("tbody tr")[:180]:
        cells = [txt(td.get_text(" ", strip=True)) for td in tr.select("td")]
        if len(cells) >= 7 and cells[1] and cells[2]:
            rows.append(cells[1:7])
    return (date, rows), url


def holders_query(name, code):
    f = f'(SECURITY_CODE="{code}")' if code else f'(HOLDER_NAME="{name}")'
    params = dict(
        reportName="RPT_F10_EH_HOLDERS",
        columns="ALL",
        filter=f,
        pageSize=100,
        sortColumns="END_DATE,HOLDER_RANK",
        sortTypes="-1,1",
    )
    data = json.loads(r.fetch(DATACENTER, params))
    if str(data.get("code")) == "9201":
        return [], DATACENTER + "?" + urlencode(params)
    if not data.get("success"):
        raise ValueError()
    return (data.get("result") or {}).get("data", []), DATACENTER + "?" + urlencode(
        params
    )


def notices(code, org, keyword=""):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,50}", org):
        raise ValueError()
    resp = requests.post(
        "https://www.cninfo.com.cn/new/hisAnnouncement/query",
        headers=r.HEADERS,
        data=dict(
            stock=code + "," + org,
            pageNum="1",
            pageSize="50",
            column="szse",
            tabName="fulltext",
            isHLtitle="false",
            searchkey=keyword,
        ),
        timeout=(4, 8),
    )
    resp.raise_for_status()
    rows = []
    for item in resp.json().get("announcements") or []:
        path = item.get("adjunctUrl", "")
        if item.get("secCode") != code or not re.fullmatch(
            r"finalpage/\d{4}-\d{2}-\d{2}/[\w.-]+\.pdf", path, re.I
        ):
            continue
        title = re.sub(r"<[^>]*>", "", txt(item.get("announcementTitle")))
        group = next(
            (
                g
                for g, pattern in [
                    ("登记变更", "工商|变更|章程|更名"),
                    ("持股变化", "增持|减持|质押|股权|回购|解除限售"),
                    ("监管与司法", "处罚|问询|诉讼|仲裁|立案|监管|整改"),
                    ("投融资", "担保|对外投资|收购|募集|融资|关联交易"),
                    ("财务", "报告|业绩|审计|财务"),
                ]
                if re.search(pattern, title)
            ),
            "其他",
        )
        rows.append(
            [path.split("/")[1], group, title, "https://static.cninfo.com.cn/" + path]
        )
    return rows, "https://www.cninfo.com.cn/new/disclosure/stock?" + urlencode(
        dict(stockCode=code, orgId=org)
    )


TOPIC_DOCS = {
    "股权结构": "权益变动",
    "投资与分支": "投资",
    "工商变更": "变更",
    "诉讼执行": "诉讼",
    "监管与税务": "监管",
    "劳动争议": "仲裁",
    "融资与经营": "融资",
    "知识产权": "专利",
    "招标采购": "中标",
    "产品资质": "资质",
}


def theme(name, label, node=None, engines=None):
    if label not in THEMES:
        raise ValueError("不支持的专题。")

    def read(engine):
        url, param, _ = r.SOURCES[engine]
        return r.parse_results(
            r.fetch(url, {param: name + " " + THEMES[label]}), engine, label
        )

    jobs = [
        r.pool.submit(read, engine)
        for engine in (r.SOURCES if engines is None else engines)
    ]
    from free_sources import rss

    def indexed():
        return [
            dict(item, engine="必应", topic=label)
            for item in rss(name, " OR ".join(THEMES[label].split()))
        ]

    jobs.append(r.pool.submit(indexed))
    hits = []
    for job in jobs:
        try:
            hits.extend(job.result())
        except (requests.RequestException, ValueError, AttributeError, TypeError):
            pass
    limited = not hits
    related = []
    if node and node["code"]:
        word = TOPIC_DOCS.get(label, "员工")
        try:
            docs, _ = notices(node["code"], node.get("org", ""), word)
        except (requests.RequestException, ValueError, AttributeError, TypeError):
            docs = node["tables"].get("公告时间线", {}).get("rows", [])
        if not any(word in row[2] for row in docs):
            docs = node["tables"].get("公告时间线", {}).get("rows", [])
        for dt, category, title, url in docs:
            if word in title and "/finalpage/" in url:
                related.append(
                    {
                        "title": title,
                        "href": url,
                        "host": "static.cninfo.com.cn",
                        "body": dt + " · " + category + " · 证券代码 " + node["code"],
                        "engine": "巨潮资讯",
                        "kind": "上市公司公告",
                    }
                )
    if limited and not related:
        return {"ts": now(), "items": [], "limited": True}
    items = [
        h
        for h in r.classify(hits, name)
        if r.key(name) in r.key(h["title"] + " " + h["body"])
    ]
    return dict(ts=now(), items=related[:20] + items[:20], limited=limited)


def extract_leads(n):
    """Only retain snippets that explicitly pair a named holder and a percentage."""
    if n["owners"]:
        return
    for h in n["themes"].get("股权结构", {}).get("items", []):
        body = h["body"]
        if not h.get("exact") or r.key(n["name"]) not in r.key(body):
            continue
        if not re.search(r"有\d+位股东|有\d+个股东|现有股东|股东信息", body):
            continue
        for name, ratio in re.findall(
            r"(?:其中|、|,|;|股东[:：])([\u4e00-\u9fff()A-Za-z0-9]{2,44})持股比例(?:为|:)?\s*(\d{1,3}(?:\.\d+)?)%",
            body,
        ):
            if 0 < float(ratio) <= 100 and not any(
                m["name"] == name for m in n["owners"]
            ):
                n["owners"].append(
                    member(name, "摘要线索 · 待核", pct(ratio), "", h["href"])
                )


def money(x):
    try:
        return f"{float(x) / 1e8:,.2f}"
    except (ValueError, TypeError):
        return "—"


def rate(x):
    try:
        return f"{float(x):,.2f}%"
    except (ValueError, TypeError):
        return "—"


def add_data(n, k, data, url):
    code = n["code"]
    tables = n["tables"]
    src = "东方财富 · " + LABELS.get(k, k)

    def rows(group):
        return [v for v in data.get(group, []) if v.get("SECURITY_CODE") == code]

    if k == "ShareholderResearch":
        for x in rows("sdgd"):
            n["owners"].append(
                member(
                    x.get("HOLDER_NAME"),
                    "十大股东",
                    pct(x.get("HOLD_NUM_RATIO")),
                    day(x.get("END_DATE")),
                    url,
                )
            )
        for x in rows("sjkzr"):
            n["control"].append(
                member(
                    x.get("HOLDER_NAME"),
                    "实际控制人",
                    pct(x.get("HOLD_RATIO")),
                    "",
                    url,
                )
            )
        tables["股东名册"] = table(
            "股东|占总股本|持股数（股）|本期变化（股）|报告期",
            [
                [
                    x.get("HOLDER_NAME"),
                    pct(x.get("HOLD_NUM_RATIO")),
                    txt(x.get("HOLD_NUM")),
                    txt(x.get("HOLD_NUM_CHANGE")),
                    day(x.get("END_DATE")),
                ]
                for x in rows("sdgd")
            ],
            src,
            url,
            "仅列披露的前十大股东，托管账户不等于最终持有人。",
        )
    if k == "控制链":
        tables["控制路径"] = table(
            "上层持有人|被持有企业|披露比例",
            data,
            "同花顺 · 控股层级",
            url,
            "仅展示可明确配对的层级。多路径、协议控制及表决权差异须另行核对。",
        )
    if k == "参控股":
        dt, records = data
        n["investments"][:0] = [member(x[0], x[1], x[2], dt, url) for x in records]
        tables["参控股企业"] = table(
            "公司|关系|参控比例|投资金额（元）|净利润（元）|并表",
            records,
            "同花顺 · 公司资料",
            url,
            dt + " 公告口径。孙公司为间接关系，未披露的中间层不作推定。",
        )
    if k == "CompanyManagement":
        n["staff"] = [
            member(x.get("PERSON_NAME"), x.get("POSITION"), "", "", url)
            for x in rows("gglb")
        ]
        tables["管理层"] = table(
            "姓名|公开职务|披露任期",
            [
                [
                    x.get("PERSON_NAME"),
                    txt(x.get("POSITION")),
                    txt(x.get("INCUMBENT_TIME")),
                ]
                for x in rows("gglb")
            ],
            src,
            url,
        )
    if k == "CompanySurvey":
        for x in rows("jbzl"):
            if r.key(x.get("ORG_NAME")) != r.key(n["name"]):
                continue
            tables["公司档案"] = table(
                "项目|公开资料",
                [
                    [label, txt(x[key], 1500)]
                    for label, key in [
                        ("企业全称", "ORG_NAME"),
                        ("曾用简称", "FORMERNAME"),
                        ("登记编号", "REG_NUM"),
                        ("员工人数", "EMP_NUM"),
                        ("法定代表人", "LEGAL_PERSON"),
                        ("董事长", "CHAIRMAN"),
                        ("注册地址", "REG_ADDRESS"),
                        ("上市市场", "TRADE_MARKET"),
                        ("行业", "INDUSTRYCSRC1"),
                        ("公司介绍", "ORG_PROFILE"),
                    ]
                    if x.get(key) not in ("--", None, "")
                ],
                src,
                url,
            )
    if k == "OperationsRequired":
        tables["财务趋势"] = table(
            "报告期|营收（亿元）|营收同比|归母净利润（亿元）|资产负债率|每股经营现金流（元）",
            [
                [
                    x.get("REPORT_DATE_NAME"),
                    money(x.get("TOTALOPERATEREVE")),
                    rate(x.get("TOTALOPERATEREVETZ")),
                    money(x.get("PARENTNETPROFIT")),
                    rate(x.get("ZCFZL")),
                    round(float(x["MGJYXJJE"]), 4)
                    if x.get("MGJYXJJE") is not None
                    else "—",
                ]
                for x in rows("zyzb")
                if x.get("CURRENCY") == "CNY"
            ],
            src,
            url,
            "金额为年初至报告期末累计值，非单季度。请比较相同报告期。",
        )
    if k == "CompanyBigNews":
        tables["监管记录"] = table(
            "公告日期|处理对象|作出机构|措施|事项",
            [
                [
                    day(x.get("NOTICE_DATE")),
                    txt(x.get("PUNISH_OBJECT")),
                    txt(x.get("SOLVE_ORG")),
                    txt(x.get("PUNISH_TYPE")),
                    txt(x.get("VIOLATE_TYPE")),
                ]
                for x in rows("wgcl")
            ],
            src,
            url,
            "相关方、董监高及中介机构的记录也会出现，须逐条核对处理对象。",
        )
        tables["股权质押"] = table(
            "公告日|出质方|质权方|数量（股）|占总股本|实际解除日",
            [
                [
                    day(x.get("NOTICE_DATE")),
                    txt(x.get("HOLDER_NAME")),
                    txt(x.get("PF_ORG")),
                    txt(x.get("PF_NUM")),
                    pct(x.get("PF_TSR")),
                    day(x.get("ACTUAL_UNFREEZE_DATE")),
                ]
                for x in rows("gqzy")
            ],
            src,
            url,
            "历史披露可能重复更新，解除日期空缺不能据此判断当前状态。",
        )
        tables["担保关系"] = table(
            "公告日|担保方|被担保方|担保方式|关联交易",
            [
                [
                    day(x.get("NOTICE_DATE")),
                    txt(x.get("GUAR_NAME")),
                    txt(x.get("GUARANTEED_NAME")),
                    txt(x.get("GUARANTEE_WAY")),
                    txt(x.get("IS_RELATED_TRADE")),
                ]
                for x in rows("dwdb")
            ],
            src,
            url,
            "核对担保方向，部分记录是拟议安排。",
        )
    if k == "公告":
        tables["公告时间线"] = table(
            "披露日期|主题|公告标题|原文",
            data,
            "巨潮资讯",
            url,
            "最近一页公告，最多 50 条，可按变更、减持、诉讼等筛选。",
        )
    if k == "历史持股":
        data = [
            x
            for x in data
            if x.get("SECURITY_CODE") == code and str(x.get("IS_REPORT")) == "1"
        ]
        tables["历期股东"] = table(
            "报告期|排名|股东|持股比例|变化（股）",
            [
                [
                    day(x.get("END_DATE")),
                    txt(x.get("HOLDER_RANK")),
                    txt(x.get("HOLDER_NAME")),
                    pct(x.get("HOLD_NUM_RATIO")),
                    txt(x.get("HOLD_NUM_CHANGE")),
                ]
                for x in data
            ],
            src,
            url,
            "按日期倒序从最近 100 条披露中筛选定期报告。",
        )
    if k == "反向查持股":
        found = {}
        for x in data:
            if r.key(x.get("HOLDER_NAME")) != r.key(n["name"]) or not re.fullmatch(
                r"\d{6}", str(x.get("SECURITY_CODE"))
            ):
                continue
            found.setdefault(x["SECURITY_CODE"], x)
        records = []
        for sc, x in found.items():
            nm = txt(x.get("SECURITY_NAME_ABBR"))
            dt = day(x.get("END_DATE"))
            ratio = pct(x.get("HOLD_NUM_RATIO"))
            records.append([nm, sc, dt, ratio, txt(x.get("HOLDER_RANK"))])
            n["investments"].append(member(nm, "曾列十大股东", ratio, dt, url, sc))
        if records:
            tables["A 股持股线索"] = table(
                "被投资企业|代码|最近命中日|当期持股比例|排名",
                records,
                src,
                url,
                "按企业全称反查最近 100 条十大股东披露。历史上榜不代表当前仍持股。",
            )


def public(name, profile=None, identity=None, automatic=False):
    node = empty_node(name)
    profile = profile or r.stock_profile(name) or {}
    code = str(profile.get("fields", {}).get("证券代码", ""))
    if r.key(profile.get("name")) != r.key(name) or not re.fullmatch(r"\d{6}", code):
        code = ""
    node["code"] = code
    jobs = {}

    def task(label, f, *args):
        jobs[r.pool.submit(f, *args)] = label

    if code:
        market = "SH" if code.startswith("6") else ("BJ" if code[0] in "489" else "SZ")
        for label in LABELS:
            task(label, structured, label, market + code)
        task("参控股", affiliates, name, code)
        task("控制链", control_chains, name, code)
        org = parse_qs(urlsplit(profile.get("disclosure", "")).query).get(
            "orgId", [""]
        )[0]
        node["org"] = org
        if org:
            task("公告", notices, code, org)
        task("历史持股", holders_query, name, code)
    if corporate(name):
        task("反向查持股", holders_query, name, "")

        def international():
            p = identity if identity is not None else gleif.profile(name)
            if not p or r.key(p.get("name")) != r.key(name):
                return [], ""
            return gleif.relations(p), gleif.LEI_API + "/" + p["lei"]

        task("GLEIF 并表关系", international)
    for f in as_completed(jobs):
        k = jobs[f]
        try:
            data, url = f.result()
            if k == "GLEIF 并表关系":
                if data:
                    node["tables"][k] = table(
                        "企业名称|合并关系|法人识别编码|来源",
                        data,
                        "GLEIF",
                        url,
                        "仅包含已报告的会计合并关系，每类最多 50 家。不能直接推断持股比例或实际控制人。",
                    )
                    for related, role, lei, source in data:
                        node["investments" if "子公司" in role else "owners"].append(
                            member(related, role, src=source)
                        )
            else:
                add_data(node, k, data, url)
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            AttributeError,
            IndexError,
            TypeError,
        ):
            node["missing"].append(LABELS.get(k, k))
    node["tables"] = {k: v for k, v in sorted(node["tables"].items()) if v["rows"]}
    if not automatic and not node["owners"]:
        try:
            node["themes"]["股权结构"] = theme(name, "股权结构")
            extract_leads(node)
        except ValueError:
            node["missing"].append("股权结构")
    return node


def control_chains(name, code):
    url = "https://basic.10jqka.com.cn/" + code + "/holder.html"
    doc = BeautifulSoup(r.fetch(url).decode("gb18030", errors="ignore"), "html.parser")
    if not doc.select(".hierarchy-wrapper"):
        raise ValueError()
    edges = []
    for pair in doc.select(".hierarchy-wrapper"):
        left = pair.select(".hierarchy-left .hierarchy-name")
        right = pair.select(".hierarchy-right .hierarchy-name")
        ratio = pair.select(".hierarchy-disc .upcolor")
        if not len(left) == len(right) == len(ratio) == 1:
            continue
        names = []
        for el in [left[0], right[0]]:
            for child in el.select("table,div,script"):
                child.decompose()
            names.append(txt(el.get_text(" ", strip=True)))
        p = txt(ratio[0].get_text(strip=True))
        if (
            all(names)
            and re.fullmatch(r"\d{1,3}(?:\.\d+)?%", p)
            and 0 < float(p[:-1]) <= 100
        ):
            edges.append([*names, p])
    return connected(name, edges), url


def connected(name, edges):
    """Keep only chains reaching this issuer. A cycle never contributes twice."""
    out = []
    nodes = {r.key(name)}
    for _ in range(18):
        frontier = set()
        for a, b, p in edges:
            if r.key(b) in nodes and r.key(a) not in nodes and [a, b, p] not in out:
                out.append([a, b, p])
                frontier.add(r.key(a))
        if not frontier:
            break
        nodes.update(frontier)
    return out


def key_for(node):
    return r.key(node["name"])


def update_depth(report, body):
    op = body.get("op")
    nodes = report.setdefault("depth", [])
    if op == "start":
        if nodes:
            return
        name = report["name"]
        profile = report.get("profile", {})
        if profile.get("source") != "东方财富 · 公司概况":
            profile = None
        nodes.append(
            public(
                name,
                profile,
                report.get("identity") or ({} if report.get("audit") else None),
            )
        )
        return
    pos = body.get("pos")
    if type(pos) != int or pos < 0 or pos >= len(nodes):
        raise ValueError("找不到目标企业。")
    n = nodes[pos]
    if op == "expand":
        target = body.get("target")
        if (
            not isinstance(target, str)
            or not target
            or target
            not in {
                m["target"] for k in ("owners", "investments", "control") for m in n[k]
            }
        ):
            raise ValueError("只能继续查询已披露的关联企业。")
        if len(nodes) >= 48:
            raise ValueError("一份快照最多保存 48 个企业，请单独查询该企业。")
        target = r.check_name(target)
        if any(key_for(x) == r.key(target) or x["code"] == target for x in nodes):
            return
        profile = r.stock_profile(target)
        if re.fullmatch(r"\d{6}", target) and not profile:
            raise ValueError("证券代码暂时无法解析，请稍后重试。")
        name = profile["name"] if profile else target
        if any(key_for(x) == r.key(name) for x in nodes):
            return
        child = public(name, profile)
        child["parent"] = pos
        child["via"] = target
        nodes.append(child)
    elif op == "theme":
        label = body.get("label")
        if not isinstance(label, str) or label not in THEMES:
            raise ValueError("未知专题。")
        if label not in n["themes"] or (
            n["themes"][label].get("limited")
            and now() - n["themes"][label]["ts"] >= 300
        ):
            n["themes"][label] = theme(n["name"], label, n)
            if label == "股权结构":
                extract_leads(n)
    else:
        raise ValueError("不支持此操作。")
