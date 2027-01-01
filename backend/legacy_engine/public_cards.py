"""Discover company details and complaint replies from current results."""

import hashlib
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import insight
import requests
import research as r
from bs4 import BeautifulSoup

SD = "360 · 水滴信用"
DATE = r"\d{4}-\d\d-\d\d"


def search_url(name):
    return "https://www.so.com/s?" + urlencode({"q": name})


def card(doc, name):
    for el in doc.select("li.res-list"):
        a = el.select_one('h3 a[data-mdurl*="shuidi.cn/company-"]')
        if (
            not a
            or r.key(a.get_text("", strip=True)) != r.key(name + "_企业信息")
            or not r.CORP.search(name)
        ):
            continue
        if urlsplit(a.get("data-mdurl")).hostname not in ("shuidi.cn", "www.shuidi.cn"):
            continue
        text = r.clean(el.get_text("|", strip=True))
        fields = {}
        for label, pattern in [
            ("成立日期", r"成立时间:\|?(" + DATE + ")"),
            ("注册资本", r"注册资本:\|?([\d.,]+[万亿元人民币港美元]+)"),
            ("统一社会信用代码", r"纳税人识别号:\s*([A-Z0-9]{18})\b"),
        ]:
            m = re.search(pattern, text)
            if m:
                fields[label] = m[1]
        for scope in el.select(".g-ellipsis1"):
            value = r.clean(scope.get_text("", strip=True))
            if len(value) > 20 and re.search(
                "项目:|经营|服务|销售|生产|许可|技术", value
            ):
                fields["经营范围摘要"] = value[:650]
                break
        people = []
        staff = []
        for p in el.select(".mh-relation-person-item-inner"):
            parts = [r.clean(v) for v in p.stripped_strings]
            if len(parts) not in (2, 3):
                continue
            person, role = parts[:2]
            ratio = re.search(
                r"持股(?:比例|占比)?[: ]*([0-9]{1,3}(?:\.\d+)?)%", " ".join(parts[1:])
            )
            pct = ratio[1] + "%" if ratio and 0 < float(ratio[1]) <= 100 else ""
            if len(parts) == 3 and not pct:
                continue
            if "法人" in role.split(","):
                fields["法定代表人"] = person
            if re.search("董事|经理|监事|法人", role):
                staff.append((person, role))
            if "股东" in role:
                people.append([person, role, pct])
        events = []
        for e in el.select(".mh-news-list-inner"):
            dt = e.parent.select_one(".mh-news-list-date")
            events.append(
                [
                    r.clean(e.get_text(" ", strip=True)),
                    dt.get_text(strip=True) if dt else "",
                ]
            )
        if fields or events or people:
            return dict(
                name=name,
                fields=fields,
                owners=people,
                staff=staff,
                source=SD,
                url=search_url(name),
                events=events,
            )


def red_url(href):
    u = urlsplit(href)
    if u.hostname not in ("people.rednet.cn", "wz.rednet.cn"):
        return ""
    params = parse_qs((u.query or u.fragment.partition("?")[2]).lower())
    ident = params.get("id", [""])[0]
    if re.fullmatch(r"\d{4,10}", ident):
        return f"https://{u.hostname}/front/messages/mdetail?id={ident}"
    return ""


def sogou(name):
    import search_limits

    url = "https://www.sogou.com/web"

    def read():
        with requests.Session() as client:
            client.trust_env = False
            resp = client.get(
                url,
                params={"query": name},
                headers={"User-Agent": "Qijian/1.0 (public company research)"},
                timeout=(4, 8),
                allow_redirects=False,
            )
            if resp.is_redirect or resp.status_code in (401, 403):
                raise r.Blocked("搜狗要求验证或跳转")
            resp.raise_for_status()
            if len(resp.content) > 3500000:
                raise ValueError("页面过大")
            return resp.content

    raw = search_limits.guarded(url, {"query": name}, read, r.Blocked)
    return parse_sogou(BeautifulSoup(raw, "html.parser", from_encoding="utf-8"), name)


