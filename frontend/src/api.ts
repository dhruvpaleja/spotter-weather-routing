import type { HeatmapResponse, PlanResponse, Place, TripInput } from "./types";

export class ApiError extends Error {}

async function parse<T>(resp: Response): Promise<T> {
  let body: unknown = null;
  try {
    body = await resp.json();
  } catch {
    /* non-JSON error page */
  }
  if (!resp.ok) {
    const b = body as { error?: string; fields?: Record<string, string[]> } | null;
    const fieldMsg = b?.fields
      ? Object.entries(b.fields)
          .map(([k, v]) => (k === "non_field_errors" ? v.join(" ") : `${k}: ${v.join(" ")}`))
          .join("; ")
      : "";
    throw new ApiError(fieldMsg || b?.error || `Request failed (${resp.status})`);
  }
  return body as T;
}

export async function planRoutes(input: TripInput, signal?: AbortSignal): Promise<PlanResponse> {
  const resp = await fetch("/api/routes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
    signal,
  });
  return parse<PlanResponse>(resp);
}

export async function fetchHeatmap(plan: PlanResponse, signal?: AbortSignal): Promise<HeatmapResponse> {
  const params = new URLSearchParams({
    bbox: plan.bbox.map((v) => v.toFixed(3)).join(","),
    start: plan.departure,
    hours: "48",
    load_lb: String(plan.load_lb),
  });
  if (plan.storm) params.set("storm", `${plan.storm.lat},${plan.storm.lon},${plan.storm.peak}`);
  const resp = await fetch(`/api/heatmap?${params}`, { signal });
  return parse<HeatmapResponse>(resp);
}

export async function searchPlaces(q: string, signal?: AbortSignal): Promise<Place[]> {
  const resp = await fetch(`/api/geocode?q=${encodeURIComponent(q)}`, { signal });
  const data = await parse<{ results: Place[] }>(resp);
  return data.results;
}
