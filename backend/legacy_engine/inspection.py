"""One company, one bounded search. Only statements traceable to returned sources."""

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from urllib.parse import urlsplit

import free_sources as free
import insight
import public_cards
import requests
import research as r
import social_search

VERSION = 4
INDEXES = {
    "企业信用公示": "gsxt.gov.cn",
    "中国执行信息公开网": "zxgk.court.gov.cn",
    "信用中国": "creditchina.gov.cn",
    "12315 投诉公示": "tsgs.12315.cn",
    "裁判文书网": "wenshu.court.gov.cn",
    "全国企业破产重整案件信息网": "pccz.court.gov.cn",
    "中国政府采购网": "ccgp.gov.cn",
    "黑猫投诉": "tousu.sina.com.cn",
}
ERRORS = (
    requests.RequestException,
    ValueError,
    TypeError,
    AttributeError,
    KeyError,
    IndexError,
    OverflowError,
)


def site(name, domain):
    # An unrestricted search result cannot be used to claim coverage of a restricted portal.
    hits = free.rss(name, "site:" + domain)
    return [h for h in hits if r.host_in(urlsplit(h["href"]).hostname or "", (domain,))]


def extras(name):
    return [(k + " · 网页索引", site, (name, v)) for k, v in INDEXES.items()] + [
        ("搜狗 · 企业全称", public_cards.sogou, (name,)),
        ("Yahoo! JAPAN · 企业全称", social_search.engines.search, (name, "yahoo")),
        ("必应网页 · 企业全称", social_search.engines.search, (name, True)),
        ("Naver · 劳动与招聘", social_search.engines.search, (name + " 面试", "naver")),
        (
            "360资讯 · 司法与处罚",
            social_search.engines.search,
            (name + " 处罚", "news360"),
        ),
    ]


def merge_news(rows, name):
    # A syndicated title can be abbreviated on the publisher page. Require the
    # same organization, complaint day, amount, publication date and publisher.
    for h in rows:
        if h.get("host") != "news.google.com" or not h.get("exact"):
            continue
        title = r.key(h["title"])
        date = re.search(r"新闻索引日期 (\d{4})-(\d{2})-(\d{2})", h.get("body", ""))
        complaint = re.search(
            re.escape(r.key(name))
            + r"(\d{1,2}月\d{1,2}日被投诉).*?涉及消费金额([\d,.]+元)",
            title,
        )
        if not date or not complaint or "-" not in title:
            continue
        source = title.rsplit("-", 1)[-1].removesuffix("网")
        for other in rows:
            if (
                other is h
                or not other.get("exact")
                or not other.get("host")
                or other["host"] == "news.google.com"
            ):
                continue
            direct = r.key(other["title"])
            article = r.key(other.get("body", ""))
            if (
                not source
                or not direct.endswith("-" + source)
                and not direct.endswith("-" + source + "网")
            ):
                continue
            if (
                r.key(name) + complaint[1] not in direct
                or "涉及消费金额" + complaint[2] not in article
            ):
                continue
            if not re.search(
                date[1]
                + r"[-年/]0?"
                + str(int(date[2]))
                + r"[-月/]0?"
                + str(int(date[3]))
                + r"(?!\d)",
                article,
            ):
                continue
            other["also"] = list(dict.fromkeys([*other.get("also", []), h["href"]]))
            other["title"] = h["title"]
            other["body"] = date[0] + " · " + other["body"]
            other["engine"] = other.get("engine", other["host"]) + "、Google 新闻"
            h["_merged"] = True
            break
    kept = [h for h in rows if not h.get("_merged")]
    for i, h in enumerate(kept, 1):
        h["id"] = i
    return kept


def evidence(items, name, alias):
    for h in items:
        if "exact" in h:
            free.tag(h)
    filtered = merge_news(r.classify(items, name, alias), name)
    for h in filtered:
        free.tag(h)
        if h["tags"]:
            h["topic"] = h["tags"][0]
    return filtered


def regulator(name, node):
    table = node["tables"].get("监管记录", {})
    for row in table.get("rows", []):
        dt, target, agency, action, reason = row
        if r.key(target) != r.key(name) or not table.get("url"):
            continue
        # The table uses a common URL. Keep only the latest direct match in the evidence feed.
        yield free.hit(
            f"{name} · 监管披露 {dt}",
            table["url"],
            " · ".join(str(v) for v in (agency, action, reason) if v),
            engine="监管记录",
            topic="监管与税务",
            regulatory=True,
        )
        break


def short_reference(name):
    base = re.sub(r"(?:股份有限公司|有限责任公司|有限公司)$", "", name)
    if base == name or len(base) < 4:
        return ""
    stem = re.sub(
        r"(品牌管理|信息技术|网络科技|软件科技|管理咨询|人力资源服务|电子商务|科技发展|企业管理)$",
        "",
        base,
    )
    return stem if len(stem) >= 4 else base