def parse_sogou(doc, name):
    if re.search(
        "验证码|访问异常|访问过于频繁|请完成验证", doc.get_text(" ", strip=True)[:450]
    ):
        raise r.Blocked("搜狗要求安全验证")
    out = []
    fields = {}
    staff = []
    card_url = ""
    keys = {
        "法定代表人": "法定代表人",
        "登记状态": "登记状态",
        "成立时间": "成立日期",
        "成立日期": "成立日期",
        "注册资本": "注册资本",
        "企业地址": "注册地址",
        "经营范围": "经营范围",
        "统一社会信用代码": "统一社会信用代码",
    }
    for panel in doc.select(".qiye230222"):
        link = panel.select_one("a.special-title[href], h3 a[href]")
        if not link:
            continue
        title = link.select_one("h3 span") or link
        url = r.safe_url(link["href"])
        if r.key(title.get_text("", strip=True)) != r.key(name) or not re.fullmatch(
            r"https://(?:www\.|m\.)?qcc\.com/firm/[a-f0-9]{32}\.html(?:\?[^#]*)?", url
        ):
            continue
        if card_url and urlsplit(url).path != urlsplit(card_url).path:
            continue
        card_url = url
        for row in panel.select("li"):
            key = row.select_one(".attribute-key")
            value = row.select_one(".attribute-centent")
            if not key or not value:
                continue
            label = keys.get(r.clean(key.get_text(strip=True)).rstrip(":"))
            val = r.clean(value.get_text("", strip=True))
            if label == "经营范围" and val.endswith(("...", "…")):
                fields.setdefault("经营范围摘要", val[:450])
            if (
                label
                and val
                and val not in ("-", "--")
                and not re.search(r"\.\.\.|…|登录|查看详情|[*]{2}", val)
            ):
                fields.setdefault(label, val[:780])
        for row in panel.select(".emp-list .text-box"):
            parts = list(row.stripped_strings)
            if (
                len(parts) == 2
                and re.fullmatch(r"[一-龥·]{2,12}", parts[0])
                and re.search("经理|董事|监事|负责人", parts[1])
            ):
                staff.append((parts[0], r.clean(parts[1])[:45]))
    if card_url and fields:
        profile = dict(
            name=name,
            source="搜狗 · 企查查公开卡片",
            url=card_url,
            fields=fields,
            staff=staff,
        )
        out.append(
            dict(
                title=name + " · 工商资料",
                href=card_url,
                body="；".join(f"{k}：{v}" for k, v in fields.items())[:560],
                indexedProfile=profile,
            )
        )
    for a in doc.select("h3 a[href], a[href*='rednet.cn']")[:50]:
        url = r.safe_url(a["href"])
        title = r.clean(a.get_text("", strip=True))
        if (
            not url
            or not title
            or r.host_in(urlsplit(url).hostname or "", ("sogou.com",))
            or url == card_url
        ):
            continue
        block = a.find_parent(class_="vrwrap") or a.parent.parent
        if block.select_one(".attribute-list"):
            continue
        body = r.clean(block.get_text(" ", strip=True))
        body = re.split(r"https?://", body, maxsplit=1)[0].strip()
        if body.startswith(title):
            body = body[len(title) :].strip()
        item = dict(
            href=url,
            title=title[:175],
            body=scrub(body)[:500],
            engine="搜狗",
            topic="企业资料",
        )
        if title.startswith(name) and re.fullmatch(
            r"https://huamaodh\.com/company/\d+", url
        ):
            code = re.search(r"统一社会信用代码[: ]+([A-Z0-9]{18})(?![A-Z0-9])", body)
            if code and r.key(name) in r.key(body):
                item["indexedProfile"] = dict(
                    name=name,
                    source="花猫导航 · 搜狗摘要",
                    url=url,
                    fields={"统一社会信用代码": code[1]},
                )
        out.append(item)
    return out


def record(name, title, body, url, category, source, key, context, **meta):
    return dict(
        title=name + " · " + title,
        body=body,
        href=url,
        engine=source,
        topic=category,
        recordKey=key,
        category=category,
        description=context,
        **meta,
    )


