import { useState } from "react";

const WIDTH = 600;
const HEIGHT = 160;
const LEFT = 34;

/** Round the top of the y axis up to 1, 2 or 5 times a power of ten. */
export function niceMax(value) {
  if (value <= 4) return 4;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 5, 10].map((step) => step * power).find((step) => step >= value);
}

/** One stacked bar per second for the last minute, the newest on the right. */
export default function BarChart({ title, data, series }) {
  const [hover, setHover] = useState(null);
  const max = niceMax(Math.max(...data.map((d) => series.reduce((sum, s) => sum + d[s.key], 0))));
  const slot = (WIDTH - LEFT) / data.length;
  const scale = (value) => (value / max) * HEIGHT;
  const ago = (index) => `${data.length - index}s ago`;
  const describe = (index) => series.map((s) => `${data[index][s.key]} ${s.label.toLowerCase()}`).join(", ");

  return (
    <figure className="chart">
      <figcaption>
        <h2>{title}</h2>
        {series.length > 1 && (
          <ul className="legend">
            {series.map((s) => (
              <li key={s.key}><i className="key" style={{ background: s.color }} />{s.label}</li>
            ))}
          </ul>
        )}
      </figcaption>
      <p className="readout">
        {hover === null ? "Point at a bar to read it." : `${ago(hover)}: ${describe(hover)}`}
      </p>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT + 30}`} role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((part) => (
          <g key={part}>
            <line className="grid" x1={LEFT} x2={WIDTH} y1={8 + HEIGHT * (1 - part)} y2={8 + HEIGHT * (1 - part)} />
            <text x={LEFT - 6} y={12 + HEIGHT * (1 - part)} textAnchor="end">{max * part}</text>
          </g>
        ))}
        {data.map((d, index) => {
          let top = 8 + HEIGHT;
          return (
            <g key={index} onMouseEnter={() => setHover(index)} onClick={() => setHover(index)}>
              <rect className="hit" data-on={hover === index || undefined} x={LEFT + index * slot} y={8} width={slot} height={HEIGHT} />
              {series.map((s) => {
                const height = scale(d[s.key]);
                if (!height) return null;
                const gap = top < 8 + HEIGHT ? 2 : 0;
                top -= height;
                return (
                  <rect key={s.key} fill={s.color} x={LEFT + index * slot + 1} y={top}
                    width={slot - 2} height={Math.max(height - gap, 1)} rx={1.5} />
                );
              })}
            </g>
          );
        })}
        <text x={LEFT} y={HEIGHT + 26}>1 min ago</text>
        <text x={WIDTH} y={HEIGHT + 26} textAnchor="end">now</text>
      </svg>
      <details>
        <summary>Show as a table</summary>
        <div className="table-scroll">
          <table>
            <thead>
              <tr><th>When</th>{series.map((s) => <th key={s.key}>{s.label}</th>)}</tr>
            </thead>
            <tbody>
              {data.map((d, index) => ({ d, index }))
                .filter(({ d }) => series.some((s) => d[s.key]))
                .reverse()
                .map(({ d, index }) => (
                  <tr key={index}><td>{ago(index)}</td>{series.map((s) => <td key={s.key}>{d[s.key]}</td>)}</tr>
                ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
