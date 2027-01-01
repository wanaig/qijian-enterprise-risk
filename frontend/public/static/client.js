"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icon = (id) =>
  '<svg aria-hidden="true"><use href="/static/icons.svg#' +
  id +
  '"></use></svg>';
const ext = (url, label, cls = "") =>
  '<a class="' +
  cls +
  '" href="' +
  esc(url) +
  '" target="_blank" rel="noopener noreferrer">' +
  label +
  "</a>";
const stamp = (t) =>
  new Date(t * 1000).toLocaleString("sv-SE", { hour12: false }).slice(0, 16);
const pill = (level) =>
  '<span class="pill ' +
  ({
    有执行记录: "hi",
    有历史公示: "hi",
    有监管披露: "hi",
    登记状态异常: "hi",
    主体信息冲突: "hi",
    有投诉线索: "mid",
    有相关线索: "mid",
    重点核验: "hi",
    建议核验: "mid",
    未见明确信号: "ok",
  }[level] || "") +
  '">' +
  esc(level) +
  "</span>";
$("#portals").innerHTML = [
  ["building-bank", "工商与股权", "登记、股东与关联企业", ""],
  ["scale", "司法与经营", "诉讼、执行与破产公告", "blue"],
  ["shield-check", "用工与监管", "欠薪、招聘陷阱与处罚", "ochre"],
  ["file-analytics", "投诉与舆情", "曝光、维权与后续进展", "violet"],
]
  .map(
    ([i, a, b, c]) =>
      `<div class="portal"><span class="tile ${c}">${icon(i)}</span><div><b>${a}</b><small>${b}</small></div></div>`,
  )
  .join("");
$$("[data-i]").forEach((e) => (e.innerHTML = icon(e.dataset.i)));

let state = { owner: false },
  rows = [],
  current = null,
  timer,
  routeNum = 0,
  afterLogin = null,
  storedName = "";
function syncVueState() {
  window.dispatchEvent(
    new CustomEvent("qijian-state", { detail: { ...state } }),
  );
}
const modal = $("#modal");
function toast(s) {
  clearTimeout(timer);
  $("#notice").textContent = s;
  $("#notice").hidden = false;
  timer = setTimeout(() => ($("#notice").hidden = true), 5100);
}
function show(body) {
  $("#dialogBody").innerHTML = body;
  if (!modal.open) modal.showModal();
}
function close() {
  modal.close();
}
function busy(text = "", sub = "正在核对公开资料，请稍候…") {
  $("#activity").textContent = text;
  $("#subtitle").textContent = sub;
  $("#busy").hidden = !text;
}
function account() {
  $("#account").innerHTML =
    icon(state.owner ? "user" : "lock") +
    "<span>" +
    (state.owner ? "个人空间" : "登录") +
    "</span>";
  $("#account").setAttribute("aria-label", state.owner ? "个人空间" : "登录");
  syncVueState();
}
async function api(url, body, signal) {
  const res = await fetch(
    "/api/" + url,
    body === undefined
      ? {}
      : {
          method: "POST",
          signal,
          headers: { "Content-Type": "application/json", "X-Qijian": "1" },
          body: JSON.stringify(body),
        },
  );
  let data;
  try {
    data = await res.json();
  } catch {
    throw Error("服务器没有返回有效数据，请检查代理和服务状态。");
  }
  if (res.status === 401) {
    aiService.cancelAssessment();
    state = { owner: false };
    rows = [];
    current = null;
    account();
    $("#report").innerHTML = "";
    $("#recent").innerHTML = "";
    $("#all").innerHTML = "";
    syncVueState();
    login(() => route());
  }
  if (!res.ok) throw Error(data.error || (typeof data.detail === "string" ? data.detail : "请求失败，请检查输入或稍后再试。"));
  return data;
}
function login(next) {
  afterLogin = next;
  show(
    '<span class="tile">' +
      icon("lock") +
      '</span><h2>登录个人空间</h2><p>输入部署时设置的访问密码，即可查询企业和查看私有报告。</p><form id="auth"><label for="pwd">访问密码</label><input type="password" id="pwd" autocomplete="current-password" required autofocus><div role="alert" class="err"></div><button class="primary">登录</button></form>',
  );
  $("#pwd").focus();
  $("#auth").onsubmit = async (e) => {
    e.preventDefault();
    let frm = e.currentTarget;
    frm.querySelector("button").disabled = true;
    try {
      state = await api("login", { password: $("#pwd").value });
      $("#pwd").value = "";
      close();
      account();
      const done = afterLogin;
      afterLogin = null;
      await refresh();
      if (done) await done();
    } catch (e) {
      if (modal.open && $(".err")) $(".err").textContent = e.message;
      else toast(e.message);
    } finally {
      frm.querySelector("button").disabled = false;
    }
  };
}
function ensure(fn) {
  if (state.owner) return fn();
  login(fn);
}
const empty = (title, detail, ico = "history") =>
  '<div class="empty">' +
  icon(ico) +
  "<div><b>" +
  title +
  "</b>" +
  detail +
  "</div></div>";