def inspect(name, stock, alias, *, preview=None, collected=None):
    auto_alias = not alias and not (stock or {}).get("alias")
    if auto_alias:
        alias = short_reference(name)
    report = free.collect(name, stock or {}, alias, additional=extras(name), preview=preview)
    report["inferredAlias"] = bool(auto_alias and alias)
    if collected:
        collected(report)
    profile = report["profile"]
    if len(profile.get("fields", {})) < 4:
        for via, query in [
            (True, name + " 法定代表人 注册资本"),
            ("naver", name + " 工商信息"),
            ("news360", name + " 成立于"),
        ]:
            label = social_search.engines.NAMES[via] + " · 工商补查"
            try:
                rows = social_search.engines.search(query, via)
                matched = [
                    dict(h, topic="企业资料", engine=label)
                    for h in r.classify(rows, name)
                    if h["exact"]
                    and r.key(name) in r.key(h["title"])
                    and re.search(
                        "成立于|注册资本|法定代表人|信用代码", h.get("body", "")
                    )
                ]
                report["items"].extend(matched)
                report["audit"].append(
                    dict(
                        label=label,
                        ok=True,
                        count=len(matched),
                        status="全称登记摘要" if matched else "未匹配",
                    )
                )
            except ERRORS as exc:
                report["audit"].append(
                    dict(
                        label=label,
                        ok=False,
                        count=0,
                        status=social_search.engines.reason(exc),
                    )
                )
    # Finish the profile first, to avoid merging conflicting registration numbers.
    try:
        node = insight.public(
            name,
            profile or {"name": name},
            report.get("identity") or {},
            automatic=True,
        )
    except ERRORS:
        node = insight.empty_node(name)
        node["missing"].append("企业经营与关联资料")
    report["depth"] = [node]
    items = list(report["items"])
    items.extend(regulator(name, node))
    # The providers below normally receive the same legal-name query. One
    # independent replacement is sufficient and their original failures stay visible.
    missed = [
        a["label"]
        for a in report["audit"]
        if (not a["ok"] or not a["count"])
        and a["label"]
        in ("百度", "搜狗 · 企业全称", "360 搜索", "Yahoo! JAPAN · 企业全称")
    ]
    if missed:
        seen_urls = {_identity(h)[0] for h in items}
        for source in ("toutiao", "naver", "news360"):
            label = social_search.engines.NAMES[source] + " · 全称补查"
            try:
                raw = social_search.engines.search(name, source)
                more = [
                    h
                    for h in r.classify(raw, name)
                    if h["exact"]
                    and h.get("title")
                    and _identity(h)[0] not in seen_urls
                    and not r.search_navigation(h["href"])
                ]
                items.extend(dict(h, engine=label, topic="企业资料") for h in more)
                report["audit"].append(
                    dict(
                        label=label,
                        ok=True,
                        count=len(more),
                        status="已补查" + "、".join(missed) if more else "本范围未匹配",
                        forSources=missed if more else [],
                    )
                )
                if more:
                    break
            except ERRORS as exc:
                report["audit"].append(
                    dict(
                        label=label,
                        ok=False,
                        count=0,
                        status=social_search.engines.reason(exc),
                    )
                )
    # Avoid firing eleven parallel requests against engines that challenge burst traffic.
    if "百度" in report["engines"] and name.startswith(
        (
            "湖南",
            "长沙",
            "株洲",
            "湘潭",
            "衡阳",
            "岳阳",
            "常德",
            "益阳",
            "郴州",
            "怀化",
            "娄底",
            "湘西",
            "邵阳",
            "永州",
            "张家界",
        )
    ):
        try:
            pages = r.parse_results(
                r.fetch("https://www.baidu.com/s", {"wd": name + " site:rednet.cn"}),
                "百度",
                "投诉与曝光",
            )
            matches = [h for h in pages if public_cards.red_url(h["href"])]
            items.extend(matches)
            report["audit"].append(
                dict(
                    label="百度 · 红网检索",
                    ok=bool(pages),
                    count=len(matches),
                    status="收录链接" if pages else "未读取结果",
                )
            )
        except ERRORS as exc:
            report["audit"].append(
                dict(
                    label="百度 · 红网检索",
                    ok=False,
                    count=0,
                    status=str(exc) if isinstance(exc, r.Blocked) else "未读取结果",
                )
            )
    # Use separate scheduling threads: the individual search jobs use the shared I/O pool.
    with ThreadPoolExecutor(max_workers=4) as executor:
        jobs = {
            executor.submit(
                insight.theme,
                name,
                label,
                node,
                engines=(
                    ["360搜索"]
                    if label in ("员工评价", "劳动争议", "诉讼执行")
                    and "360 搜索" in report["engines"]
                    else []
                ),
            ): label
            for label in insight.THEMES
        }
        for job in as_completed(jobs):
            label = jobs[job]
            try:
                result = job.result()
            except ERRORS:
                result = dict(ts=insight.now(), items=[], limited=True)
            node["themes"][label] = result
    for label in insight.THEMES:
        t = node["themes"][label]
        rows = t["items"]
        ok = bool(rows) or not t["limited"]
        report["audit"].append(
            dict(
                label="专题 · " + label,
                ok=ok,
                count=len(rows),
                status=(
                    "匹配资料" if rows else "本范围未匹配" if ok else "未取得可读结果"
                ),
            )
        )
        for h in rows:
            if r.key(name) in r.key(h["title"] + " " + h["body"]):
                items.append(dict(h, topic=label, engine=h.get("engine") or label))
    public_cards.enrich(report, node, items)
    profile = report["profile"]
    insight.extract_leads(node)
    report["items"] = evidence(items, name, report["alias"])
    report["autoQuery"] = True
    for h in report["items"]:
        h["origin"] = (
            "政府历史通报索引"
            if h.get("bulletin")
            else "公开留言原文"
            if h.get("post")
            else "企业公开卡片"
            if h.get("recordKey")
            else "自动检索"
        )

    report["fields"] = {
        k: v
        for k, v in r.extract_fields(report["items"]).items()
        if k not in profile.get("fields", {})
    }
    report["engines"] = [x["label"] for x in report["audit"] if x["ok"]]
    report["total"] = len(report["audit"])
    report["searched"] = len(report["engines"])
    report["coverage"] = sorted({h["topic"] for h in report["items"]})
    report["inspectionVersion"] = VERSION
    return summarize(report)


