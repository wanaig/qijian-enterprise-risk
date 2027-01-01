export type JobStatus = "queued" | "running" | "completed" | "failed";

export interface SearchJobAccepted {
  id: string;
  status: "queued";
  poll_url: string;
}

export interface SearchJobStatus {
  id: string;
  name: string;
  status: JobStatus;
  progress: number;
  error: string | null;
  report: Report | null;
}

export interface Report {
  id: string;
  profile?: { fields?: Record<string, string> };
  items?: Array<{ title: string; href: string; engine: string; exact: boolean }>;
  assessment?: { summary: string };
  choices?: Array<{ name: string; n: number }>;
}
