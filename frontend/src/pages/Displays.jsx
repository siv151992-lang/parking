import { useEffect, useState } from "react";
import { Copy, Monitor, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { del, get, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Spinner, useFetch, useToast } from "../components/ui";

const EMPTY = {
  name: "", title: "PARKING", show_total: true, show_rows: true, show_offices: false,
  row_ids: [], office_ids: [], full_text: "FULL", line_width: 16, is_active: true,
};
const ONLINE_SECONDS = 120;
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];

/** The board's address as the board must use it (this server's network address). */
const fullUrl = (path) => `${window.location.origin}${path}`;

function seenText(s, now) {
  if (!s.last_seen_at) return { label: "Never connected", color: "slate" };
  const ago = Math.round((now - new Date(s.last_seen_at).getTime()) / 1000);
  if (ago < ONLINE_SECONDS) return { label: "Online", color: "green" };
  const mins = Math.round(ago / 60);
  return { label: mins < 120 ? `Last seen ${mins} min ago` : `Last seen ${new Date(s.last_seen_at).toLocaleString()}`, color: "amber" };
}

/** What the board shows, drawn like an LED board (amber text on black). */
function LedPreview({ id }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    let alive = true;
    const load = () => get(`/api/display-signs/${id}/preview`).then((d) => alive && setData(d)).catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => { alive = false; clearInterval(t); };
  }, [id]);
  if (!data) return <div className="h-24 rounded-lg bg-black" />;
  return (
    <pre className="rounded-lg bg-black text-amber-400 font-mono text-sm leading-6 p-3 overflow-x-auto" aria-label="Board preview">
      {data.lines.length ? data.lines.join("\n") : "(nothing to show: choose what the board shows)"}
    </pre>
  );
}

function CopyLink({ label, path, hint }) {
  const toast = useToast();
  const url = fullUrl(path);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      toast("Link copied", "success");
    } catch {
      toast("Copy failed: select the link and copy it", "error");
    }
  };
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-slate-600">{label}</p>
      <div className="flex items-center gap-2 min-w-0">
        <code className="text-xs bg-slate-100 rounded px-2 py-1 truncate min-w-0 flex-1 select-all">{url}</code>
        <button type="button" onClick={copy} className="p-1.5 rounded hover:bg-slate-100 text-slate-600 shrink-0" title={`Copy ${label}`} aria-label={`Copy ${label}`}><Copy size={14} /></button>
      </div>
      {hint && <p className="text-[11px] text-slate-500 mt-0.5">{hint}</p>}
    </div>
  );
}

function Picker({ label, items, value, onChange }) {
  if (!items.length) return null;
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <fieldset className="text-sm">
      <legend className="text-xs text-slate-500 mb-1">{label} <span className="text-slate-400">(none ticked = all)</span></legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {items.map((x) => (
          <label key={x.id} className="flex items-center gap-1.5"><input type="checkbox" checked={value.includes(x.id)} onChange={() => toggle(x.id)} /> {x.name}</label>
        ))}
      </div>
    </fieldset>
  );
}

