export type RiskLabel = "Low" | "Moderate" | "High" | "Severe" | "No Travel";

export interface Place {
  name: string;
  lat: number;
  lon: number;
}

export interface Checkpoint {
  index: number;
  lat: number;
  lon: number;
  mile: number;
  covers_mi: number;
  eta: string;
  hours_from_departure: number;
  wind_mph: number;
  gust_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  risk: RiskLabel;
  risk_score: number;
  factors: { wind: RiskLabel; rain: RiskLabel; snow: RiskLabel };
  reasons: string[];
  forecast_available: boolean;
}

export interface RouteSummary {
  miles_by_risk: Record<RiskLabel, number>;
  avg_risk_score: number;
  max_risk: RiskLabel;
  has_no_travel: boolean;
  worst_stretch: string | null;
}

export interface RouteOption {
  id: string;
  label: string;
  distance_mi: number;
  duration_h: number;
  driving_h: number;
  arrival: string;
  geometry: [number, number][];
  geometry_hours: number[];
  checkpoints: Checkpoint[];
  summary: RouteSummary;
  recommended: boolean;
  rank: number;
}

export interface PlanResponse {
  origin: Place;
  destination: Place;
  departure: string;
  load_lb: number;
  interval_mi: number;
  hos: boolean;
  scenario: Scenario;
  storm: { lat: number; lon: number; peak: number } | null;
  weather_source?: string;
  routes: RouteOption[];
  recommendation: {
    route_id: string | null;
    ranking: string[];
    explanation: string;
    warnings: string[];
  };
  bbox: [number, number, number, number];
}

export type HeatLayer = "risk" | "wind" | "rain" | "snow";

export interface HeatmapResponse {
  cols: number;
  rows: number;
  lons: number[];
  lats: number[];
  corners: [[number, number], [number, number], [number, number], [number, number]];
  start: string;
  hours: number;
  layers: Record<HeatLayer, number[][]>;
  values: { wind_mph: number[][]; rain_in_hr: number[][]; snow_in_hr: number[][] };
  available: boolean[];
}

export type Scenario = "live" | "storm";

export interface TripInput {
  origin: string;
  destination: string;
  departure: string; // ISO, UTC
  load_lb: number;
  interval_mi: 10 | 25 | 50;
  hos: boolean;
  scenario: Scenario;
}
