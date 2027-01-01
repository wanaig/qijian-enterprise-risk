"""Bounded web tools for model-planned corporate research. No browser credentials."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import engine_index
import inspection
import public_posts
import research as r
import social_search

WORDS = {
    "股东姓名": [
        "股东信息",
        "股东名称",
        "股东及出资信息",
        "股东名单",
        "投资人信息",
        "股东变更",
        "股东及出资人",
    ],
    "持股比例": [
        "持股比例",
        "股权结构",
        "股权比例",
        "持股占比",
        "股东持股",
        "股权穿透",
        "持股百分比",
    ],
    "司法案件": [
        "裁判文书",
        "案号",
        "执行法院",
        "执行标的",
        "被执行人",
        "开庭公告",
        "判决书",
        "劳动争议",
        "民事判决书",
        "执行裁定书",
        "合同纠纷",
    ],
    "员工评价": [
        "员工评价",
        "离职经历",
        "前员工",
        "入职体验",
        "工作体验",
        "加班",
        "员工点评",
        "面试经历",
        "拖欠工资",
        "工作氛围",
        "员工吐槽",
        "离职原因",
        "避雷",
    ],
}
PATTERNS = {
    "股东姓名": r"股东|出资人|投资人信息",
    "持股比例": r"持股|股权比例|股权结构|股份比例",
    "司法案件": r"案号|法院|被执行人|裁判文书|民初|开庭公告|判决书|执恢|执行标的|劳动争议",
    "员工评价": r"入职|离职|员工评价|前员工|员工点评|面试经历|工作体验|加班|工资|工作氛围|员工吐槽",
}


def plan(proposals):
    proposals = proposals if isinstance(proposals, dict) else {}
    result = []
    for label, allowed in WORDS.items():
        raw = proposals.get(label, [])
        selected = (
            list(
                dict.fromkeys(w for w in raw[:5] if isinstance(w, str) and w in allowed)
            )[:2]
            if isinstance(raw, list)
            else []
        )
        words = list(dict.fromkeys(selected + allowed))[:2]
        result.append(dict(topic=label, words=words, selected=len(selected)))
    return result


def relevant(h, name, topic):
    text = r.clean(h.get("title")) + "。" + r.clean(h.get("body"))
    if (
        not h.get("title")
        or not r.safe_url(h.get("href"))
        or r.search_navigation(h["href"])
    ):
        return False
    if re.search(re.escape(r.key(name)) + r"[一-龥]{0,12}分公司", r.key(text)):
        return False
    if r.key(name) not in r.key(text) or not r.CORP.search(name):
        return False
    if topic == "员工评价":
        return inspection.feedback_type(h) in ("员工自述线索", "面试经历")
    return bool(re.search(PATTERNS[topic], text)) and not re.search(
        r"(?:暂无|未查到|未发现|无相关)(?:相关)?(?:股东|持股|司法|诉讼|开庭|被执行|裁判)",
        text,
    )


def lookup(task):
    topic, anchor, word, engine, name = task
    check = dict(
        topic=topic,
        anchor=anchor,
        word=word,
        engine=engine_index.NAMES[engine],
        ok=False,
        returned=0,
        matched=0,
        count=0,
    )
    try:
        rows = engine_index.search(anchor + " " + word, engine)
        check.update(ok=True, returned=len(rows))
        hits = []
        for h in rows:
            if r.key(name) in r.key(h.get("title", "") + " " + h.get("body", "")):
                check["matched"] += 1
            if not relevant(h, name, topic):
                continue
            title = public_posts.clean(h["title"])[:180]
            body = public_posts.clean(h.get("body", ""))[:420]
            if r.key(name) not in r.key(title + " " + body):
                continue
            hits.append(
                dict(
                    title=title,
                    body=body,
                    href=r.safe_url(h["href"]),
                    topic=topic,
                    engine=check["engine"],
                )
            )
        check["count"] = len(hits)
        return check, hits
    except social_search.FAILURES as exc:
        check["error"] = engine_index.reason(exc)
        return check, []


def inspect(report, payload):
    name = r.check_name(report["name"])
    plans = plan(payload.get("focus"))
    aliases = {h["name"] for h in social_search.candidates(report)}
    alias = (
        next(
            (
                s
                for s in (payload.get("aliases") or [])
                if isinstance(s, str) and s in aliases and len(s) >= 3
            ),
            None,
        )
        if isinstance(payload.get("aliases"), list)
        else None
    )
    tasks = []
    for i, p in enumerate(plans):
        for j, word in enumerate(p["words"]):
            anchor = alias if alias and j and p["topic"] == "员工评价" else name
            for engine in (
                (True, "naver"),
                ("yahoo", False),
                ("news360", "google_news"),
                ("naver", True),
            )[(i + j) % 4]:
                tasks.append((p["topic"], anchor, word, engine, name))
    checks = []
    found = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for check, rows in pool.map(lookup, tasks):
            checks.append(check)
            found.extend(rows)
        # Empty and off-topic results also warrant a second, independent index.
        retries = []
        for p in plans:
            if not any(a["count"] for a in checks if a["topic"] == p["topic"]):
                word = p["words"][0]
                engines = [
                    e for t, a, w, e, _ in tasks if t == p["topic"] and w == word
                ]
                alt = next(
                    e
                    for e in (True, "yahoo", "naver", "google_news")
                    if e not in engines
                )
                retries.append((p["topic"], name, word, alt, name))
        for check, rows in pool.map(lookup, retries):
            checks.append(dict(check, retry=True))
            found.extend(rows)
    existing = {
        inspection._identity(h)[0]
        for h in [
            *report["items"],
            *report.get("detailItems", []),
            *report.get("wideSearch", {}).get("items", []),
            *report.get("platformIndex", {}).get("items", []),
            *report.get("publicPosts", {}).get("items", []),
        ]
    }
    items = []
    for h in r.classify(found, name):
        if not h["exact"] or inspection._identity(h)[0] in existing:
            continue
        topics = [k for k in WORDS if relevant(h, name, k)]
        if not topics:
            continue
        existing.add(inspection._identity(h)[0])
        h.update(
            id=8101 + len(items),
            origin="联网深查",
            focusTopics=topics,
            indirect=True,
            context="全称命中，搜索摘要待核实，不能推断持股或案件责任",
        )
        items.append(h)
        if len(items) == 16:
            break
    return dict(
        ts=int(time.time()),
        plan=plans,
        audit=checks,
        items=items,
        read=sum(a["ok"] for a in checks),
        selected=sum(p["selected"] for p in plans),
    )


def apply(report, focus):
    """Add exact evidence to the report view; snippets never become confirmed owners."""
    if (
        not report.get("depth")
        or not focus
        or "代码不一致" in report.get("assessment", {}).get("summary", "")
    ):
        return
    n = report["depth"][0]
    for h in focus["items"]:
        for topic in h["focusTopics"]:
            label = {
                "股东姓名": "股权结构",
                "持股比例": "股权结构",
                "司法案件": "诉讼执行",
            }.get(topic, topic)
            bucket = n["themes"].setdefault(
                label, dict(ts=focus["ts"], limited=False, items=[])
            )["items"]
            if not any(row["href"] == h["href"] for row in bucket):
                bucket.append(h)
