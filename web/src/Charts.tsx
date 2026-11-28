import { useState } from "react";
import CountUp from "./CountUp";

export type PipelineStep = { label: string; value: number; tone?: "removed" };

export function Pipeline({ steps }: { steps: PipelineStep[] }) {
  return (
    <ol className="pipeline" aria-label="Last check, step by step">
      <span className="pipeline-line" aria-hidden="true">
        <span className="pipeline-line-fill" />
      </span>
      {steps.map((step, index) => (
        <li
          key={step.label}
          className={step.tone ? `pipeline-node ${step.tone}` : "pipeline-node"}
          style={{ animationDelay: `${300 + index * 260}ms` }}
        >
          <span className="pipeline-dot" style={{ animationDelay: `${300 + index * 260}ms` }} />
          <strong>
            <CountUp value={step.value} />
          </strong>
          <span>{step.label}</span>
        </li>
      ))}
    </ol>
  );
}

type Tip = { label: string; value: string; x: number; y: number } | null;

export type Bucket = { label: string; short: string; value: number; emphasis: boolean };

export function Columns({ buckets, unit }: { buckets: Bucket[]; unit: string }) {
  const [tip, setTip] = useState<Tip>(null);
  const top = Math.max(1, ...buckets.map((bucket) => bucket.value));

  return (
    <div className="columns-chart">
      <div className="columns-plot" onPointerLeave={() => setTip(null)}>
        <span className="columns-grid top" aria-hidden="true">
          <em>{top}</em>
        </span>
        <span className="columns-grid base" aria-hidden="true">
          <em>0</em>
        </span>
        {buckets.map((bucket, index) => {
          const text = `${bucket.value} ${bucket.value === 1 ? unit : unit + "s"}`;
          const show = (target: HTMLElement) => {
            const box = target.getBoundingClientRect();
            const parent = target.parentElement!.getBoundingClientRect();
            setTip({ label: bucket.label, value: text, x: box.left - parent.left + box.width / 2, y: box.top - parent.top });
          };
          return (
            <button
              key={bucket.label}
              type="button"
              className="column-slot"
              aria-label={`${bucket.label}: ${text}`}
              onPointerEnter={(event) => show(event.currentTarget.firstElementChild as HTMLElement)}
              onFocus={(event) => show(event.currentTarget.firstElementChild as HTMLElement)}
              onBlur={() => setTip(null)}
            >
              <span
                className={bucket.emphasis ? "column emphasis" : "column"}
                style={{ height: `${(bucket.value / top) * 100}%`, animationDelay: `${index * 45}ms` }}
              >
              </span>
              {index % 2 === 0 && <span className="column-label">{bucket.short}</span>}
            </button>
          );
        })}
        {tip && (
          <span className="chart-tip" style={{ left: tip.x, top: tip.y }} role="status">
            <strong>{tip.value}</strong>
            <span>{tip.label}</span>
          </span>
        )}
      </div>
    </div>
  );
}

export type BarRow = { label: string; value: number };

export function RankedBars({ rows, total }: { rows: BarRow[]; total: number }) {
  const top = Math.max(1, ...rows.map((row) => row.value));
  return (
    <ul className="ranked-bars">
      {rows.map((row, index) => (
        <li
          key={row.label}
          className="ranked-row"
          aria-label={`${row.label}: ${row.value} of ${total}`}
          title={`${row.label}: ${row.value} of ${total}`}
        >
          <span className="ranked-label">{row.label}</span>
          <span className="ranked-track">
            <span
              className="ranked-fill"
              style={{ width: `${(row.value / top) * 100}%`, animationDelay: `${200 + index * 70}ms` }}
            />
          </span>
          <span className="ranked-value">
            <CountUp value={row.value} />
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Meter({ value, limit }: { value: number; limit: number }) {
  const share = limit > 0 ? Math.min(1, value / limit) : 0;
  return (
    <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={limit} aria-valuenow={value}>
      <span className="meter-fill" style={{ width: `${share * 100}%` }} />
    </div>
  );
}
