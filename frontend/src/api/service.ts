import type { ChatPayload, DataSourceMode, Journey, PlanRequest, PlanResponse } from "../types/contract";
import { agentChat, agentHealth, agentPlan, AgentHttpError } from "./http";
import type { AgentHealth } from "./http";
import { mockChat, mockPlan } from "./mock";

export { AgentHttpError };
export type { AgentHealth };

export function sendChat(text: string, mode: DataSourceMode, base: string): Promise<ChatPayload> {
  if (mode === "mock") return mockChat(text);
  return agentChat(base, text);
}

export function sendPlan(query: PlanRequest, mode: DataSourceMode, base: string): Promise<PlanResponse> {
  if (mode === "mock") return mockPlan(query);
  return agentPlan(base, query);
}

export async function checkHealth(mode: DataSourceMode, base: string): Promise<AgentHealth | null> {
  if (mode !== "agent") return null;
  try {
    return await agentHealth(base);
  } catch (e) {
    return null;
  }
}

/** 从 /chat payload 提取可展示的行程：journeys 为空时回退到 fastest_partial（late 场景）。 */
export function extractJourneys(payload?: ChatPayload | null): Journey[] {
  if (!payload) return [];
  if (payload.journeys && payload.journeys.length) return payload.journeys;
  const fp = payload.response?.fastest_partial;
  if (fp) return [fp];
  return [];
}

export function pickInitialJourneyId(payload?: ChatPayload | null): string | null {
  const list = extractJourneys(payload);
  if (!list.length) return null;
  const best = list.find((j) => j.is_best);
  if (best) return best.journey_id;
  const byId = list.find((j) => j.journey_id === payload?.best_journey_id);
  return byId ? byId.journey_id : list[0].journey_id;
}

export function findJourneyById(journeys: Journey[], id?: string | null): Journey | null {
  if (!id) return null;
  return journeys.find((j) => j.journey_id === id) || null;
}
