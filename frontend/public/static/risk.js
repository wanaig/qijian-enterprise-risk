"use strict";

function reportedFieldCount(r) {
  const keys = new Set(Object.keys(r.profile?.fields || {}));
  for (const [key, field] of Object.entries(r.fields || {})) {
    if (field.value && r.items.some(item => item.exact && item.id === field.ref)) keys.add(key);
  }
  return keys.size;
}
function autoPanel(r) {
  const d = r.digest,
    idx = r.audit.filter((x) => x.label.endsWith("网页索引")),
    topics = r.audit.filter((x) => x.label.startsWith("专题 · ")),
    unavailable = r.audit.filter((x) => !x.ok);
  const metrics = [
    ["去重后资料", r.items.length + " 条"],
    ["企业全称匹配", r.assessment.exact + " 条"],
    ["有匹配的专题", topics.filter(x => x.ok && x.count > 0).length + " / " + topics.length + " 项"],
    ["企业资料字段", reportedFieldCount(r) + " 项"],
    ["企业资料表", Object.keys(r.depth?.[0]?.tables || {}).length + " 组"],
    ...(r.depth?.[0]?.staff?.length ? [["主要人员", r.depth[0].staff.length + " 名"]] : []),
  ];
  return `<aside class="panel autoPanel"><h2>调查概况</h2>
 ${metrics.map(([k, v]) => `<div class="autoMetric"><span>${k}</span><b>${v}</b></div>`).join("")}
 ${
   r.autoQuery
     ? `<h3>本次资料来源</h3>${Object.entries(
         r.items.reduce((out, h) => {
           const origin = h.origin || "自动检索";
           out[origin] = (out[origin] || 0) + 1;
           return out;
         }, {}),
       )
         .map(
           ([type, n]) =>
             `<div class="autoMetric"><span>${esc(type)}</span><b>${n} 条</b></div>`,
         )
         .join("")}<p>相同原文和案号会合并。记录条数不代表风险事件数。</p>`
     : ""
 }
 <h3>企业画像</h3><p>${d.profile.length ? d.profile.map(esc).join("，") + "。" : "本次未取得可确认的登记、股权或经营数据。"}</p>
 ${
   r.depth?.[0]?.owners?.length
     ? "<h3>股东与上级企业</h3>" +
       r.depth[0].owners
         .slice(0, 6)
         .map(
           (o) =>
             `<div class="autoMetric"><span>${o.src ? ext(o.src, esc(o.name)) : esc(o.name)}<br><small>${esc(o.role)}</small></span><b>${esc(o.ratio || "—")}</b></div>`,
         )
         .join("")
     : ""
 }
 ${r.archiveDate ? `<h3>资料时点</h3><p>含 ${esc(r.archiveDate)} 保存的公开资料。标为存档或摘录的内容仅反映采集时的情况。重新查询会同步检索可访问的新资料。</p>` : ""}
 ${
   r.publicCounts
     ? "<h3>公开栏目统计</h3>" +
       Object.entries(r.publicCounts)
         .map(
           ([k, n]) =>
             `<div class="autoMetric"><span>${esc(k)}</span><b>${esc(n)}</b></div>`,
         )
         .join("") +
       "<p>同一案件可能出现在多个栏目。没有明细的统计不计入案件合计。</p>"
     : ""
 }
 <h3>数据覆盖</h3><p>${r.searched} / ${r.total} 组检索返回可读结果。${idx.length ? `其中按 ${idx.length} 个平台的域名搜索了公开网页，仅覆盖已被收录的页面。` : r.freshOnly ? "仅统计本次可读取的公开资料。" : "本报告来自旧快照，仅汇总当时已保存的资料。"}</p>
 ${unavailable.length || d.missing.length ? `<details><summary>未获取的资料</summary><p>${[...unavailable.map((x) => x.label + "（" + x.status + "）"), ...d.missing].map(esc).join("、")}</p></details>` : ""}
 <p class="footNote">受限、未公开或未收录的信息可能遗漏，无匹配记录不代表没有风险。</p></aside>`;
}
function sourceNotice(r) {
  const limited = (r.audit || []).filter(x => !x.ok && /^(工商公开页|Yahoo! JAPAN · 企业全称|百度|360 搜索|搜狗 · 企业全称)$/.test(x.label));
  if (!limited.length) return "";
  return "<p class=footNote><b>部分来源未读到</b>　" + limited.slice(0, 3).map(x => esc(x.label + "（" + x.status + "）")).join("、") + (limited.length > 3 ? "等 " + limited.length + " 组" : "") + "。未检出不能排除风险。</p>";
}
function autoSummary(r) {
  const d = r.digest,
    a = r.assessment;
  const ref = (id) => {
    const h = r.items.find((x) => x.id === id);
    return h
      ? ext(h.href, "来源 " + id + icon("external-link"), "digestRef")
      : "";
  };
  return `<div class="digest ${["有执行记录", "登记状态异常", "有监管披露", "有历史公示", "主体信息冲突"].includes(a.level) ? "attention" : ""}">
 <div><h2>${icon("file-analytics")}${r.archiveDate ? "历史报告 · 含人工整理资料" : r.autoQuery ? "自动调查总结 · 按企业名称检索" : "历史资料总结"}</h2>
 <p>${esc(a.summary)} ${ref(d.summaryRef)}</p>
 ${(r.moduleFacts || []).slice(0, 4).map(f => `<p><b>${esc(f.label)}</b>　${esc(f.value)} ${f.href ? ext(f.href,"来源","digestRef") : ""}</p>`).join("")}
 ${sourceNotice(r)}
 ${d.facts
   .filter((f) => f.id !== d.summaryRef)
   .map((f) => `<p><b>${esc(f.category)}</b>　${esc(f.text)} ${ref(f.id)}</p>`)
   .join("")}
 ${
   r.items.some((h) => h.caseNo)
     ? `<div class="caseGrid">${r.items
         .filter((h) => h.caseNo)
         .map(
           (h) =>
             `<div><b>${esc(h.caseNo)}</b> ${ref(h.id)}<br>${esc(h.body)}</div>`,
         )
         .join("")}</div>`
     : ""
 }
 ${r.postSummary ? "<p><b>网络反馈</b>　" + esc(r.postSummary) + "</p>" : ""}
 <p class="jobBrief"><b>求职判断</b>　${esc(d.job)}</p></div></div>`;
}