def events(name, rows, source):
    cases = {}
    results = {}
    url = search_url(name)
    for raw, stamp in rows:
        text = r.clean(raw)
        m = re.search(r"案号:\s*(\(\d{4}\)[\u4e00-\u9fff\dA-Za-z]{2,32}号)", text)
        if text.startswith(
            (
                "新增开庭公告",
                "新增立案信息",
                "新增裁判文书",
                "新增行政处罚",
                "新增被执行人",
                "新增失信被执行人",
                "新增劳动仲裁",
                "新增股权冻结",
                "新增破产案件",
            )
        ):
            category = (
                "监管与税务"
                if "行政处罚" in text
                else "欠薪与用工"
                if "劳动仲裁" in text
                else "诉讼与执行"
            )
            role = next(
                (
                    k
                    for k in (
                        "被告",
                        "被执行人",
                        "原告",
                        "申请执行人",
                        "当事人",
                        "被处罚人",
                    )
                    if re.search(
                        r"(?:^|[ ,;])"
                        + k
                        + r":\s*"
                        + re.escape(name)
                        + r"(?= |$|[、,;])",
                        text,
                    )
                ),
                "",
            )
            if (
                not role
                and r.key(name) not in r.key(text)
                and ("原告" in text or "被告" in text or "被执行人:" in text)
            ):
                continue
            key = "dynamic-" + (m[1] if m else text[:175])
            if m and text.startswith("新增被执行人") and role == "被执行人":
                row = cases.setdefault(m[1], {})
                val = re.search(r"执行标的(?:\(元\))?:\s*([0-9]+(?:\.\d+)?)", text)
                if val:
                    row["amount"] = val[1]
                continue
            results[key] = record(
                name,
                text.split(",")[0] + " · " + stamp,
                scrub(text) + "。仅凭索引不能认定责任。",
                url,
                category,
                source,
                key,
                "企业动态 · " + (role or "角色未明确"),
                docket=m[1] if m and role and category == "诉讼与执行" else "",
                role=role,
                indirect=role not in ("被告", "被执行人", "被处罚人"),
            )
            continue
        if m:
            obj = re.search(r"限消令对象:\s*(.*?)\s*发布日期:", text)
            if obj and r.key(obj[1]) != r.key(name):
                continue
            if not text.startswith(("新增终本案件", "被限制高消费")):
                continue
            row = cases.setdefault(m[1], {})
            for k, pattern in [
                ("court", r"执行法院:\s*(\S+?法院)"),
                ("end", r"终本日期:\s*(" + DATE + ")"),
                ("limit", r"发布日期:\s*(" + DATE + ")"),
                ("amount", r"执行标的\(元\):\s*(\d{1,18}(?:,\d{3})*(?:\.\d+)?)"),
            ]:
                val = re.search(pattern, text)
                if val:
                    row[k] = val[1]
        elif text.startswith("新增经营异常") and "列入原因:" in text:
            key = "exception-" + stamp
            results[key] = record(
                name,
                "经营异常 · " + stamp,
                text.split("列入原因:")[1],
                url,
                "经营与债务",
                source,
                key,
                "历史列入记录 · 当前状态未确认",
            )
        elif text.startswith("被列入税务非正常户"):
            results["tax"] = record(
                name,
                "税务非正常户记录",
                text
                + "。不同平台动态日期可能不同，未确认准确列入日期、是否已解除或有无欠税。",
                url,
                "监管与税务",
                source,
                "tax",
                "税务状态线索 · 不等于欠税",
            )
    for num, row in cases.items():
        details = [row.get("court", "")]
        if row.get("amount"):
            details.append("执行标的 " + row["amount"] + " 元")
        if row.get("limit"):
            details.append("限消发布 " + row["limit"])
        if row.get("end"):
            details.append("终本 " + row["end"])
        results[num] = record(
            name,
            "执行案号 " + num,
            "，".join(filter(None, details)) + "。",
            url,
            "诉讼与执行",
            source,
            num,
            "企业信息卡 · 未取得法院文书",
            caseNo=num,
            case=row,
        )
    return list(results.values())


PORTALS = {"百姓呼声": ("rapi", "people"), "问政湖南": ("wzapi", "wz")}


def search_posts(term, portal):
    api, host = PORTALS[portal]
    urls = []
    for page in (1, 2):
        raw = r.fetch(
            f"https://{api}.rednet.cn/front/msg/index",
            form={
                "area_id": "",
                "is_list": 1,
                "is_reply": "3",
                "page": page,
                "pageNum": 10,
                "page_num": 10,
                "search": term,
            },
        )
        if len(raw) > 4500000:
            raise ValueError("页面过大")
        data = json.loads(raw)["data"]
        rows = data["rows"]
        if not isinstance(rows, list):
            raise ValueError("格式变化")
        for row in rows[:10]:
            ident = str(row["id"])
            if re.fullmatch(r"\d{4,10}", ident):
                urls.append(
                    f"https://{host}.rednet.cn/front/messages/mdetail?id={ident}"
                )
        if len(rows) < 10 or int(data["total"]) <= 10 * page:
            break
    return list(dict.fromkeys(urls))


