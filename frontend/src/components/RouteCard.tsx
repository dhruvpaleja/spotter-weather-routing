import { RISK_COLORS, RISK_LEVELS, ROUTE_COLORS } from "../risk";
import { fmtDuration, fmtMiles, fmtTime } from "../format";
import type { RouteOption } from "../types";

interface Props {
  route: RouteOption;
  selected: boolean;
  hos: boolean;
  onSelect(): void;
  onCheckpoint(index: number): void;
}

export function RouteCard({ route, selected, hos, onSelect, onCheckpoint }: Props) {
  const s = route.summary;
  const total = route.distance_mi || 1;

  return (
    <article
      className={`route ${selected ? "selected" : ""} ${route.recommended ? "recommended" : ""}`}
      style={{ ["--route" as string]: ROUTE_COLORS[route.id] }}
      onClick={onSelect}
      onKeyDown={(e) => e.target === e.currentTarget && e.key === "Enter" && onSelect()}
      tabIndex={0}
      aria-current={selected}
      aria-label={`${route.label}${route.recommended ? ", recommended" : ""}. Click to highlight on the map.`}
    >
      <header>
        <span className="swatch" aria-hidden>{route.id}</span>
        <h3>{route.label}</h3>
        {route.recommended && <span className="badge rec">Recommended</span>}
        {s.has_no_travel && <span className="badge nt">No Travel</span>}
        <span className="rank">#{route.rank}</span>
      </header>

      <dl className="stats">
        <div>
          <dt>Distance</dt>
          <dd>{fmtMiles(route.distance_mi)}</dd>
        </div>
        <div>
          <dt>{hos ? "Trip time" : "Drive time"}</dt>
          <dd>{fmtDuration(route.duration_h)}</dd>
        </div>
        <div>
          <dt>Arrive</dt>
          <dd>{fmtTime(route.arrival)}</dd>
        </div>
      </dl>

      <div className="strip" role="img" aria-label={`Risk along ${route.label} from origin to destination`}>
        {route.checkpoints.map((c) => (
          <i
            key={c.index}
            style={{ flexGrow: Math.max(c.covers_mi, 0.01), background: RISK_COLORS[c.risk] }}
            title={`mile ${Math.round(c.mile)}: ${c.risk}`}
          />
        ))}
      </div>
      <div className="strip-ends">
        <span>origin</span>
        <span>destination</span>
      </div>

      <ul className="miles">
        {RISK_LEVELS.map((lvl) => {
          const mi = s.miles_by_risk[lvl] ?? 0;
          return (
            <li key={lvl} className={mi > 0 ? "" : "zero"}>
              <i style={{ background: RISK_COLORS[lvl] }} />
              <span>{lvl}</span>
              <b>{fmtMiles(mi)}</b>
              <small>{((mi / total) * 100).toFixed(0)}%</small>
            </li>
          );
        })}
      </ul>

      <p className="meta">
        Avg risk score <b>{s.avg_risk_score.toFixed(2)}</b> / 4 &middot; worst <b>{s.max_risk}</b>
        {s.worst_stretch && <span className="worst">{s.worst_stretch}</span>}
      </p>

      {selected && (
        <details className="cp-table" onClick={(e) => e.stopPropagation()}>
          <summary>{route.checkpoints.length} checkpoints</summary>
          <table>
            <thead>
              <tr>
                <th>Mile</th>
                <th>ETA</th>
                <th>Wind</th>
                <th>Rain</th>
                <th>Snow</th>
                <th>Risk</th>
              </tr>
            </thead>
            <tbody>
              {route.checkpoints.map((c) => (
                <tr key={c.index} onClick={() => onCheckpoint(c.index)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onCheckpoint(c.index)}>
                  <td>{Math.round(c.mile)}</td>
                  <td>{fmtTime(c.eta)}</td>
                  <td>{c.wind_mph.toFixed(0)}</td>
                  <td>{c.rain_in_hr.toFixed(2)}</td>
                  <td>{c.snow_in_hr.toFixed(2)}</td>
                  <td>
                    <i className="dot" style={{ background: RISK_COLORS[c.risk] }} />
                    {c.risk}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="units">Wind mph, rain and snow in/hr.</p>
        </details>
      )}
    </article>
  );
}