function renderRisk(r) {
  const all = r.items.filter((h) => h.tags?.length);
  const a = r.assessment;
  const byTopic = r.digest.dimensions.map((x) => x.name);
  const f = r.profile?.fields || {};
  const summary = ["登记状态", "统一社会信用代码", "注册资本", "成立日期"]
    .filter((k) => f[k])
    .map((k) => `<span>${k} ${esc(f[k])}</span>`)
    .join("");
  $("#deep").innerHTML =
    `<section class="panel riskHead"><div class="heading"><h1>${esc(r.name)}</h1>${pill(a.level)}</div>
 <div class="meta"><span>${stamp(r.ts)} 查询</span>${r.alias ? `<span>${r.inferredAlias ? "自动补查" : "补查名称"} · ${esc(r.alias)}</span>` : ""}${summary}<button class="text noprint" data-view="basic">查看企业档案 ${icon("chevron-right")}</button></div>
 ${autoSummary(r)}
 </section>
 <div class="riskGrid"><div class="primaryCol"><section class="panel">
 <div class="heading"><h2>风险线索</h2><small>一个来源可涉及多个分类</small></div>
 <div class="topicGrid">${["全部", ...byTopic].map((v, i) => `<button data-risk="${i}" aria-pressed="${!i}">${v}<b>${i ? all.filter((h) => h.tags.includes(v)).length : all.length}</b></button>`).join("")}</div>
 <div id="risks"></div>
 </section>
 <section class="panel"><details class="reach" ${!all.length ? "open" : ""}><summary>检索覆盖 <span>${r.searched} / ${r.total} 组可读取</span></summary><p>网页索引通过搜索引擎按企业全称和来源域名筛选，无法读取登录或验证码后的数据库。${r.freshOnly ? "本次查询未使用历史报告补数。" : ""}法院破产网仅检查首页，搜索和新闻仅检查返回的部分结果。匹配数按各组分别统计，跨组会重复。</p><div class="coverageRows">${r.audit.map((x) => `<div><span>${esc(x.label)}</span><small class="${x.ok ? "" : "unavailable"}">${esc(x.status)}${x.count ? " · " + x.count : ""}</small></div>`).join("")}</div></details></section>
 <section class="panel notes"><div class="heading"><h2>个人备注</h2><button class="outline noprint" id="addNote">添加记录</button></div><div id="notesList"></div></section>
 </div>${autoPanel(r)}</div>`;
  function showRisks(i) {
    const chosen = byTopic[i - 1],
      list = chosen ? all.filter((h) => h.tags.includes(chosen)) : all;
    $$("[data-risk]").forEach((b) =>
      b.setAttribute(
        "aria-pressed",
        Number(b.dataset.risk) === i ? "true" : "false",
      ),
    );
    const group = (title, rows) =>
      rows.length
        ? `<h3 class="groupTitle">${title} <span>${rows.length}</span></h3>` +
          rows
            .map(
              (h) =>
                `<article class="entry">${ext(h.href, esc(h.title) + icon("external-link"))}<p>${esc(h.body)}</p>${(h.also || []).map((url) => ext(url, "同文其他来源")).join(" ")}<div class="tags">${h.origin ? `<span>${esc(h.origin)}</span>` : ""}<span class="tag ${h.bulletin ? "mid" : ""}">${esc(h.context)}</span><span>${esc(h.engine)} · ${esc(h.host)}</span></div></article>`,
            )
            .join("")
        : "";
    $("#risks").innerHTML =
      (r.registrationAlert
        ? `<p class="regWarn">公开页登记状态为“${esc(r.registrationAlert)}”，请先核实企业能否正常签约。</p>`
        : "") +
      (list.length
        ? group(
            "政府历史公示",
            list.filter((h) => h.bulletin),
          ) +
          group(
            "全称相关资料",
            list.filter((h) => h.exact && !h.bulletin && !h.indirect),
          ) +
          group(
            "留言、处理进展与未明确责任的资料",
            list.filter((h) => h.exact && h.indirect),
          ) +
          group(
            "简称或关联主体 · 不计入企业结论",
            list.filter((h) => !h.exact),
          )
        : `<div class="noRisk">${icon("file-search")}<b>可读资料中未匹配到${chosen ? esc(chosen) : "相关"}线索</b><p>记录可能未公开、未被收录或未使用企业全称。未取得的来源已列入调查概况。</p></div>`);
  }
  showRisks(0);
  $$("[data-risk]").forEach(
    (b) => (b.onclick = () => showRisks(+b.dataset.risk)),
  );
  function listNotes() {
    $("#notesList").innerHTML =
      (r.notes || [])
        .map(
          (n) =>
            `<article class="entry"><p>${esc(n.text)}</p><div class="meta"><span>${stamp(n.ts)}</span>${n.url ? ext(n.url, "查看原文" + icon("external-link")) : ""}<button class="text noprint" data-remove-note="${esc(n.id)}">删除</button></div></article>`,
        )
        .join("") || "<p>可选，仅保存在本次查询中。</p>";
    $$("[data-remove-note]").forEach(
      (b) =>
        (b.onclick = () =>
          confirmBox(
            "删除这条核验记录？",
            "删除后无法恢复。",
            "删除",
            () => saveNote({ remove: b.dataset.removeNote }),
            true,
          )),
    );
  }
  async function saveNote(body) {
    try {
      const res = await api("notes/" + r.id, body);
      r.notes = res.notes;
      if (current === r && $("#notesList")) listNotes();
      close();
      toast("个人备注已更新");
    } catch (e) {
      const el = $("#noteError");
      if (el) el.textContent = e.message;
      else toast(e.message);
    }
  }
  listNotes();
  $("#addNote").onclick = () => {
    show(
      `<h2>添加核验记录</h2><p>${esc(r.name)}</p><form id="manualForm"><textarea aria-label="核验记录" rows="5" minlength="2" maxlength="1200" required placeholder="记录平台、事项、日期和处理结果"></textarea><input type="url" aria-label="原文链接" placeholder="https:// 原文链接（选填）" maxlength="1800"><p id="noteError" role="alert"></p><button class="primary">保存到这份快照</button></form>`,
    );
    $("#manualForm").onsubmit = async (e) => {
      e.preventDefault();
      const btn = $("#manualForm button");
      btn.disabled = true;
      await saveNote({
        text: $("#manualForm textarea").value,
        url: $("#manualForm input").value,
      });
      btn.disabled = false;
    };
  };
}
