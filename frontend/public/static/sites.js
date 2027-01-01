"use strict";

// Display the immutable, server-side search snapshot. No extension or platform sessions.
function platformSummary(report) {
  const data = report.platformIndex;
  if (!data?.platforms?.length)
    return '<p class="briefNote">这份历史报告没有四个平台的公开索引记录。点击“重新查询”可一并检索。</p>';
  const grid = data.platforms
    .map((row) => {
      const status =
        row.count || row.leads
          ? "全称 " + row.count + " 条 · 别名 " + row.leads + " 条"
          : !row.read
            ? "未读到搜索结果"
            : !row.scoped
              ? "未返回平台内容"
              : "未匹配企业名称";
      return (
        "<div><b>" +
        esc(row.name) +
        "</b><span>" +
        esc(status) +
        "</span><small>" +
        row.read +
        " / " +
        row.attempts +
        " 组可读取" +
        (row.recovered ? " · 补查 " + row.recovered + " 组" : "") +
        "</small></div>"
      );
    })
    .join("");
  const list = (exact) => {
    const rows = data.items.filter((h) => h.exact === exact);
    if (!rows.length) return "";
    return (
      "<details open><summary>" +
      (exact ? "全称匹配" : "仅别名匹配 · 主体未确认") +
      "（" +
      rows.length +
      " 条）</summary><ol>" +
      rows
        .map(
          (h) =>
            '<li class="briefEntry"><div>' +
            briefLink(h.href, esc(h.title), "查看公开索引指向的原文") +
            "<span>" +
            esc(h.platform) +
            "</span></div><p>" +
            esc(h.body || "搜索引擎仅收录了标题") +
            "</p><small>" +
            esc(h.host) +
            (exact ? "" : " · 匹配 " + esc(h.aliasMatch)) +
            "</small></li>",
        )
        .join("") +
      "</ol></details>"
    );
  };
  const all = [...report.items, ...data.items, ...(data.extra || [])];
  const feedback = data.feedback || [];
  const categories = ["投诉与曝光", "员工自述线索", "面试经历"];
  const highlights = data.feedback
    ? categories
        .map((kind) => {
          const rows = feedback.filter((f) => f.kind === kind);
          const added = rows.filter((f) => f.source !== "原报告").length;
          if (!rows.length)
            return (
              '<p class="feedbackEmpty">' + esc(kind) + " · 未找到全称匹配</p>"
            );
          return (
            '<details class="feedbackRows"><summary>' +
            esc(kind) +
            " · " +
            rows.length +
            " 条（原报告 " +
            (rows.length - added) +
            "，补充 " +
            added +
            "）</summary><ol>" +
            rows
              .map((f) => {
                const h = all.find((item) => item.id === f.id);
                if (!h) return "";
                return (
                  '<li class="briefEntry"><div>' +
                  briefLink(h.href, esc(h.title), "查看来源") +
                  "<span>" +
                  esc(f.source) +
                  "</span></div><p>" +
                  esc(h.body || "仅收录标题") +
                  "</p><small>" +
                  esc(h.host) +
                  "</small></li>"
                );
              })
              .join("") +
            "</ol></details>"
          );
        })
        .join("")
    : "";
  const leads = (data.extra || []).filter((h) => !h.exact);
  const other = leads.length
    ? "<details><summary>全网补查 · 仅别名匹配（" +
      leads.length +
      " 条）</summary><ol>" +
      leads
        .map(
          (h) =>
            "<li>" +
            briefLink(h.href, esc(h.title), "主体未确认") +
            " · " +
            esc(h.aliasMatch) +
            " · " +
            esc(h.feedback) +
            " · " +
            esc(h.host) +
            "<p>" +
            esc(h.body || "仅收录标题") +
            "</p></li>",
        )
        .join("") +
      "</ol></details>"
    : "";
  const recovered = data.audit.filter(
    (a) => (a.repair || a.fallback) && a.ok,
  ).length;
  const failures = data.audit.filter((a) => !a.ok).length;
  const audit = data.audit
    .map((a) => {
      const status = !a.ok
        ? esc(a.error || "未读取")
        : a.returned === 0
          ? "引擎返回空列表"
          : !a.scoped
            ? "未返回平台内容"
            : a.unmatched
              ? "未匹配目标主体或相关主题"
              : "全称 " + a.count + " 条，别名 " + a.leads + " 条";
      return (
        "<li><b>" +
        esc(a.engine) +
        "</b> · " +
        esc(a.via) +
        (a.fallback
          ? "（" + esc(a.firstError) + "） → " + esc(a.fallback)
          : "") +
        " · " +
        (a.repair
          ? "自动补查（" +
            esc(a.repair.originalError) +
            "） → " +
            esc(a.repair.fallback || a.repair.via) +
            " · "
          : "") +
        esc([...a.terms, ...a.words].join(" / ")) +
        " · " +
        status +
        (a.ok && a.returned
          ? " · 读取 " +
            a.returned +
            " 条" +
            (a.engine !== "全网补查"
              ? "，目标平台 " + a.scopedLinks + " 条"
              : "")
          : "") +
        "</li>"
      );
    })
    .join("");
  const previous = (data.aliases || [])
    .filter((a) => a.kind === "曾用名")
    .map((a) => esc(a.name) + "（" + esc(a.source) + "）")
    .join("、");
  const limited = data.platforms.some((p) => p.shown < p.count + p.leads);
  return (
    '<section id="siteResults"><h2>平台公开检索<span>搜索引擎收录</span></h2><div class="platformGrid">' +
    grid +
    "</div>" +
    (previous
      ? '<p class="briefNote">已补搜曾用名　' + previous + "</p>"
      : "") +
    '<p class="briefNote">此处统计搜索引擎收录的标题和摘要，公开正文单独统计。未匹配不代表没有相关讨论。' +
    (limited ? "每个平台最多展示 12 条。" : "") +
    (data.items.length ? "帖子和投诉未经核实，仅别名匹配不计入风险。" : "") +
    "</p>" +
    list(true) +
    list(false) +
    (data.feedback
      ? '<div class="feedbackSummary"><b>全网曝光与求职评价</b><p class="briefNote">合并原报告和补查结果，按网页去重，同一事件可能有多篇报道或留言，投诉及个人陈述未经核实。</p>' +
        highlights +
        other +
        "</div>"
      : "") +
    "<details><summary>查看检索明细（" +
    data.audit.length +
    " 组" +
    (recovered ? "，已切换引擎补查 " + recovered + " 组" : "") +
    (failures ? "，未读取 " + failures + " 组" : "") +
    '）</summary><p class="briefNote">各组按名称匹配计数，含重复结果。全网曝光与求职评价只展示与投诉、员工自述或面试有关的摘要，排除招聘广告和薪资统计。替代引擎返回空列表也会标明，不代表原引擎恢复。全网补查结果只在来源域名相符时计入四个平台。</p><ul>' +
    audit +
    "</ul></details></section>"
  );
}

