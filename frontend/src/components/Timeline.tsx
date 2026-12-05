import { useCallback, useEffect, useRef, useState } from "react";
import { heatGradientCss } from "../risk";
import { fmtTime } from "../format";
import type { HeatLayer, RouteOption } from "../types";

const MAX_HOURS = 48;
const LAYERS: { id: HeatLayer; label: string }[] = [
  { id: "risk", label: "Risk" },
  { id: "wind", label: "Wind" },
  { id: "rain", label: "Rain" },
  { id: "snow", label: "Snow" },
];
const SPEEDS = [2, 6]; // forecast hours per second

interface Props {
  departure: string | null;
  status: "idle" | "loading" | "ready" | "error";
  error?: string | null;
  layer: HeatLayer;
  onLayer(layer: HeatLayer): void;
  showHeat: boolean;
  onShowHeat(v: boolean): void;
  onHour(hour: number): void;
  selected: RouteOption | null;
}

export function Timeline({ departure, status, error, layer, onLayer, showHeat, onShowHeat, onHour, selected }: Props) {
  const [hour, setHour] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(SPEEDS[0]);
  const hourRef = useRef(0);
  const raf = useRef<number | null>(null);

  const apply = useCallback(
    (h: number) => {
      hourRef.current = h;
      setHour(h);
      onHour(h);
    },
    [onHour],
  );

  // New plan: rewind.
  useEffect(() => {
    setPlaying(false);
    apply(0);
  }, [departure, apply]);

  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      let next = hourRef.current + dt * speed;
      if (next > MAX_HOURS) next = 0;
      apply(next);
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => {
      if (raf.current) cancelAnimationFrame(raf.current);
    };
  }, [playing, speed, apply]);

  const disabled = status !== "ready";
  const depMs = departure ? Date.parse(departure) : Date.now();
  const arrivalH = selected ? selected.duration_h : null;
  const ticks = [0, 6, 12, 18, 24, 30, 36, 42, 48];

  return (
    <section className="timeline" aria-label="Forecast timeline">
      <div className="tl-top">
        <button
          className="tl-play"
          onClick={() => setPlaying((p) => !p)}
          disabled={disabled}
          aria-label={playing ? "Pause" : "Play forecast"}
        >
          {playing ? (
            <svg viewBox="0 0 24 24" width="18" height="18"><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
          ) : (
            <svg viewBox="0 0 24 24" width="18" height="18"><path d="M7 4.5v15a1 1 0 0 0 1.5.87l12-7.5a1 1 0 0 0 0-1.74l-12-7.5A1 1 0 0 0 7 4.5z" /></svg>
          )}
        </button>
        <div className="tl-now">
          <span className="tl-clock">{fmtTime(depMs + hour * 3600_000)}</span>
          <span className="tl-offset">+{hour.toFixed(1)} h from departure</span>
        </div>
        <div className="tl-controls">
          <div className="seg small" role="group" aria-label="Heatmap layer">
            {LAYERS.map((l) => (
              <button key={l.id} className={l.id === layer ? "on" : ""} onClick={() => onLayer(l.id)} aria-pressed={l.id === layer}>
                {l.label}
              </button>
            ))}
          </div>
          <div className="seg small" role="group" aria-label="Playback speed">
            {SPEEDS.map((s) => (
              <button key={s} className={s === speed ? "on" : ""} onClick={() => setSpeed(s)} aria-pressed={s === speed}>
                {s}h/s
              </button>
            ))}
          </div>
          <label className="switch">
            <input type="checkbox" checked={showHeat} onChange={(e) => onShowHeat(e.target.checked)} />
            <span>Heatmap</span>
          </label>
        </div>
      </div>

      <div className="tl-track">
        <input
          type="range"
          min={0}
          max={MAX_HOURS}
          step={0.01}
          value={hour}
          disabled={disabled}
          onChange={(e) => {
            setPlaying(false);
            apply(Number(e.target.value));
          }}
          aria-label="Forecast hour"
          style={{ ["--pct" as string]: `${(hour / MAX_HOURS) * 100}%` }}
        />
        {arrivalH !== null && arrivalH <= MAX_HOURS && (
          <span className="tl-arrive" style={{ left: `${(arrivalH / MAX_HOURS) * 100}%` }} title={`${selected?.label} arrives`}>
            arrive
          </span>
        )}
        <div className="tl-ticks" aria-hidden>
          {ticks.map((t) => (
            <span key={t} style={{ left: `${(t / MAX_HOURS) * 100}%` }}>
              {t === 0 ? "dep" : `+${t}h`}
            </span>
          ))}
        </div>
      </div>

      <div className="tl-foot">
        <div className="tl-legend">
          <span>Low</span>
          <i style={{ background: heatGradientCss() }} />
          <span>No Travel</span>
        </div>
        <span className="tl-status">
          {status === "loading" && "Loading 48 h forecast grid…"}
          {status === "error" && (error || "Forecast grid unavailable")}
          {status === "ready" && "Forecast grid loaded once; scrubbing is local"}
          {status === "idle" && "Plan a trip to load the forecast"}
        </span>
      </div>
    </section>
  );
}
