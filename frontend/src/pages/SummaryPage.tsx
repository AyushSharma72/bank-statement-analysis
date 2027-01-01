import { useEffect, useState } from "react";
import { ApiClientError, apiFetch } from "../api/client";
import type { ReconciliationReport } from "./UploadPage";

interface MonthlySummary {
  month: string;
  income: string;
  spend: string;
  net_savings: string;
  transaction_count: number;
}

interface CategorySummary {
  category: string;
  total_spend: string;
  total_income: string;
  transaction_count: number;
  spend_percentage: string;
}

export interface StatementSummary {
  bank?: string | null;
  total_income: string;
  total_spend: string;
  net_savings: string;
  transaction_count: number;
  months: MonthlySummary[];
  categories: CategorySummary[];
  reconciliation?: ReconciliationReport | null;
}

interface SummaryPageProps {
  refreshKey: number;
  onActivity: () => void;
}

function formatINR(value: string): string {
  const num = Number(value);
  if (Number.isNaN(num)) return value;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function SummaryPage({ refreshKey, onActivity }: SummaryPageProps) {
  const [summary, setSummary] = useState<StatementSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    apiFetch<StatementSummary>("/api/summary")
      .then((data) => {
        if (!cancelled) {
          setSummary(data);
          onActivity();
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setSummary(null);
          if (err instanceof ApiClientError) {
            if (err.code === "SESSION_REQUIRED" || err.code === "NO_STATEMENT") {
              setError("Upload a bank statement PDF first to view your monthly summary.");
            } else {
              setError(`${err.code}: ${err.message}`);
            }
          } else {
            setError("Failed to load summary.");
          }
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [refreshKey, onActivity]);

  if (loading) {
    return (
      <section>
        <h2>Monthly Summary</h2>
        <p className="muted">Loading reconciled summary...</p>
      </section>
    );
  }

  if (error || !summary) {
    return (
      <section>
        <h2>Monthly Summary</h2>
        <p className="muted">{error ?? "No statement loaded."}</p>
      </section>
    );
  }

  const recon = summary.reconciliation;

  return (
    <section className="summary-section">
      <div className="section-header">
        <div>
          <h2>Monthly Summary {summary.bank ? `· ${summary.bank}` : ""}</h2>
          <p className="muted">{summary.transaction_count} reconciled transactions</p>
        </div>
        {recon && (
          <span
            className={
              recon.status === "matched" ? "recon-badge matched" : "recon-badge mismatch"
            }
          >
            {recon.status === "matched"
              ? "Reconciliation: Matched (100%)"
              : `Reconciliation: Mismatch (Row ${(recon.mismatch?.row_index ?? 0) + 1})`}
          </span>
        )}
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Total Income</span>
          <strong className="kpi-value positive">{formatINR(summary.total_income)}</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Total Spend</span>
          <strong className="kpi-value negative">{formatINR(summary.total_spend)}</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Net Savings</span>
          <strong className="kpi-value">{formatINR(summary.net_savings)}</strong>
        </div>
      </div>

      <h3>Month-by-Month Breakdown</h3>
      <div className="month-grid">
        {summary.months.map((m) => (
          <div key={m.month} className="month-card">
            <div className="month-card-head">
              <strong>{m.month}</strong>
              <span className="muted">{m.transaction_count} txns</span>
            </div>
            <div className="month-row">
              <span>Income</span>
              <span className="positive">{formatINR(m.income)}</span>
            </div>
            <div className="month-row">
              <span>Spend</span>
              <span className="negative">{formatINR(m.spend)}</span>
            </div>
            <div className="month-row total">
              <span>Net</span>
              <span>{formatINR(m.net_savings)}</span>
            </div>
          </div>
        ))}
      </div>

      <h3>Category Breakdown</h3>
      <div className="category-list">
        {summary.categories.map((cat) => {
          const pct = Math.min(100, Math.max(0, Number(cat.spend_percentage)));
          return (
            <div key={cat.category} className="category-row">
              <div className="category-meta">
                <span>
                  <strong>{cat.category}</strong>{" "}
                  <span className="muted">({cat.transaction_count})</span>
                </span>
                <span>
                  {formatINR(cat.total_spend)} · {cat.spend_percentage}%
                </span>
              </div>
              <div className="bar-track" aria-hidden="true">
                <div className="bar-fill" style={{ width: `${pct}%` }} />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