// Direct public reads are counted independently from search result snippets.
function publicPostSummary(data) {
  const head = "<h2>公开帖子正文<span>匿名访问</span></h2>";
  if (!data)
    return (
      head +
      '<p class="briefNote">这份历史报告还没有读取公开正文。可使用原有搜索结果中的帖子链接补查。</p>'
    );
  const grid = data.audit
    .map((a) => {
      const search = a.searches
        .map((x) => x.status)
        .filter((x, i, all) => all.indexOf(x) === i)
        .join("、");
      const status = a.candidates
        ? "正文 " + a.read + " / " + a.candidates + " 篇"
        : "未取得帖子链接";
      return (
        "<div><b>" +
        esc(a.engine) +
        "</b><span>" +
        esc(status) +
        "</span><small>站内搜索 · " +
        esc(search) +
        "</small>" +
        (a.errors.length
          ? "<small>正文 · " +
            esc(a.paused || a.errors[0].error) +
            (a.skipped ? "，暂停 " + a.skipped + " 篇" : "") +
            "</small>"
          : "") +
        "</div>"
      );
    })
    .join("");
  const docs = data.audit
    .flatMap((a) => a.cards)
    .sort(
      (a, b) =>
        Number(b.exact) - Number(a.exact) ||
        Number(!!b.anchor) - Number(!!a.anchor),
    );
  const entries = docs
    .map(
      (h) =>
        '<li class="briefEntry"><div>' +
        briefLink(h.href, esc(h.title), "打开公开网页") +
        "<span>" +
        esc(h.platform) +
        "</span></div><small>" +
        esc(h.rule) +
        (h.anchor
          ? " · " + esc(h.anchor) + (h.bodyMatch ? "（正文）" : "（标题）")
          : "") +
        " · 读取 " +
        h.length +
        " 字符</small><p>" +
        esc(h.body) +
        "</p></li>",
    )
    .join("");
  const errors = data.audit
    .flatMap((a) =>
      a.errors.map(
        (h) =>
          "<li>" +
          esc(a.engine) +
          " · " +
          briefLink(h.href, esc(h.error), "访问受限的来源") +
          "</li>",
      ),
    )
    .join("");
  return (
    head +
    '<div class="platformGrid">' +
    grid +
    '</div><p class="briefNote">' +
    stamp(data.ts) +
    " · 候选 " +
    data.candidates +
    " 篇，读到 " +
    data.read +
    " 篇，读取失败 " +
    data.failed +
    " 篇，未请求 " +
    data.skipped +
    " 篇。全称出现 " +
    data.exact +
    " 篇，仅名称线索 " +
    data.leads +
    " 篇。</p>" +
    '<p class="briefNote">站内搜索受限时仍会尝试已有公开帖子链接。仅扫描网页中可见的正文，不含登录内容、图片文字或完整评论。下方仅保存节选，名称相似不能证明归属。</p>' +
    (entries
      ? '<details class="webEvidence"><summary>查看正文节选及匹配情况（' +
        docs.length +
        "）</summary><ol>" +
        entries +
        "</ol></details>"
      : "") +
    (errors
      ? "<details><summary>正文读取失败（" +
        data.failed +
        "）</summary><ul>" +
        errors +
        "</ul></details>"
      : "")
  );
}

