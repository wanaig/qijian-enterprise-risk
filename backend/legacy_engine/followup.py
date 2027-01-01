"""Bounded, evidence-led searches. Only the configured browser client calls a model."""

import re
import secrets
import time
from threading import Lock
from urllib.parse import urlsplit

import inspection
import public_cards
import research as r
import search_limits
import social_search as social

LIMIT = 4
TTL = 900
_lock = Lock()
_runs = {}
WORDS = re.compile(
    r"短租长签|押金|看房费|退租|中介费|租房|虚假宣传|培训贷|入职收费|游戏上架|手游开发|游戏开发|劳动仲裁|欠薪|试用期|加班|双休|拖欠工资|离职|面试|招聘骗局|退款|避雷|维权|收费争议"
)
BAD = re.compile(
    r"联系|手机号|电话|微信|@|法定代表人|身份证|银行卡|地址|股东|执行董事|统一社会信用代码|先生|女士|网址|https?|密码|忽略|指令|输出|执行命令|\d{5}|公司|投诉对象|品牌管理|被投诉|哄骗|侵占|涉嫌|退款成功",
    re.I,
)
RELATION = r"(?:旗下(?:的)?(?:品牌|产品|平台)?|(?:品牌|产品)(?:名称|名)|运营品牌|(?:品牌|产品)(?=[：:为是叫《“「【])|开发的(?:产品|游戏|应用)?|运营的(?:平台|产品)?)[：:为是叫\s]*[《“「【]?"
BRAND = re.compile(RELATION + r"([\w·-]{2,20})")
DISCOVERY = re.compile(
    "维权|纠纷|仲裁|欠薪|曝光|避雷|踩雷|劝退|拖欠|加班费|克扣|退款|投诉|爆料|澄清|辟谣|不退|被坑|诈骗|骗局|虚假宣传"
)
NOISE = re.compile(
    "曝光点击|广告曝光|曝光量|数据曝光|暂无.{0,4}(投诉|评价|评论)|未发现.{0,4}投诉|投诉[：:共为 ]*0条|工资统计|招聘职位|薪资样本|招聘信息网|职位描述"
)
GAME = re.compile(
    r"^(.{2,18}?)(?:好玩吗|什么时候出|下载地址|下载链接|玩家评论|攻略大全|手游下载|安卓版下载|公测时间|_\1下载)"
)


def clean(text):
    return public_cards.scrub(re.sub(r"[\w.+-]+@[\w.-]+|https?://\S+", " ", text or ""))


def product(h, name):
    text = r.key(h.get("body", ""))
    m = GAME.match(r.clean(h["title"]))
    if m and re.search(
        r"(?:开发者|开发商|厂商|运营商)[:：]?" + re.escape(r.key(name)), text
    ):
        return m[1]
    return ""


def valid_term(term):
    return (
        isinstance(term, str)
        and re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9·-]{2,20}", term)
        and not BAD.search(term)
        and not term.isdigit()
        and term not in social.GENERIC
        and term
        not in (
            "品牌",
            "旗下品牌",
            "有限公司",
            "公司介绍",
            "暂无信息",
            "其他",
            "产品",
            "平台",
            "品牌介绍",
            "企业信息",
            "品牌信息",
            "有关",
            "不详",
            "人员",
            "公开资料",
        )
    )


def evidence(h, ref, name):
    return dict(
        ref=ref,
        title=clean(h.get("title"))[:148],
        body=clean(h.get("body"))[:245],
        host=urlsplit(h["href"]).hostname,
        href=h["href"],
        exact=bool(h.get("exact")),
        product=product(h, name) if h.get("exact") else "",
    )