def story(h, name):
    title = h["title"]
    if h.get("recordKey"):
        return h["body"]
    if h.get("bulletin"):
        return (
            "企业全称出现在《"
            + title
            + "》中。该记录反映公示时的情况，本次资料无法确认目前是否仍未处理。"
        )
    if h.get("regulatory"):
        return title + "。" + h["body"][:115]
    if h.get("mention"):
        return "《" + title + "》提到该企业，但未确定其在事件中的角色。"
    if re.search(r"被告[:： ]*" + re.escape(name), h["body"]):
        return (
            "《"
            + title[:90]
            + "》中该企业列为被告。仅凭被告身份无法判断判决结果或责任。"
        )
    if "澄清" in h.get("context", ""):
        return "资料涉及澄清、处理进展或其他当事人，不据此认定企业有责。"
    news = re.search(r"新闻索引日期 (\d{4}-\d\d-\d\d)", h["body"])
    text = title.split(" - ")[0]
    publisher = title.rsplit(" - ", 1)[-1] if news and " - " in title else h["host"]
    prefix = (
        (news[1] + " 收录的" if news else "") + publisher[:36] + "报道"
        if news
        else h["host"] + " 的公开资料"
    )
    complaint = re.search(
        re.escape(name)
        + r"(?:(?:于)?(\d{1,2}月\d{1,2}日))?被投诉[,，]?\s*涉及消费金额\s*([\d,.]+)\s*(万?)元",
        text,
    )
    if complaint:
        amount = complaint[2]
        if amount.endswith(".00"):
            amount = amount[:-3]
        amount = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", ",", amount)
        detail = (
            "该企业"
            + (("于 " + complaint[1] + " ") if complaint[1] else "")
            + "被投诉，涉及消费金额 "
            + amount
            + complaint[3]
            + " 元。"
        )
        status = re.search(
            r"(?:处理结果|调解结果|处理状态)[:： ]+([^。；;\n]{2,40})", h["body"]
        )
        return (
            prefix
            + "提到，"
            + detail
            + (
                "来源列出的处理情况为“" + status[1] + "”。"
                if status
                else "这条资料未披露处理结果。"
            )
            + "消费金额不代表罚款、赔偿或欠薪。"
        )
    result = prefix + "提到“" + text[:110] + "”。"
    if h["tags"] == ["投诉与曝光"]:
        result += "投诉或报道本身不能证明企业违法。"
    return result