def scrub(txt):
    txt = re.sub(
        r"(?i)(?:wxid_[\w-]+|(?:微信号|电话|手机|QQ)[:： ]*[\w-]{5,}|(?<!\d)1[3-9](?:\s*\d){9}(?!\d)|\d{7,17}[0-9Xx])",
        "[已隐藏]",
        txt,
    )
    return r.clean(txt)


def read_post(name, url, aliases=()):
    url = red_url(url)
    if not url:
        return None
    doc = BeautifulSoup(r.fetch(url), "html.parser", from_encoding="utf-8")

    def text(selector):
        el = doc.select_one(selector)
        return el.get_text(" ", strip=True) if el else ""

    title = text(".detail .title")
    content = text(".detail .content")
    replies = " ".join(e.get_text(" ", strip=True) for e in doc.select(".reply-item"))
    joined = title + " " + content + " " + replies
    if not title or not r.CORP.search(name):
        return None
    exact = r.key(name) in r.key(joined)
    if not exact and not any(r.key(alias) in r.key(joined) for alias in aliases):
        return None
    if re.search(re.escape(r.key(name)) + r"[一-龥]{0,12}分公司", r.key(joined)):
        return None
    date = re.search(DATE, text(".author-date"))
    subject = (
        "、".join(
            k
            for k, expr in [
                ("租期与合同", "短租|长签|租期"),
                ("押金与退款", "押金|退费|退款|退还|定金"),
                ("用工与工资", "劳动关系|拖欠工资|欠薪|加班费|劳动仲裁"),
                ("社保", "社保|社会保险"),
                ("收费争议", "收费|价格|管理费|中介费"),
                ("商品与服务", "售后|质量|维修|发货"),
                ("招聘", "付费入职|虚假招聘|招聘诈骗|培训贷"),
            ]
            if re.search(expr, title + content)
        )
        or "留言涉及该企业"
    )
    outcomes = []
    for expr, desc in [
        ("与.{0,35}无任何关系|与.{0,30}无关", "回复中有撇清关联的说明"),
        ("全额退还|全额退款|已将费用退还|已全额退回", "回复提到已退款"),
        ("除.{0,12}以外的其他费用", "部分费用按协商退回"),
        ("已和解|协商结束|已协商一致", "回复提到和解或协商结束"),
        ("未在.{0,25}备案", "回复提到当时未备案"),
        ("不在注册地", "回复提到企业已不在注册地经营"),
        ("无法认定|无法核实", "回复称部分情况无法认定或核实"),
        ("不在我辖区|不属于.{0,12}管辖", "涉及管辖范围"),
    ]:
        if re.search(expr, replies):
            outcomes.append(desc)
    result = (
        "，".join(outcomes[:3])
        if outcomes
        else ("有后续回复，未识别出明确处置结论" if replies else "未读取到处理结果")
    )
    body = (
        (date[0] + " · " if date else "")
        + "网友反映"
        + subject
        + "。"
        + result
        + "。留言为当事人陈述，不能据此认定企业有责。"
    )
    canonical = re.sub(r"\W+", "", r.key(content))
    fingerprint = (
        hashlib.sha256(canonical.encode()).hexdigest() if len(canonical) > 55 else url
    )
    if not exact:
        term = next(
            a
            for a in sorted(aliases, key=len, reverse=True)
            if r.key(a) in r.key(joined)
        )
        return dict(
            title=scrub(title)[:115],
            body=body,
            href=url,
            engine="红网",
            post=True,
            indirect=True,
            aliasMatch=term,
            fingerprint=fingerprint,
        )
    filing = ""
    for reply in doc.select(".reply-item"):
        line = r.clean(reply.get_text(" ", strip=True))
        agency = re.match(r"([一-龥]{2,16}住房和城乡建设局)\s", line)
        when = re.search(r"(20\d{2}-\d{2}-\d{2})", line)
        detail = re.search(
            re.escape(name)
            + r"[^。；]{0,48}经查,该公司未在([一-龥]{2,18}住建系统)备案",
            line,
        )
        if agency and when and detail:
            filing = f"{when[1]} {agency[1]}回复称，当时未在{detail[1]}备案。仅为该次回复，不代表当前状态或行政处罚。"
            break
    return record(
        name,
        "红网留言 · " + scrub(title)[:90],
        body,
        url,
        "投诉与曝光",
        "红网 · "
        + ("问政湖南" if urlsplit(url).hostname == "wz.rednet.cn" else "百姓呼声"),
        url,
        "原文全称匹配 · " + ("有后续说明" if outcomes else "未认定责任"),
        indirect=True,
        post=True,
        fingerprint=fingerprint,
        hasOutcome=bool(outcomes),
        filingReply=filing,
    )