function list(arr, archive = false) {
  if (!state.owner)
    return empty(
      "查询记录仅自己可见",
      '<button class="text" data-action="login">登录后查看已保存的企业报告</button>',
      "lock",
    );
  if (!arr.length)
    return empty(
      archive && rows.length ? "没有匹配的记录" : "还没有查询记录",
      archive && rows.length
        ? "换一个关键词试试。"
        : "查询完成后，企业报告会自动保存在这里。",
    );
  return arr
    .map(
      (r) =>
        '<div class="row"><a href="#r/' +
        r.id +
        '"><span class="tile">' +
        icon("building-skyscraper") +
        "</span>" +
        esc(r.name) +
        "</a>" +
        pill(r.level) +
        '<span class="muted">' +
        r.count +
        " 条资料</span><time>" +
        stamp(r.ts) +
        "</time>" +
        (archive
          ? '<button class="icon" data-delete="' +
            r.id +
            '" aria-label="删除该报告">' +
            icon("trash") +
            "</button>"
          : '<a class="icon" aria-label="查看报告" href="#r/' +
            r.id +
            '">' +
            icon("chevron-right") +
            "</a>") +
        "</div>",
    )
    .join("");
}
function lists() {
  $("#recent").innerHTML = list(rows.slice(0, 4));
  $("#all").innerHTML = list(
    rows.filter((r) =>
      r.name
        .toLowerCase()
        .includes($("#historyFilter").value.trim().toLowerCase()),
    ),
    true,
  );
}
async function refresh() {
  rows = state.owner ? (await api("history")).rows : [];
  lists();
}
$("#historyFilter").oninput = lists;
function go(hash) {
  if (location.hash === "#" + hash) route();
  else location.hash = hash;
}
async function route() {
  const turn = ++routeNum;
  document.querySelector("#companyBrief")?.close();
  close();
  const path = location.hash.slice(1),
    isReport = /^r\/[a-f0-9]{32}$/.test(path),
    isHistory = path === "history";
  const isAI = path === "ai";
  aiService.leave();
  $("#home").hidden = isReport || isHistory || isAI;
  $("#aiTab").classList.toggle("active", isAI);
  $("#archive").hidden = !isHistory;
  $("#report").hidden = !isReport;
  $("#homeTab").classList.toggle("active", !isHistory && !isAI);
  $("#historyTab").classList.toggle("active", isHistory);
  document.title = "企鉴 · " + (isHistory ? "查询记录" : "企业风险查询");
  window.scrollTo(0, 0);
  if (isAI) {
    document.title = "AI 服务 · 企鉴";
    if (!state.owner) {
      login(route);
      return;
    }
    await aiService.showSettings();
    return;
  }
  if (isHistory) {
    $("#historyFilter").value = "";
    lists();
  }
  if (!isReport) return;
  $("#report").innerHTML = empty("企业报告", state.owner ? "正在读取报告…" : "登录后查看报告。", "lock");
  if (!state.owner) {
    login(route);
    return;
  }
  try {
    const r = await api("report/" + path.slice(2));
    if (turn === routeNum) {
      render(r);
      if (r.audit && aiService.shouldOpen(r.id)) openBrief(r);
    }
  } catch (e) {
    toast(e.message);
    if (state.owner) go("history");
  }
}
async function search(name, opts = {}) {
  name = name.trim();
  if (!name) {
    $("#query").focus();
    return;
  }
  if (!state.owner) {
    login(() => search(name, opts));
    return;
  }
  if ($("#home").hidden) go("home");
  $("#choices").innerHTML = "";
  try {
    const result = await window.runSearch(name, opts.alias ?? $("#alias").value.trim(), !!opts.literal);
    if (result.choices) {
      storedName = name;
      $("#choices").innerHTML =
        "<h2>确认企业主体</h2><p>" +
        (result.choices.length
          ? "从公开资料中找到以下名称，请按劳动合同上的全称选择。"
          : "暂未找到明确的企业全称。请补充地区和完整名称，或仅查看简称线索。") +
        "</p>" +
        result.choices
          .map(
            (c) =>
              '<button class="choice" data-choice="' +
              esc(c.name) +
              '">' +
              esc(c.name) +
              "<small>" +
              c.n +
              " 个来源</small>" +
              icon("chevron-right") +
              "</button>",
          )
          .join("") +
        '<form class="mini" id="fullname"><input aria-label="补充公司全称" required maxlength="72" placeholder="手动输入企业全称"><button class="outline">按全称查询</button></form><button class="text spacer" data-action="literal">仅搜索“' +
        esc(name) +
        "”的线索</button>";
      $("#fullname").onsubmit = (e) => {
        e.preventDefault();
        search($("#fullname input").value, { literal: true });
      };
      $("#choices").scrollIntoView({ block: "nearest" });
      return;
    }
    $("#choices").innerHTML = "";
    await refresh();

    aiService.queue(result.report.id);
    if ($("#home").hidden) toast("查询已完成，可在查询记录中打开。");
    else go("r/" + result.report.id);
  } catch (e) {
    toast(e.message);
  } finally {
    busy();
  }
}
function reference(id) {
  return '<button class="ref" data-ref="' + id + '">来源 ' + id + "</button>";
}
function showField(label, val, ref, info) {
  const v =
    esc(val) +
    (ref ? reference(ref) : "") +
    (info?.url ? " " + ext(info.url, esc(info.source), "field-source") : "");
  return (
    "<div><dt>" +
    esc(label) +
    "</dt><dd>" +
    (String(val).length > 120
      ? "<details><summary>展开查看</summary>" + v + "</details>"
      : v) +
    "</dd></div>"
  );
}
function entry(h) {
  return (
    '<section class="entry" id="e' +
    h.id +
    '" data-group="' +
    (h.exact ? "exact" : "other") +
    '" data-flag="' +
    Boolean(h.signal || current.digest?.facts.some((f) => f.id === h.id)) +
    '" data-official="' +
    (h.kind === "官方披露") +
    '">' +
    ext(h.href, "[" + h.id + "] " + esc(h.title) + icon("external-link")) +
    "<p>" +
    esc(h.body || "暂无摘要，请查阅原文。") +
    '</p><div class="tags">' +
    (h.signal ? '<span class="tag mid">' + esc(h.signal) + "</span>" : "") +
    '<span class="tag ' +
    (h.exact ? "ok" : "") +
    '">' +
    (h.exact ? "全称匹配" : "仅作线索") +
    "</span><span>" +
    esc(h.kind) +
    " · " +
    esc(h.host) +
    "</span><span>" +
    esc(h.topic) +
    " / " +
    esc(h.engine) +
    "</span></div></section>"
  );
}
function render(r) {
  current = r;
  document.title = r.name + " - 企鉴报告";
  const a = r.assessment,
    p = r.profile,
    flagged = r.items.filter(
      (h) => h.signal || r.digest?.facts.some((f) => f.id === h.id),
    );
  const fields =
    Object.entries(p.fields || {})
      .map(([k, v]) => showField(k, v, null, p.fieldSources?.[k]))
      .join("") +
    Object.entries(r.fields)
      .map(([k, v]) => showField(k, v.value, v.ref))
      .join("");
  const chips = [
    ["all", "全部", r.items.length],
    ["exact", "全称匹配", a.exact],
    ["flag", "重点线索", flagged.length],
    [
      "official",
      "官方披露",
      r.items.filter((h) => h.kind === "官方披露").length,
    ],
    ["other", "仅作线索", r.items.length - a.exact],
  ];
  const questions = [
    "劳动合同、社保缴纳和实际用工是否为同一家企业？",
    "试用期薪资、发薪日和绩效考核规则能否写进合同？",
    "岗位是否需要驻场，项目结束后如何安排？",
  ];
  if (flagged.length)
    questions.unshift("相关记录发生在哪一年，后续是否有整改或解除公告？");
  $("#report").innerHTML =
    '<div class="tools"><button class="text" data-action="back">' +
    icon("arrow-left") +
    '返回查询</button><button class="outline" data-action="brief">查询简报</button><button class="outline" data-action="again">' +
    icon("refresh") +
    '重新查询</button><button class="primary" data-action="pdf">' +
    icon("download") +
    "导出 PDF</button></div>" +
    '<section class="panel"><div class="heading"><h1>' +
    esc(r.name) +
    "</h1>" +
    pill(a.level) +
    '</div><div class="meta"><span>' +
    stamp(r.ts) +
    "</span><span>" +
    r.items.length +
    " 条资料</span><span>" +
    a.exact +
    " 条全称匹配</span><span>" +
    a.domains +
    " 个匹配域名</span><span>" +
    (r.audit
      ? r.searched + " / " + r.total + " 组可读"
      : esc(
          r.engines.join("、") || (p.url ? "仅公司概况" : "未取得公开摘要"),
        )) +
    "</span></div>" +
    '<div class="verdict ' +
    (a.flagged ? "warn" : "") +
    '"><strong>' +
    esc(a.level) +
    " · " +
    flagged.length +
    " 条重点线索</strong><p>" +
    esc(a.summary) +
    "</p></div>" +
    (r.total && r.searched < r.total
      ? '<p class="spacer muted">检索覆盖有限，' +
        r.total +
        " 组请求中有 " +
        r.searched +
        " 组返回可解析的结果。" +
        "受限来源不计入结论。" +
        "</p>"
      : "") +
    "<details><summary>判定方法与数据范围</summary><p>将公开资料与企业名称匹配，按用工、招聘、投诉、司法、债务、监管和安全等主题筛选。按链接及标题去重。全称与风险词在同一段短句中出现时，先过滤常见否定句和其他主体，再标记为待核验。政府、法院和交易所等域名命中时优先提示。其他摘要只作补充，不能替代原文和实时工商登记。历史记录也会被搜到，未按年份自动降级。" +
    (r.total
      ? "已返回的主题为 " + esc(r.coverage.join("、") || "无") + "。"
      : "当前为导入的历史快照，未发起联网检索。") +
    "</p></details></section>" +
    '<div class="reportgrid"><section class="panel"><h2>企业资料</h2><dl class="profile">' +
    (fields || "<p>公开来源未返回可确认的工商字段。</p>") +
    ((r.moduleFacts || []).length
      ? "<dt>其他公开资料（不属于工商登记）</dt><dd></dd>" +
        r.moduleFacts
          .map((x) =>
            showField(x.label, x.value, null, {
              url: x.href,
              source: x.source,
            }),
          )
          .join("")
      : "") +
    '</dl><div class="meta">' +
    (p.url
      ? ext(p.url, esc(p.source) + icon("external-link"))
      : esc(p.source || "")) +
    (p.gleif ? ext(p.gleif, "GLEIF 法人资料" + icon("external-link")) : "") +
    (p.disclosure
      ? ext(p.disclosure, "巨潮公告" + icon("external-link"))
      : "") +
    "</div><details><summary>资料说明</summary>LEI 状态只说明编码是否续期，登记信息以工商公示为准。带有来源编号的字段由搜索摘要提取，可能存在同名、时间或单位误差。导入资料来自用户提供的文件。</details></section>" +
    '<section class="panel"><h2>重点资料</h2>' +
    (flagged.length
      ? '<ul class="points">' +
        flagged
          .slice(0, 5)
          .map(
            (h) =>
              '<li><span class="tag mid">' +
              esc(h.signal || h.topic) +
              "</span> " +
              ext(h.href, esc(h.title)) +
              reference(h.id) +
              "</li>",
          )
          .join("") +
        "</ul>"
      : "<p>没有匹配到明确的监管或违法处理记录。</p>") +
    '<h3 class="spacer">面试时可以问</h3><ul class="points">' +
    questions.map((q) => "<li>" + q + "</li>").join("") +
    "</ul></section></div>" +
    '<section class="panel"><div class="heading"><h2>来源与原文</h2><button class="text noprint" data-action="json">' +
    icon("download") +
    '导出 JSON</button></div><div class="searchbar slim noprint">' +
    icon("search") +
    '<input id="sourceFilter" type="search" aria-label="搜索报告原文摘要" placeholder="筛选标题、摘要或来源"><small id="sourceCount" aria-live="polite"></small></div><div class="tabs">' +
    chips
      .map(
        ([id, n, c]) =>
          '<button data-tab="' + id + '">' + n + " " + c + "</button>",
      )
      .join("") +
    "</div>" +
    r.items.map(entry).join("") +
    '<div id="noentry" class="noprint">' +
    empty("暂无匹配资料", "试试其他关键词或切换分类。", "file-search") +
    "</div></section>";
  $("#sourceFilter").oninput = () =>
    filter($("[data-tab].selected")?.dataset.tab || "all");
  filter("all");
  setupDepth(r);
}
function filter(group) {
  $$("[data-tab]").forEach((b) =>
    b.classList.toggle("selected", b.dataset.tab === group),
  );
  let n = 0;
  const q = plain($("#sourceFilter").value);
  $$("#report .entry[data-group]").forEach((e) => {
    e.hidden =
      (q && !plain(e.textContent).includes(q)) ||
      !(
        group === "all" ||
        group === e.dataset.group ||
        e.dataset[group] === "true"
      );
    if (!e.hidden) n++;
  });
  $("#noentry").hidden = n > 0;
  $("#sourceCount").textContent = n + " 条";
}
function confirmBox(title, message, label, fn, danger = false) {
  show(
    "<h2>" +
      title +
      "</h2><p>" +
      message +
      '</p><div class="actions"><button class="outline" data-action="close">取消</button><button id="confirm" class="' +
      (danger ? "danger" : "primary") +
      '">' +
      label +
      "</button></div>",
  );
  $("#confirm").onclick = async () => {
    close();
    try {
      await fn();
    } catch (e) {
      toast(e.message);
    }
  };
}
$("#account").onclick = () =>
  state.owner
    ? confirmBox(
        "个人空间",
        "已登录。报告保存在当前服务器的个人数据库中。退出登录不会删除报告。",
        "退出登录",
        async () => {
          await api("logout", {});
          history.replaceState(null, "", "/");
          location.reload();
        },
      )
    : login();