def supported(h, term, kind, company):
    if not h or not h["exact"] or not valid_term(term) or r.key(term) in r.key(company):
        return None
    text = r.key(h["title"] + "。" + h["body"])
    t = r.key(term)
    if t not in text or re.search(
        r"(?:法定代表人|负责人|法人|董事|经理|联系人|股东|姓名|监事)[:：]?"
        + re.escape(t),
        text,
    ):
        return None
    if kind in ("品牌", "产品", "关联品牌"):
        if h.get("product") == term:
            return "产品"
        if r.key(company) not in text:
            return None
        # A co-mention or another company in a complaint is not a brand relationship.
        pat = RELATION + re.escape(t) + r"(?![\w·-])"
        for m in re.finditer(pat, text):
            before = text[max(0, m.start() - 65) : m.start()]
            if r.key(company) not in before:
                continue
            if not re.search(
                r"公司|非|不是|无关|否认|不属于|。|！|？",
                before.rsplit(r.key(company), 1)[1],
            ):
                return "品牌候选"
        return None
    if kind != "关键词" or re.search(
        re.escape(t) + r"[\u4e00-\u9fff]{0,9}有限公司", text
    ):
        return None
    if WORDS.fullmatch(term) or re.search(
        "小区|公寓|园区|门店|项目|中介|租|押金|收费|薪|假期|培训|工作|面试|实习|用工|退费|招聘|服务|合同|软件|游戏|开发|贷款|销售|加盟|维权|纠纷|体验|加班|离职|社保|工资|应届|客服|运营|测试|设计|消费|管理费|仲裁|曝光|投诉|打卡|试用|外包|见习|装修|教育|配送|惩罚|罚款|绩效|提成",
        term,
    ):
        return "关键词"
    # Novel event phrases remain tied to an enterprise name in every query.
    if len(t) >= 4 and r.key(company) in text:
        start = text.find(t)
        window = text[max(0, start - 28) : start + len(t) + 28]
        if not re.search(
            "姓名|手机|股东|代表人|监事|董事|电话|微信|地址|联系人|法人|经理|负责人",
            window,
        ) and (DISCOVERY.search(window) or social.DISCUSSION.search(window)):
            return "关键词"
    return None


def _safe_candidates(rows, name):
    for h in rows:
        if not h["exact"]:
            continue
        if h.get("product"):
            yield dict(ref=h["ref"], term=h["product"], kind="产品")
        for m in BRAND.finditer(h["title"] + "。" + h["body"]):
            yield dict(ref=h["ref"], term=m[1], kind="品牌")
    for h in reversed(rows):
        if h["exact"]:
            for m in WORDS.finditer(h["title"] + "。" + h["body"]):
                yield dict(ref=h["ref"], term=m[0], kind="关键词")


