"use client";
// The one screen of the made-up app: the jobs the shop still holds.
import { jobLabel } from "../../components/jobLabel";
import type { Job } from "../../lib/types";

export function waitingList(jobs: Job[]): string[] {
  return jobs.filter((job) => job.stage !== "collected").map(jobLabel);
}
