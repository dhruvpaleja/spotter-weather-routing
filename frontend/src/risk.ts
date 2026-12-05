import type { RiskLabel } from "./types";

export const RISK_LEVELS: RiskLabel[] = ["Low", "Moderate", "High", "Severe", "No Travel"];

export const RISK_COLORS: Record<RiskLabel, string> = {
  Low: "#16a34a",
  Moderate: "#eab308",
  High: "#f97316",
  Severe: "#dc2626",
  "No Travel": "#3b0764",
};

export const ROUTE_COLORS: Record<string, string> = {
  A: "#1d4ed8",
  B: "#7c3aed",
  C: "#0e7490",
};

/**
 * Colour ramp for the heatmap, indexed by the server's continuous risk index
 * (0..4, where floor(index) is the discrete level). Low stays nearly
 * transparent so the basemap reads through calm areas.
 */
const STOPS: [number, [number, number, number, number]][] = [
  [0.0, [22, 163, 74, 0]],
  [0.3, [22, 163, 74, 0.07]],
  [0.999, [132, 204, 22, 0.3]],
  [1.0, [234, 179, 8, 0.34]],
  [1.999, [245, 158, 11, 0.44]],
  [2.0, [249, 115, 22, 0.5]],
  [2.999, [234, 88, 12, 0.58]],
  [3.0, [220, 38, 38, 0.62]],
  [3.999, [185, 28, 28, 0.7]],
  [4.0, [59, 7, 100, 0.74]],
];

const LUT_SIZE = 401; // one entry per 0.01 of index
export const HEAT_LUT: Uint8ClampedArray = (() => {
  const lut = new Uint8ClampedArray(LUT_SIZE * 4);
  for (let i = 0; i < LUT_SIZE; i++) {
    const x = (i / (LUT_SIZE - 1)) * 4;
    let j = 0;
    while (j < STOPS.length - 2 && x > STOPS[j + 1][0]) j++;
    const [x0, c0] = STOPS[j];
    const [x1, c1] = STOPS[j + 1];
    const f = x1 === x0 ? 0 : Math.min(1, Math.max(0, (x - x0) / (x1 - x0)));
    for (let k = 0; k < 3; k++) lut[i * 4 + k] = c0[k] + (c1[k] - c0[k]) * f;
    lut[i * 4 + 3] = (c0[3] + (c1[3] - c0[3]) * f) * 255;
  }
  return lut;
})();

export function heatLutIndex(index: number): number {
  const i = Math.round(Math.min(4, Math.max(0, index)) * 100);
  return i * 4;
}

export function heatGradientCss(): string {
  const parts = STOPS.filter((_, i) => i !== 0).map(([x, [r, g, b, a]]) => {
    const alpha = Math.max(0.15, Math.min(1, a * 1.35));
    return `rgba(${r},${g},${b},${alpha}) ${(x / 4) * 100}%`;
  });
  return `linear-gradient(90deg, ${parts.join(", ")})`;
}