const actions = {
  close,
  login: () => login(),
  back: () => go("home"),
  brief: () => openBrief(current),
  again: () =>
    search(current.name, {
      refresh: true,
      previous: current.id,
      alias: current.requestedAlias || "",
      literal: true,
    }),
  pdf: () => window.print(),
  literal: () => search(storedName, { literal: true }),
  json: () => {
    const blob = new Blob([JSON.stringify(current, null, 2)], {
      type: "application/json",
    });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = current.name + "-企鉴.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  },
  import: () =>
    ensure(() =>
      confirmBox(
        "从 Ghost Job 导入",
        "在安装了 Ghost Job 的电脑运行随附的 export_ghost.py，选择一家企业，再上传生成的 JSON 文件。只导入该公司的工商资料和搜索摘要，按本站规则重新分析。",
        "选择文件",
        () => $("#upload").click(),
      ),
    ),
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.action) actions[d.action]?.();
  if (d.choice)
    search(d.choice, {
      literal: true,
      alias: $("#alias").value.trim() || storedName,
    });
  if (d.tab) filter(d.tab);
  if (d.ref) {
    $("#sourceFilter").value = "";
    filter("all");
    const entry = $("#e" + d.ref);
    if (entry) {
      entry.scrollIntoView({ block: "center" });
      entry.querySelector("a").focus({ preventScroll: true });
    }
  }
  if (d.delete)
    confirmBox(
      "删除这份报告？",
      "只会删除所选时间的快照，其他查询不受影响。此操作无法撤销。",
      "删除报告",
      async () => {
        await api("delete/" + d.delete, {});
        await aiService.remove(d.delete);
        await refresh();
        toast("报告已删除");
      },
      true,
    );
});
$("#upload").onchange = async (e) => {
  let file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    if (file.size > 950000) throw Error("文件过大，请选择单个企业的 JSON。");
    let company = JSON.parse(await file.text());
    const r = await api("import", { company });
    await refresh();
    go("r/" + r.id);
    toast("已按原查询时间导入并重新分析");
  } catch (e) {
    toast(e instanceof SyntaxError ? "文件格式不正确。" : e.message);
  }
};
let printDetails = [];
window.addEventListener("beforeprint", () => {
  printDetails = $$("#report details:not([open])");
  printDetails.forEach((e) => (e.open = true));
});
window.addEventListener("afterprint", () =>
  printDetails.forEach((e) => (e.open = false)),
);
window.addEventListener("hashchange", route);
window.addEventListener("qijian-login-required", () => {
  aiService.cancelAssessment();
  state = { owner: false };
  rows = [];
  current = null;
  lists();
  account();
  login(route);
});
window.qijianLegacy = {
  startAssessment: aiService.startAssessment,
  previewAssessment: aiService.previewAssessment,
  cancelAssessment: aiService.cancelAssessment,
  api,
  search,
  route,
  refresh,
  render,
  openBrief,
  login,
  getState: () => ({ ...state }),
};
(async () => {
  try {
    state = await api("state");
    account();
    await refresh();
    await route();
  } catch (e) {
    toast(e.message);
  }
})();