def summarize(report):
    name = report["name"]
    items = report["items"]
    prior = report["assessment"]
    conflict = "代码不一致" in prior.get("summary", "")
    subject = re.escape(r.key(name))
    complainant = re.compile(
        subject + r"[,，]?(?:也|曾|已|亦|此前){0,3}向[^。；,，]{2,32}(?:举报|报案|投诉)"
    )
    issuing_affiliate = re.compile(
        subject + r"(?:\(以下简称[^)]{1,15}\))?旗下的?[^。,；]{2,40}(?:公开发布|发布)"
    )
    for item in items:
        if (
            not item.get("exact")
            or not item.get("tags")
            or item.get("caseNo")
            or item.get("recordKey")
        ):
            continue
        body = r.key(item.get("body", ""))
        if complainant.search(body) or (
            issuing_affiliate.search(body)
            and re.search("操作证|飞手违规|驾驶员违规", item["title"] + body)
        ):
            item.update(
                tags=[],
                signal="",
                indirect=True,
                context="材料中企业为举报方或关联公告发布方",
            )
    a = r.judge(items)
    node = (report.get("depth") or [insight.empty_node(name)])[0]
    matching = [h for h in items if h.get("tags") and h["exact"]]
    other = sum(bool(h.get("tags")) and not h["exact"] for h in items)
    direct = [
        h
        for h in matching
        if (
            "澄清" not in h.get("context", "")
            or re.search(r"被告[:： ]*" + re.escape(name), h["body"])
        )
        and not h.get("mention")
        and not h.get("indirect")
    ]

    def priority(h):
        return (
            bool(h.get("bulletin") or h.get("regulatory")),
            bool(h.get("caseNo")),
            bool(h.get("recordKey")),
            bool(h.get("caseNo") or h.get("role") == "被告"),
            h.get("engine", "").startswith("红网"),
            bool(h.get("signal")),
            h["kind"] == "官方披露",
            "涉及消费金额" in h["title"],
            "欠薪与用工" in h["tags"],
        )

    ranked = sorted(direct, key=priority, reverse=True)
    selected = []
    seen = set()
    for h in ranked:
        key = h["tags"][0]
        if key in seen:
            continue
        seen.add(key)
        selected.append(h)
    tags = {k for h in direct for k in h["tags"]}
    problem = report.get("registrationAlert")
    if conflict:
        level = "主体信息冲突"
        conclusion = "同名记录的统一社会信用代码不一致，已停止合并。下面的资料按名称匹配，不能归为同一主体。"
    elif problem:
        level = "登记状态异常"
        conclusion = f"工商公开页显示登记状态为“{problem}”。先确认签约主体是否仍具备正常履约条件。"
    elif ranked and ranked[0].get("caseNo"):
        level = "有执行记录"
        cases = [h["case"] for h in ranked if h.get("caseNo")]
        amounts = [
            Decimal(h["amount"].replace(",", "")) for h in cases if h.get("amount")
        ]
        amount = (
            f"，执行标的合计 {sum(amounts):,} 元" if len(amounts) == len(cases) else ""
        )
        conclusion = (
            f"水滴信用公开卡片列出 {len(cases)} 个执行案号{amount}。"
            + f"其中 {sum(bool(h.get('limit')) for h in cases)} 个有限消记录，{sum(bool(h.get('end')) for h in cases)} 个显示终本。同一案号只统计一次。"
            + "终本指本次执行程序结束，不能据此判断是否已清偿、尚欠多少或限消是否仍有效。"
        )
    elif ranked:
        top = ranked[0]
        level = (
            "有历史公示"
            if top.get("bulletin")
            else "有监管披露"
            if top.get("regulatory")
            else "有投诉线索"
            if "被投诉" in top["title"]
            else "有相关线索"
        )
        conclusion = story(top, name)
        if len(tags) > len(top["tags"]):
            conclusion += (
                "另有"
                + "、".join(
                    k for k in free.TOPICS if k in tags and k not in top["tags"]
                )
                + "方面的相关资料。"
            )
    elif matching or other:
        level = "归属不明"
        conclusion = "相关内容只涉及简称、关联主体、事件进展或角色不明的记录，未据此认定该企业有责。"
    elif not direct and (
        report.get("moduleFacts") or report.get("profile", {}).get("fields")
    ):
        level = "风险资料不足"
        conclusion = (
            f"本次取得 {a['exact']} 条全称相关资料，尚缺直接反映履约或用工风险的证据。"
        )
    elif not a["exact"]:
        level = "信息不足"
        conclusion = "本次没有获取到能与该企业全称对应的风险资料，现有信息不足以判断其履约或用工情况。"
    else:
        level = "未见明确线索"
        conclusion = f"本次在 {a['exact']} 条匹配企业全称的资料中未识别到明确风险线索。未公开、未收录或受限的记录不在结论范围内。"
    employment = tags.intersection({"欠薪与用工", "招聘陷阱"})
    if employment:
        job = (
            "发现"
            + "、".join(sorted(employment))
            + "相关内容。"
            + (
                "优先关注发薪和用工稳定性。"
                if "欠薪与用工" in employment
                else "警惕入职前收费、贷款或培训安排。"
            )
        )
    elif tags == {"投诉与曝光"}:
        job = "本次只发现投诉或舆情线索，未发现能直接指向该企业欠薪或招聘欺诈的证据。"
    elif not direct and not a["exact"]:
        job = "缺少与用工主体直接相关的材料，无法评估招聘及发薪风险。"
    else:
        job = "可读资料中未识别出直接指向该企业的欠薪或招聘骗局线索。"
    tables = node["tables"]
    fields = report["profile"].get("fields", {})
    profile = []
    for k in ("登记状态", "成立日期", "注册资本", "参保人数", "登记城市"):
        val = fields.get(k) or report["fields"].get(k, {}).get("value")
        if val:
            profile.append(k + " " + str(val))
    if fields.get("法定代表人"):
        profile.append("法定代表人 " + fields["法定代表人"])
    if fields.get("国标行业"):
        profile.append(fields["国标行业"])
    if node["staff"]:
        profile.append(f"主要人员 {len(node['staff'])} 名")
    if report.get("moduleFacts"):
        profile.append(
            "取得" + "、".join(dict.fromkeys(x["label"] for x in report["moduleFacts"]))
        )
    if node["control"]:
        profile.append(
            "披露的实控人 " + "、".join(x["name"] for x in node["control"][:3])
        )
    if node["owners"]:
        profile.append(f"取得 {len(node['owners'])} 条股东或上级企业关系")
    if node["investments"]:
        profile.append(f"取得 {len(node['investments'])} 条投资或并表关系")
    if "财务趋势" in tables:
        row = tables["财务趋势"]["rows"][0]
        profile.append(f"{row[0]} 营收 {row[1]} 亿元，归母净利润 {row[3]} 亿元")
    if "监管记录" in tables:
        rows = tables["监管记录"]["rows"]
        profile.append(
            f"监管表共 {len(rows)} 条，处理对象与全称一致的有 {sum(r.key(v[1]) == r.key(name) for v in rows)} 条"
        )
    posts = [h for h in items if h.get("post")]
    if posts:
        num = sum(bool(h.get("hasOutcome")) for h in posts)
        report["postSummary"] = (
            f"红网有 {len(posts)} 条提及企业全称的去重留言，其中 {num} 条识别到处理进展或澄清。网友陈述不计作已认定的违规或员工评价。"
        )
    facts = [
        dict(id=h["id"], text=story(h, name), category=h["tags"][0])
        for h in selected[:5]
    ]
    if report.get("autoQuery"):
        a["flagged"] = len(direct)
        direct_employment = [h for h in direct if "欠薪与用工" in h["tags"]]
        if direct_employment and not any(
            re.search(
                "欠薪|拖欠工资|拒不支付|不发工资|克扣工资", h["title"] + h["body"]
            )
            for h in direct_employment
        ):
            job = "查到劳动争议或用工相关资料，现有内容不足以认定欠薪。"
        if not any(feedback_type(h) == "员工自述线索" for h in items if h.get("exact")):
            job += " 本次未取得可归属的员工自述。"
    a.update(level=level, summary=conclusion)
    report["assessment"] = a
    report["digest"] = dict(
        job=job,
        profile=profile,
        facts=facts,
        other=other,
        summaryRef=ranked[0]["id"] if ranked and not problem and not conflict else None,
        subjects=len(node["themes"]),
        tables=len(tables),
        missing=node["missing"],
        dimensions=[
            dict(name=k, count=sum(k in h["tags"] for h in direct)) for k in free.TOPICS
        ],
    )
    return report


