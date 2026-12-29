import { Link } from "react-router-dom";
import BarChart from "../components/BarChart.jsx";
import { useStats } from "../hooks.js";

const ORDERS = [{ key: "orders", label: "Orders", color: "#3451D1" }];
const DECISIONS = [
  { key: "confirmed", label: "Confirmed", color: "#3451D1" },
  { key: "rejected", label: "Rejected", color: "#E0662B" },
];

export default function Dashboard({ id }) {
  const { stats, live } = useStats(id);

  if (!stats) {
    return (
      <p className="notice">
        Waiting for the live totals of event {id}. <Link to="/">Go to the sale</Link>.
      </p>
    );
  }
  const sold = stats.seats_total - stats.seats_left;

  return (
    <>
      <section className="billing">
        <div>
          <h1>{stats.event.name}</h1>
          <p>Live sales at {stats.event.venue}</p>
        </div>
        <p className="signal" data-live={live || undefined} role="status">
          {live ? "Updating every second" : "Connection lost, reconnecting"}
        </p>
      </section>

      <div className="board" data-stale={!live || undefined}>
        <div className="panel headline">
          <p><strong data-testid="seats-left">{stats.seats_left}</strong> of {stats.seats_total} seats left</p>
          <div className="meter" role="meter" aria-label="Seats sold" aria-valuemin={0} aria-valuemax={stats.seats_total} aria-valuenow={sold}>
            <div style={{ width: `${(sold / (stats.seats_total || 1)) * 100}%` }} />
          </div>
        </div>
        <dl className="panel totals">
          {[
            ["Orders per second", stats.orders_per_second, "rate"],
            ["Orders", stats.orders, "orders"],
            ["Confirmed", stats.confirmed, "confirmed"],
            ["Rejected", stats.rejected, "rejected"],
            ["Waiting", stats.pending, "pending"],
          ].map(([label, value, key]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd data-testid={key}>{value.toLocaleString("en")}</dd>
            </div>
          ))}
        </dl>
        <div className="panel">
          <BarChart title="Orders per second" data={stats.series} series={ORDERS} />
        </div>
        <div className="panel">
          <BarChart title="Decisions per second" data={stats.series} series={DECISIONS} />
        </div>
      </div>
      <Link className="quiet" to={`/events/${stats.event.id}`}>Back to the seat map</Link>
    </>
  );
}
