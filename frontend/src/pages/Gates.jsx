import { useEffect, useState } from "react";
import { Copy, DoorOpen, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { del, get, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { fmtDateTime } from "../lib/format";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Select, Spinner, useFetch, useToast } from "../components/ui";

const EMPTY = { name: "", direction: "ENTRY", camera_id: null, open_policy: "REGISTERED", rfid_enabled: true, pulse_ms: 5000, is_active: true };
const POLICY = {
  REGISTERED: "Registered vehicles (employees, reserved, RFID cards)",
  ANY: "Every counted vehicle (not blacklisted): usual for exits",
  MANUAL: "Only by hand (Open button)",
};
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];

function CopyLink({ label, path }) {
  const toast = useToast();
  const url = `${window.location.origin}${path}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(url); toast("Link copied", "success"); } catch { toast("Copy failed: select the link and copy it", "error"); }
  };
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-slate-600">{label}</p>
      <div className="flex items-center gap-2 min-w-0">
        <code className="text-xs bg-slate-100 rounded px-2 py-1 truncate min-w-0 flex-1 select-all">{url}</code>
        <button type="button" onClick={copy} className="p-1.5 rounded hover:bg-slate-100 text-slate-600 shrink-0" aria-label={`Copy ${label}`} title={`Copy ${label}`}><Copy size={14} /></button>
      </div>
    </div>
  );
}

/** Open buttons for every active gate (used on this page and the Security Desk). */
export function GateButtons({ gates, onOpened }) {
  const toast = useToast();
  const [busy, setBusy] = useState(null);
  const open = async (g) => {
    setBusy(g.id);
    try {
      const r = await post(`/api/gates/${g.id}/open`, { reason: "" });
      toast(r.online ? `${g.name}: opening` : `${g.name} is offline: it opens when the controller connects (within 15 s)`, r.online ? "success" : "warning");
      onOpened?.();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(null);
    }
  };
  const list = (gates || []).filter((g) => g.is_active);
  if (!list.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {list.map((g) => (
        <Button key={g.id} variant={g.online ? "primary" : "secondary"} icon={DoorOpen} loading={busy === g.id} onClick={() => open(g)}
          title={g.online ? "Lift the barrier now" : "Controller offline"}>
          Open {g.name}{g.online ? "" : " (offline)"}
        </Button>
      ))}
    </div>
  );
}

export default function Gates() {
  const { can } = useAuth();
  const manage = can("gates.manage");
  const toast = useToast();
  const gates = useFetch(() => get("/api/gates"), []);
  const cams = useFetch(() => (manage ? get("/api/cameras").catch(() => []) : Promise.resolve([])), [manage]);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const t = setInterval(() => gates.reload(), 10000);
    return () => clearInterval(t);
  }, [gates.reload]); // eslint-disable-line react-hooks/exhaustive-deps

  const gateCams = (Array.isArray(cams.data) ? cams.data : cams.data?.items || []).filter((c) => !c.row_id);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const save = async () => {
    setBusy(true);
    try {
      const body = { name: form.name, direction: form.direction, camera_id: form.camera_id, open_policy: form.open_policy,
        rfid_enabled: form.rfid_enabled, pulse_ms: Number(form.pulse_ms), is_active: form.is_active };
      if (form.id) await put(`/api/gates/${form.id}`, body);
      else await post("/api/gates", body);
      toast(form.id ? "Gate saved" : "Gate added", "success");
      setForm(null);
      gates.reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const act = async (fn, msg) => {
    try { await fn(); toast(msg, "success"); gates.reload(); } catch (e) { toast(e.message, "error"); }
  };
  const list = gates.data || [];

  return (
    <div className="space-y-4">
      <PageHeader title="Gates & RFID" subtitle="Barriers that open for allowed vehicles, RFID cards or by hand">
        {manage && <Button icon={Plus} onClick={() => setForm({ ...EMPTY, direction: list.some((g) => g.direction === "ENTRY") ? "EXIT" : "ENTRY" })}>Add gate</Button>}
      </PageHeader>

      {LOCAL_HOSTS.includes(window.location.hostname) && manage && (
        <p className="text-sm bg-amber-50 text-amber-900 rounded-lg p-3">
          You opened the console as <b>{window.location.hostname}</b>: a gate controller cannot reach that address. Open it with this computer's
          network address (for example <code>http://192.168.1.20:8000</code>) before copying the links.
        </p>
      )}

      {!gates.data ? <Spinner /> : list.length === 0 ? (
        <Card><div className="text-center py-10 text-slate-500 space-y-2">
          <DoorOpen className="mx-auto text-slate-400" />
          <p>No gates yet. Add one for each barrier with a controller (ESP32 with a relay, optionally an RFID reader).</p>
        </div></Card>
      ) : (
        <>
          <Card title="Open a barrier"><GateButtons gates={list} onOpened={gates.reload} /></Card>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            {list.map((g) => (
              <Card key={g.id} className="min-w-0" title={<span className="flex items-center gap-2 flex-wrap">{g.name}
                <Badge color={g.direction === "ENTRY" ? "green" : "orange"}>{g.direction}</Badge>
                {!g.is_active ? <Badge color="slate">Off</Badge> : g.online ? <Badge color="green">Online</Badge> : <Badge color="amber">{g.last_seen_at ? "Offline" : "Never connected"}</Badge>}</span>}
                action={manage && (
                  <div className="flex gap-1">
                    <button type="button" className="p-1.5 rounded hover:bg-slate-100" aria-label={`Edit ${g.name}`} title="Edit" onClick={() => setForm({ ...g })}><Pencil size={15} /></button>
                    <button type="button" className="p-1.5 rounded hover:bg-slate-100" aria-label={`New link for ${g.name}`} title="New secret link"
                      onClick={() => window.confirm("Make new secret links? The controller stops working until you put the new links in it.") && act(() => post(`/api/gates/${g.id}/new-link`), "New links made")}><RefreshCw size={15} /></button>
                    <button type="button" className="p-1.5 rounded hover:bg-red-50 text-red-600" aria-label={`Delete ${g.name}`} title="Delete"
                      onClick={() => window.confirm(`Delete ${g.name}?`) && act(() => del(`/api/gates/${g.id}`), "Gate deleted")}><Trash2 size={15} /></button>
                  </div>
                )}>
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm mb-3">
                  <dt className="text-slate-500">Opens for</dt><dd>{POLICY[g.open_policy]}</dd>
                  <dt className="text-slate-500">Plate camera</dt><dd>{g.camera_name || "None (RFID / by hand only)"}</dd>
                  <dt className="text-slate-500">RFID cards</dt><dd>{g.rfid_enabled ? "On" : "Off"}</dd>
                  <dt className="text-slate-500">Last opened</dt><dd>{g.last_open_at ? `${fmtDateTime(g.last_open_at)} · ${g.last_open_reason}` : "—"}</dd>
                  {g.last_seen_ip && <><dt className="text-slate-500">Controller</dt><dd>{g.last_seen_ip} · {fmtDateTime(g.last_seen_at)}</dd></>}
                </dl>
                {manage && (
                  <div className="space-y-2">
                    <CopyLink label="Poll link (controller asks: open?)" path={g.feeds.poll} />
                    <CopyLink label="RFID link (controller sends card numbers)" path={g.feeds.rfid} />
                  </div>
                )}
              </Card>
            ))}
          </div>
        </>
      )}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? "Edit gate" : "Add gate"}
        footer={<><Button variant="secondary" onClick={() => setForm(null)}>Cancel</Button><Button loading={busy} onClick={save} disabled={!form?.name?.trim()}>Save</Button></>}>
        {form && (
          <div className="space-y-3">
            <div className="grid sm:grid-cols-2 gap-3">
              <Field label="Gate name *"><Input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Main gate in" autoFocus /></Field>
              <Field label="Direction"><Select value={form.direction} onChange={(e) => set("direction", e.target.value)} options={[{ value: "ENTRY", label: "Entry" }, { value: "EXIT", label: "Exit" }]} /></Field>
              <Field label="Plate camera at this barrier" className="sm:col-span-2">
                <Select value={form.camera_id ?? ""} onChange={(e) => set("camera_id", e.target.value ? Number(e.target.value) : null)}
                  options={[{ value: "", label: "None" }, ...gateCams.map((c) => ({ value: c.id, label: `${c.name} (${c.direction})` }))]} />
              </Field>
              <Field label="Opens automatically for" className="sm:col-span-2">
                <Select value={form.open_policy} onChange={(e) => set("open_policy", e.target.value)} options={Object.entries(POLICY).map(([value, label]) => ({ value, label }))} />
              </Field>
              <Field label="Barrier up for (ms)" hint="Servo barriers: how long it stays up. Relay: the barrier's own timer decides.">
                <Input type="number" min={500} max={60000} step={500} value={form.pulse_ms} onChange={(e) => set("pulse_ms", e.target.value)} />
              </Field>
            </div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.rfid_enabled} onChange={(e) => set("rfid_enabled", e.target.checked)} /> RFID cards open this gate (and count the vehicle in / out)</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={(e) => set("is_active", e.target.checked)} /> Gate on</label>
            <p className="text-xs text-slate-500">Blacklisted vehicles never open a gate. Simulated cameras never move a real barrier.</p>
          </div>
        )}
      </Modal>
    </div>
  );
}

/** "Open barrier" row for guards on the monitoring pages (nothing shown without gates or permission). */
export function GateBar() {
  const { can } = useAuth();
  const allowed = can("gates.open");
  const gates = useFetch(() => (allowed ? get("/api/gates").catch(() => []) : Promise.resolve([])), [allowed]);
  const active = (gates.data || []).filter((g) => g.is_active);
  if (!allowed || !active.length) return null;
  return (
    <div className="bg-white rounded-xl ring-1 ring-slate-200 p-3 flex flex-wrap items-center gap-3">
      <span className="text-sm font-medium text-slate-700 flex items-center gap-1"><DoorOpen size={16} /> Barriers</span>
      <GateButtons gates={active} onOpened={gates.reload} />
    </div>
  );
}
