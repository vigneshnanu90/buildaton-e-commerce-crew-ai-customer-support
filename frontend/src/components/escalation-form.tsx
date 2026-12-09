"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Clock, Loader2, Mail, Paperclip, Send } from "lucide-react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/api/http";
import type { EscalationTicket, Order } from "@/lib/types";
import { useChat } from "./providers";
import { CUSTOMER } from "@/lib/customer";
import { AttachButton, FileChip, UploadStatus, useUploader } from "./uploads";

/** What the customer filled in, shown on the confirmation so it's clear the form above was sent. */
type SentForm = { subject: string; order_id?: string };

export function TicketConfirmation({ ticket, sent, compact = false, duplicate = false }: {
  ticket: EscalationTicket; sent?: SentForm; compact?: boolean; duplicate?: boolean;
}) {
  const emailed = ticket.status === "sent";
  if (duplicate)
    return (
      <div className={`rounded-xl border border-amber/30 bg-amber/10 ${compact ? "p-3" : "p-5"}`} data-testid="duplicate-ticket">
        <p className="flex items-center gap-2 font-medium text-amber"><Clock className="size-5" /> You already have an open ticket for this</p>
        <p className="mt-1.5 text-sm text-[#d8d6f5]">
          Ticket <span className="font-mono font-semibold">{ticket.ticket_id}</span> was opened{" "}
          {new Date(ticket.created_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}.
          The team will reply by email {ticket.expected_response}, so no second ticket was created (one per issue every 24 hours).
        </p>
      </div>
    );
  return (
    <div className={`rounded-xl border border-mint/30 bg-mint/10 ${compact ? "p-3" : "p-5"}`}>
      <p className="flex items-center gap-2 font-medium text-mint">
        <CheckCircle2 className="size-5" /> {sent ? "Form sent: ticket created" : "Ticket created for our support team"}
      </p>
      {sent && (
        <p className="mt-1.5 text-sm text-[#d8d6f5]">
          <span className="text-muted">Subject:</span> {sent.subject}
          {sent.order_id && <> · <span className="text-muted">Order:</span> #{sent.order_id}</>}
        </p>
      )}
      <p className="mt-1.5 text-sm text-[#d8d6f5]">
        Ticket <span className="font-mono font-semibold">{ticket.ticket_id}</span>.{" "}
        {emailed
          ? <>We emailed the team with your conversation and will reply {ticket.expected_response}.</>
          : <>It&apos;s saved in our support queue with your conversation; the team will reply by email {ticket.expected_response}.</>}
      </p>
      {ticket.attachments?.length ? (
        <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-[#d8d6f5]">
          <Paperclip className="size-3.5" /> Attached: {ticket.attachments.join(", ")}
        </p>
      ) : null}
      {!emailed && (
        <p className="mt-1.5 flex items-center gap-1.5 text-xs text-amber"><Mail className="size-3.5" /> {ticket.status === "failed" || ticket.status === "needs_check"
          ? <>The email notification couldn&apos;t be sent; the team picks it up from the support queue.</>
          : <>The email notification couldn&apos;t be sent yet (status: queued). We retry automatically.</>}</p>
      )}
    </div>
  );
}

export function EscalationForm({ orderId, conversationId, compact = false, onSent }: {
  orderId?: string; conversationId?: string; compact?: boolean; onSent?: (t: EscalationTicket) => void;
}) {
  const chatFiles = useChat().files; // files already attached in this chat go with the email automatically
  const uploader = useUploader(conversationId);
  const [form, setForm] = useState({
    name: CUSTOMER.name, email: CUSTOMER.email, subject: orderId ? `Help with order #${orderId}` : "", message: "", order_id: orderId ?? "",
  });
  const [state, setState] = useState<"idle" | "sending" | "error">("idle");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  useEffect(() => { api.listOrders().then(setOrders).catch(() => setOrders([])); }, []);
  const [ticket, setTicket] = useState<EscalationTicket | null>(null);
  const [duplicate, setDuplicate] = useState<EscalationTicket | null>(null);
  // the form is much taller than the confirmation that replaces it: bring the confirmation into view
  // instead of leaving the chat list to jump when its scroll height drops
  const doneRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (ticket || duplicate) doneRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [ticket, duplicate]);
  const inChat = conversationId ? chatFiles : [];
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  if (ticket)
    return <div ref={doneRef}><TicketConfirmation ticket={ticket} sent={{ subject: form.subject, order_id: form.order_id || undefined }} compact={compact} /></div>;
  if (duplicate) return <div ref={doneRef}><TicketConfirmation ticket={duplicate} compact={compact} duplicate /></div>;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setState("sending");
    setErrorText(null);
    try {
      const ids = [...inChat, ...uploader.files].map((f) => f.attachment_id);
      const t = await api.escalate({ ...form, order_id: form.order_id || undefined, conversation_id: conversationId,
        ...(ids.length ? { attachment_ids: ids } : {}) });
      setTicket(t);
      onSent?.(t);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body.ticket) {
        setDuplicate(e.body.ticket as EscalationTicket); // one ticket per issue every 24 hours
        return;
      }
      setErrorText(e instanceof ApiError && e.status !== 0 ? e.message : null);
      setState("error");
    }
  };

  const field = "w-full rounded-xl border border-line bg-white/[0.04] px-3 py-2 text-sm placeholder:text-muted/70 focus:border-violet/60 focus:outline-none";
  return (
    <form onSubmit={submit} className={`space-y-3 ${compact ? "rounded-xl border border-line bg-white/[0.03] p-3" : ""}`}>
      {!compact && (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">Name<input required className={`${field} mt-1`} value={form.name} onChange={set("name")} /></label>
          <label className="text-sm">Email<input required type="email" className={`${field} mt-1`} value={form.email} onChange={set("email")} /></label>
        </div>
      )}
      <div className={`grid gap-3 ${compact ? "" : "sm:grid-cols-2"}`}>
        <label className="text-sm">Subject<input required className={`${field} mt-1`} placeholder="What do you need help with?" value={form.subject} onChange={set("subject")} /></label>
        <label className="text-sm">Related order <span className="text-muted">(optional)</span>
          <select className={`${field} mt-1`} value={form.order_id} onChange={set("order_id")}>
            <option value="">None</option>
            {orders.map((o) => <option key={o.order_id} value={o.order_id}>#{o.order_id} · {o.product_name}</option>)}
          </select>
        </label>
      </div>
      <label className="block text-sm">Message
        <textarea required rows={compact ? 3 : 5} className={`${field} mt-1 resize-y`} placeholder="Tell us what happened. Your chat history is attached automatically." value={form.message} onChange={set("message")} />
      </label>
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-1.5" aria-label="Files for the support team">
          {inChat.map((f) => <FileChip key={f.attachment_id} file={f} />)}
          {uploader.files.map((f) => <FileChip key={f.attachment_id} file={f} onRemove={() => uploader.remove(f.attachment_id)} />)}
          <span className="inline-flex items-center text-xs text-muted">
            <AttachButton onFiles={uploader.add} disabled={state === "sending"} label="Add proof (photo or PDF)" />
            {inChat.length + uploader.files.length ? "Add more" : "Add a photo or PDF as proof (max 5 MB)"}
          </span>
        </div>
        <UploadStatus uploading={uploader.uploading} error={uploader.error} />
      </div>
      {state === "error" && <p className="text-sm text-red-300">{errorText ?? "Couldn't send. Please try again."}</p>}
      <div className="flex items-center justify-between gap-3">
        <p className="flex items-center gap-1.5 text-xs text-muted"><Mail className="size-3.5" /> Sent via Gmail to support</p>
        <button disabled={state === "sending" || uploader.uploading} className="btn-primary flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium disabled:opacity-60">
          {state === "sending" ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />} Send to support
        </button>
      </div>
    </form>
  );
}
