import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Ticket from "../components/Ticket.jsx";
import { usePolling } from "../hooks.js";
import { api, isFinal } from "../lib.js";

const STATES = {
  pending: {
    stamp: "In line", tone: "wait", step: 1,
    title: "Your order is in",
    text: "We are checking that the seat is still free. This page updates by itself.",
  },
  confirmed: {
    stamp: "Confirmed", tone: "good", step: 2,
    title: "The seat is yours",
    text: "Your ticket is being printed. This page updates by itself.",
  },
  ticket_ready: {
    stamp: "Admit one", tone: "good", step: 3,
    title: "Your ticket is ready",
    text: "Download the PDF and keep it for the door.",
  },
  rejected: {
    stamp: "Seat taken", tone: "bad", step: 1,
    title: "Someone else got this seat",
    text: "Their order arrived first. You have not been charged. Other seats may still be free.",
  },
};

const STEPS = ["Order placed", "Seat confirmed", "Ticket ready"];

export default function OrderPage({ id }) {
  const { data: order, error } = usePolling(
    () => api(`/api/orders/${encodeURIComponent(id)}`),
    1500,
    (data) => isFinal(data.status),
  );
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    setSlow(false);
    const timer = setTimeout(() => setSlow(true), 12000);
    return () => clearTimeout(timer);
  }, [order?.status]);

  if (!order) {
    if (error?.status === 404 || error?.status === 422) {
      return <p className="notice">There is no order at this address. <Link to="/">Go to the sale</Link>.</p>;
    }
    return <p className="notice">{error ? "Reaching the box office…" : "Finding your order…"}</p>;
  }

  const state = STATES[order.status];
  return (
    <section className="order" data-status={order.status}>
      <div aria-live="polite">
        <h1>{state.title}</h1>
        <p>{state.text}</p>
      </div>

      <Ticket
        eventName={order.event_name}
        venue={order.venue}
        seat={order.seat_label}
        buyer={order.buyer_name}
        stamp={state.stamp}
        tone={state.tone}
      />

      {order.status !== "rejected" && (
        <ol className="steps">
          {STEPS.map((step, index) => (
            <li key={step} data-done={index < state.step || undefined}>{step}</li>
          ))}
        </ol>
      )}

      {order.status === "ticket_ready" && (
        <a className="buy" href={`/api/orders/${order.id}/ticket`} download>Download ticket</a>
      )}
      {order.status === "rejected" && <Link className="buy" to={`/events/${order.event_id}`}>Pick another seat</Link>}

      {!isFinal(order.status) && slow && (
        <p className="hint">This is taking longer than usual. Your order is saved, so you can come back to this address.</p>
      )}
      {error && !isFinal(order.status) && <p className="hint">Connection lost. Trying again.</p>}
      <p className="hint">Order {order.id}</p>
    </section>
  );
}