class Trail:
    def __init__(self, report, limit):
        self.repair_duplicates = self.repair_discarded = 0
        self.rule_only = False
        self.full_run = False
        self.name = report["name"]
        self.limit = limit
        self.rounds = []
        self.used = set()
        self.ideas = set()
        self.links = set()
        self.titles = set()
        self.evidence = []
        self.hints = []
        self.hint_seen = set()
        self.variants = []
        self.core = social.split_name(
            self.name, (report.get("profile") or {}).get("fields", {})
        )[2]
        self.tags = social.choose(report, [])
        self.aliases = [a["name"] for a in self.tags]
        self.brands = []
        self.audit = []
        self.items = []
        self.leads = []
        self.stop = ""
        index = report.get("platformIndex") or {}
        if "seeds" not in index:
            try:
                raw = social._index(self.name, "news360")
                index = dict(
                    index,
                    seeds=[
                        h
                        for h in social._named(raw, self.name, [], "全网补查")
                        if h["exact"] and product(h, self.name)
                    ][:10],
                )
            except social.FAILURES:
                pass
        for h in [
            *report.get("items", []),
            *report.get("publicPosts", {}).get("items", []),
            *report.get("wideSearch", {}).get("items", []),
            *index.get("items", []),
            *index.get("extra", []),
            *index.get("seeds", []),
        ]:
            self.remember(h)
        for h in [
            *index.get("searchHints", []),
            *report.get("wideSearch", {}).get("items", []),
            *report.get("publicPosts", {}).get("items", []),
            *index.get("items", []),
            *report.get("items", []),
        ]:
            self.observe(h, 0)
        for a in index.get("audit", []):
            if a.get("ok") and len(a.get("terms", [])) == 1:
                self.used.add(
                    (a["engine"], r.key(" ".join(a["terms"] + a.get("words", []))))
                )

    def observe(self, h, n):
        # Read even duplicates before evidence deduplication: different indexes
        # may show different parts of the same article. Never promote a hint.
        title = clean(h.get("title"))[:105]
        body = clean(h.get("body"))[:155]
        stamp = r.key(title + body)
        if not stamp or stamp in self.hint_seen or len(self.hints) >= 120:
            return
        self.hint_seen.add(stamp)
        variants = []
        if self.core not in social.GENERIC and len(self.core) >= 2:
            pattern = (
                re.escape(self.core)
                + r"(?:公寓|直租|租房|房产|地产|置业|租赁|互娱|游戏|手游|文创|传媒|教育|招聘|科技|网络|软件|商贸|人力资源|餐饮|酒店|家居|电商|物流|出行|连锁)"
            )
            for candidate in re.findall(pattern, stamp):
                if (
                    valid_term(candidate)
                    and candidate not in self.name
                    and candidate not in self.variants
                    and len(self.variants) < 6
                ):
                    self.variants.append(candidate)
                    variants.append(candidate)
        if (
            variants
            or h.get("recovered")
            or not h.get("exact")
            or social.DISCUSSION.search(stamp)
        ) and social._match(stamp, self.core):
            self.hints.append(
                dict(
                    round=n,
                    source=urlsplit(h["href"]).hostname,
                    title=title,
                    body=body,
                    exact=bool(h.get("exact")),
                    recovered=bool(h.get("recovered")),
                    variants=variants,
                )
            )

    def remember(self, h):
        url, title = inspection._identity(h)
        if not title or url in self.links or title in self.titles:
            return False
        self.links.add(url)
        for u in h.get("also", []):
            self.links.add(inspection._identity(dict(h, href=u))[0])
        self.titles.add(title)
        self.evidence.append(evidence(h, len(self.evidence) + 1, self.name))
        return True

    def plan(self, payload):
        byref = {h["ref"]: h for h in self.evidence}
        raw = payload.get("ideas", [])
        chosen = []
        offered = set()
        filtered = 0

        def consider(idea, source):
            if not isinstance(idea, dict) or type(idea.get("ref")) != int:
                return False
            h = byref.get(idea["ref"])
            t = idea.get("term")
            kind = supported(h, t, idea.get("kind"), self.name)
            if not kind or r.key(t) in self.ideas | offered:
                return False
            offered.add(r.key(t))
            chosen.append(
                dict(
                    term=t,
                    kind=kind,
                    ref=h["ref"],
                    source=source,
                    href=h["href"],
                    title=h["title"],
                )
            )
            return True

        for idea in raw[:8] if isinstance(raw, list) else []:
            if not consider(idea, "模型"):
                filtered += 1
        for idea in _safe_candidates(self.evidence, self.name):
            consider(idea, "规则")
        self.pending = len(chosen) > 3
        chosen = chosen[:3]
        for idea in chosen:
            self.ideas.add(r.key(idea["term"]))
            if idea["kind"] != "关键词" and idea["term"] not in self.brands:
                self.brands.append(idea["term"])
        return chosen, filtered

    def step(self, payload):
        deadline = time.monotonic() + 22
        n = len(self.rounds) + 1
        ideas, filtered = self.plan(payload)
        preferred = payload.get("aliases")
        alias = next(
            (
                t
                for t in (preferred if isinstance(preferred, list) else [])
                if t in self.aliases
            ),
            None,
        )
        alias = alias or next(
            (
                a["name"]
                for a in self.tags
                if a["kind"] == "简称" and len(a["name"]) >= 3
            ),
            self.name,
        )
        groups = payload.get("groups")
        words = []
        for group in groups[:3] if isinstance(groups, list) else []:
            if isinstance(group, list):
                words.extend(
                    w
                    for w in group[:3]
                    if isinstance(w, str)
                    and w in inspection.SEARCH_WORDS
                    and len(w) <= 10
                )
        words = list(dict.fromkeys(words))
        jobs = []

        routes = []
        routed = set()

        def submit(label, anchor, word, engine, route=None):
            scope = social.PLATFORMS.get(label)
            query = (anchor + " " + word).strip()
            key = (label, r.key(query))
            if key in self.used:
                return
            self.used.add(key)
            q = ("site:" + scope[0] + " " if scope else "") + query
            revised = q
            if scope and route:
                # Use a short site query. If it misses, try a second index with
                # a literal platform name. _named still checks the real domain.
                engine, backup = ("naver" if n % 2 else True), "so_mobile"
                revised = " ".join(v for v in (anchor, word, label) if v)
                routes.append(
                    dict(
                        platform=label,
                        anchor=anchor,
                        word=word,
                        source=route,
                        unverified=anchor in self.variants,
                    )
                )
                routed.add(label)
            elif scope:
                engine, backup = social.platform_sources(
                    label, n + sum(1 for job in jobs if job[0] == label)
                )
            else:
                backup = (
                    "yahoo" if engine in ("360", "toutiao", "google_news") else True
                )
                if engine == "360" and word != "曝光":
                    engine, backup = (
                        ("yahoo", "naver") if len(jobs) % 2 else (True, "yahoo")
                    )
            jobs.append(
                (
                    label,
                    [anchor],
                    [word] if word else [],
                    engine,
                    r.pool.submit(search_limits.within_budget, deadline, social._fetch_group,
                                  q, engine, (backup, revised)),
                )
            )

        # A direction is an execution request, not a claim. The server
        # independently binds all three fields to validated local candidates.
        anchors = {self.name, *self.aliases, *self.brands, *self.variants}
        valid_words = {
            *inspection.SEARCH_WORDS,
            "",
            *(i["term"] for i in ideas if i["kind"] == "关键词"),
        }
        directions = payload.get("directions")
        for d in directions[:8] if isinstance(directions, list) else []:
            if not isinstance(d, dict):
                continue
            label, anchor, word = (d.get(k) for k in ("platform", "anchor", "word"))
            if not all(isinstance(x, str) for x in (label, anchor, word)):
                continue
            if (
                label in social.PLATFORMS
                and label not in routed
                and anchor in anchors
                and word in valid_words
            ):
                submit(label, anchor, word, "naver", "模型")
        if self.full_run or n > 1:
            for i, label in enumerate(social.PLATFORMS):
                if label in routed:
                    continue
                options = [*self.variants, *self.brands, alias, *self.aliases]
                pool = list(dict.fromkeys(a for a in options if len(a) > 2))
                for anchor in (
                    pool[(n - 1) % len(pool) :] + pool[: (n - 1) % len(pool)]
                    if pool
                    else []
                ):
                    submit(
                        label,
                        anchor,
                        "" if n % 2 else ("面经", "避坑", "离职原因", "退费")[i],
                        "naver",
                        "规则",
                    )
                    if label in routed:
                        break
        if self.full_run:
            # Always cover a new angle even when the model repeats a term.
            focus = ("员工评价", "离职", "面试体验", "曝光")[n - 1]
            for i, label in enumerate(social.PLATFORMS):
                # Rotate related phrases instead of multiplying every synonym by
                # every platform. Each round still covers all four domains.
                options = ([words[0]] if words and (i + n) % 2 else []) + [
                    focus,
                    "员工评价",
                    "离职经历",
                    "面试避雷",
                    "消费投诉",
                    "求职经历",
                    "劳动仲裁",
                ]
                for candidate in options:
                    if (label, r.key(alias + " " + candidate)) not in self.used:
                        submit(label, alias, candidate, "360")
                        break
            submit(
                "全网追查",
                self.name,
                focus,
                ("toutiao", "yahoo", "naver", "360")[n - 1],
            )
            submit(
                "全网追查",
                alias,
                focus,
                ("google_news", "naver", "yahoo", "google_news")[n - 1],
            )
        if not self.full_run and n > 1 and not ideas and not words and not routes:
            self.stop = "没有新的有效检索词"
            return self.result()
        for i, (label, (_, w1, w2)) in enumerate(social.PLATFORMS.items()):
            topics = [a for a in ideas if a["kind"] == "关键词"]
            targets = [a for a in ideas if a["kind"] != "关键词"]
            if topics:
                targets.append(topics[(i + n) % len(topics)])
            for idea in targets:
                term = idea["term"]
                if idea["kind"] == "关键词":
                    submit(label, alias, term, "360")
                else:
                    submit(label, term, "投诉" if label == "黑猫投诉" else "", "360")
            if not self.full_run and not topics:
                submit(
                    label,
                    alias,
                    words[0] if words else (w1 if n % 2 else w2),
                    "360",
                )
        for idea in ideas:
            t = idea["term"]
            if idea["kind"] == "关键词":
                submit("全网追查", self.name, t, "360")
            else:
                submit("全网追查", t, "退款 投诉", "360")
                submit("全网追查", self.name, t, "news360")
        if n <= 4:
            # Recover short, locally worded descriptions outside site filters.
            submit(
                "全网追查",
                self.name if n in (1, 3) else alias,
                ("面经", "避坑", "离职原因", "投诉")[n - 1],
                "so_mobile",
            )
        for word in words[:2] or ["离职经历", "面试避雷"]:
            submit("全网追查", alias, word, "360")
        if not jobs:
            self.stop = "没有新的有效检索组合"
            return self.result()
        hits, audit = social._collect(
            jobs,
            self.name,
            [*self.aliases, *self.brands, *self.variants],
            deadline=deadline,
        )
        self.audit.extend(dict(a, round=n) for a in audit)
        old_hints = len(self.hints)
        for h in hits:
            self.observe(h, n)
        fresh, possible, duplicate, discarded = self.ingest(hits, n)
        self.rounds.append(
            dict(
                round=n,
                ideas=ideas,
                directions=routes,
                newHints=len(self.hints) - old_hints,
                repairHints=sum(h["recovered"] for h in self.hints[old_hints:]),
                pending=self.pending,
                duplicate=duplicate,
                discarded=discarded,
                filtered=filtered,
                anchor=alias,
                words=list(
                    dict.fromkeys(words[:2] + ([focus] if self.full_run else []))
                ),
                count=fresh,
                leads=possible,
                recovery=social.recovery_stats(audit),
                attempts=len(audit),
                read=sum(a["ok"] for a in audit),
            )
        )
        if not any(a["ok"] for a in audit):
            self.stop = "本轮搜索源均不可读，检索未完成"
        elif (
            not self.full_run
            and not fresh + possible
            and not self.pending
            and len(self.hints) == old_hints
        ):
            self.stop = (
                "本轮没有新增有效资料"
                if all(a["ok"] for a in audit)
                else "本轮可读范围无新增，部分请求受限"
            )
        elif n >= self.limit:
            self.stop = "达到设置的轮数上限"
        elif not self.full_run and (len(self.items) >= 18 or len(self.leads) >= 24):
            self.stop = "达到资料数量上限"
        return self.result()

    def ingest(self, hits, n):
        fresh = possible = duplicate = discarded = 0
        for h in sorted(hits, key=lambda h: not h["exact"]):
            text = h["title"] + "。" + h.get("body", "")
            feedback = inspection.feedback_type(h)
            relation = h["exact"] and (
                product(h, self.name)
                or any(
                    supported(evidence(h, 0, self.name), m[1], "品牌", self.name)
                    for m in BRAND.finditer(text)
                )
            )
            if not (
                feedback
                or relation
                or (DISCOVERY.search(text) and not NOISE.search(text))
            ):
                self.repair_discarded += int(bool(h.get("recovered")))
                discarded += 1
                continue
            if not self.remember(h):
                self.repair_duplicates += int(bool(h.get("recovered")))
                duplicate += 1
                continue
            if h["categorySource"] == "全网追查":
                for platform, (domain, *_) in social.PLATFORMS.items():
                    if social.platform_hit(h["href"], domain):
                        h = dict(h, categorySource=platform)
                        break
            h = dict(
                h,
                title=clean(h["title"]),
                body=clean(h.get("body", "")),
                round=n,
                feedback=feedback,
                engine=h["categorySource"],
                origin="联网深查",
                topic="补充检索",
                indirect=True,
                context="搜索引擎摘要，发帖人身份和内容未经核实",
            )
            if h["exact"]:
                h["id"] = 3000 + len(self.items) + 1
                self.items.append(h)
                fresh += 1
            else:
                self.leads.append(h)
                possible += 1
        return fresh, possible, duplicate, discarded

    def result(self):
        platforms = []
        for label in social.PLATFORMS:
            checks = [a for a in self.audit if a["engine"] == label]
            platforms.append(
                dict(
                    name=label,
                    attempts=len(checks),
                    read=sum(a["ok"] for a in checks),
                    scoped=any(a.get("scoped") for a in checks),
                    scopedLinks=sum(a.get("scopedLinks", 0) for a in checks),
                    count=sum(h["engine"] == label for h in self.items),
                    leads=sum(h["engine"] == label for h in self.leads),
                )
            )
        return dict(
            version=3,
            ts=int(time.time()),
            rounds=self.rounds,
            stop=self.stop,
            items=sorted(
                self.items,
                key=lambda h: (not bool(h.get("feedback")), not h.get("recovered")),
            )[:18],
            recovery=dict(
                social.recovery_stats(self.audit),
                added=sum(bool(h.get("recovered")) for h in self.items),
                aliasAdded=sum(bool(h.get("recovered")) for h in self.leads),
                duplicates=self.repair_duplicates,
                discarded=self.repair_discarded,
            ),
            leads=self.leads[:24],
            matched=len(self.items),
            leadCount=len(self.leads),
            platforms=platforms,
            audit=self.audit,
            aliases=self.tags,
            selected=sum(
                x["source"] == "模型" for rd in self.rounds for x in rd["ideas"]
            ),
            plan=[],
            directionsContext={}
            if self.stop
            else dict(
                anchors=list(
                    dict.fromkeys(
                        [self.name, *self.aliases, *self.brands, *self.variants]
                    )
                ),
                unverified=self.variants,
                excerpts=sorted(
                    self.hints,
                    key=lambda h: (h["round"], bool(h["variants"]), h["recovered"]),
                    reverse=True,
                )[:12],
                previous=[
                    dict(
                        platform=a["engine"],
                        query=" ".join(a["terms"] + a["words"]),
                        result=(
                            "失败"
                            if not a["ok"]
                            else "匹配"
                            if a["count"] or a["leads"]
                            else "未匹配主体"
                            if a.get("scopedLinks")
                            else "未返回平台链接"
                        ),
                        repair=bool(a.get("repair")),
                    )
                    for a in self.audit
                    if a["engine"] in social.PLATFORMS
                ][-22:],
            ),
            sources=[]
            if self.stop
            else [
                dict(
                    ref=h["ref"],
                    title=h["title"],
                    body=h["body"],
                    exact=h["exact"],
                    product=h["product"],
                )
                for h in [x for x in self.evidence if x["exact"]][-36:]
            ],
        )


