import type { SearchJobAccepted, SearchJobStatus } from "./types";

const base = import.meta.env.VITE_API_BASE ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  const data = (await response.json()) as T & { detail?: string };
  if (!response.ok) throw new Error(data.detail ?? `请求失败 (${response.status})`);
  return data;
}

export function createSearch(name: string, alias: string): Promise<SearchJobAccepted> {
  return request<SearchJobAccepted>("/api/v2/search/jobs", {
    method: "POST",
    body: JSON.stringify({ name, alias, fresh: true }),
  });
}

export function getSearch(jobId: string): Promise<SearchJobStatus> {
  return request<SearchJobStatus>(`/api/v2/search/jobs/${jobId}`);
}
