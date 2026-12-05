import type { RouteOption } from "../types";

/** Where the truck on `route` is `hour` hours after departure. */
export function positionAt(route: RouteOption, hour: number): { lngLat: [number, number]; arrived: boolean } {
  const hrs = route.geometry_hours;
  const geom = route.geometry;
  if (hour <= 0) return { lngLat: geom[0], arrived: false };
  if (hour >= hrs[hrs.length - 1]) return { lngLat: geom[geom.length - 1], arrived: true };
  let lo = 0;
  let hi = hrs.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (hrs[mid] <= hour) lo = mid;
    else hi = mid;
  }
  const span = hrs[hi] - hrs[lo];
  const f = span > 0 ? (hour - hrs[lo]) / span : 0;
  const [x0, y0] = geom[lo];
  const [x1, y1] = geom[hi];
  return { lngLat: [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f], arrived: false };
}