def complaint_pages(report, items):
    name = report["name"]
    links = {}
    keep = []
    for h in items:
        url = red_url(h["href"])
        if url:
            links[url] = h
        elif h.get("host") not in ("image.so.com", "image.baidu.com"):
            keep.append(h)
    items[:] = keep
    if not r.CORP.search(name):
        return
    jobs = {}
    for portal in PORTALS:
        for term in dict.fromkeys([name, report.get("alias", "")]):
            if len(term) < 4:
                continue
            jobs[r.pool.submit(search_posts, term, portal)] = portal + (
                " · 全称" if term == name else " · 简称"
            )
    for job, label in jobs.items():
        try:
            results = job.result()
            for url in results:
                links.setdefault(url, None)
            report["audit"].append(
                dict(
                    label=label,
                    ok=True,
                    count=len(results),
                    status="候选链接，另查正文" if results else "未匹配",
                )
            )
        except (
            requests.RequestException,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
        ):
            report["audit"].append(
                dict(label=label, ok=False, count=0, status="检索页不可用")
            )
    if not links:
        return
    jobs = {url: r.pool.submit(read_post, name, url) for url in list(links)[:24]}
    matched = 0
    failed = 0
    by_content = {}
    for url, job in jobs.items():
        try:
            post = job.result()
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            post = None
            failed += 1
        if post:
            key = post.pop("fingerprint")
            if key in by_content:
                original = by_content[key]
                original.setdefault("also", []).append(post["href"])
                if post.get("filingReply") and not original.get("filingReply"):
                    original.update(
                        filingReply=post["filingReply"], filingUrl=post["href"]
                    )
                if post["body"] != original["body"]:
                    original["body"] += (
                        " 另一渠道回复摘要：" + post["body"].split("。", 1)[-1]
                    )
            else:
                by_content[key] = post
                items.append(post)
            matched += 1
        elif links[url] and r.key(name) in r.key(links[url]["title"]):
            items.append(dict(links[url], indirect=True))
    report["audit"].append(
        dict(
            label="红网 · 留言与处理回复",
            count=matched,
            ok=failed < len(jobs),
            status=f"发现 {len(links)} 页，读取 {len(jobs) - failed} 页，全称匹配",
        )
    )


def directory_fields(doc, name):
    for table in doc.select("table"):
        fields = {}
        for cell in table.select("td[data-label]"):
            label = r.clean(cell["data-label"])
            if label not in {
                "企业名称",
                "统一社会信用代码",
                "法定代表人",
                "经营状态",
                "成立日期",
                "注册资本",
                "实缴资本",
                "企业类型",
                "所属行业",
                "工商注册号",
                "组织机构代码",
                "营业期限",
                "登记机关",
                "注册地址",
                "经营范围",
            }:
                continue
            value = r.clean(
                (cell.select_one(".copy-text") or cell).get_text(" ", strip=True)
            )
            if (
                value
                and value not in ("-", "--", "未知", "暂无")
                and not re.search(r"\*|登录|查看详情|复制", value)
            ):
                fields[
                    {"经营状态": "登记状态", "所属行业": "国标行业"}.get(label, label)
                ] = value[:800]
        if r.key(fields.pop("企业名称", "")) == r.key(name):
            return fields
    return {}


