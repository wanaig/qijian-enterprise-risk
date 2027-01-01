"use strict";
const briefBox = document.createElement("dialog");
briefBox.id = "companyBrief";
briefBox.className = "sheetReport";
briefBox.setAttribute("aria-labelledby", "briefName");
document.body.append(briefBox);
const sourceNames = {
  "jobui.com": "职友集",
  "liepin.com": "猎聘",
  "zhaopin.com": "智联招聘",
  "zhipin.com": "BOSS直聘",
  "kanzhun.com": "看准网",
  "51job.com": "前程无忧",
  "maimai.cn": "脉脉",
  "qcc.com": "企查查",
  "aiqicha.baidu.com": "爱企查",
  "aiqicha.com": "爱企查",
  "tianyancha.com": "天眼查",
  "qizhidao.com": "企知道",
  "shuidi.cn": "水滴信用",
  "rednet.cn": "红网",
  "news.google.com": "Google 新闻",
  "sohu.com": "搜狐",
  "sina.com.cn": "新浪",
  "zhihu.com": "知乎",
  "cctv.com": "央视网",
};
const sourceTitle = (host) =>
  sourceNames[
    Object.keys(sourceNames).find((k) => host === k || host?.endsWith("." + k))
  ] || host;
const safeWeb = (url) => /^https?:\/\//i.test(String(url || ""));
function briefLink(url, label, title) {
  if (!safeWeb(url)) return label;
  return (
    '<a href="' +
    esc(url) +
    '" title="' +
    esc(title) +
    '" target="_blank" rel="noopener noreferrer">' +
    label +
    "</a>"
  );
}
function briefTag(h) {
  if (!h.exact) return "仅简称";
  if (h.post) return "投诉与回复";
  if (h.tags?.length) return h.tags[0];
  if (/薪酬|工资待遇|工资水平/.test(h.title)) return "薪酬";
  if (/招聘|职位|在招/.test(h.title)) return "招聘";
  if (/面试|怎么样|口碑|评价/.test(h.title)) return "求职参考";
  if (/企查查|爱企查|天眼查|企知道|工商|企业信息/.test(h.title)) return "工商";
  return h.kind === "官方披露" ? "官方披露" : "企业资料";
}
function briefFields(r) {
  const p = r.profile || {},
    vals = { ...p.fields },
    src = { ...p.fieldSources };
  for (const [k, entry] of Object.entries(r.fields || {})) {
    if (vals[k] || !entry.value) continue;
    const raw = r.items.find((h) => h.id === entry.ref);
    if (!raw?.exact) continue;
    vals[k] = entry.value;
    src[k] = { url: raw.href, source: "检索摘要 · " + sourceTitle(raw.host) };
  }
  const rows = [],
    used = new Set();
  function add(label, keys, fallback = "", derived = null) {
    const k = keys.find((k) => vals[k] && !/^(-+|加载中|暂无)$/.test(vals[k]));
    const data = derived || src[k] || (k ? p : null);
    rows.push({
      label,
      value: (k ? vals[k] : fallback) || "暂未获取",
      missing: !k && !fallback,
      url: data?.url,
      source: data?.source,
    });
    keys.forEach((k) => used.add(k));
  }
  add("企业名称", ["企业名称", "公司名称"], r.name, p);
  add("法定代表人", ["法定代表人", "法人代表", "法人"]);
  add("成立时间", ["成立日期", "成立时间"]);
  add("企业类型", ["企业类型", "公司类型"]);
  add("经营状态", ["登记状态", "经营状态"]);
  add("注册资本", ["注册资本", "注册资金"]);
  add("注册地址", ["注册地址", "住所", "办公地址"]);
  add("营业期限", ["营业期限", "经营期限"]);
  const place = String(vals["注册地址"] || "").match(
    /^(北京市|天津市|上海市|重庆市|内蒙古自治区|新疆维吾尔自治区|宁夏回族自治区|广西壮族自治区|西藏自治区|[一-龥]{2,3}省)/,
  )?.[1];
  add(
    "所属地区",
    ["所属地区", "登记城市"],
    place,
    !vals["所属地区"] && !vals["登记城市"] && place
      ? src["注册地址"] || p
      : null,
  );
  add("统一社会信用代码", ["统一社会信用代码"]);
  add("核准日期", ["核准日期", "核准时间"]);
  add("登记机关", ["登记机关", "登记机构"]);
  add(vals["经营范围"] ? "经营范围" : "经营范围摘要", ["经营范围", "经营范围摘要"]);
  const more = Object.keys(vals)
    .filter((k) => !used.has(k) && vals[k])
    .map((k) => ({
      label: k,
      value: vals[k],
      ...(src[k] || { source: p.source, url: p.url }),
    }));
  return { rows, more, vals };
}
function briefAssessment(r, data) {
  const { rows, vals } = data;
  const field = (k) => rows.find((x) => x.label === k && !x.missing);
  const exact = r.items.filter((h) => h.exact);
  const cases = exact.filter((h) => h.caseNo);
  const level = r.assessment?.level,
    counts = r.publicCounts || {};
  const conflict = level === "主体信息冲突";
  const caution =
    exact.some((h) => h.tags?.length) ||
    [
      "司法案件",
      "失信被执行人",
      "被执行人",
      "经营异常",
      "限制消费令",
      "行政处罚",
      "税务非正常户",
      "终本案件",
    ].some((k) => counts[k] > 0);
  const problem = !!r.registrationAlert || level === "登记状态异常";
  const high =
    problem ||
    cases.length > 0 ||
    counts["失信被执行人"] > 0 ||
    level === "有监管披露";
  const status = field("经营状态")?.value;
  const enough =
    !r.archiveDate &&
    r.autoQuery &&
    /^(存续|开业|在业|正常)/.test(status || "") &&
    field("统一社会信用代码") &&
    new Set(exact.map((h) => h.host)).size >= 2;
  const [color, label] = conflict
    ? ["mute", "主体待确认"]
    : high
      ? ["high", "较高风险"]
      : caution
        ? ["watch", "需关注"]
        : enough
          ? ["low", "低风险"]
          : ["mute", "信息不足"];
  const lines = [];
  function point(text, ...refs) {
    lines.push({ text, refs: refs.filter((x) => x?.url || x?.href) });
  }
  const born = field("成立时间")?.value,
    capital = field("注册资本")?.value;
  const ageDate = /^(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})/.exec(born || "");
  let age = "";
  if (ageDate) {
    const asOf = new Date(r.ts * 1000 + 8 * 3600000);
    const months =
      (asOf.getUTCFullYear() - Number(ageDate[1])) * 12 +
      asOf.getUTCMonth() +
      1 -
      Number(ageDate[2]) -
      Number(asOf.getUTCDate() < Number(ageDate[3]));
    if (months >= 0)
      age =
        months < 1
          ? "成立不足一个月"
          : months < 12
            ? "成立 " + months + " 个月"
            : "成立约 " + Math.floor(months / 12) + " 年";
  }
  const headline = conflict
    ? "同名资料的信用代码不一致，已停止合并"
    : problem
      ? "企业登记状态异常"
      : cases.length
        ? "查到 " + cases.length + " 个执行案号，需关注履约风险"
        : high
          ? "有失信或监管相关记录"
          : caution
            ? [
                age,
                level === "归属不明"
                  ? "有相关资料，责任归属尚不明确"
                  : "查到风险相关记录，详见下方来源",
              ]
                .filter(Boolean)
                .join("，")
            : enough
              ? [age, "登记状态为" + status, "可读资料中未见明确风险"]
                  .filter(Boolean)
                  .join("，")
              : "现有资料不足以判断企业风险";
  const facts = [
    born && born + " 成立",
    capital && "注册资本 " + capital,
    status && "登记状态为" + status,
    vals["企业规模"] && "企业规模为" + vals["企业规模"],
    vals["国标行业"] &&
      "所属行业为" + String(vals["国标行业"]).replace(/\s*\(.*?\)$/, ""),
  ].filter(Boolean);
  if (facts.length)
    point(
      facts.join("，") + "。",
      field("经营状态") || field("成立时间") || field("注册资本"),
    );
  const find = (id) => r.items.find((h) => h.id === id);
  if ((high || caution || conflict) && r.assessment?.summary)
    point(r.assessment.summary, find(r.digest?.summaryRef));
  for (const f of (r.digest?.facts || [])
    .filter((f) => f.id !== r.digest.summaryRef)
    .slice(0, 3))
    point(f.text, find(f.id));
  const jobs = exact.filter(
    (h) =>
      /^(BOSS直聘|猎聘|智联招聘|前程无忧|职友集)$/.test(sourceTitle(h.host)) &&
      /招聘|在招职位/.test(h.title) &&
      !h.tags?.length,
  );
  const orgs = [...new Map(jobs.map((h) => [sourceTitle(h.host), h])).values()]
    .sort(
      (a, b) =>
        Number(sourceTitle(a.host) === "职友集") -
        Number(sourceTitle(b.host) === "职友集"),
    )
    .slice(0, 3);
  const staff = vals["参保人数"];
  if (orgs.length)
    point(
      orgs.map((h) => sourceTitle(h.host)).join("、") +
        "有与企业全称匹配的招聘资料。" +
        (counts["招聘信息"]
          ? "工商平台收录 " +
            counts["招聘信息"] +
            " 条招聘信息，当前在招数量未知。"
          : "当前在招数量未知。"),
      ...orgs,
    );
  if (staff)
    point(
      "参保人数为 " +
        String(staff).replace(/^(\d+)\s+(\d{4}年报)$/, "$1 人（$2）") +
        "，不能据此推断目前在职人数。",
      (vals["参保人数"] && r.profile?.fieldSources?.["参保人数"]) || r.profile,
    );
  const job = r.digest?.job;
  if (job && !conflict) point(job);
  if (!conflict && r.platformIndex?.feedback) {
    const newItems = r.platformIndex.feedback.filter(
      (f) => f.source !== "原报告",
    );
    if (newItems.length)
      point(
        "公开索引另有 " +
          newItems.length +
          " 条全称匹配线索，见上方“全网曝光与求职评价”。这些摘要未经核实，不直接改变风险等级。",
      );
  }
  if (r.postSummary)
    point(
      r.postSummary,
      exact.find((h) => h.post),
    );
  const similar = r.items.filter((h) => !h.exact).length;
  if (similar)
    point(
      "另有 " + similar + " 条仅匹配简称或关联主体的结果，未计入企业直接风险。",
    );
  return { color, label, headline, lines };
}