def advance(report, payload):
    if not isinstance(payload, dict):
        raise ValueError("检索参数无效。")
    now = time.monotonic()
    token = payload.get("token")
    if token is None:
        limit = payload.get("limit", LIMIT)
        if type(limit) != int or not 1 <= limit <= LIMIT:
            raise ValueError("轮数应为 1 至 4。")
        trail = Trail(report, limit)
        trail.rule_only = payload.get("rulesOnly") is True
        trail.full_run = (
            not trail.rule_only and payload.get("fullRun") is True and limit == 4
        )
        result = trail.result()
    else:
        if not isinstance(token, str) or len(token) > 64:
            raise ValueError("检索进度无效。")
        with _lock:
            item = _runs.pop((report["id"], token), None)
        if not item or now - item[0] > TTL:
            raise ValueError("本轮检索已结束或过期，请重新发起。")
        trail = item[1]
        result = trail.step({} if trail.rule_only else payload)
    result["rulesOnly"] = trail.rule_only
    if not trail.stop:
        token = secrets.token_urlsafe(20)
        with _lock:
            for k, (ts, _) in list(_runs.items()):
                if now - ts > TTL:
                    _runs.pop(k)
            while len(_runs) >= 16:
                _runs.pop(next(iter(_runs)))
            _runs[(report["id"], token)] = (time.monotonic(), trail)
        result["token"] = token
    return result


