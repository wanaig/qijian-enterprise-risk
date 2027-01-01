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
  report: Record<string, unknown> | null;
}
