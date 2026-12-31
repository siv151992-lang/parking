import { useCallback } from "react";
import { get } from "../lib/api";
import { fmtNum } from "../lib/format";
import { useLiveRefresh } from "../lib/realtime";
import { Card, useFetch } from "./ui";

const hm = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
const W = 600;
const H = 110;

function headline(f) {
  if (f.is_full) return { text: "The car park is full now", cls: "text-red-700" };
  if (f.full_at) return { text: `Expected to be full around ${hm(f.full_at)}`, cls: "text-red-700" };
  return { text: "Not expected to fill up today", cls: "text-emerald-700" };
}

/** Expected number of vehicles for the rest of today, from what is usual on this kind of day. */
export default function ForecastCard() {
  const data = useFetch(() => get("/api/dashboard/forecast"), []);
  const reload = useCallback(() => data.reload(), [data]);
  useLiveRefresh(["entry", "exit", "occupancy"], reload, 15000);
  const f = data.data;
  if (!f) return null;
  if (!f.ready) {
    return (
      <Card title="Rest of today">
        <p className="text-sm text-slate-600">
          The forecast starts after {f.days_needed} days of recorded traffic ({f.days_used} so far).
        </p>
      </Card>
    );
  }
  const h = headline(f);
  const t0 = new Date(f.points[0].time).getTime();
  const span = Math.max(1, new Date(f.points.at(-1).time).getTime() - t0);
  const x = (iso) => ((new Date(iso).getTime() - t0) / span) * W;
  const y = (n) => H - (Math.min(n, f.capacity) / f.capacity) * (H - 6);
  const line = f.points.map((p) => `${x(p.time).toFixed(1)},${y(p.vehicles).toFixed(1)}`).join(" ");
  return (
    <Card title="Rest of today">
      <p className={`text-lg font-semibold ${h.cls}`}>{h.text}</p>
      <p className="text-sm text-slate-600 mb-3">
        Highest: about {fmtNum(f.peak.vehicles)} of {fmtNum(f.capacity)} vehicles at {hm(f.peak.time)}. Estimate from the last {f.days_used} {f.basis}.
      </p>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="w-full h-28" role="img" aria-label={`Expected vehicles until midnight. ${h.text}.`}>
        <line x1="0" x2={W} y1={y(f.capacity)} y2={y(f.capacity)} stroke="#dc2626" strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
        <polygon points={`0,${H} ${line} ${W},${H}`} fill="#1e3a8a" opacity="0.12" />
        <polyline points={line} fill="none" stroke="#1e3a8a" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="flex justify-between text-xs text-slate-500 mt-1">
        <span>now · {fmtNum(f.inside)}</span><span>red line: full ({fmtNum(f.capacity)})</span><span>midnight</span>
      </div>
    </Card>
  );
}