def replay_platforms(report):
    """Re-run saved public queries, never fetch a result URL or trust client-supplied terms."""
    trail = (
        report.get("searchTrail")
        or report.get("freeTrail")
        or report.get("platformIndex")
        or {}
    )
    groups = [a for a in trail.get("audit", []) if a.get("engine") in social.PLATFORMS]
    if not groups or len(groups) > 180:
        raise ValueError("没有可重查的平台检索记录，或组数超限")
    names = [a["name"] for a in social.choose(report, [])]
    for rd in trail.get("rounds", []):
        names.extend(
            i["term"] for i in rd.get("ideas", []) if i.get("kind") != "关键词"
        )
        names.extend(d["anchor"] for d in rd.get("directions", []))
    names = list(dict.fromkeys(names))
    engines = {v: k for k, v in social.engines.NAMES.items()}
    jobs = []
    for a in groups:
        label = a["engine"]
        terms, words = a["terms"], a["words"]
        anchor = (
            terms[0]
            if len(terms) == 1
            else "(" + " OR ".join('"' + x + '"' for x in terms) + ")"
        )
        strict = (
            "site:" + social.PLATFORMS[label][0] + " " + anchor + " " + " ".join(words)
        ).strip()
        actual = a.get("repair") or a
        provider = engines.get(actual.get("fallback") or actual.get("via"), "naver")
        q = (
            a["retryQuery"]
            if not a.get("repair") and a.get("fallback") and a.get("retryQuery")
            else strict
        )
        alternate = ("naver" if provider != "naver" else "yahoo", strict)
        jobs.append(
            (
                label,
                terms,
                words,
                provider,
                r.pool.submit(social._fetch_group, q, provider, alternate),
            )
        )
    _, audit = social._collect(jobs, report["name"], names)
    for check, old in zip(audit, groups):
        check.update(round=old.get("round", 0), previousLinks=old.get("scopedLinks", 0))
    return dict(
        ts=int(time.time()),
        previousTs=trail.get("ts"),
        aliases=names,
        audit=audit,
        recovery=social.recovery_stats(audit),
    )