# Only these public topics can leave the service. Never search raw model output,
# private notes, arbitrary URLs or names of people suggested in a snippet.
SEARCH_WORDS = (
    "面经 入职感受 离职原因 工作体验 单休 试岗收费 面试避雷 避坑 踩雷 吐槽 无偿加班 被辞退 公司氛围 真实感受 退押金 不退费 加班费 劳动合同 招聘陷阱 霸王条款 爆料 职场 求职经历 裁员赔偿 强制消费 试用期工资 前员工 薪资拖欠 员工评价 面试体验 避雷 离职 试岗 面试 劝退 双休 工作氛围 薪资待遇 退费 租房 中介费 加班 试用期 社保 公积金 工资待遇 劳动仲裁 劳动争议 欠薪 拖欠工资 裁员 违法解除 工伤 竞业限制 招聘骗局 培训贷 招转培 虚假招聘 收费 押金 "
    "投诉 曝光 维权 举报 黑猫投诉 消费纠纷 虚假宣传 退款 预付卡 合同纠纷 加盟纠纷 服务质量 食品安全 质量抽检 数据泄露 隐私 侵权 "
    "被执行人 限制消费 失信 执行裁定 开庭公告 判决 诉讼 股权冻结 股东纠纷 经营异常 注销 停业 破产 清算 债务 违约 欠税 处罚 行政处罚 监管通报 环保处罚 安全事故 违法 立案 调查 "
    "回应 通报 整改 辟谣 澄清 调解 撤诉 和解 已履行 解除执行 信用修复 处理结果"
).split()
SEARCH_DEFAULTS = [
    ["欠薪", "劳动仲裁", "员工评价"],
    ["投诉", "曝光", "招聘骗局"],
    ["被执行人", "行政处罚", "经营异常"],
]
FOLLOW_UP = ["曝光", "投诉", "澄清", "处理结果", "整改"]


