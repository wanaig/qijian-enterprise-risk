<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import { createSearch, getSearch } from "./api";
import type { SearchJobStatus } from "./types";

const name = ref("");
const alias = ref("");
const job = ref<SearchJobStatus | null>(null);
const loading = ref(false);
const error = ref("");
let timer: number | undefined;

const level = computed(() => {
  const assessment = job.value?.report?.assessment as { level?: string } | undefined;
  return assessment?.level ?? "待评估";
});

const facts = computed(() => {
  const report = job.value?.report;
  if (!report) return [];
  const items = (report.items as Array<{ title?: string; body?: string }> | undefined) ?? [];
  return items.slice(0, 8);
});

function stopPolling() {
  if (timer) window.clearInterval(timer);
  timer = undefined;
}

async function refresh() {
  if (!job.value) return;
  const current = await getSearch(job.value.id);
  job.value = current;
  if (current.status === "completed" || current.status === "failed") {
    loading.value = false;
    stopPolling();
    if (current.error) error.value = current.error;
  }
}

async function submit() {
  const query = name.value.trim();
  if (query.length < 2) {
    error.value = "请输入至少 2 个字符的企业名称。";
    return;
  }
  error.value = "";
  stopPolling();
  loading.value = true;
  job.value = null;
  try {
    const accepted = await createSearch(query, alias.value.trim());
    job.value = {
      id: accepted.id,
      name: query,
      status: "queued",
      progress: 0,
      error: null,
      report: null,
    };
    timer = window.setInterval(() => void refresh(), 1000);
    await refresh();
  } catch (err) {
    loading.value = false;
    error.value = err instanceof Error ? err.message : "创建查询任务失败。";
  }
}

onBeforeUnmount(stopPolling);
</script>

<template>
  <main class="page-shell">
    <header class="topbar">
      <div>
        <p class="eyebrow">QIJIAN / ENTERPRISE INTELLIGENCE</p>
        <h1>企鉴</h1>
      </div>
      <span class="badge">现代化异步查询</span>
    </header>

    <section class="hero panel">
      <div>
        <p class="eyebrow">公开资料 · 风险线索 · 可追溯证据</p>
        <h2>一次查询，先看核心风险，再等完整报告。</h2>
        <p class="muted">查询任务在后台并发执行，页面不会被单个平台的限流或超时卡住。</p>
      </div>
      <form class="search-form" @submit.prevent="submit">
        <label>
          企业名称
          <input v-model="name" maxlength="72" placeholder="例如：湖南百用网络科技有限公司" />
        </label>
        <label>
          品牌或曾用名（可选）
          <input v-model="alias" maxlength="300" placeholder="多个名称用顿号分隔" />
        </label>
        <button class="primary" :disabled="loading">{{ loading ? "任务执行中…" : "开始查询" }}</button>
      </form>
      <p v-if="error" class="error">{{ error }}</p>
    </section>

    <section v-if="job" class="panel status-panel">
      <div class="status-head">
        <div>
          <p class="eyebrow">任务状态</p>
          <h2>{{ job.name }}</h2>
        </div>
        <strong :class="['status', job.status]">{{ job.status }}</strong>
      </div>
      <div class="progress"><span :style="{ width: `${job.progress}%` }"></span></div>
      <p class="muted">已完成 {{ job.progress }}% · 结果会持续写入报告</p>
    </section>

    <section v-if="job?.status === 'completed'" class="result-grid">
      <article class="panel score-card">
        <p class="eyebrow">综合提示</p>
        <div class="score">{{ level }}</div>
        <p class="muted">评级基于本次取得的公开资料，不能替代人工核验。</p>
      </article>
      <article class="panel">
        <p class="eyebrow">已取得资料</p>
        <div class="metric">{{ facts.length }}</div>
        <p class="muted">首屏展示前 8 条证据摘要，完整报告保存在任务结果中。</p>
      </article>
    </section>

    <section v-if="facts.length" class="panel evidence-panel">
      <div class="section-head"><h2>证据摘要</h2><span class="muted">自动去重</span></div>
      <article v-for="(fact, index) in facts" :key="index" class="evidence">
        <h3>{{ fact.title || "未命名资料" }}</h3>
        <p>{{ fact.body || "暂无摘要" }}</p>
      </article>
    </section>

    <footer>企鉴 · Vue 3 + FastAPI · 公开资料仅供风险核验参考</footer>
  </main>
</template>
