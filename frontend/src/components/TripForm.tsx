import { useState } from "react";
import { PlaceInput } from "./PlaceInput";
import { toLocalInput } from "../format";
import type { Scenario, TripInput } from "../types";

export interface FormState {
  origin: string;
  destination: string;
  departureLocal: string;
  load: string;
  interval: 10 | 25 | 50;
  hos: boolean;
  scenario: Scenario;
}

export function defaultForm(): FormState {
  const d = new Date(Date.now() + 15 * 60_000);
  d.setMinutes(Math.ceil(d.getMinutes() / 15) * 15, 0, 0);
  return {
    origin: "Dallas, TX",
    destination: "Denver, CO",
    departureLocal: toLocalInput(d),
    load: "36000",
    interval: 25,
    hos: false,
    scenario: "live",
  };
}

export function toTripInput(f: FormState): TripInput {
  return {
    origin: f.origin.trim(),
    destination: f.destination.trim(),
    departure: new Date(f.departureLocal).toISOString(),
    load_lb: Number(f.load) || 0,
    interval_mi: f.interval,
    hos: f.hos,
    scenario: f.scenario,
  };
}

const EXAMPLES: { label: string; patch: Partial<FormState> }[] = [
  { label: "Dallas → Denver", patch: { origin: "Dallas, TX", destination: "Denver, CO", scenario: "live" } },
  { label: "Chicago → Minneapolis", patch: { origin: "Chicago, IL", destination: "Minneapolis, MN", scenario: "live" } },
  { label: "Storm demo", patch: { origin: "Kansas City, MO", destination: "Denver, CO", scenario: "storm", load: "42000" } },
];

interface Props {
  initial: FormState;
  busy: boolean;
  onSubmit(f: FormState): void;
}

export function TripForm({ initial, busy, onSubmit }: Props) {
  const [f, setF] = useState<FormState>(initial);
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }));
  const now = new Date();
  const minDep = toLocalInput(new Date(now.getTime() - 60 * 60_000));
  const maxDep = toLocalInput(new Date(now.getTime() + 3 * 24 * 3600_000 - 60_000));

  return (
    <form
      className="trip"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(f);
      }}
    >
      <div className="od">
        <PlaceInput label="Origin" value={f.origin} onChange={(v) => set("origin", v)} placeholder="City, address or lat,lon" />
        <button
          type="button"
          className="swap"
          title="Swap origin and destination"
          aria-label="Swap origin and destination"
          onClick={() => setF((s) => ({ ...s, origin: s.destination, destination: s.origin }))}
        >
          ⇅
        </button>
        <PlaceInput label="Destination" value={f.destination} onChange={(v) => set("destination", v)} placeholder="City, address or lat,lon" />
      </div>

      <div className="row2">
        <div className="field">
          <label htmlFor="dep">Departure</label>
          <input
            id="dep"
            type="datetime-local"
            value={f.departureLocal}
            min={minDep}
            max={maxDep}
            onChange={(e) => set("departureLocal", e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="load">Load (lb)</label>
          <input
            id="load"
            type="number"
            inputMode="numeric"
            min={0}
            max={80000}
            step={500}
            value={f.load}
            onChange={(e) => set("load", e.target.value)}
            required
          />
        </div>
      </div>

      <div className="row2">
        <div className="field">
          <span className="label">Checkpoint every</span>
          <div className="seg" role="group" aria-label="Checkpoint spacing">
            {([10, 25, 50] as const).map((n) => (
              <button type="button" key={n} className={f.interval === n ? "on" : ""} aria-pressed={f.interval === n} onClick={() => set("interval", n)}>
                {n} mi
              </button>
            ))}
          </div>
        </div>
        <div className="field">
          <span className="label">Weather</span>
          <div className="seg" role="group" aria-label="Weather source">
            <button type="button" className={f.scenario === "live" ? "on" : ""} aria-pressed={f.scenario === "live"} onClick={() => set("scenario", "live")}>
              Live
            </button>
            <button
              type="button"
              className={f.scenario === "storm" ? "on" : ""}
              aria-pressed={f.scenario === "storm"}
              onClick={() => set("scenario", "storm")}
              title="Adds a synthetic storm on the fastest route so the risk logic has something to react to"
            >
              + Demo storm
            </button>
          </div>
        </div>
      </div>

      <label className="check">
        <input type="checkbox" checked={f.hos} onChange={(e) => set("hos", e.target.checked)} />
        <span>
          Include hours-of-service stops <small>(30 min after 8 h driving, 10 h rest after 11 h)</small>
        </span>
      </label>

      <button className="primary" type="submit" disabled={busy}>
        {busy ? <span className="spinner" aria-hidden /> : null}
        {busy ? "Checking routes and forecasts…" : "Plan routes"}
      </button>

      <div className="examples">
        <span>Try</span>
        {EXAMPLES.map((ex) => (
          <button
            type="button"
            key={ex.label}
            onClick={() => {
              const next = { ...f, ...ex.patch };
              setF(next);
              onSubmit(next);
            }}
            disabled={busy}
          >
            {ex.label}
          </button>
        ))}
      </div>
    </form>
  );
}