def search_plan(proposals):
    if not isinstance(proposals, list) or len(proposals) > 8:
        raise ValueError("检索计划格式无效。")
    plan = []
    for group in proposals:
        if not isinstance(group, list) or not 1 <= len(group) <= 3:
            continue
        if any(not isinstance(w, str) or w not in SEARCH_WORDS for w in group):
            continue
        if not any(set(group) == set(g) for g in plan):
            plan.append(list(dict.fromkeys(group)))
        if len(plan) == 3:
            break
    selected = len(plan)
    for default in SEARCH_DEFAULTS:
        if len(plan) == 3:
            break
        if not any(set(default) == set(g) for g in plan):
            plan.append(default)
    return plan + [FOLLOW_UP], selected


def _chinanews(query):
    raw = r.fetch("https://sou.chinanews.com.cn/search.do", {"q": query})
    if len(raw) > 3000000:
        raise ValueError("搜索页过大")
    match = re.search(r"\bvar\s+docArr\s*=\s*", raw.decode("utf8"))
    if not match:
        raise ValueError("未读取到中新搜索结果")
    docs, _ = json.JSONDecoder().raw_decode(match.string, match.end())
    if not isinstance(docs, list):
        raise ValueError("无效的搜索结果")

    def clean(s):
        return re.sub(r"</?em>", "", s, flags=re.I)

    out = []
    for doc in docs[:12]:
        link = r.safe_url(doc.get("url", ""))
        if not link or not r.host_in(
            urlsplit(link).hostname or "", ("chinanews.com.cn", "chinanews.com")
        ):
            continue
        date = (doc.get("pubtime") or doc.get("createtime") or "")[:10]
        out.append(
            free.hit(
                clean(doc.get("title", "")),
                link,
                date + " " + clean(doc.get("content_without_tag", "")),
            )
        )
    return out


def _supplement(name, words, engine):
    if engine == "中国新闻网":
        return _chinanews(" ".join([name, *words]))
    if engine == "央视网":
        return free.cctv(name + " " + words[0])
    if engine == "必应网页":
        doc = free.html(
            r.fetch("https://cn.bing.com/search", {"q": f'"{name}" {words[0]}'})
        )
        results = []
        for row in doc.select("li.b_algo")[:12]:
            a = row.select_one("h2 a[href]")
            if a and r.safe_url(a["href"]):
                desc = row.select_one(".b_caption p, p")
                results.append(
                    free.hit(
                        a.get_text("", strip=True),
                        a["href"],
                        desc.get_text("", strip=True) if desc else "",
                    )
                )
        if not results:
            raise ValueError("未读取到网页摘要")
        return results
    if engine == "360搜索":
        url, param, _ = r.SOURCES[engine]
        page = r.fetch(url, {param: name + " " + words[0]})
        results = r.parse_results(page, engine, "补充检索")
        if not results:
            raise ValueError("未读到搜索结果")
        return results
    return free.rss(name, "(" + " OR ".join(words) + ")", engine == "Google 新闻")


def _identity(hit):
    # Match the original report even when search engines append tracking codes.
    from urllib.parse import parse_qsl

    u = urlsplit(hit["href"])
    params = tuple(
        sorted(
            (k, v)
            for k, v in parse_qsl(u.query)
            if not k.lower().startswith(("utm_", "spm", "froms"))
        )
    )
    return (
        (u.hostname or "").removeprefix("www."),
        u.path.rstrip("/"),
        params,
    ), re.sub(r"\W", "", r.key(hit["title"]))[:200]


def feedback_type(h):
    """Classify what the snippet actually says, independent of the search query."""
    title = r.clean(h.get("title"))
    body = r.clean(h.get("body"))
    text = title + "。" + body
    if h.get("post") and "投诉与曝光" in h.get("tags", []):
        return "投诉与曝光"
    if h.get("bulletin") or h.get("recordKey") or h.get("regulatory"):
        return ""
    if re.search(
        r"(?:暂无|尚无|没有|未查到|未发现|无)(?:任何|相关|有效)?(?:员工评价|评论|投诉|差评|面试评价|评价|欠薪)|(?:投诉|评价|点评)[为共:： ]*0条",
        text,
    ):
        return ""
    # Recruitment advertisements, salary aggregates and game reviews are not testimony.
    if re.search(
        r"职位对比|招聘岗位为分析依据|工资统计|薪酬区间|招聘职位|岗位样本|工资样本|在招职位|算法统计|薪资样本|招聘信息网|职位描述|玩家评价|游戏攻略|游戏介绍|好玩吗|玩法简介|游戏评测",
        text,
    ):
        return ""
    if re.search(
        r"(?:入职|离职|在职|工作|实习)[^。！？]{0,22}(?:个人感受|真实感受|真实体验|亲身感受|的体验|记录一下|我的感受|工作感受|[天周月年]感受|入职感想)",
        text,
    ) and not re.search(
        r"怎么样|什么体验|怎样的体验|什么样的体验|[?？]|入职攻略", title
    ):
        return "员工自述线索"
    if re.search(
        r"我(?:本人|之前|曾经|以前|已经|是|在|也在|刚|从|当时|去年|今年|就)?[^。！？]{0,22}(?:干了|上班|离职|入职|工作了|待了|做了|转正|任职)|(?:在职|离职|前)员工(?:说|称|表示|爆料|反映|自述|点评|评价)|(?:亲历|亲身经历).{0,10}(?:入职|离职|加班)",
        text,
    ) and re.search(
        "工资|加班|管理|工作|待遇|薪资|氛围|离职|入职|社保|上班|双休|单休|试用期", text
    ):
        return "员工自述线索"
    if re.search(
        "面经分享|我的面经|面试踩坑|面试经历|面试经验分享|分享面试经验|面试避雷|面试复盘|亲历面试|我.{0,12}(?:面试过|去面试|参加了面试)|一面.{0,24}二面",
        text,
    ) and not re.search("暂无面试|面试技巧|题库|面试经验汇总", text):
        return "面试经历"
    if re.search(
        "被投诉|发起投诉|我要投诉|投诉对象|投诉内容|被曝光|投诉.{1,30}(?:欠薪|退费|押金|欺诈|不退|虚假|拖欠|收费)|不退押金|拒绝退款|拖欠工资|拖欠薪资|招聘骗局|入职收费|培训贷|维权经历|爆料|避雷经历|违法辞退",
        text,
    ):
        return "投诉与曝光"
    if r.host_in(
        h.get("host", ""), ("tousu.sina.com.cn",)
    ) and "/complaint/view/" in h.get("href", ""):
        return "投诉与曝光"
    return ""


