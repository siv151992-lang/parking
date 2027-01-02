// Step 1: choose when, then an office (list + map) with free-slot counts for that time.
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Accessibility, BatteryCharging, ChevronRight, Clock, LocateFixed, MapPin, Search, Umbrella, UserRound } from "lucide-react";
import { Spinner } from "./ui";
import { useFetchT } from "./hooks";
import { useLiveRefresh } from "../lib/realtime";
import type { MyVehicle, OfficeSummary } from "./api";
import { VEHICLE_LABEL, atLocal, parkingApi } from "./api";
import type { Window } from "./components";
import { OfficeMap, WindowPicker, defaultWindow } from "./components";

export function windowFromParams(p: URLSearchParams): Window {
  const d = defaultWindow();
  return { day: p.get("day") || d.day, from: p.get("from") || d.from, to: p.get("to") || d.to };
}

type Pos = { lat: number; lng: number };
/** Straight-line distance in km (haversine). */
function km(a: Pos, lat: number, lng: number) {
  const r = (d: number) => (d * Math.PI) / 180;
  const h = Math.sin(r(lat - a.lat) / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(lat)) * Math.sin(r(lng - a.lng) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}
const fmtKm = (d: number) => (d < 1 ? `${Math.round(d * 1000)} m` : `${d.toFixed(d < 10 ? 1 : 0)} km`);
type Filters = { q: string; free: boolean; ev: boolean; accessible: boolean; covered: boolean; maxKm: number };
const NO_FILTERS: Filters = { q: "", free: false, ev: false, accessible: false, covered: false, maxKm: 0 };

export default function FindParking() {
  const [params, setParams] = useSearchParams();
  const [win, setWin] = useState<Window>(() => windowFromParams(params));
  const [vtype, setVtype] = useState(params.get("type") || "");
  const nav = useNavigate();
  const valid = win.to > win.from;
  const start = valid ? atLocal(win.day, win.from) : "";
  const end = valid ? atLocal(win.day, win.to) : "";
  const offices = useFetchT<OfficeSummary[]>(() => (valid ? parkingApi.offices(start, end, vtype) : Promise.resolve([])), [start, end, vtype]);
  const vehicles = useFetchT<MyVehicle[]>(() => parkingApi.myVehicles(), []);
  useLiveRefresh(["booking"], offices.reload, 800);

  const update = (w: Window) => {
    setWin(w);
    setParams({ day: w.day, from: w.from, to: w.to, ...(vtype ? { type: vtype } : {}) }, { replace: true });
  };
  const open = (id: number) => nav(`/park/office/${id}?day=${win.day}&from=${win.from}&to=${win.to}`);
  const [f, setF] = useState<Filters>(NO_FILTERS);
  const [pos, setPos] = useState<Pos | null>(null);
  const [locating, setLocating] = useState(false);
  const [locError, setLocError] = useState("");
  const locate = () => {
    if (!navigator.geolocation) { setLocError("This browser cannot share your location"); return; }
    setLocating(true);
    setLocError("");
    navigator.geolocation.getCurrentPosition(
      (p) => { setPos({ lat: p.coords.latitude, lng: p.coords.longitude }); setLocating(false); },
      (e) => { setLocError(e.code === 1 ? "Location permission was refused" : "Your location could not be found"); setLocating(false); },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 },
    );
  };
  const data = offices.data;
  const all = useMemo(() => data || [], [data]);
  const list = useMemo(() => {
    const q = f.q.trim().toLowerCase();
    const withDist = all.map((o) => ({ o, d: pos && o.latitude != null && o.longitude != null ? km(pos, o.latitude, o.longitude) : null }));
    const kept = withDist.filter(({ o, d }) =>
      (!q || [o.name, o.city, o.address].some((x) => (x || "").toLowerCase().includes(q)))
      && (!f.free || o.slots_free > 0) && (!f.ev || o.ev_free > 0) && (!f.accessible || o.accessible_free > 0)
      && (!f.covered || o.is_covered) && (!f.maxKm || (d != null && d <= f.maxKm)));
    if (pos) kept.sort((a, b) => (a.d ?? 1e9) - (b.d ?? 1e9));
    return kept;
  }, [all, f, pos]);
  const filtered = f.q.trim() !== "" || f.free || f.ev || f.accessible || f.covered || f.maxKm > 0;
  const chip = (key: "free" | "ev" | "accessible" | "covered", label: string) => (
    <label className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm ring-1 cursor-pointer ${f[key] ? "bg-navy-900 text-white ring-navy-900" : "bg-white text-slate-700 ring-slate-300"}`}>
      <input type="checkbox" className="sr-only" checked={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.checked })} /> {label}
    </label>
  );
  const myTypes = [...new Set((vehicles.data || []).map((v) => v.vehicle_type))];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy-900">Book a parking slot</h1>
        <p className="text-sm text-slate-500 mt-1">Choose when you need parking, then an office.</p>
      </div>

      {vehicles.data && vehicles.data.length === 0 && (
        <div className="rounded-xl bg-amber-50 text-amber-900 ring-1 ring-amber-200 px-4 py-3 text-sm flex flex-wrap items-center gap-2">
          Add your vehicle first, so security knows it is yours.
          <Link to="/park/vehicles" className="font-semibold underline">Add a vehicle</Link>
        </div>
      )}

      <div className="bg-white rounded-xl ring-1 ring-slate-200 p-4 space-y-3">
        <WindowPicker value={win} onChange={update} />
        {myTypes.length > 1 && (
          <label className="flex items-center gap-2 text-sm text-slate-600">
            Vehicle type
            <select value={vtype} onChange={(e) => setVtype(e.target.value)} className="rounded-lg ring-1 ring-slate-300 py-1 px-2 text-sm">
              <option value="">All</option>
              {myTypes.map((t) => <option key={t} value={t}>{VEHICLE_LABEL[t]}</option>)}
            </select>
          </label>
        )}
        {!valid && <p role="alert" className="text-sm text-red-600">The end time must be after the start time.</p>}
        <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-100">
          <div className="relative flex-1 min-w-[12rem] mt-2">
            <Search size={15} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input type="search" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="Search office, city or area"
              aria-label="Search office, city or area" className="w-full rounded-lg ring-1 ring-slate-300 py-1.5 pl-8 pr-2 text-sm" />
          </div>
          <button type="button" onClick={locate} disabled={locating}
            className="mt-2 inline-flex items-center gap-1.5 rounded-lg ring-1 ring-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-60">
            <LocateFixed size={15} /> {locating ? "Finding you…" : pos ? "Update my location" : "Near me"}
          </button>
          {pos && (
            <select value={f.maxKm} onChange={(e) => setF({ ...f, maxKm: Number(e.target.value) })} aria-label="Distance"
              className="mt-2 rounded-lg ring-1 ring-slate-300 py-1.5 px-2 text-sm">
              <option value={0}>Any distance</option>
              {[1, 5, 10, 25, 50].map((d) => <option key={d} value={d}>Within {d} km</option>)}
            </select>
          )}
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filters">
          {chip("free", "Has free slots")}{chip("ev", "EV charging")}{chip("accessible", "Accessible")}{chip("covered", "Covered")}
          {filtered && <button type="button" onClick={() => setF(NO_FILTERS)} className="text-sm text-navy-700 underline px-1">Clear</button>}
        </div>
        {locError && <p role="alert" className="text-sm text-amber-700">{locError}</p>}
      </div>

      {offices.error && <p role="alert" className="text-sm text-red-600">Could not load offices: {offices.error.message}</p>}
      {offices.loading && !offices.data ? <Spinner /> : (
        <div className="grid grid-cols-1 lg:grid-cols-5 gap-5">
          <ul className="min-w-0 lg:col-span-3 space-y-3" aria-label="Offices">
            {list.map(({ o, d }) => {
              const full = o.slots_free === 0;
              return (
                <li key={o.id}>
                  <button type="button" onClick={() => open(o.id)}
                    className="w-full text-left bg-white rounded-xl ring-1 ring-slate-200 hover:ring-navy-300 p-4 flex items-center gap-4 transition">
                    <div className={`w-16 h-16 shrink-0 rounded-xl flex flex-col items-center justify-center ${full ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"}`}>
                      <span className="text-2xl font-bold tabular-nums leading-none">{o.slots_free}</span>
                      <span className="text-[11px] font-medium">free</span>
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="font-semibold text-slate-900 flex flex-wrap items-baseline gap-x-2">{o.name}
                        {d != null && <span className="text-xs font-normal text-slate-500">{fmtKm(d)} away</span>}</p>
                      <p className="text-sm text-slate-500 flex items-center gap-1 truncate"><MapPin size={13} className="shrink-0" /> {[o.address, o.city].filter(Boolean).join(", ") || "—"}</p>
                      <p className="text-xs text-slate-500 mt-1 flex flex-wrap gap-x-3 gap-y-1">
                        <span className="flex items-center gap-1"><Clock size={12} /> {o.is_24h ? "Open 24 hours" : `${o.open_time}–${o.close_time}`}</span>
                        {o.ev_free > 0 && <span className="flex items-center gap-1 text-sky-700"><BatteryCharging size={12} /> {o.ev_free} EV</span>}
                        {o.accessible_free > 0 && <span className="flex items-center gap-1 text-sky-700"><Accessibility size={12} /> {o.accessible_free} accessible</span>}
                        {o.visitor_free > 0 && <span className="flex items-center gap-1 text-violet-700"><UserRound size={12} /> {o.visitor_free} visitor</span>}
                        <span className="flex items-center gap-1"><Umbrella size={12} /> {o.is_covered ? "Covered" : "Open air"}</span>
                      </p>
                      {(o.facilities || []).length > 0 && (
                        <p className="mt-1.5 flex flex-wrap gap-1">
                          {o.facilities.slice(0, 4).map((x) => <span key={x} className="text-[11px] rounded-full bg-slate-100 text-slate-600 px-2 py-0.5">{x}</span>)}
                          {o.facilities.length > 4 && <span className="text-[11px] text-slate-500">+{o.facilities.length - 4} more</span>}
                        </p>
                      )}
                    </div>
                    <ChevronRight className="text-slate-400 shrink-0" size={20} />
                  </button>
                </li>
              );
            })}
            {list.length === 0 && valid && (
              <li className="bg-white rounded-xl ring-1 ring-slate-200 p-8 text-center text-sm text-slate-500">
                {all.length && filtered ? <>No office matches these filters. <button type="button" className="underline text-navy-700" onClick={() => setF(NO_FILTERS)}>Clear filters</button></> : "No offices with parking are set up yet."}
              </li>
            )}
          </ul>
          <div className="min-w-0 lg:col-span-2">
            <div className="lg:sticky lg:top-20">
              <OfficeMap offices={list.map((x) => x.o)} onSelect={open} className="h-64 lg:h-[26rem]" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
