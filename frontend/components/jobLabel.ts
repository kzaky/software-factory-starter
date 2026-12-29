"use client";
// A screen-only helper: the words shown for each stage of a repair job.
import type { Job, Stage } from "../lib/types";

const WORDS: Record<Stage, string> = {
  booked: "Booked in",
  in_repair: "In repair",
  ready: "Ready to collect",
  collected: "Collected",
};

export function jobLabel(job: Job): string {
  return `${job.customer}: ${job.bike} (${WORDS[job.stage]})`;
}
