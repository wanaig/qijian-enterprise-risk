import type { SearchJobAccepted, SearchJobStatus } from "./types";

const base = import.meta.env.VITE_API_BASE ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Qijian": "1", ...(init?.headers ?? {}) },
  });
  const data = (await response.json()) as T & { detail?: string; error?: string };
  if (response.status === 401) {
    window.dispatchEvent(new Event("qijian-login-required"));
    throw Error("登录已过期，请重新登录后再查询");
  }
  if (!response.ok) throw new Error(data.error || (typeof data.detail === "string" ? data.detail : "请检查企业名称和输入长度"));
  return data;
}

export function createSearch(name: string, alias: string, literal = false): Promise<SearchJobAccepted> {
  return request<SearchJobAccepted>("/api/v2/search/jobs", {
    method: "POST",
    body: JSON.stringify({ name, alias, literal, fresh: true }),
  });
}

export function getSearch(jobId: string, since: number): Promise<SearchJobStatus> {
  return request<SearchJobStatus>(`/api/v2/search/jobs/${jobId}?since=${since}`);
}