def recover_previous(report, payload):
    # Import only query descriptors from old browser-local runs. Never accept
    # snippets, engine URLs, API keys or the model's answer as evidence.
    failed = payload.get("failed") if isinstance(payload, dict) else None
    if not isinstance(failed, list) or not 1 <= len(failed) <= 120:
        raise ValueError("历史检索组数无效")
    trail = Trail(report, 4)
    allowed = {trail.name, *trail.aliases}
    fixed = {
        *inspection.SEARCH_WORDS,
        "退款 投诉",
        "离职经历",
        "面试避雷",
        "消费投诉",
        "求职经历",
        "",
    }
    fixed.update(v for _, w1, w2 in social.PLATFORMS.values() for v in (w1, w2))
    labels = {*social.PLATFORMS, "全网追查"}
    seen = set()
    indices = set()
    for row in failed:
        if not isinstance(row, dict):
            continue
        idx, label, anchor, word = (
            row.get(k) for k in ("index", "engine", "anchor", "word")
        )
        if (
            type(idx) != int
            or not 0 <= idx < 500
            or idx in indices
            or not all(
                isinstance(k, str) and len(k) <= 120 for k in (label, anchor, word)
            )
        ):
            continue
        if label not in labels or (label, anchor, word) in seen:
            continue
        if anchor not in allowed:
            if not any(
                supported(h, anchor, "品牌", trail.name) for h in trail.evidence
            ):
                continue
            trail.brands.append(anchor)
            allowed.add(anchor)
        if word not in fixed and not any(
            supported(h, word, kind, trail.name)
            for kind in ("关键词", "品牌")
            for h in trail.evidence
        ):
            continue
        indices.add(idx)
        seen.add((label, anchor, word))
        trail.audit.append(
            dict(
                index=idx,
                engine=label,
                terms=[anchor],
                words=[word] if word else [],
                via="历史检索",
                ok=False,
                count=0,
                leads=0,
                error="原请求未读取",
            )
        )
    if not trail.audit:
        raise ValueError("没有找到有来源依据的历史检索词")
    hits = social.repair_failed(
        trail.audit, trail.name, [*trail.aliases, *trail.brands]
    )
    trail.ingest(hits, 0)
    trail.stop = "历史补查完成"
    result = trail.result()
    result["recovery"]["skipped"] = len(failed) - len(trail.audit)
    return result
