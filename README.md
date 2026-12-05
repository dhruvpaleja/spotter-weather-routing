# Weather-aware truck routing

Take-home for Spotter (Full Stack Developer). Enter an origin, a destination, a departure time and a load weight. The app finds up to three driving routes, checks the forecast at each checkpoint for the hour the truck will actually be there, scores the risk, and recommends a route with a plain-language reason.

**Live:** https://spotter-weather-routing-0l8c.onrender.com
(free Render instance: the first request after a quiet spell can take ~50 s while it wakes up)

Quick links once it is up:

- [Dallas, TX to Denver, CO](https://spotter-weather-routing-0l8c.onrender.com/?o=Dallas%2C+TX&d=Denver%2C+CO&w=36000&n=25)
- [Chicago, IL to Minneapolis, MN](https://spotter-weather-routing-0l8c.onrender.com/?o=Chicago%2C+IL&d=Minneapolis%2C+MN&w=36000&n=10)
- [Storm demo, Kansas City to Denver, 42,000 lb](https://spotter-weather-routing-0l8c.onrender.com/?o=Kansas+City%2C+MO&d=Denver%2C+CO&w=42000&n=25&s=storm)

## What it does

1. **Routes.** Asks OSRM for up to 3 alternatives. OSRM often returns one or two, so the backend forces extra candidates through a waypoint pushed sideways from the trip midpoint, trims any out-and-back spur that waypoint causes, and drops candidates that overlap an existing route by more than 80% or are more than 45% slower than the fastest.
2. **Checkpoints.** Samples every 10, 25 or 50 miles along each route (origin and destination included). The ETA at each checkpoint is departure plus cumulative travel time. OSRM's car timings are capped at 65 mph for a loaded truck. Hours-of-service stops (30 min after 8 h driving, 10 h rest after 11 h) are an optional toggle.
3. **Weather at ETA.** One batched Open-Meteo request covers every checkpoint on every route. Wind is interpolated between hours. Precipitation for hour H is the total for H-1..H, so a truck at 14:20 uses the 15:00 value.
4. **Risk.** Each checkpoint gets a level from wind, rain and snow, with the load rules applied to wind. The worst of the three wins, and the popup says why.
5. **Recommendation.** Routes are ranked by the order below and the explanation names the criterion that separated each route from the winner.
6. **Map and heatmap.** Routes are colour-coded and the recommended one has a glow. Checkpoints are coloured by risk, with popups. A corridor heatmap covers 0 to 48 h from departure. The whole grid of hourly forecasts loads once, and the slider and play button blend between hours in the browser, so scrubbing never refetches. Truck markers show where each route's truck would be at the slider time.

### Demo storm

Weather on the day you test may be calm, and then every checkpoint is Low. The **+ Demo storm** toggle lays a synthetic storm over the real forecast, centred where the fastest route's truck will be at 45% of its trip and drifting east. It adds wind, snow and some rain. The same storm feeds the checkpoints and the heatmap, so you can watch the recommendation move off the fastest route. The UI labels it clearly. It is off by default.

## Risk rules

| Factor | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25 to < 35 | 35 to < 45 | 45 to < 55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 to < 0.25 | 0.25 to < 0.50 | 0.50 to 1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 to < 1.0 | 1.0 to < 2.0 | 2.0 to 3.0 | > 3.0 |

Load rules (applied to wind):

- wind ≥ 55 mph: No Travel for any load
- wind 45 to 54 mph and load > 30,000 lb: No Travel
- wind 35 to 44 mph and load > 40,000 lb: Severe

Checkpoint risk is the worst of wind, rain and snow.

**Boundaries.** The brief's bands share their edges (for example "0.10–0.25 Moderate, 0.25–0.50 High"). A value exactly on a shared edge goes to the higher band. The exception is the top of Severe for rain and snow, where the brief says "> 1.00" and "> 3.0" for No Travel, so exactly 1.00 in/hr rain and 3.0 in/hr snow stay Severe. Wind is half-open, so 34.9 mph is Moderate and 35.0 is High. Every edge has a test.

Rules use sustained 10 m wind. Gusts are shown in the popup but not scored. Rain is Open-Meteo `rain + showers`. Snow is `snowfall` in inches of snow per hour (not water equivalent), requested with `precipitation_unit=inch`.

## Recommendation logic

Routes are sorted by this key, best first:

1. fewest **No Travel** miles. Any No Travel flags the route, and if every route has some, a warning says to delay departure
2. fewest **Severe** miles
3. fewest **High** miles
4. lowest mile-weighted **average risk score** (Low 0, Moderate 1, High 2, Severe 3, No Travel 4)
5. shortest **travel time**

Each checkpoint covers the road halfway to its neighbours, so the miles per level always add up to the route length. Miles are compared at 0.1 mi and scores at 0.01, so sampling noise never decides a tie on its own.

## Architecture

```
 Browser (React + Vite + TypeScript, MapLibre GL)
   |  TripForm ── POST /api/routes ───────────────┐
   |  MapView  <── routes, checkpoints, summary    |
   |  Timeline ── GET /api/heatmap (once) ──────┐  |
   |     slider/play -> HeatCanvas blends hours  |  |
   |     locally, MapLibre canvas source         |  |
   v                                             v  v
 Django + DRF (gunicorn, WhiteNoise serves the built app)
   routing/views.py      validation, error mapping (400 / 502)
   routing/planner.py    geocode -> routes -> checkpoints -> weather -> risk -> rank
   routing/heatmap.py    Mercator-spaced grid x 49 hourly frames
   routing/alternatives.py   OSRM alternatives + detour synthesis, spur trim, dedupe
   pure modules:  risk.py  recommend.py  geo.py  timing.py   (no I/O, unit tested)
   clients/       geocode.py (Photon)  osrm.py  weather.py (Open-Meteo, batched)
                  all cached in Django's cache (LocMem; swap to Redis by config)
   |            |              |
 Photon     OSRM public    Open-Meteo
```

No database. All upstream services are free and need no key. Forecasts are cached per 0.1° grid point for 30 minutes, routes for 6 hours and geocodes for a day.

## API

### `POST /api/routes`

```json
{
  "origin": "Dallas, TX",
  "destination": "Denver, CO",
  "departure": "2026-12-05T14:00:00Z",
  "load_lb": 36000,
  "interval_mi": 25,
  "hos": false,
  "scenario": "live"
}
```

`origin` and `destination` accept free text or `lat,lon`. `departure` is optional (defaults to now) and must fall within the next 3 days. `interval_mi` is 10, 25 or 50. `scenario` is `live` or `storm`.

Response (trimmed):

```json
{
  "origin": {"name": "Dallas, Texas, US", "lat": 32.77, "lon": -96.79},
  "destination": {"name": "Denver, Colorado, US", "lat": 39.74, "lon": -104.98},
  "departure": "2026-12-05T14:00:00Z",
  "routes": [{
    "id": "A", "label": "Route A", "recommended": true, "rank": 1,
    "distance_mi": 795.2, "duration_h": 14.33, "driving_h": 14.33, "arrival": "...",
    "geometry": [[-96.79, 32.77], "..."], "geometry_hours": [0, "..."],
    "checkpoints": [{
      "mile": 25.0, "eta": "...", "hours_from_departure": 0.42,
      "wind_mph": 12.3, "gust_mph": 21.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0,
      "risk": "Low", "risk_score": 0,
      "factors": {"wind": "Low", "rain": "Low", "snow": "Low"},
      "reasons": ["All factors below Moderate thresholds"], "covers_mi": 25.0
    }],
    "summary": {
      "miles_by_risk": {"Low": 795.2, "Moderate": 0, "High": 0, "Severe": 0, "No Travel": 0},
      "avg_risk_score": 0.0, "max_risk": "Low", "has_no_travel": false, "worst_stretch": null
    }
  }],
  "recommendation": {"route_id": "A", "ranking": ["A", "B", "C"], "explanation": "...", "warnings": []},
  "bbox": [-104.99, 32.77, -96.79, 39.74],
  "storm": null
}
```

Errors are `400 {"error", "fields"}` for bad input and `502 {"error"}` when an upstream service fails or rate-limits.

### `GET /api/heatmap?bbox=W,S,E,N&start=ISO&hours=48&load_lb=36000[&storm=lat,lon,unix]`

Returns a grid of at most about 150 cells over the padded corridor, with rows spaced evenly in Web Mercator so each sample sits at its pixel centre on the map. Response:

- `cols`, `rows`, `lons`, `lats`, `corners`
- `layers.{risk,wind,rain,snow}[hour][cell]`: a continuous 0–4 index where `floor(index)` is the discrete level (load rules included in `risk` and `wind`)
- `values.{wind_mph,rain_in_hr,snow_in_hr}[hour][cell]`: raw readings, for hover

### `GET /api/geocode?q=...`

Place suggestions for the input fields (Photon).

### `GET /api/health`

## Run locally

Needs Python 3.12+ and Node 20+.

```bash
# backend
python -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt     # Windows: .venv\Scripts\pip
cd backend && ../.venv/bin/python manage.py runserver      # http://127.0.0.1:8000

# frontend (dev server with /api proxied to Django)
cd frontend && npm install && npm run dev                  # http://localhost:5173

# or build once and let Django serve it at :8000
cd frontend && npm run build
```

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest
```

111 tests:

- `test_risk.py`: every threshold edge for wind, rain and snow, each load rule including the exact 30,000 and 40,000 lb edges, worst-of-three, reason text, and the heatmap index staying consistent with the discrete levels
- `test_recommend.py`: each tie-break in order, No Travel beating any amount of Severe, float-noise ties, warnings
- `test_geo_timing.py`: sampling, mile coverage, interpolation, overlap, truck speed cap, HOS breaks
- `test_weather_fallback.py`: MET Norway parsing (hourly and 6-hourly steps, snow from temperature, the H-1..H precipitation convention) and the switch on a 429
- `test_api.py`: end-to-end through Django with OSRM, Photon and Open-Meteo faked. A wind band on the direct route forces the planner to pick a synthesised detour. Also covers validation, the heatmap shape and the storm scenario

Frontend type-checks with `npm run typecheck` (strict TypeScript).

## Deploy

`render.yaml` is a Render blueprint: one Docker web service. The Dockerfile builds the React app with Node, then runs Django with gunicorn on Python 3.12. WhiteNoise serves the built files, so the app and API share one URL. In Render choose **New > Blueprint**, point it at this repo, and accept the defaults.

## Trade-offs and next steps

- **Public demo servers.** OSRM's public server and Open-Meteo's free tier are rate-limited and not for production. Batching, a 0.1° snap and caching keep a plan to roughly 2 to 5 OSRM calls and 2 to 6 Open-Meteo calls. A real deployment would run its own OSRM (or a truck-aware router with height, weight and hazmat restrictions) and a paid forecast feed.
- **Forecast fallback.** Open-Meteo's free tier limits calls per IP, and a free Render instance shares its IP with other apps, so it can get a 429 that has nothing to do with this app's own traffic. When that happens the backend switches to MET Norway's locationforecast for 10 minutes and the UI shows a "Forecast: MET Norway" badge. MET has no separate snowfall field, so snow is derived from precipitation when the air is at or below 0.5 °C (10:1 ratio), and gusts fall back to sustained wind (gusts are not scored).
- **Car profile, not truck.** OSRM's car profile does not know truck restrictions. The 65 mph cap covers speed only.
- **Synthesised alternatives** can be less natural than a router's own alternatives. The spur trim and overlap filter catch the worst cases.
- **In-memory cache** is per process, which is why gunicorn runs one worker with threads. Redis would allow more workers.
- **Forecast horizon.** Departure is limited to the next 3 days, so the trip plus the 48 h heatmap stays inside Open-Meteo's 7-day forecast. Checkpoints outside it are flagged and treated as Low.
- **Sustained wind only.** Gusts are displayed but not scored. A gust rule for high-profile empty trailers would be a sensible addition.
- **Next:** suggest the earliest departure in the next 24 h with no Severe or No Travel miles (the heatmap data already supports this), add road-closure and visibility feeds, and save trips.

## Notes

AI coding tools were used while building this. Dhruv owned the design decisions: the rule boundaries, the recommendation order, synthesising detours when OSRM falls short, loading the 48 h grid once and blending hours on a canvas, the demo storm, and the optional HOS model.

Map data © OpenStreetMap contributors. Basemap by OpenFreeMap. Routing by OSRM. Forecasts by Open-Meteo (CC BY 4.0), with MET Norway (CC BY 4.0) as the fallback. Geocoding by Photon (komoot).