def article_registration(doc, name):
    heading = doc.select_one("h1")
    if not heading or r.key(name) not in r.key(heading.get_text(strip=True)):
        return {}
    for paragraph in doc.select("article p"):
        line = r.clean(paragraph.get_text("", strip=True))
        start = re.match(
            r"(?:天眼查|企查查)(?:数据|信息|资料)?显示[, :]*"
            + re.escape(r.clean(name))
            + r"[, ]+",
            line,
        )
        if not start:
            continue
        text = line[start.end() :]
        if re.search(r"(有限公司|股份公司|分公司|子公司)", text):
            continue
        fields = {}
        for label, pattern in [
            ("成立日期", r"成立于(\d{4}年\d{1,2}月\d{1,2}日)"),
            ("报道所述地址", r"位于([^,。;…]{8,110})(?=[,。;])"),
            (
                "注册资本",
                r"(?:企业)?注册资本(?:为)?([0-9,.]+(?:亿|万)?(?:元人民币|人民币|元|港元|美元))",
            ),
            ("报道所述行业", r"以从事([^,。;]{2,30}?)为主的企业"),
        ]:
            matched = re.search(pattern, text)
            if matched:
                fields[label] = matched[1]
        if fields:
            return fields
    return {}


def article_sources(report, items):
    import public_posts as posts

    name = report["name"]
    out = []
    seen = set()
    for hit in items:
        url = hit.get("href", "")
        if len(seen) >= 2:
            break
        if (
            url in seen
            or not re.fullmatch(r"https://www\.sohu\.com/a/\d+_\d+/?", url)
            or r.key(name) not in r.key(hit["title"])
        ):
            continue
        seen.add(url)
        try:
            doc = BeautifulSoup(posts._read(url), "html.parser", from_encoding="utf-8")
            fields = article_registration(doc, name)
            status = "已读取同名企业登记引述" if fields else "正文未见可归属的登记引述"
            if fields:
                out.append(
                    dict(
                        name=name,
                        fields=fields,
                        url=url,
                        source="搜狐报道 · 文中引述（报道时）",
                    )
                )
                headline = doc.select_one("h1").get_text(" ", strip=True)
                amount = re.search(r"涉及消费金额([0-9,.]+元)", headline)
                if amount and r.key(name) in r.key(headline) and "被投诉" in headline:
                    hit["body"] += " · " + amount[0]
        except (requests.RequestException, ValueError) as exc:
            fields = {}
            status = posts.reason(exc)
        report["audit"].append(
            dict(
                label="搜狐 · 报道正文",
                ok=bool(fields) or status.startswith("正文"),
                count=len(fields),
                status=status,
            )
        )
    return out


def read_directory(report, items):
    import public_posts as posts

    urls = list(
        dict.fromkeys(
            h["href"]
            for h in items
            if h.get("exact")
            and re.fullmatch(r"https://huamaodh\.com/company/\d+/?", h.get("href", ""))
        )
    )
    for url in urls[:2]:
        try:
            doc = BeautifulSoup(posts._read(url), "html.parser", from_encoding="utf-8")
            fields = directory_fields(doc, report["name"])
            status = (
                f"全称核对，读到 {len(fields)} 个登记字段"
                if fields
                else "未读到同名工商表"
            )
        except (requests.RequestException, ValueError) as exc:
            fields = {}
            status = posts.reason(exc)
        report["audit"].append(
            dict(
                label="花猫导航 · 企业详情",
                ok=bool(fields),
                status=status,
                count=len(fields),
            )
        )
        if fields:
            return dict(
                name=report["name"],
                fields=fields,
                url=url,
                source="花猫导航 · 企业详情",
            )


