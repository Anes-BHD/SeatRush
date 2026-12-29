import { seatRows } from "../lib.js";

export default function SeatMap({ seats, selected, onSelect }) {
  return (
    <div className="hall">
      <div className="stage">Stage</div>
      <div className="rows">
        {seatRows(seats).map(([row, rowSeats]) => (
          <div className="row" key={row}>
            <span className="row-name" aria-hidden="true">{row}</span>
            <div className="row-seats">
              {rowSeats.map((seat, index) => {
                // Seats away from the centre sit a little higher, curving around the stage.
                const offCentre = (index - (rowSeats.length - 1) / 2) / (rowSeats.length / 2 || 1);
                return (
                  <button
                    type="button"
                    key={seat.id}
                    className="seat"
                    style={{ "--lift": `${-(offCentre ** 2) * 14}px` }}
                    data-aisle={index === Math.floor(rowSeats.length / 2) || undefined}
                    disabled={!seat.available}
                    aria-pressed={selected?.id === seat.id}
                    aria-label={`Seat ${seat.label}, ${seat.available ? "available" : "sold"}`}
                    onClick={() => onSelect(seat)}
                  >
                    {seat.label.slice(row.length)}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <ul className="legend">
        <li><i className="key key-free" />Available</li>
        <li><i className="key key-picked" />Your pick</li>
        <li><i className="key key-sold" />Sold</li>
      </ul>
    </div>
  );
}
