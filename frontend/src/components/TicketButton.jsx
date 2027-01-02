import { useState } from "react";
import QRCode from "qrcode";
import { Copy, ExternalLink, Share2, Ticket } from "lucide-react";
import { post } from "../lib/api";
import { Button, Modal, useToast } from "./ui";

/** Digital parking ticket of one visit: a link (and QR code) the driver opens on their phone. */
export default function TicketButton({ sessionId, plate }) {
  const toast = useToast();
  const [ticket, setTicket] = useState(null);
  const [busy, setBusy] = useState(false);
  const open = async (e) => {
    e?.stopPropagation();
    setBusy(true);
    try {
      const { path } = await post(`/api/sessions/${sessionId}/ticket`);
      const url = `${window.location.origin}${path}`;
      setTicket({ url, qr: await QRCode.toDataURL(url, { margin: 1, width: 240 }) });
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(ticket.url);
      toast("Ticket link copied", "success");
    } catch {
      toast("Copy failed: select the link and copy it", "error");
    }
  };
  const share = async () => {
    const text = `Parking ticket ${plate || ""}: ${ticket.url}`;
    if (navigator.share) {
      try { await navigator.share({ title: "Parking ticket", text, url: ticket.url }); } catch { /* cancelled */ }
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, "_blank", "noopener");
    }
  };
  return (
    <>
      <Button size="sm" variant="ghost" icon={Ticket} loading={busy} onClick={open} title="Digital ticket" aria-label={`Digital ticket for ${plate || "vehicle"}`}>Ticket</Button>
      <Modal open={!!ticket} onClose={() => setTicket(null)} title={`Digital ticket ${plate || ""}`}>
        {ticket && (
          <div className="space-y-3 text-center">
            <img src={ticket.qr} alt="QR code of the ticket link" className="mx-auto w-48 h-48" />
            <p className="text-sm text-slate-600">The driver scans this with their phone camera (or gets the link) to see the entry time and how long they have parked.</p>
            <code className="block text-xs bg-slate-100 rounded px-2 py-1 break-all select-all">{ticket.url}</code>
            <div className="flex flex-wrap justify-center gap-2">
              <Button size="sm" variant="secondary" icon={Copy} onClick={copy}>Copy link</Button>
              <Button size="sm" variant="secondary" icon={Share2} onClick={share}>Share</Button>
              <a href={ticket.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm text-navy-700 px-3 py-1.5"><ExternalLink size={14} /> Open</a>
            </div>
          </div>
        )}
      </Modal>
    </>
  );
}
