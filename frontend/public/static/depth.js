"use strict";
let index = 0,
  view = "graph",
  sheet = "",
  topic = "股权结构",
  referenceReport = null,
  chartPage = [0, 0],
  linkedHistory = [];
const selected = () => current.depth?.[index];
const nodes = () => current.depth || [];

const plain = (x) =>
  String(x || "")
    .normalize("NFKC")
    .replace(/\s+/g, "")
    .toLowerCase();
function indexFor(target) {
  if (!target) return -1;
  return nodes().findIndex(
    (n) =>
      plain(n.name) === plain(target) || n.code === target || n.via === target,
  );
}
function setupDepth(r) {
  index = 0;
  view = "graph";
  chartPage = [0, 0];
  referenceReport = null;
  sheet = "";
  topic =
    Object.keys(r.depth?.[0]?.themes || {}).find(
      (k) => r.depth[0].themes[k].items.length,
    ) || "股权结构";
  const box = document.createElement("section");
  box.id = "deep";
  $("#report .tools").after(box);
  const base = document.createElement("div");
  base.id = "basic";
  while (box.nextElementSibling) base.append(box.nextElementSibling);
  $("#report").append(base);
  const controls = document.createElement("div");
  controls.id = "reportNav";
  controls.innerHTML = `${r.audit ? '<button data-view="risk">风险与曝光</button>' : ""}<button data-view="basic">企业档案</button><button data-view="graph">股权穿透</button><button data-view="data">经营与风险</button><button data-view="theme">专题检索</button><button data-view="links">查两企关系</button><button data-view="diff">快照对比</button>`;
  box.before(controls);
  view = r.audit ? "risk" : r.depth?.length ? "graph" : "basic";
  displayDepth();
}
function orderPath(i) {
  let a = [];
  while (Number.isInteger(i) && nodes()[i] && !a.includes(i)) {
    a.unshift(i);
    i = nodes()[i].parent;
  }
  return a;
}
function pathBar() {
  if (nodes().length < 2) return "";
  const path = orderPath(index);
  return `<div class="pathbar">${path.map((i) => `<button type="button" data-index="${i}" ${i === index ? 'aria-current="true"' : ""}>${esc(nodes()[i].name)}</button>`).join(icon("chevron-right"))}
 ${
   nodes().length > 1
     ? `<select id="switchNode" aria-label="已查企业">${nodes()
         .map(
           (n, i) =>
             `<option value="${i}" ${i === index ? "selected" : ""}>${i === index ? "当前 · " : ""}${esc(n.name)}</option>`,
         )
         .join("")}</select>`
     : ""
 }</div>`;
}
function displayDepth() {
  if (!$("#deep")) return;
  const basic = view === "basic";
  $("#basic").hidden = !basic;
  $("#deep").hidden = basic;
  $$("#reportNav button").forEach((b) =>
    b.classList.toggle("active", b.dataset.view === view),
  );
  if (basic) return;
  if (view === "risk") {
    renderRisk(current);
    return;
  }
  if (view === "diff") {
    $("#deep").innerHTML =
      '<section class="panel"><h2>' +
      esc(current.name) +
      '</h2><div id="subview"></div></section>';
    showDiff();
    return;
  }
  const n = selected();
  if (!n) {
    $("#deep").innerHTML =
      `<div class="panel deepOpening"><span class="tile">${icon("building-skyscraper")}</span><h2>${esc(current.name)}</h2><p>按企业名称查询公开持股、参控股与经营披露。普通企业也可继续按专题检索。</p><button class="primary" data-investigate="start">加载公开资料</button></div>`;
    return;
  }
  const meta = `<div class="deepTitle"><div><h1>${esc(n.name)}</h1><div class="meta"><span>${n.code ? "A 股 · " + esc(n.code) : "企业公开资料"}</span><span>${stamp(n.ts)} 获取</span><span>${Object.keys(n.tables).length} 组结构化资料</span></div></div></div>`;
  $("#deep").innerHTML =
    pathBar() +
    `<section class="panel mainInvest">${meta}<div id="subview"></div><div class="scopeLine">${n.missing.length ? "未取得完整数据的来源或专题：" + esc(n.missing.join("、")) + "。" : ""}未列出不代表不存在。持股、任职和处罚请按各自披露日期核对。</div></section>`;
  const side = $("#switchNode");
  if (side) side.onchange = () => switchNode(+side.value);
  if (view === "graph") graph(n);
  if (view === "data") showTables(n);
  if (view === "theme") showTopics(n);

  if (view === "links") showLinks(n);
}
async function loadDepth(body) {
  const r = current;
  const loading =
    body.op === "theme" ? "正在检索" + body.label : "正在核对企业关系";
  busy(loading, "按企业全称、证券代码与披露日期整理来源");
  try {
    const result = await api("depth/" + r.id, { ...body, pos: index });
    if (current !== r || location.hash !== "#r/" + r.id) return;
    r.depth = result.nodes;
    if (body.op === "expand") {
      const i = indexFor(body.target);
      if (i >= 0) {
        switchNode(i);
        return;
      }
    }
    displayDepth();
  } catch (e) {
    toast(e.message);
  } finally {
    busy();
  }
}
function switchNode(pos) {
  if (!nodes()[pos]) return;
  index = pos;
  view = "graph";
  chartPage = [0, 0];
  sheet = "";
  topic = "股权结构";
  displayDepth();
  $("#reportNav").scrollIntoView({ block: "start" });
}
function memberTitle(m) {
  const i = indexFor(m.target);
  const name = esc(m.name);
  return m.target
    ? `<button class="target" data-expand="${esc(m.target)}" title="${name}">${name}${icon(i >= 0 ? "circle-check" : "chevron-right")}</button>`
    : `<strong title="${name}">${name}</strong>`;
}
function nodeCard(m) {
  return `<div class="entity"><div class="who">${memberTitle(m)}</div><div class="tagline"><span>${esc(m.role)}</span><b>${esc(m.ratio)}</b></div>${m.date ? `<small>${esc(m.date)}</small>` : ""}</div>`;
}
function branch(members, side) {
  const p = chartPage[side],
    arr = members.slice(p * 4, p * 4 + 4);
  return `<div class="branch b${side}"><div class="branchHead"><b>${side ? "投资及下级企业" : "股东与上级企业"} <em>${members.length}</em></b>${members.length > 4 ? `<div class="turn noprint"><button data-switch="${side}" data-step="-1" aria-label="上一组" ${p ? "" : "disabled"}>${icon("chevron-left")}</button>${p + 1}/${Math.ceil(members.length / 4)}<button data-switch="${side}" data-step="1" aria-label="下一组" ${(p + 1) * 4 >= members.length ? "disabled" : ""}>${icon("chevron-right")}</button></div>` : ""}</div><div class="branchItems">${arr.map(nodeCard).join("") || `<div class="unavailable">暂缺可展示的关系<button class="text" data-topic="${side ? "投资与分支" : "股权结构"}">查找相关资料</button></div>`}</div></div>`;
}
function controlPanel(n) {
  const t = n.tables["控制路径"];
  if (!t) return "";
  let end = n.name,
    nodesSeen = new Set([plain(end)]),
    product = 1;
  const seq = [];
  for (let i = 0; i < 18; i++) {
    const next = t.rows.filter((row) => plain(row[1]) === plain(end));
    if (next.length !== 1 || nodesSeen.has(plain(next[0][0]))) break;
    const [a, b, p] = next[0];
    nodesSeen.add(plain(a));
    seq.unshift([a, p]);
    product *= Number.parseFloat(p) / 100;
    end = a;
  }
  if (!seq.length) return "";
  const prefix = seq
    .map(
      ([a, p]) =>
        `<span class="actor">${esc(a)}</span><span class="percent">${esc(p)} <b>→</b></span>`,
    )
    .join("");
  return `<div class="trace"><div class="traceLabel">已披露的控制路径 ${ext(t.url, "查看来源" + icon("external-link"))}</div><div class="traceRow">${prefix}<span class="actor">${esc(n.name)}</span></div>${seq.length > 1 ? `<small>这条路径按比例相乘约为 ${(product * 100).toFixed(4).replace(/0+$/, "").replace(/\.$/, "")}% ，仅表示该路径的间接比例，不能替代表决权或最终受益权认定。</small>` : ""}</div>`;
}
function publishedCounts(n, section) {
  const groups = {
    股权结构: ["股东信息", "股权冻结", "股权出质", "主要人员"],
    投资与分支: ["对外投资", "分支机构"],
    工商变更: ["变更记录", "企业年报"],
    诉讼执行: [
      "司法案件",
      "开庭公告",
      "裁判文书",
      "限制消费令",
      "终本案件",
      "被执行人",
      "失信被执行人",
    ],
    监管与税务: [
      "行政处罚",
      "税务非正常户",
      "经营异常",
      "欠税公告",
      "严重违法",
      "环保处罚",
    ],
    劳动争议: ["劳动仲裁"],
    融资与经营: ["破产案件"],
    知识产权: ["商标信息", "专利信息", "知识产权"],
    产品资质: ["行政许可"],
    招标采购: ["招投标"],
  };
  return (n.tables["公开栏目统计"]?.rows || [])
    .filter(([k, v]) => groups[section]?.includes(k) && Number(v) > 0)
    .map(([k, v]) => k + " " + v + " 条")
    .join(" · ");
}
function countNote(n, section) {
  const line = publishedCounts(n, section);
  if (!line) return "";
  const t = n.tables["公开栏目统计"];
  return (
    '<div class="scopeLine"><strong>' +
    esc(line) +
    "</strong>　" +
    ext(t.url, esc(t.source)) +
    "<br>这是来源页面的栏目统计，可能重叠。下方仅列出取得明细的记录。</div>"
  );
}
function graph(n) {
  const labels = [
    ["owners", "股东与上级企业"],
    ["investments", "投资及下级企业"],
    ["control", "披露的实控人"],
    ["staff", "主要人员"],
  ];
  $("#subview").innerHTML =
    countNote(n, "股权结构") +
    countNote(n, "投资与分支") +
    (!n.owners.length && !n.investments.length && !n.control.length
      ? '<p class="scopeLine">未取得可归属的股东、控制人或投资披露。产品、合作与同名关系不计作持股。</p>'
      : "") +
    controlPanel(n) +
    `<div class="network">${branch(n.owners, 0)}<div class="hub"><div class="coreNode">${icon("building-skyscraper")}<strong>${esc(n.name)}</strong>${n.control.length ? `<small>实控人 · ${esc(n.control.map((x) => x.name).join("、"))}</small>` : "<small>暂未取得实控人披露</small>"}</div><div class="hubHint">选中带有 › 的企业继续查<br>已查企业可直接切换</div></div>${branch(n.investments, 1)}</div>
 <div class="graphFoot">并表关系仅表示会计合并范围，不等同于直接持股。孙公司、历史持仓和分支机构不表示当前直接持股。路径导航记录查阅顺序。</div>
 <div class="relChips tabs">${labels.map(([k, v]) => `<button data-rel="${k}">${v} ${n[k].length ? n[k].length + " 条明细" : "暂无明细"}</button>`).join("")}</div><div id="relTable"></div>`;
  relations(labels.find(([k]) => n[k].length)?.[0] || "owners");
}
function relations(k) {
  const group = selected()[k];
  $$(".relChips button").forEach((b) =>
    b.classList.toggle("selected", b.dataset.rel === k),
  );
  $("#relTable").innerHTML = group.length
    ? `<div class="tableBox"><table><thead><tr><th>名称</th><th>披露关系</th><th>比例</th><th>报告或公告日</th><th>来源</th></tr></thead><tbody>${group.map((m) => `<tr><td>${memberTitle(m)}</td><td>${esc(m.role)}</td><td>${esc(m.ratio || "—")}</td><td>${esc(m.date || "—")}</td><td>${m.src ? ext(m.src, "原文") : "—"}</td></tr>`).join("")}</tbody></table></div>`
    : empty(
        "暂无对应资料",
        "已取得的公开资料中未找到明确的关联关系。",
        "file-search",
      );
}
function showTables(n) {
  const keys = Object.keys(n.tables);
  if (!keys.length) {
    $("#subview").innerHTML =
      empty(
        "暂无结构化披露",
        "非上市企业可通过专题检索寻找公开证据。",
        "file-search",
      ) + '<button class="outline" data-view="theme">查看专题</button>';
    return;
  }
  if (!keys.includes(sheet))
    sheet = keys.includes("公司档案") ? "公司档案" : keys[0];
  $("#subview").innerHTML =
    `<div class="sheetMenu tabs">${keys.map((k) => `<button data-sheet="${esc(k)}" class="${sheet === k ? "selected" : ""}">${esc(k)} ${n.tables[k].rows.length}</button>`).join("")}</div><div class="filterRow"><h3>${esc(sheet)}</h3><input id="rowFilter" type="search" placeholder="筛选本表内容" aria-label="筛选本表内容"><button class="outline noprint" data-investigate="csv">${icon("download")} CSV</button></div><div id="dataTable"></div>`;
  $("#rowFilter").oninput = () => dataTable(n);
  dataTable(n);
}
function filtered(t) {
  return t.rows.filter((row) =>
    plain(row.join(" ")).includes(plain($("#rowFilter").value)),
  );
}
function dataTable(n) {
  const t = n.tables[sheet],
    found = filtered(t);
  $("#dataTable").innerHTML =
    `<div class="tableInfo">${ext(t.url, esc(t.source) + icon("external-link"))}<span>显示 ${found.length} / ${t.rows.length} 条</span>${esc(t.note)}</div><div class="tableBox"><table><thead><tr>${t.cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${found.map((row) => `<tr>${row.map((v, i) => `<td>${i === 3 && sheet.startsWith("公开资料 · ") && /^https?:\/\//i.test(v) ? ext(v, "原文" + icon("external-link")) : i === 3 && sheet === "公告时间线" && String(v).startsWith("https://static.cninfo.com.cn/") ? ext(v, "PDF" + icon("external-link")) : esc(v === "" || v == null ? "—" : v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function csv() {
  const t = selected().tables[sheet];
  const val = (x) => {
    let v = String(x ?? "");
    if (/^\s*[=+@\-]/.test(v) && !/^[-+]?\d+(\.\d+)?%?$/.test(v)) v = "'" + v;
    return '"' + v.replaceAll('"', '""') + '"';
  };
  const text = [t.cols, ...filtered(t)]
    .map((row) => row.map(val).join(","))
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" }),
  );
  a.download = selected().name + "-" + sheet + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function showTopics(n) {
  const item = n.themes[topic];
  const fallback =
    '<p class="scopeLine">此专题的部分来源未返回可读结果，其他渠道已保留。</p>';
  $("#subview").innerHTML =
    `<div class="sheetMenu tabs">${Array.from(
      new Set([...Object.keys(n.themes), ...(state.themes || [])]),
    )
      .map(
        (k) =>
          `<button data-topic="${esc(k)}" class="${k === topic ? "selected" : ""}">${esc(k)}${n.themes[k]?.items.length ? " " + n.themes[k].items.length : publishedCounts(n, k) ? " · 仅统计" : ""}</button>`,
      )
      .join(
        "",
      )}</div><div class="filterRow"><h3>${esc(topic)}</h3>${item ? `<small>${stamp(item.ts)} · 已自动汇集公开资料</small>` : `<button class="primary" data-investigate="theme">${icon("search")}检索此专题</button>`}</div>` +
    countNote(n, topic) +
    (item?.limited ? fallback : "") +
    (!item
      ? `<p>此关联企业或旧快照未包含该专题。</p>`
      : item.items.length
        ? item.items
            .map(
              (h) =>
                `<div class="entry">${ext(h.href, esc(h.title) + icon("external-link"))}<p>${esc(h.body)}</p><div class="meta">${esc(h.engine)} · ${esc(h.host)} · ${esc(h.kind)}</div></div>`,
            )
            .join("")
        : item.limited
          ? ""
          : empty(
              "未找到匹配的公开摘要",
              "已完成此专题的公开检索，当前返回范围内无匹配。",
            ));
}
function compare(a, b) {
  const groups = [];
  const add = (k, v, w) => {
    if (v && w && plain(v) !== plain(w)) groups.push([k, v, w]);
  };
  const older = a.depth?.[0],
    newer = b.depth?.[0];
  const fields = (r) => ({
    ...Object.fromEntries(
      Object.entries(r.fields || {}).map(([k, o]) => [k, o.value]),
    ),
    ...r.profile.fields,
  });
  const af = fields(a),
    bf = fields(b);
  for (const k of Object.keys(af)) add(k, af[k], bf[k]);
  add("核验提示", a.assessment.level, b.assessment.level);
  if (a.audit && b.audit) {
    add("品牌或曾用名", a.alias || "未补充", b.alias || "未补充");
    add(
      "可读取的检索组",
      a.searched + "/" + a.total,
      b.searched + "/" + b.total,
    );
    const leads = (report) =>
      new Map(
        report.items
          .filter((h) => h.tags?.length)
          .map((h) => [plain(h.title), h]),
      );
    const before = leads(a),
      after = leads(b);
    for (const [key, h] of after)
      if (!before.has(key))
        groups.push([
          h.exact ? "新增全称线索" : "新增待确认线索",
          "上次未匹配",
          h.title,
        ]);
    for (const [key, h] of before)
      if (!after.has(key)) groups.push(["本次未匹配", h.title, "需回看原文"]);
  }
  if (older && newer) {
    add(
      "实控人",
      older.control
        .map((x) => x.name)
        .sort()
        .join("、"),
      newer.control
        .map((x) => x.name)
        .sort()
        .join("、"),
    );
    for (const key of [
      "股东名册",
      "参控股企业",
      "登记股东",
      "管理层",
      "GLEIF 并表关系",
    ]) {
      const t = older.tables[key],
        u = newer.tables[key];
      if (!t || !u) continue;
      const list = (v) =>
        new Map(
          v.rows.map((row) => [
            row[0],
            row[key === "参控股企业" || key === "登记股东" ? 2 : 1] || "未标明",
          ]),
        );
      const x = list(t),
        y = list(u);
      for (const name of new Set([...x.keys(), ...y.keys()]))
        add(
          key + " · " + name,
          x.get(name) || "本次未列出",
          y.get(name) || "本次未列出",
        );
    }
  }
  return groups;
}
function showDiff() {
  linkedHistory = rows.filter(
    (r) => r.id !== current.id && plain(r.name) === plain(current.name),
  );
  $("#subview").innerHTML =
    `<p class="scopeLine">对比原始查询主体 ${esc(current.name)} 的两份快照。新增线索指本次首次搜到的标题，可能是旧闻。未再搜到不代表记录已解除。工商及持股信息仅对比两期都有的字段。</p>` +
    (!linkedHistory.length
      ? empty(
          "还没有第二份同名报告",
          "使用顶部“重新查询”保存新快照，再比较两次变化。",
          "history",
        )
      : `<div class="filterRow"><select id="compareWith" aria-label="选择对比快照">${linkedHistory.map((r, i) => `<option value="${i}">${stamp(r.ts)} · ${esc(r.level)} · ${r.count} 条资料</option>`).join("")}</select><button class="outline" data-investigate="compare">比较记录</button></div><div id="diffResult"></div>`);
}
async function runDiff() {
  const selectedRecord = linkedHistory[+$("#compareWith").value];
  try {
    referenceReport = await api("report/" + selectedRecord.id);
    const container = $("#diffResult");
    if (!container) return;
    const [a, b] = [referenceReport, current].sort((x, y) => x.ts - y.ts);
    const rows = compare(a, b);
    container.innerHTML = rows.length
      ? `<div class="tableBox"><table><thead><tr><th>变化项</th><th>${stamp(a.ts)}</th><th>${stamp(b.ts)}</th></tr></thead><tbody>${rows.map((row) => `<tr>${row.map((x) => `<td>${esc(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
      : empty(
          "可比较字段未见差异",
          "两份报告的数据范围可能不同，建议同时查阅原文。",
        );
  } catch (e) {
    toast(e.message);
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.view) {
    view = d.view;
    displayDepth();
    if (!["basic", "risk", "diff"].includes(view) && !nodes().length)
      loadDepth({ op: "start" });
    return;
  }
  if (d.investigate) {
    if (d.investigate === "start") loadDepth({ op: "start" });

    if (d.investigate === "theme") loadDepth({ op: "theme", label: topic });
    if (d.investigate === "compare") runDiff();
    if (d.investigate === "csv") csv();
    if (d.investigate === "link") runLinks();
    return;
  }
  if (d.index !== undefined) switchNode(+d.index);
  if (d.expand) {
    const existing = indexFor(d.expand);
    if (existing >= 0) switchNode(existing);
    else loadDepth({ op: "expand", target: d.expand });
  }
  if (d.switch !== undefined) {
    chartPage[+d.switch] += +d.step;
    graph(selected());
  }
  if (d.rel) relations(d.rel);
  if (d.sheet) {
    sheet = d.sheet;
    showTables(selected());
  }
  if (d.topic) {
    topic = d.topic;
    view = "theme";
    displayDepth();
  }
});

let comparisonOptions = [];
function showLinks(n) {
  const options = new Map();
  for (const [i, o] of nodes().entries())
    if (i !== index) options.set(plain(o.name), { name: o.name, node: o });
  for (const r of rows)
    if (plain(r.name) !== plain(n.name) && !options.has(plain(r.name)))
      options.set(plain(r.name), r);
  comparisonOptions = [...options.values()];
  $("#subview").innerHTML =
    `<p class="scopeLine">从本报告已展开的企业和历史报告中选择第二家。只比对已获取的关系，未匹配不代表没有关联。</p>` +
    (comparisonOptions.length
      ? `<div class="filterRow"><select id="pairs" aria-label="选择另一家企业">${comparisonOptions.map((o, i) => `<option value="${i}">${esc(o.name)} · ${o.node ? "本报告" : stamp(o.ts)}</option>`).join("")}</select><button class="primary" data-investigate="link">${icon("link")} 查找关联</button></div><div id="linkResult"></div>`
      : empty(
          "先查询另一家企业",
          "可在股权穿透中展开关联企业，或在首页新查一份深度报告。",
          "link",
        ));
}
function relationshipPath(a, b, group) {
  const adj = new Map(),
    codes = new Map(group.filter((x) => x.code).map((x) => [x.code, x.name]));
  function bind(x, y, edge) {
    const u = plain(x),
      v = plain(y);
    if (!adj.has(u)) adj.set(u, []);
    adj.get(u).push({ v, edge });
  }
  for (const org of group) {
    for (const k of ["owners", "control", "investments"])
      for (const m of org[k]) {
        if (!m.target || m.role.includes("待核")) continue;
        const other = codes.get(m.target) || m.target;
        const [src, dest] =
          k === "investments" ? [org.name, other] : [other, org.name];
        const edge = { src, dest, m };
        bind(src, dest, edge);
        bind(dest, src, edge);
      }
  }
  const q = [{ v: plain(a.name), path: [] }],
    visited = new Set([plain(a.name)]);
  for (const { v, path } of q) {
    if (path.length >= 18) continue;
    for (const next of adj.get(v) || []) {
      if (visited.has(next.v)) continue;
      const steps = [...path, next.edge];
      if (next.v === plain(b.name)) return steps;
      visited.add(next.v);
      q.push({ v: next.v, path: steps });
    }
  }
  return [];
}
async function runLinks() {
  const a = selected(),
    candidate = comparisonOptions[+$("#pairs").value];
  if (!candidate) return;
  try {
    const report = candidate.node
      ? current
      : await api("report/" + candidate.id);
    const b = candidate.node || report.depth?.[0],
      out = $("#linkResult");
    if (!out) return;
    if (!b) {
      out.innerHTML = empty(
        "另一份报告仅有基础信息",
        "请在该报告中先加载股权穿透资料。",
      );
      return;
    }
    const path = relationshipPath(a, b, [
      ...nodes(),
      ...(report === current ? [] : report.depth),
    ]);
    const list = (x) =>
      ["staff", "owners", "control", "investments"].flatMap((k) =>
        x[k].filter((m) => !m.role.includes("待核")),
      );
    const left = list(a),
      right = list(b),
      shared = [];
    for (const x of left) {
      if (
        x.name.length < 2 ||
        ["无实际控制人", "无控股股东", "无", "不适用", "--", "暂无"].includes(
          x.name,
        )
      )
        continue;
      const y = right.find((y) => plain(y.name) === plain(x.name));
      if (y && !shared.some((z) => z[0] === x.name))
        shared.push([x.name, x, y]);
    }
    const cite = (m) =>
      m.src
        ? ext(
            m.src,
            esc([m.role, m.ratio, m.date].filter(Boolean).join(" · ")) +
              icon("external-link"),
          )
        : esc(m.role);
    out.innerHTML =
      `<div class="trace"><b>${esc(a.name)}</b> 与 <b>${esc(b.name)}</b><p>两份资料取自 ${stamp(a.ts)} 和 ${stamp(b.ts)}。以下按数据源的原始方向展示，包含历史关系，不代表现在存在共同控制。</p></div><h3 class="spacer">企业关联路径</h3>` +
      (path.length
        ? `<ul class="points">${path.map((e) => `<li>${esc(e.src)} → ${esc(e.dest)}　${cite(e.m)}</li>`).join("")}</ul>`
        : empty(
            "没有找到可连接的企业路径",
            "可先展开更多股东或参控股企业再比较。",
            "link",
          )) +
      `<h3 class="spacer">共同名称与任职线索 · ${shared.length}</h3><p class="scopeLine">只做同名匹配。同名自然人不能认定为同一人，托管机构同时持股也不能说明两家公司属于同一集团。</p>` +
      (shared.length
        ? `<div class="tableBox"><table><thead><tr><th>相同名称</th><th>${esc(a.name)}</th><th>${esc(b.name)}</th></tr></thead><tbody>${shared.map(([name, x, y]) => `<tr><td>${esc(name)}</td><td>${cite(x)}</td><td>${cite(y)}</td></tr>`).join("")}</tbody></table></div>`
        : "");
  } catch (e) {
    toast(e.message);
  }
}