export default function Displays() {
  const { can } = useAuth();
  const manage = can("occupancy.manage");
  const toast = useToast();
  const signs = useFetch(() => get("/api/display-signs"), []);
  const rows = useFetch(() => get("/api/rows").catch(() => []), []);
  const offices = useFetch(() => get("/api/offices").catch(() => []), []);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => { setNow(Date.now()); signs.reload(); }, 30000);
    return () => clearInterval(t);
  }, [signs.reload]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const save = async () => {
    setBusy(true);
    try {
      const body = { ...form, line_width: Number(form.line_width) };
      delete body.id;
      if (form.id) await put(`/api/display-signs/${form.id}`, body);
      else await post("/api/display-signs", body);
      toast(form.id ? "Display saved" : "Display added", "success");
      setForm(null);
      signs.reload();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const act = async (fn, msg) => {
    try { await fn(); toast(msg, "success"); signs.reload(); } catch (e) { toast(e.message, "error"); }
  };

  const local = LOCAL_HOSTS.includes(window.location.hostname);
  const list = signs.data || [];

  return (
    <div className="space-y-4">
      <PageHeader title="LED Displays" subtitle="Boards outside the car park showing free spaces">
        {manage && <Button icon={Plus} onClick={() => setForm({ ...EMPTY })}>Add display</Button>}
      </PageHeader>

      {local && (
        <p className="text-sm bg-amber-50 text-amber-900 rounded-lg p-3">
          You opened this console as <b>{window.location.hostname}</b>. A board cannot reach that address: open the console with this
          computer's network address (for example <code>http://192.168.1.20:8000</code>) and copy the links from there.
        </p>
      )}

      {!signs.data ? <Spinner /> : list.length === 0 ? (
        <Card><div className="text-center py-10 text-slate-500 space-y-2">
          <Monitor className="mx-auto text-slate-400" />
          <p>No displays yet. Add one for each LED board or screen at the entrance.</p>
        </div></Card>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          {list.map((s) => {
            const seen = seenText(s, now);
            return (
              <Card key={s.id} className="min-w-0" title={<span className="flex items-center gap-2">{s.name}
                {!s.is_active ? <Badge color="slate">Off</Badge> : <Badge color={seen.color}>{seen.label}</Badge>}</span>}
                action={manage && (
                  <div className="flex gap-1">
                    <button type="button" className="p-1.5 rounded hover:bg-slate-100" title="Edit" aria-label={`Edit ${s.name}`} onClick={() => setForm({ ...s })}><Pencil size={15} /></button>
                    <button type="button" className="p-1.5 rounded hover:bg-slate-100" title="New secret link" aria-label={`New link for ${s.name}`}
                      onClick={() => window.confirm("Make a new secret link? The board stops working until you put the new link in it.") && act(() => post(`/api/display-signs/${s.id}/new-link`), "New link made")}><RefreshCw size={15} /></button>
                    <button type="button" className="p-1.5 rounded hover:bg-red-50 text-red-600" title="Delete" aria-label={`Delete ${s.name}`}
                      onClick={() => window.confirm(`Delete ${s.name}?`) && act(() => del(`/api/display-signs/${s.id}`), "Display deleted")}><Trash2 size={15} /></button>
                  </div>
                )}>
                <div className="space-y-3">
                  <LedPreview id={s.id} key={`${s.id}-${JSON.stringify([s.title, s.show_total, s.show_rows, s.show_offices, s.row_ids, s.office_ids, s.full_text, s.line_width])}`} />
                  <CopyLink label="Web page (LED player / TV)" path={s.feeds.page} hint="Full-screen page that refreshes every 10 s: for LED boards that show a web page, or a TV" />
                  <CopyLink label="Text (ESP32 / Arduino / controller)" path={s.feeds.text} hint={`One line per item, ${s.line_width} characters`} />
                  <CopyLink label="JSON (programmable controller)" path={s.feeds.json} />
                  {s.last_seen_ip && <p className="text-[11px] text-slate-500">Last read from {s.last_seen_ip}</p>}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? "Edit display" : "Add display"}
        footer={<><Button variant="secondary" onClick={() => setForm(null)}>Cancel</Button><Button loading={busy} onClick={save} disabled={!form?.name?.trim()}>Save</Button></>}>
        {form && (
          <div className="space-y-4">
            <div className="grid sm:grid-cols-2 gap-3">
              <Field label="Display name *"><Input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Main gate board" autoFocus /></Field>
              <Field label="Top line"><Input value={form.title} maxLength={32} onChange={(e) => set("title", e.target.value)} placeholder="PARKING" /></Field>
              <Field label="Text when full"><Input value={form.full_text} maxLength={16} onChange={(e) => set("full_text", e.target.value)} /></Field>
              <Field label="Characters per line" hint="Lines up name and number in the text feed. Longer text scrolls on P10 boards"><Input type="number" min={8} max={64} value={form.line_width} onChange={(e) => set("line_width", e.target.value)} /></Field>
            </div>
            <fieldset className="space-y-2 text-sm">
              <legend className="text-xs text-slate-500 mb-1">Show on the board</legend>
              <label className="flex items-center gap-2"><input type="checkbox" checked={form.show_total} onChange={(e) => set("show_total", e.target.checked)} /> Total free spaces</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={form.show_rows} onChange={(e) => set("show_rows", e.target.checked)} /> Free spaces per row</label>
              {form.show_rows && <div className="pl-6"><Picker label="Rows" items={rows.data || []} value={form.row_ids} onChange={(v) => set("row_ids", v)} /></div>}
              <label className="flex items-center gap-2"><input type="checkbox" checked={form.show_offices} onChange={(e) => set("show_offices", e.target.checked)} /> Free booking slots per office</label>
              {form.show_offices && <div className="pl-6"><Picker label="Offices" items={offices.data || []} value={form.office_ids} onChange={(v) => set("office_ids", v)} /></div>}
            </fieldset>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={(e) => set("is_active", e.target.checked)} /> Display on (off: its links stop answering)</label>
          </div>
        )}
      </Modal>
    </div>
  );
}
