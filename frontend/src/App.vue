<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from "vue";
import { createSearch, getSearch } from "./api";
import type { Report } from "./types";

type Assessment = { status: string; summary?: string };
declare global {
  interface Window {
    qijianLegacy: {
      search: (name: string) => Promise<void>;
      startAssessment: (id: string, update: (state: Assessment) => void) => void;
      previewAssessment: (report: Report) => void;
      cancelAssessment: () => void;
    };
    runSearch: typeof runSearch;
  }
}
const query = ref("");
const alias = ref("");
const ready = ref(false);
const running = ref(false);
const activeName = ref("");
const progress = ref(0);
const elapsed = ref(0);
const error = ref("");
const assessment = ref<Assessment | null>(null);
const preview = ref<Report | null>(null);
const fieldList = computed(() => Object.entries(preview.value?.profile?.fields || {}));
const phase = computed(() => {
  if (error.value) return "查询中断";
  if (progress.value >= 85) return "合并公开正文和补查证据";
  if (progress.value >= 65) return "核对平台索引和企业明细";
  if (progress.value >= 42) return "并行检索股权、司法与员工评价";
  return progress.value ? "核对工商信息与公开来源" : "正在提交查询";
});
function currentRoute() {
  const path = location.hash.slice(1);
  if (/^r\/[a-f0-9]{32}$/.test(path)) return "report";
  return ["history","ai"].includes(path) ? path : "home";
}
const route = ref(currentRoute());
function syncRoute() { route.value = currentRoute(); }
function submitSearch() {
  if (!running.value && ready.value) void window.qijianLegacy.search(query.value.trim());
}
function exampleClick(e: MouseEvent) {
  const b = (e.target as Element).closest("button");
  if (!b || running.value) return;
  query.value = b.textContent?.trim() || "";
  alias.value = "";
  const input = document.querySelector<HTMLInputElement>("#alias");
  if (input) input.value = "";
  submitSearch();
}

async function runSearch(name: string, brands: string, literal: boolean) {
  if (running.value) throw Error("已有查询正在执行");
  activeName.value = name;
  running.value = true;
  preview.value = null;
  assessment.value = null;
  progress.value = elapsed.value = 0;
  error.value = "";
  const start = Date.now();
  const clock = window.setInterval(() => {elapsed.value = Math.floor((Date.now()-start)/1000)}, 1000);
  try {
    const job = await createSearch(name, brands, literal);
    window.qijianLegacy.startAssessment(job.id, value => { assessment.value = value; });
    let since = -1;
    for (;;) {
      const result = await getSearch(job.id, since);
      since = progress.value = result.progress;
      if (result.report) preview.value = result.report;
      if (result.status === "failed") throw Error(result.error || "查询失败");
      if (result.status === "running" && result.report) {
        window.qijianLegacy.previewAssessment(result.report);
      }
      if (result.status === "completed" && result.report) {
        if (result.report.choices) window.qijianLegacy.cancelAssessment();
        return { report: result.report, choices: result.report.choices };
      }
      await new Promise(resolve => window.setTimeout(resolve, since < 42 ? 500 : 1250));
    }
  } catch (err) {
    window.qijianLegacy.cancelAssessment();
    error.value = err instanceof Error ? err.message : "请求中断，请查看查询记录";
    throw err;
  } finally {
    clearInterval(clock);
    running.value = false;
  }
}
onMounted(async () => {
  window.runSearch = runSearch;
  window.addEventListener("hashchange", syncRoute);
  // Report renderers share classic-script bindings. Load in dependency order after Vue mounts.
  try {
    for (const file of ["risk","depth","brief","sites","review","ai","client"]) {
      await new Promise<void>((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "/static/" + file + ".js";
        script.onload = () => resolve();
        script.onerror = reject;
        document.head.append(script);
      });
    }
    ready.value = true;
  } catch {
    error.value = "报告组件加载失败，请刷新页面";
  }
});
onBeforeUnmount(() => window.removeEventListener("hashchange", syncRoute));
</script>