def enrich(report, node, items):
    name = report["name"]
    live = report.pop("companyCard", {}) or {}
    profile = report["profile"]
    sources = [p for p in (profile, live) if p]
    detail = read_directory(report, items)
    if detail:
        sources.append(detail)
    for h in items:
        extra = h.pop("indexedProfile", None)
        if extra and r.key(extra["name"]) == r.key(name) and extra["url"] == h["href"]:
            sources.append(extra)
    for h in items:
        if h.get("host") != "aiqicha.baidu.com" or not h["title"].startswith(name):
            continue
        content = r.clean(h["body"])
        if not content.startswith("企业名称" + name + "统一社会信用代码"):
            continue
        values = {}
        for label, expr in [
            ("统一社会信用代码", r"统一社会信用代码\s*([0-9A-Z]{18})"),
            ("法定代表人", r"法定代表人\s*(.{2,12}?)(?:他投资|她投资|经营状态)"),
            ("成立日期", r"成立日期\s*(" + DATE + ")"),
            ("登记状态", r"经营状态\s*([一-龥]{2,6})\s"),
        ]:
            m = re.search(expr, content)
            if m:
                values[label] = m[1]
        if values.get("统一社会信用代码"):
            sources.append(
                dict(
                    name=name, fields=values, url=h["href"], source="爱企查 · 搜索摘要"
                )
            )
    sources.extend(article_sources(report, items))
    codes = {
        p["fields"]["统一社会信用代码"]
        for p in sources
        if p.get("fields", {}).get("统一社会信用代码")
    }
    if len(codes) > 1 or "代码不一致" in report["assessment"].get("summary", ""):
        report["assessment"]["summary"] = "统一社会信用代码不一致"
        return
    if sources:
        fields = {}
        refs = {}
        for p in sources:
            for key, value in p.get("fields", {}).items():
                if value and key not in fields:
                    fields[key] = value
                    if p.get("url"):
                        refs[key] = {"source": p["source"], "url": p["url"]}
        base = sources[0]
        report["profile"] = {
            k: v
            for k, v in base.items()
            if k
            not in (
                "events",
                "owners",
                "publicOwners",
                "publicCounts",
                "publicCases",
                "staff",
            )
        }
        report["profile"].update(fields=fields, fieldSources=refs)
        status = fields.get("登记状态", "")
        if re.search("注销|吊销|迁出|停业|撤销", status):
            report["registrationAlert"] = status
    if profile.get("publicCases"):
        report["registryCases"] = [
            dict(c, href=profile["url"], engine=profile["source"])
            for c in profile["publicCases"]
        ]
    counts = profile.get("publicCounts", {})
    if counts:
        node["tables"]["公开栏目统计"] = insight.table(
            "类别|页面显示数量",
            [[k, str(v)] for k, v in counts.items()],
            profile["source"],
            profile["url"],
            "平台汇总，仅展示可读数字。栏目可能重叠，不作为新增案件。",
        )
        report["publicCounts"] = counts
    known = {r.key(m["name"]): m for m in node["owners"]}
    for src, rows in [
        (profile, profile.get("publicOwners", [])),
        (live, live.get("owners", [])),
    ]:
        for person, role, pct in rows:
            key = r.key(person)
            value = insight.member(person, role, pct, "", src["url"])
            if key not in known:
                node["owners"].append(value)
                known[key] = value
            elif "待核" in known[key]["role"] or (
                pct and not known[key]["ratio"] and "股东" in known[key]["role"]
            ):
                known[key].update(value)
    staff_seen = {r.key(m["name"]) for m in node["staff"]}
    for src in sources:
        for n, role in src.get("staff", []):
            if r.key(n) not in staff_seen:
                node["staff"].append(insight.member(n, role, "", "", src["url"]))
                staff_seen.add(r.key(n))
    if live:
        rows = events(name, live["events"], SD + " · 本次读取")
        items.extend(rows)
        cases = [h for h in rows if h.get("caseNo")]
        if cases:
            node["tables"]["执行案件"] = insight.table(
                "案号|执行法院|标的（元）|限消发布|终本日期",
                [
                    [h["caseNo"]]
                    + [
                        h["case"].get(k, "—")
                        for k in ("court", "amount", "limit", "end")
                    ]
                    for h in cases
                ],
                SD,
                search_url(name),
                "按案号合并。执行标的不等于未履行金额，未核实当前限消状态。",
            )
        if live["events"]:
            node["tables"]["企业动态"] = insight.table(
                "索引日期|公开摘要",
                [[dt, scrub(txt)[:245]] for txt, dt in live["events"]],
                SD,
                search_url(name),
                "动态可能涉及关联方或旧名称，不将所有动态归作本企业风险。",
            )
        report["audit"].append(
            dict(
                label=SD,
                status="已读企业卡片，动态",
                ok=True,
                count=len(live["events"]),
            )
        )
        items[:] = [
            h
            for h in items
            if not (h.get("host") == "shuidi.cn" and "_企业信息" in h["title"])
        ]
    complaint_pages(report, items)