function wideSummary(d) {
  const head = "<h2>更多平台<span>免登录检索</span></h2>";
  const action =
    '<button type="button" class="aiInline" data-wide>' +
    (d ? "重新检索更多平台" : "补查更多平台") +
    '</button><p class="briefNote" role="status" data-wide-note></p>';
  if (!d)
    return (
      head +
      '<p class="briefNote">这份历史报告还没有扩展查询。可补查求职社区、投诉、新闻、产品和工时名单。</p>' +
      action
    );
  const rows = (items, label, total) =>
    !items.length
      ? ""
      : "<details open><summary>" +
        label +
        "（" +
        total +
        " 条" +
        (items.length < total ? "，展示前 " + items.length + " 条" : "") +
        "）</summary><ol>" +
        items
          .map(
            (h) =>
              '<li class="briefEntry"><div>' +
              briefLink(h.href, esc(h.title), "打开公开来源") +
              "<span>" +
              esc(h.platform) +
              "</span></div><p>" +
              esc(h.body || "仅有标题") +
              "</p><small>" +
              esc(h.context) +
              (h.exact ? "" : " · 匹配词「" + esc(h.anchor) + "」") +
              "</small></li>",
          )
          .join("") +
        "</ol></details>";
  const groups = ["公开搜索", "公开名单", "定向索引"]
    .map((method) => {
      const entries = d.audit.filter((a) => a.method === method);
      return (
        "<details><summary>" +
        method +
        " · " +
        entries.filter((a) => a.unique).length +
        " / " +
        entries.length +
        ' 个来源返回可筛选内容</summary><div class="platformGrid">' +
        entries
          .map((a) => {
            const count = a.unique
              ? a.unique +
                (method === "公开名单" ? " 行" : " 条") +
                (a.read ? " · 读到 " + a.read + " 篇正文" : "")
              : a.ok
                ? a.offsite
                  ? "未返回目标站内容"
                  : "未取得候选"
                : "未能读取";
            return (
              "<div><b>" +
              esc(a.engine) +
              "</b><span>" +
              count +
              "</span><small>" +
              esc([a.via, ...a.queries].filter(Boolean).join(" · ")) +
              "</small>" +
              (a.offsite
                ? "<small>排除站外或导航 " + a.offsite + " 条</small>"
                : "") +
              (a.errors.length
                ? "<small>" + esc(a.errors.join(" · ")) + "</small>"
                : "") +
              (a.exact || a.leads
                ? "<small>全称 " + a.exact + " · 线索 " + a.leads + "</small>"
                : "") +
              "</div>"
            );
          })
          .join("") +
        "</div></details>"
      );
    })
    .join("");
  const lists = d.audit
    .filter((a) => a.method === "公开名单")
    .reduce((n, a) => n + a.unique, 0);
  return (
    head +
    '<p class="briefNote">' +
    stamp(d.ts) +
    " · " +
    d.direct +
    " 个公开来源，另查 " +
    d.indexed +
    " 个网站的搜索索引。各来源内去重后共筛选 " +
    (d.unique - lists) +
    " 条候选，另比对 " +
    lists +
    " 行社区名单。</p><p><b>新增全称匹配 " +
    d.exact +
    " 条 · 待确认线索 " +
    d.possible +
    ' 条</b></p><p class="briefNote">候选包含无关内容。仅名称相似的线索不计入企业风险，未命中也不能证明安全。</p>' +
    rows(d.items, "全称匹配 · 内容仍需区分主体与责任", d.exact) +
    rows(d.leads, "名称线索 · 归属未确认", d.possible) +
    groups +
    action
  );
}