<template>
    <header>
      <div class="wrap bar">
        <a href="#home" class="brand"
          ><img src="/static/mark.svg" width="37" height="37" alt="" />企鉴</a
        >
        <nav>
          <a href="#home" id="homeTab">企业查询</a
          ><a href="#history" id="historyTab">查询记录</a
          ><a href="#ai" id="aiTab">AI 服务</a>
        </nav>
        <button class="plain" id="account"></button>
      </div>
    </header>
    <main class="wrap">
      <section id="home" v-show="route === 'home'">
        <div class="hero">
          <div class="intro">
            <h1>企业风险查询</h1>
            <p>
              一次查询工商、司法、用工和投诉曝光。配置模型后，查询时默认自动评估，可在「AI 服务」中关闭。
            </p>
            <form id="lookup" @submit.prevent="submitSearch">
              <div class="searchbar">
                <span data-i="search"></span
                ><input
                  id="query"
                  v-model="query"
                  maxlength="72"
                  type="search"
                  aria-label="企业名称、信用代码或证券代码"
                  placeholder="输入企业名称、信用代码或 A 股代码"
                  required
                  autocomplete="off"
                /><button class="primary" type="submit" :disabled="running || !ready">{{ running ? "查询中…" : "一键查询" }}</button>
              </div>
              <div class="aliasBox">
                <label for="alias">品牌或曾用名</label
                ><input
                  id="alias"
                  v-model="alias"
                  autocomplete="off"
                  maxlength="200"
                  placeholder="选填，多个用顿号分隔，系统会自动提取别名"
                />
              </div>
            </form>
            <div class="examples" @click="exampleClick">
              试试搜索<button>长亮科技</button><button>比亚迪</button
              ><button>华为技术有限公司</button>
            </div>
          </div>
        </div>
        <p v-if="error" class="search-error" role="alert">{{ error }}</p>
        <section v-if="running || (error && preview)" class="panel preview">
          <div class="heading"><h2>{{ activeName }}</h2><strong>{{ elapsed }} 秒</strong></div>
          <progress :value="progress" max="100"></progress>
          <p role="status">{{ phase }} · {{ preview?.items?.length ?? 0 }} 条初步资料 · {{ fieldList.length }} 个工商字段</p>
          <section v-if="assessment" class="live-ai" aria-live="polite">
            <strong>AI 评估</strong>
            <span>{{ assessment.status }}</span>
            <p v-if="assessment.summary">{{ assessment.summary }}</p>
          </section>
          <p v-if="preview?.assessment" class="preview-note">{{ preview.assessment.summary }}</p>
          <dl class="profile" v-if="fieldList.length">
            <div v-for="[key,val] in fieldList.slice(0,6)" :key="key"><dt>{{ key }}</dt><dd>{{ val }}</dd></div>
          </dl>
          <div v-for="(item,i) in preview?.items?.slice(0,5)" :key="i" class="preview-item">
            <a :href="item.href" target="_blank" rel="noopener noreferrer">{{ item.title }}</a>
            <small>{{ item.engine }} · {{ item.exact ? "全称匹配" : "仅作线索" }}</small>
          </div>
          <small>以上为本次初步结果，完整报告会合并重复来源，并区分别名线索和全称匹配。</small>
        </section>
        <div id="choices"></div>
        <section class="module">
          <div class="heading"><h2>自动调查范围</h2></div>
          <div id="portals" class="portals"></div>
        </section>
        <section class="module">
          <div class="heading">
            <h2>最近查询</h2>
            <button class="text" data-action="import">
              <span data-i="file-import"></span>导入报告</button
            ><a href="#history" class="text"
              >全部记录<span data-i="chevron-right"></span
            ></a>
          </div>
          <div class="history" id="recent"></div>
        </section>
      </section>
      <section id="aiSettings" v-show="route === 'ai'">
        <div class="aiIntro">
          <div>
            <h1>AI 服务</h1>
            <p>连接自己的大模型，自动分析工商、招聘与风险资料。</p>
          </div>
          <span class="saveStatus" id="aiSaved" role="status"></span>
        </div>
        <div class="aiLayout">
          <section class="aiPanel">
            <div class="aiTitle">
              <h2>大模型</h2>
              <span>OpenAI 兼容接口</span>
            </div>
            <div class="aiPresets" aria-label="常用接口">
              <button data-provider="qwen">通义千问</button
              ><button data-provider="deepseek">DeepSeek</button
              ><button data-provider="openai">OpenAI</button
              ><button data-provider="ollama">本机 Ollama</button
              ><button data-provider="custom">自定义</button>
            </div>
            <form id="aiForm" autocomplete="off">
              <label for="aiBase">1. 接口地址</label>
              <input
                id="aiBase"
                type="url"
                spellcheck="false"
                placeholder="https://api.example.com/v1"
                maxlength="650"
                required
              />
              <p class="aiHelp">
                填写服务商提供的 Base URL，无需拼接 /chat/completions。
              </p>
              <label for="aiKey">2. API Key</label>
              <div class="keyWrap">
                <input
                  id="aiKey"
                  type="password"
                  autocomplete="new-password"
                  spellcheck="false"
                  placeholder="输入 API Key，本机免密服务可留空"
                  maxlength="4096"
                /><button type="button" id="aiReveal" aria-pressed="false">
                  显示
                </button>
              </div>
              <p class="aiHelp">
                密钥仅在当前浏览器加密保存，不写入企业报告。更换接口地址会清空密钥。
              </p>
              <label for="aiModel">3. 模型</label>
              <div class="aiModelRow">
                <input
                  id="aiModel"
                  list="aiModels"
                  placeholder="输入模型名称，或从列表选择"
                  spellcheck="false"
                  maxlength="240"
                  required
                /><datalist id="aiModels"></datalist
                ><button type="button" class="aiOutline" id="aiList">
                  <span data-i="refresh"></span>获取模型列表
                </button>
              </div>
              <select id="aiSelect" aria-label="已获取的模型" hidden></select>
              <label for="aiTemp">4. 温度 <small>可选</small></label>
              <div class="aiTempRow">
                <button type="button" data-step="-1" aria-label="降低温度">
                  −</button
                ><input
                  id="aiTemp"
                  type="number"
                  min="0"
                  max="2"
                  step="any"
                  placeholder="自动"
                /><button type="button" data-step="1" aria-label="提高温度">
                  +
                </button>
              </div>
              <p class="aiHelp">
                留空使用模型默认值。可填 0 到 2，数值越低，回答通常越稳定。
              </p>
              <div class="aiChecks">
                <button type="submit" id="aiTest" class="aiOutline">
                  测试连接</button
                ><span id="aiFeedback" aria-live="polite"></span>
              </div>
            </form>
          </section>
          <aside class="aiAside">
            <section class="aiPanel">
              <div class="aiTitle">
                <h2>自动评估</h2>
                <label class="aiSwitch"
                  ><input
                    type="checkbox"
                    id="aiEnabled"
                    role="switch"
                    aria-label="查询时自动评估" /><span></span
                ></label>
              </div>
              <p>
                配置模型后默认开启。新查询取得首批有效资料时，自动将企业名称、公开工商信息和检索摘要发给模型。不会发送个人备注、登录密码或完整查询历史。
              </p>
              <p>
                初评最多调用一次，后续证据变化时再综合评估一次。联网深查和逐条复核另计，可能产生服务商费用。关闭后可在简报中手动评估。
              </p>
            </section>
            <section class="aiPanel">
              <div class="aiTitle">
                <h2>联网深查</h2>
                <label class="aiSwitch"
                  ><input
                    type="checkbox"
                    id="aiWeb"
                    role="switch"
                    aria-label="联网深查" /><span></span
                ></label>
              </div>
              <p>
                逐轮分析公开摘要，发现产品、品牌和事件关键词，再补查四个平台的公开正文及全网索引。没有新增资料且候选词已查完时提前结束。仅匹配别名的内容单独展示。
              </p>
              <label class="roundLimit" for="aiRounds"
                >最多检索轮数
                <select id="aiRounds">
                  <option value="1">1 轮 · 原有模式</option>
                  <option value="2">2 轮</option>
                  <option value="3">3 轮</option>
                  <option value="4" selected>4 轮</option>
                </select></label
              >
              <p id="roundCost"></p>
              <p>
                规划时会发送企业名称、候选别名、公开摘要和检索进度。每轮提取的新词须能在引用资料中找到，无法核实关联的品牌不会作为企业事实。
              </p>
              <div id="aiNativeBox" hidden>
                <label class="aiRadio"
                  ><input
                    type="checkbox"
                    id="aiNative"
                  />同时请求千问原生联网</label
                >
                <p>
                  仅用于规划搜索方向，可能另收搜索费。请先确认所选百炼千问模型支持联网。最终评估只引用企鉴取得的资料。
                </p>
              </div>
            </section>
            <section class="aiPanel">
              <h2>连接方式</h2>
              <label class="aiRadio"
                ><input
                  type="radio"
                  name="aiRoute"
                  value="direct"
                  checked
                />浏览器直连</label
              >
              <p>
                浏览器直接请求模型服务，密钥不经过企鉴服务器。适合本机模型和允许跨域的服务。
              </p>
              <label class="aiRadio"
                ><input
                  type="radio"
                  name="aiRoute"
                  value="relay"
                />通过企鉴服务器转发</label
              >
              <p>
                适合不支持跨域的公网 HTTPS
                接口。密钥随请求经过你的企鉴服务器，服务器不保存密钥。
              </p>
            </section>
            <button id="aiClear" class="text">
              <span data-i="trash"></span>清除本机配置
            </button>
          </aside>
        </div>
      </section>
      <section id="archive" v-show="route === 'history'">
        <div class="heading">
          <h1>查询记录</h1>
          <button data-action="import" class="outline">
            <span data-i="file-import"></span>导入报告
          </button>
        </div>
        <div class="searchbar slim">
          <span data-i="search"></span
          ><input
            id="historyFilter"
            type="search"
            placeholder="按企业名称筛选"
            aria-label="筛选历史记录"
          />
        </div>
        <div class="history" id="all"></div>
      </section>
      <article id="report" v-show="route === 'report'"></article>
      <footer>
        企鉴<span>·</span>仅供求职参考，工商及司法信息请以官方原文为准。
      </footer>
    </main>
    <dialog id="modal">
      <button class="icon close" aria-label="关闭" data-action="close">
        <span data-i="x"></span>
      </button>
      <div id="dialogBody"></div>
    </dialog>
    <input id="upload" type="file" accept=".json,application/json" hidden />
    <div id="busy" hidden role="status">
      <div>
        <i class="spinner"></i><strong id="activity"></strong
        ><small id="subtitle"></small>
      </div>
    </div>
    <div id="notice" hidden role="status"></div>

</template>