function briefParts(r) {
  const data = briefFields(r),
    summary = briefAssessment(r, data);
  const entries = r.items
    .slice()
    .sort(
      (a, b) =>
        Number(b.exact) - Number(a.exact) ||
        Number(!!b.tags?.length) - Number(!!a.tags?.length) ||
        Number(/工商|招聘|口碑/.test(briefTag(b))) -
          Number(/工商|招聘|口碑/.test(briefTag(a))),
    );
  const refLink = (ref) =>
    briefLink(
      ref.href || ref.url,
      icon("external-link") +
        '<span class="refName">' +
        esc(ref.source || sourceTitle(ref.host) || "查看来源") +
        "</span>",
      ref.source || ref.title || "来源",
    );
  const fields = (items) =>
    items
      .map(
        (x) =>
          '<div class="briefField"><dt>' +
          esc(x.label) +
          '</dt><dd class="' +
          (x.missing ? "missing" : "") +
          '">' +
          esc(x.value) +
          (x.url ? refLink(x) : "") +
          "</dd></div>",
      )
      .join("");
  const unavailable = (r.audit || []).filter((x) => !x.ok).map((x) => x.label);
  const owners = r.depth?.[0]?.owners || [];
  function entry(h) {
    const text = String(h.body || "")
      .replace(/(?:www\.)?[a-z\d.-]+\.(?:com|cn|net)反馈$/i, "")
      .trim();
    const source = sourceTitle(h.host);
    return (
      '<li class="briefEntry"><div>' +
      briefLink(h.href, esc(h.title), "查看原文 · " + source) +
      "<span>" +
      esc(briefTag(h)) +
      "</span></div><p>" +
      esc(text || "仅有标题，暂未读到正文摘要。") +
      "</p><small>" +
      esc(source) +
      (h.exact ? "" : " · 主体未确认") +
      "</small></li>"
    );
  }
  const fallback = (r.audit || []).find((a) => a.ok && a.forSources?.length);
  const riskNotice = r.archiveDate
    ? "本报告含历史人工摘录，重新查询将只用自动检索资料。"
    : !r.autoQuery
      ? "本页展示保存的历史资料。"
      : "评估仅覆盖本次可读的公开资料。" +
        (unavailable.length
          ? "未完整读取" +
            unavailable.slice(0, 4).map(esc).join("、") +
            (unavailable.length > 4
              ? "等 " + unavailable.length + " 组来源"
              : "") +
            "。"
          : "") +
        (fallback
          ? "已通过" +
            esc(fallback.label.split(" · ")[0]) +
            "补查企业全称，匹配 " +
            fallback.count +
            " 条。"
          : "");
  const basis =
    '<section class="briefAssessment"><h2>风险评估<span>自动分析</span></h2><div class="briefLead"><b class="' +
    summary.color +
    '">' +
    esc(summary.label) +
    "</b><strong>" +
    esc(summary.headline) +
    "</strong></div><ul>" +
    summary.lines
      .map(
        (line) =>
          "<li>" + esc(line.text) + line.refs.map(refLink).join("") + "</li>",
      )
      .join("") +
    '</ul><p class="briefNote">' +
    riskNotice +
    "</p></section>";
  const body =
    detailOverview(r) +
    "<section><h2>工商信息</h2><dl>" +
    fields(data.rows.filter((x) => !x.missing)) +
    "</dl>" +
    (data.rows.some((x) => x.missing)
      ? '<p class="briefNote">本次工商资料不完整，未取得的字段已省略。</p>'
      : "") +
    (r.moduleFacts?.length
      ? "<h3>其他公开资料</h3><dl>" +
        fields(r.moduleFacts.map((h) => ({ ...h, url: h.href }))) +
        "</dl>"
      : "") +
    (r.priorSnapshot && data.rows.some((x) => x.missing)
      ? '<h3>同名历史工商资料</h3><p class="briefNote">' +
        stamp(r.priorSnapshot.ts) +
        " · 仅供参考，不代表最新登记状态。</p><dl>" +
        fields(
          briefFields({
            ...r,
            profile: r.priorSnapshot.profile,
            fields: {},
          }).rows.filter(
            (x) =>
              !x.missing &&
              data.rows.some((y) => y.label === x.label && y.missing),
          ),
        ) +
        "</dl>"
      : "") +
    (data.more.length
      ? "<details><summary>更多登记信息（" +
        data.more.length +
        "）</summary><dl>" +
        fields(data.more) +
        "</dl></details>"
      : "") +
    (owners.length
      ? '<h2 class="briefOwnership">股东与上级企业</h2><dl>' +
        owners
          .map(
            (o) =>
              '<div class="briefField"><dt>' +
              esc(o.name) +
              "</dt><dd>" +
              esc([o.role, o.ratio].filter(Boolean).join(" · ")) +
              (!o.ratio ? " · 未取得持股比例" : "") +
              (o.src ? refLink({ url: o.src, source: "关系来源" }) : "") +
              "</dd></div>",
          )
          .join("") +
        "</dl>"
      : "") +
    "</section>" +
    '<details class="auditFold"><summary>网上搜索与证据（' +
    entries.length +
    " 条）</summary>" +
    (entries.length
      ? "<ol>" + entries.map(entry).join("") + "</ol>"
      : '<p class="briefNote">本次没有匹配的公开网页，不能据此认定企业没有风险。</p>') +
    "</details>";
  return { basis, body };
}
function focusStatus(focus) {
  if (!focus?.audit) return "";
  const found = focus.items || [];
  const topics = focus.plan.map(p => {
    const rows=focus.audit.filter(a=>a.topic===p.topic);
    return "<li>" + esc(p.topic) + " · " + esc(p.words.join("、")) +
      " · 可读 " + rows.filter(a=>a.ok).length + "/" + rows.length +
      " 组 · 新增摘要 " + found.filter(h=>h.focusTopics.includes(p.topic)).length + " 条</li>";
  });
  return '<p class="briefNote">' + (focus.selected ? "模型选词 " + focus.selected + " 个" : "采用系统备用词") +
    " · 专项检索可读 " + focus.read + "/" + focus.audit.length +
    " 组 · 四项专项新增 " + found.length + " 条（不含全网补查）</p>" +
    found.map(h=>"<p>"+briefLink(h.href,esc(h.title),h.engine)+"<br>"+esc(h.body)+"</p>").join("") +
    '<details><summary>查看专项检索词与来源</summary><ul>'+topics.join("")+"</ul><p>" +
    esc([...new Set(focus.audit.map(a=>a.engine))].join("、"))+"</p></details>";
}
function detailOverview(r) {
  const s = r.detailSummary;
  if (!s) return "";
  const rows = (r.detailRecords || []).map((h) =>
    "<li><strong>" + esc(h.detailType) + "</strong>　" +
    briefLink(h.href, esc(h.title), h.engine) + "<p>" + esc(h.body) + "</p></li>"
  );
  const counts = [
    ["股东姓名或名称", s.owners, " 个"],
    ["持股比例", s.ratios, " 项"],
    ["可识别案号", s.cases, " 个"],
    ["员工点评与自述", s.reviews, " 条"],
    ["面试经历", s.interviews, " 条"],
  ];
  const published = r.publicCounts || {};
  const source = r.depth?.[0]?.tables?.["公开栏目统计"]?.url;
  const coverage = [];
  if (Number.isInteger(published["股东信息"]) && published["股东信息"] > s.owners) {
    coverage.push("公开页的股东栏目显示 " + published["股东信息"] + " 条，本次读到 " + s.owners + " 个姓名");
  }
  if (Number.isInteger(published["司法案件"]) && published["司法案件"] > 0 && !s.cases) {
    coverage.push("公开页的司法案件栏目显示 " + published["司法案件"] + " 条，本次未读到案号");
  }
  const coverageText = coverage.length
    ? '<p class="briefNote">' + coverage.map(esc).join("。") + "。" +
      (source ? briefLink(source,"查看栏目来源","查看栏目来源") : "") + "</p>" : "";
  return '<section><h2>本次查到的明细</h2>' + coverageText + '<dl>' +
    counts.map(([k, v, unit]) => '<div class="briefField"><dt>' + k +
      "</dt><dd>" + (v ? v + unit : "未取得") + "</dd></div>").join("") +
    '</dl><p class="briefNote">未取得明细不代表没有相关记录。案号按件去重，公告提及不等于负有责任，用户自述未经核实。</p>' +
    (rows.length ? "<ol>" + rows.join("") + "</ol>" : "") + '<div data-focus-status>' + focusStatus(r.focusTrail) + "</div></section>";
}
function riskFirst(r) {
  const facts = r.digest?.facts || [],
    old = r.priorSnapshot,
    dims = r.digest?.dimensions || [];
  const earlier = (old?.facts || []).filter(
    (f) => !facts.some((n) => n.text === f.text),
  );
  const userPosts = r.items.filter((h) => h.exact && h.post).length;
  const evidence = (f, url) =>
    "<li><b>" +
    esc(f.category) +
    "</b>　" +
    esc(f.text) +
    " " +
    (url ? briefLink(url, "来源", "打开来源") : "") +
    "</li>";
  const now = facts
    .map((f) => evidence(f, r.items.find((x) => x.id === f.id)?.href))
    .join("");
  const historical = earlier.map((f) => evidence(f, f.href)).join("");
  const rootNode = r.depth?.[0];
  const summaryStats = rootNode
    ? Object.fromEntries(
        Object.entries({
          诉讼与执行: "诉讼执行",
          监管与税务: "监管与税务",
          欠薪与用工: "劳动争议",
          经营与债务: "融资与经营",
        }).map(([label, group]) => [label, publishedCounts(rootNode, group)]),
      )
    : {};
  const lines = Object.values(summaryStats).filter(Boolean);
  const active = dims.filter((x) => x.count > 0 || summaryStats[x.name]);
  const names = [
    ...new Set(
      [...active, ...facts.map((x) => ({ name: x.category }))].map(
        (x) => x.name,
      ),
    ),
  ];
  const context = old
    ? "同名历史快照 · " +
      stamp(old.ts) +
      " · " +
      (r.profile?.fields?.统一社会信用代码
        ? "信用代码一致"
        : "本次未核实信用代码")
    : "";
  return (
    '<section class="riskFirst"><h2>风险速览</h2><strong class="' +
    (names.length || earlier.length ? "warn" : "uncertain") +
    '">' +
    esc(
      names.length
        ? "需关注 · " + names.join("、")
        : earlier.length
          ? "有历史风险线索，当前状态未确认"
          : "资料有限，无法排除风险",
    ) +
    "</strong><p>全称匹配 " + r.assessment.exact + " 条 · 企业资料字段 " +
    reportedFieldCount(r) + " 项 · 资料表 " +
    Object.keys(rootNode?.tables || {}).length + " 组</p>" +
    sourceNotice(r) + "<p>" +
    esc(r.digest?.job || "以下仅依据可读取的公开资料。") +
    "</p>" +
    '<div class="riskCounts">' +
    dims
      .map(
        (x) =>
          '<div class="' +
          (x.count || summaryStats[x.name] ? "hit" : "") +
          '">' +
          esc(x.name) +
          "<b>" +
          (x.count
            ? x.count + " 条"
            : summaryStats[x.name]
              ? "有统计"
              : "未检出") +
          "</b></div>",
      )
      .join("") +
    "</div>" +
    (lines.length
      ? "<p><b>公开栏目统计</b>　" +
        briefLink(rootNode.tables["公开栏目统计"].url, "来源", "查看统计来源") +
        "<br>" +
        esc(lines.join(" · ")) +
        "</p><small>统计可能重叠，无法据此确认案件角色、责任或当前状态。</small>"
      : "") +
    (now ? "<ul>" + now + "</ul>" : "") +
    (userPosts
      ? "<p>另有 " +
        userPosts +
        " 条全称相关公开留言，可能涉及同一事件，未作责任认定。</p>"
      : "") +
    (historical
      ? "<h3>历史线索 · 不代表当前状态</h3><small>" +
        esc(context) +
        "</small><ul>" +
        historical +
        "</ul>"
      : "") +
    (r.priorMentions || [])
      .map(
        (m) =>
          "<p>" +
          esc(m.platform) +
          " · 历史提及 " +
          stamp(m.ts) +
          " " +
          briefLink(m.href, esc(m.title), "历史来源") +
          "</p>",
      )
      .join("") +
    "</section>"
  );
}
function showEvidence(r, web, review) {
  const target = briefBox.querySelector("#extraEvidence");
  if (!target || current?.id !== r.id) return;
  const seen = new Set(r.items.map((h) => h.href));
  const rows = [
    ...(r.wideSearch?.items || []),
    ...(r.publicPosts?.items || []),
    ...(r.platformIndex?.items || []),
    ...(web?.items || []),
    ...(review?.rows || [])
      .filter(
        (h) =>
          h.label === "全称相关" &&
          [h.title, h.body].some((t) => t?.includes(r.name)),
      )
      .map((h) => ({ ...h, exact: true })),
    ...(r.wideSearch?.leads || []),
  ].filter((h) => {
    if (
      !safeWeb(h.href) ||
      seen.has(h.href) ||
      (!h.exact && !h.anchor && !h.aliasMatch)
    )
      return false;
    seen.add(h.href);
    return true;
  });
  target.hidden = !rows.length;
  target.innerHTML = rows.length
    ? "<h2>补充资料与线索</h2><ol>" +
      rows
        .map(
          (h) =>
            '<li class="briefEntry"><div>' +
            briefLink(h.href, esc(h.title), "查看来源") +
            "<span>" +
            esc(h.platform || h.host) +
            "</span></div><small>" +
            (h.exact ? "全称提及，未认定责任" : "仅名称相似，归属未确认") +
            "</small><p>" +
            esc(h.body) +
            "</p></li>",
        )
        .join("") +
      "</ol>"
    : "";
}
function openBrief(r) {
  const { basis, body } = briefParts(r);
  const meta = [
    r.alias && r.alias !== r.name ? r.alias : "",
    "查询于 " + stamp(r.ts),
  ]
    .filter(Boolean)
    .join(" · ");
  briefBox.innerHTML =
    '<div class="briefTop"><div><h1 id="briefName">' +
    esc(r.name) +
    "</h1><p>" +
    esc(meta) +
    '</p></div><button type="button" data-brief="expand">完整调查' +
    icon("chevron-right") +
    "</button></div>" +
    '<div class="briefScroll" tabindex="0" autofocus>' +
    '<details class="auditFold assessmentBasis" open><summary>本次评估依据</summary>' +
    '<div data-brief-basis>' + basis + '</div></details>' +
    '<section id="aiAssessment"></section>' +
    riskFirst(r) +
    '<div data-brief-body>' + body + '</div>' +
    '<section id="extraEvidence" hidden></section>' +
    "</div>" +
    '<div class="briefBottom"><button data-brief="download">' +
    icon("download") +
    '下载报告</button><button data-brief="refresh">' +
    icon("refresh") +
    '重新查询</button><button data-brief="exit">关闭</button></div>';
  if (!briefBox.open) briefBox.showModal();
  briefBox.querySelector(".briefScroll").scrollTop = 0;
  showEvidence(r, r.searchTrail || r.freeTrail);
  aiService.attach(r);
}
async function downloadBrief() {
  const snapshot = briefBox.cloneNode(true),
    name = current.name;
  snapshot
    .querySelectorAll("button,.briefBottom,svg")
    .forEach((el) => el.remove());
  snapshot.querySelectorAll("details").forEach((el) => (el.open = true));
  const assessment = snapshot.querySelector("#aiAssessment");
  if (!assessment?.querySelector("strong")) {
    const evidence = assessment?.querySelector(".webEvidence");
    if (evidence) assessment.replaceChildren(evidence);
    else assessment?.remove();
  }
  const style = await fetch("/static/brief.css");
  if (!style.ok) throw new Error("无法读取报告样式");
  const css = await style.text();
  const html =
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><title>' +
    esc(name) +
    " · 企鉴</title><style>" +
    css +
    '</style></head><body class="savedBrief"><main class="sheetReport">' +
    snapshot.innerHTML +
    "</main></body></html>";
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([html], { type: "text/html;charset=utf-8" }),
  );
  link.download = name.replace(/[\\/:*?"<>|]/g, "_") + "-企业调查报告.html";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
briefBox.addEventListener("cancel", (event) => {
  event.preventDefault();
  briefBox.close();
  go("home");
});
briefBox.addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-brief]");
  if (!btn) return;
  const type = btn.dataset.brief;
  if (type === "download") {
    try {
      await downloadBrief();
    } catch {
      btn.textContent = "下载失败，重试";
    }
    return;
  }
  briefBox.close();
  if (type === "exit") go("home");
  if (type === "refresh") await actions.again();
});
