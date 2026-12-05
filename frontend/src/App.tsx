import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchHeatmap, planRoutes } from "./api";
import { MapView, type MapHandle } from "./components/MapView";
import { RouteCard } from "./components/RouteCard";
import { Timeline } from "./components/Timeline";
import { TripForm, defaultForm, toTripInput, type FormState } from "./components/TripForm";
import { fmtDateTime, toLocalInput } from "./format";
import { RISK_COLORS, RISK_LEVELS } from "./risk";
import type { HeatLayer, HeatmapResponse, PlanResponse } from "./types";

function formFromUrl(): { form: FormState; autorun: boolean } {
  const base = defaultForm();
  const q = new URLSearchParams(window.location.search);
  if (!q.get("o") || !q.get("d")) return { form: base, autorun: false };
  const t = q.get("t");
  const dep = t ? new Date(t) : null;
  const depOk = dep && !isNaN(+dep) && dep.getTime() > Date.now() - 3600_000 && dep.getTime() < Date.now() + 3 * 86400_000;
  const n = Number(q.get("n"));
  return {
    form: {
      origin: q.get("o")!,
      destination: q.get("d")!,
      departureLocal: depOk ? toLocalInput(dep!) : base.departureLocal,
      load: q.get("w") ?? base.load,
      interval: n === 10 || n === 25 || n === 50 ? n : base.interval,
      hos: q.get("hos") === "1",
      scenario: q.get("s") === "storm" ? "storm" : "live",
    },
    autorun: true,
  };
}

function writeUrl(f: FormState) {
  const q = new URLSearchParams({
    o: f.origin,
    d: f.destination,
    t: new Date(f.departureLocal).toISOString(),
    w: f.load,
    n: String(f.interval),
  });
  if (f.hos) q.set("hos", "1");
  if (f.scenario === "storm") q.set("s", "storm");
  window.history.replaceState(null, "", `?${q}`);
}

export default function App() {
  const initial = useMemo(formFromUrl, []);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [heat, setHeat] = useState<HeatmapResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [heatStatus, setHeatStatus] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [heatError, setHeatError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [layer, setLayer] = useState<HeatLayer>("risk");
  const [showHeat, setShowHeat] = useState(true);
  const mapRef = useRef<MapHandle>(null);
  const inflight = useRef<AbortController | null>(null);

  const run = useCallback(async (f: FormState) => {
    inflight.current?.abort();
    const ctrl = new AbortController();
    inflight.current = ctrl;
    setBusy(true);
    setError(null);
    writeUrl(f);
    try {
      const p = await planRoutes(toTripInput(f), ctrl.signal);
      setPlan(p);
      setSelected(p.recommendation.route_id);
      setHeat(null);
      setHeatStatus("loading");
      setBusy(false);
      try {
        const h = await fetchHeatmap(p, ctrl.signal);
        setHeat(h);
        setHeatStatus("ready");
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        setHeatError((e as Error).message);
        setHeatStatus("error");
      }
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError((e as Error).message);
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    if (initial.autorun) run(initial.form);
  }, [initial, run]);

  const onHour = useCallback((h: number) => mapRef.current?.setHour(h), []);
  const selectedRoute = plan?.routes.find((r) => r.id === selected) ?? null;
  const rec = plan?.recommendation;

  return (
    <div className="app">
      <aside className="panel">
        <header className="brand">
          <div className="logo" aria-hidden>
            <svg viewBox="0 0 32 32" width="28" height="28">
              <rect width="32" height="32" rx="8" fill="currentColor" />
              <path d="M7 21h18M10 21l4-10 4 6 3-3 4 7" stroke="#fff" strokeWidth="2.4" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <h1>Weather-aware truck routing</h1>
            <p>Up to three routes, checked against the forecast for when your truck is actually there.</p>
          </div>
        </header>

        <TripForm initial={initial.form} busy={busy} onSubmit={run} />

        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}

        {plan && rec && (
          <section className="results" aria-live="polite">
            <div className="rec">
              <div className="rec-kicker">
                Recommendation
                {plan.scenario === "storm" && <span className="badge demo">Demo storm on</span>}
                {plan.weather_source && plan.weather_source !== "Open-Meteo" && (
                  <span
                    className="badge"
                    title="Open-Meteo is rate limiting this server, so forecasts come from MET Norway (snow derived from temperature)"
                  >
                    Forecast: {plan.weather_source}
                  </span>
                )}
              </div>
              <p>{rec.explanation}</p>
              {rec.warnings.map((w) => (
                <p key={w} className="warn">
                  {w}
                </p>
              ))}
              <p className="rec-meta">
                {plan.origin.name} → {plan.destination.name}
                <br />
                Departs {fmtDateTime(plan.departure)} · {Number(plan.load_lb).toLocaleString()} lb · checkpoint every {plan.interval_mi} mi
              </p>
            </div>

            {[...plan.routes].sort((a, b) => a.rank - b.rank).map((r) => (
              <RouteCard
                key={r.id}
                route={r}
                hos={plan.hos}
                selected={r.id === selected}
                onSelect={() => setSelected(r.id)}
                onCheckpoint={(i) => mapRef.current?.focusCheckpoint(r.id, i)}
              />
            ))}
          </section>
        )}

        {!plan && !busy && (
          <section className="intro">
            <h2>How it decides</h2>
            <ol>
              <li>Fewest miles in No Travel conditions</li>
              <li>Then fewest Severe miles</li>
              <li>Then fewest High miles</li>
              <li>Then the lowest average risk</li>
              <li>Then the shortest trip</li>
            </ol>
            <p>
              Each checkpoint uses the forecast at the truck's ETA there. Wind, rain and snow are scored separately and the worst one counts. Heavy loads make strong wind worse.
            </p>
          </section>
        )}

        <footer className="credits">
          Routing © OSRM / OpenStreetMap · Forecasts © Open-Meteo / MET Norway · Geocoding © Photon
          <br />
          <a href="https://github.com/dhruvpaleja/spotter-weather-routing" target="_blank" rel="noreferrer">
            Source on GitHub
          </a>
        </footer>
      </aside>

      <main className="stage">
        <MapView
          ref={mapRef}
          plan={plan}
          heat={heat}
          heatLayer={layer}
          showHeat={showHeat}
          selectedRoute={selected}
          onSelectRoute={setSelected}
        />
        <div className="legend" aria-label="Checkpoint risk legend">
          {RISK_LEVELS.map((l) => (
            <span key={l}>
              <i style={{ background: RISK_COLORS[l] }} />
              {l}
            </span>
          ))}
        </div>
        {busy && <div className="map-busy">Routing and fetching forecasts…</div>}
        <Timeline
          departure={plan?.departure ?? null}
          status={heatStatus}
          error={heatError}
          layer={layer}
          onLayer={setLayer}
          showHeat={showHeat}
          onShowHeat={setShowHeat}
          onHour={onHour}
          selected={selectedRoute}
        />
      </main>
    </div>
  );
}
