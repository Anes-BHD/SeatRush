import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import SeatMap from "../components/SeatMap.jsx";
import Ticket from "../components/Ticket.jsx";
import { useNow, usePolling } from "../hooks.js";
import { api, formatCountdown, keyFor } from "../lib.js";

export default function EventPage({ id }) {
  const base = `/api/events/${encodeURIComponent(id)}`;
  const event = usePolling(
    async () => {
      const data = await api(base);
      // The server's clock decides when the sale opens.
      return { ...data, opensAt: Date.parse(data.sale_starts_at) - Date.parse(data.server_time) + Date.now() };
    },
    5000,
    () => true,
  );
  const seats = usePolling(() => api(`${base}/seats`), 2000);

  if (event.error?.status === 404) {
    return <p className="notice">There is no event {id}. <Link to="/">Go to the first sale</Link>.</p>;
  }
  if (!event.data || !seats.data) {
    return <p className="notice">{event.error || seats.error ? "Reaching the box office…" : "Loading the hall…"}</p>;
  }
  return <Sale event={event.data} seats={seats.data} stale={Boolean(seats.error)} />;
}

function Sale({ event, seats, stale }) {
  const navigate = useNavigate();
  const now = useNow();
  const [picked, setPicked] = useState(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState(null);
  const [sending, setSending] = useState(false);
  const attempt = useRef(null);

  const open = now >= event.opensAt;
  const left = seats.filter((seat) => seat.available).length;
  const selected = picked && seats.find((seat) => seat.id === picked.id);

  // Someone else can take the picked seat while the buyer is typing.
  useEffect(() => {
    if (selected && !selected.available && !sending) {
      setPicked(null);
      setProblem(`Seat ${selected.label} has just been sold. Pick another one.`);
    }
  }, [selected, sending]);

  async function buy(e) {
    e.preventDefault();
    if (!open || !selected || !name.trim() || sending) return;
    attempt.current = keyFor(attempt.current, selected.id, name);
    setSending(true);
    setProblem(null);
    try {
      const order = await api("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": attempt.current.key },
        body: JSON.stringify({ seat_id: selected.id, buyer_name: name.trim() }),
      });
      navigate(`/orders/${order.id}`);
    } catch (error) {
      setProblem(error.status ? error.message : "No connection. Press Buy again; you will not be ordered twice.");
      setSending(false);
    }
  }

  let button = "Pick a seat";
  if (!open) button = "Sale not open yet";
  else if (sending) button = "Sending order…";
  else if (selected) button = `Buy seat ${selected.label}`;
  else if (left === 0) button = "Sold out";

  return (
    <>
      <section className="billing">
        <div>
          <h1>{event.name}</h1>
          <p>{event.venue}</p>
        </div>
        <div className="clock" role="timer">
          {open ? (
            <>
              <strong>{left}</strong>
              <span>of {seats.length} seats left</span>
            </>
          ) : (
            <>
              <strong>{formatCountdown(event.opensAt - now)}</strong>
              <span>until the sale opens</span>
            </>
          )}
        </div>
      </section>

      <div className="sale">
        <div>
          <SeatMap
            seats={seats}
            selected={selected}
            onSelect={(seat) => {
              setPicked(seat);
              setProblem(null);
            }}
          />
          {stale && <p className="hint">The seat map is not updating. Trying again.</p>}
        </div>

        <form className="counter" onSubmit={buy}>
          <Ticket eventName={event.name} venue={event.venue} seat={selected?.label} buyer={name.trim()} />
          <label htmlFor="buyer">Name on the ticket</label>
          <input id="buyer" value={name} maxLength={80} autoComplete="name" onChange={(e) => setName(e.target.value)} />
          <button className="buy" disabled={!open || !selected || !name.trim() || sending}>{button}</button>
          {problem && <p className="problem" role="alert">{problem}</p>}
          <p className="hint">
            {selected && !name.trim() ? "Add your name to buy this seat." : "No payment is taken in this version."}
          </p>
          <Link className="quiet" to={`/dashboard/${event.id}`}>Watch live sales</Link>
        </form>
      </div>
    </>
  );
}
