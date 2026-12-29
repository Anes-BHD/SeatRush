/** A two-part admission ticket: the show on the left, the seat on the torn-off stub. */
export default function Ticket({ eventName, venue, seat, buyer, stamp, tone, children }) {
  return (
    <div className="ticket">
      <div className="ticket-main">
        <h2>{eventName}</h2>
        <p>{venue}</p>
        {buyer && <p className="holder">Held for <strong>{buyer}</strong></p>}
        {children}
      </div>
      <div className="ticket-stub">
        <span>Seat</span>
        <strong>{seat || "?"}</strong>
      </div>
      {stamp && <div key={stamp} className={`stamp stamp-${tone}`}>{stamp}</div>}
    </div>
  );
}