def feedback_summary(report, platform_rows, extra):
    links, titles, found, additions = set(), set(), [], []

    def record(h, source):
        url, title = _identity(h)
        if not title or url in links or (title in titles and not h.get("post")):
            return
        links.add(url)
        titles.add(title)
        kind = feedback_type(h)
        if not kind or not h.get("exact"):
            return
        found.append(dict(id=h["id"], kind=kind, source=source))

    for h in report.get("items", []):
        record(h, "原报告")
    for h in platform_rows:
        record(h, "四平台索引")
    start = max([1000] + [h["id"] for h in platform_rows + report.get("items", [])])
    for h in extra:
        kind = feedback_type(h)
        if not kind:
            continue
        url, title = _identity(h)
        if not title or url in links or title in titles:
            continue
        h = dict(
            h,
            id=start + len(additions) + 1,
            title=public_cards.scrub(h["title"]),
            body=public_cards.scrub(h.get("body", "")),
            platform=h.get("via", "全网补查"),
            origin="平台公开索引",
            indirect=True,
            context="全网搜索摘要，内容和身份未经核实",
            feedback=kind,
        )
        record(h, "全网补查")
        additions.append(h)
        if len(additions) >= 16:
            break
    return found, additions


def platform_index(report):
    """Query public search engines only. Preserve independent coverage for each domain."""
    aliases, hits, audit = social_search.scan(report, [], [], platforms_only=True)
    items, platforms = [], []
    extra = []
    for h in hits:
        if h["categorySource"] == "全网补查":
            # Credit a broad search to a platform only with a validated post URL.
            matched = next(
                (
                    label
                    for label, (domain, *_) in social_search.PLATFORMS.items()
                    if social_search.platform_hit(h["href"], domain)
                ),
                None,
            )
            if matched:
                h["categorySource"] = matched
            elif not r.host_in(
                h.get("host", ""), tuple(d[0] for d in social_search.PLATFORMS.values())
            ):
                extra.append(h)
    for label in social_search.PLATFORMS:
        checks = [a for a in audit if a["engine"] == label]
        urls, titles, selected = set(), set(), []
        for h in sorted(hits, key=lambda row: not row["exact"]):
            if h["categorySource"] != label:
                continue
            url, title = _identity(h)
            if not title or url in urls or title in titles:
                continue
            urls.add(url)
            titles.add(title)
            selected.append(
                dict(
                    h,
                    title=public_cards.scrub(h["title"]),
                    body=public_cards.scrub(h.get("body", "")),
                    platform=label,
                    origin="平台公开索引",
                    indirect=True,
                    context="仅为搜索引擎收录摘要，发帖人身份和内容未经核实",
                )
            )
        exact = sum(h["exact"] for h in selected)
        platforms.append(
            dict(
                name=label,
                attempts=len(checks),
                read=sum(a["ok"] for a in checks),
                scoped=bool(selected) or any(a.get("scoped") for a in checks),
                recovered=sum(
                    bool(a.get("fallback") or a.get("repair")) and a["ok"]
                    for a in checks
                ),
                count=exact,
                leads=len(selected) - exact,
                shown=min(len(selected), 12),
            )
        )
        items.extend(selected[:12])
    start = max(1000, max((h["id"] for h in report.get("items", [])), default=0) + 100)
    for i, item in enumerate(items, start + 1):
        item["id"] = i
    feedback, additions = feedback_summary(report, items, extra)
    return dict(
        version=8,
        # These are planning hints, never risk findings. Preserve a short,
        # scrubbed excerpt from related job and product listings.
        searchHints=[
            dict(
                title=public_cards.scrub(h["title"])[:115],
                body=public_cards.scrub(h.get("body", ""))[:165],
                exact=h["exact"],
                href=h["href"],
                recovered=bool(h.get("recovered")),
            )
            for h in extra
            if re.search(
                "带看|公寓|直租|求职|招聘|面试|薪酬|开发者|旗下|入职|离职|投诉|曝光",
                h["title"] + h.get("body", ""),
            )
        ][:16],
        recovery=social_search.recovery_stats(audit),
        seeds=[
            dict(
                title=public_cards.scrub(h["title"]),
                body=public_cards.scrub(h.get("body", ""))[:265],
                href=h["href"],
                exact=True,
            )
            for h in extra
            if h.get("exact")
            and re.search(
                "开发者|开发商|旗下|品牌名|运营商|产品名称|厂商", h.get("body", "")
            )
        ][:12],
        aliases=aliases,
        platforms=platforms,
        items=items,
        audit=audit,
        feedback=feedback,
        extra=additions,
    )


