export type Stage = "booked" | "in_repair" | "ready" | "collected";

export interface Job {
  id: number;
  customer: string;
  bike: string;
  stage: Stage;
}