def web_research(report, proposals, aliases=None):
    name = r.check_name(report["name"])
    plan, selected = search_plan(proposals)
    jobs = []
    for i, words in enumerate(plan):
        for engine in (
            ["必应索引", "Google 新闻", "360搜索"]
            if i < 2
            else ["必应索引", "Google 新闻", "必应网页"]
        ):
            terms = words[:1] if engine in ("360搜索", "必应网页") else words
            jobs.append(
                (engine, terms, r.pool.submit(_supplement, name, terms, engine))
            )
    for engine, terms in [
        ("中国新闻网", []),
        ("中国新闻网", plan[0][:1]),
        ("中国新闻网", plan[2][:1]),
        ("央视网", plan[1][:1]),
    ]:
        jobs.append((engine, terms, r.pool.submit(_supplement, name, terms, engine)))
    audit, items = [], []
    for engine, terms, future in jobs:
        try:
            raw = future.result()
            hits = [h for h in r.classify(raw, name) if h["exact"] and h["title"]]
            audit.append(dict(engine=engine, words=terms, ok=True, count=len(hits)))
            items.extend(dict(h, engine=engine, topic="补充检索") for h in hits)
        except ERRORS as exc:
            audit.append(
                dict(
                    engine=engine,
                    via=engine,
                    terms=[name],
                    words=terms,
                    ok=False,
                    count=0,
                    error=social_search.engines.reason(exc),
                )
            )
    items.extend(
        dict(h, engine=h["via"], topic="补充检索")
        for h in social_search.repair_failed(audit, name, [])
        if h["exact"]
    )
    chosen, hits, checks = social_search.scan(report, aliases or [], plan)
    audit.extend(checks)
    items.extend(
        dict(h, engine=h["categorySource"], topic="补充检索")
        for h in hits
        if h["exact"]
    )
    urls, titles = set(), set()
    for h in report.get("items", []):
        for alt in h.get("also", []):
            urls.add(_identity(dict(h, href=alt))[0])
        url, title = _identity(h)
        urls.add(url)
        titles.add(title)
    extra = []
    for h in evidence(items, name, ""):
        url, title = _identity(h)
        if not h["exact"] or not title or url in urls or title in titles:
            continue
        urls.add(url)
        titles.add(title)
        extra.append(h)
    extra.sort(
        key=lambda h: (
            bool(h.get("recovered") and feedback_type(h)),
            bool(h.get("tags")),
            h.get("kind") == "官方披露",
            bool(h.get("signal")),
        ),
        reverse=True,
    )
    start = max((h["id"] for h in report.get("items", [])), default=0)
    for i, h in enumerate(extra[:12], start + 1):
        h.update(id=i, origin="联网深查")
    leads = []
    for h in hits:
        if h["exact"]:
            continue
        url, title = _identity(h)
        if not title or title in titles or url in urls:
            continue
        urls.add(url)
        titles.add(title)
        leads.append(h)
    platforms = []
    for label in social_search.PLATFORMS:
        checks_for = [a for a in checks if a["engine"] == label]
        platforms.append(
            dict(
                name=label,
                attempts=len(checks_for),
                read=sum(a["ok"] for a in checks_for),
                scoped=any(a.get("scoped") for a in checks_for),
                count=sum(h.get("categorySource") == label for h in extra),
                leads=sum(h["categorySource"] == label for h in leads),
            )
        )
    return dict(
        version=2,
        recovery=dict(
            social_search.recovery_stats(audit),
            added=sum(bool(h.get("recovered")) for h in extra),
            aliasAdded=sum(bool(h.get("recovered")) for h in leads),
        ),
        aliases=chosen,
        leads=leads[:12],
        leadCount=len(leads),
        platforms=platforms,
        items=extra[:12],
        matched=len(extra),
        audit=audit,
        plan=plan,
        selected=selected,
    )
