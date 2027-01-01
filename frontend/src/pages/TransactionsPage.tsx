import { useCallback, useEffect, useState } from "react";
import { ALLOWED_CATEGORIES, ApiClientError, apiFetch } from "../api/client";

interface TransactionRow {
  id: number;
  txn_date: string;
  narration: string;
  debit: string;
  credit: string;
  balance: string;
  category: string;
}

interface TransactionsResponse {
  transactions: TransactionRow[];
  total_count: number;
  filtered_count: number;
}

interface TransactionsPageProps {
  refreshKey: number;
  onActivity: () => void;
}

export function TransactionsPage({ refreshKey, onActivity }: TransactionsPageProps) {
  const [rows, setRows] = useState<TransactionRow[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [month, setMonth] = useState("");
  const [category, setCategory] = useState("");
  const [txType, setTxType] = useState<"" | "debit" | "credit">("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<number | null>(null);

  const loadTransactions = useCallback(async () => {
    setLoading(true);
    setError(null);
    const params = new URLSearchParams();
    if (month) params.set("month", month);
    if (category) params.set("category", category);
    if (txType) params.set("type", txType);
    if (search.trim()) params.set("search", search.trim());

    const qs = params.toString();
    try {
      const data = await apiFetch<TransactionsResponse>(
        `/api/transactions${qs ? `?${qs}` : ""}`,
      );
      setRows(data.transactions);
      setTotalCount(data.total_count);
      onActivity();
    } catch (err: unknown) {
      setRows([]);
      if (err instanceof ApiClientError) {
        if (err.code === "SESSION_REQUIRED" || err.code === "NO_STATEMENT") {
          setError("Upload a bank statement PDF first to explore transactions.");
        } else {
          setError(`${err.code}: ${err.message}`);
        }
      } else {
        setError("Failed to load transactions.");
      }
    } finally {
      setLoading(false);
    }
  }, [month, category, txType, search, onActivity]);

  useEffect(() => {
    void loadTransactions();
  }, [loadTransactions, refreshKey]);

  const handleCategoryChange = async (id: number, newCategory: string) => {
    setSavingId(id);
    setError(null);
    try {
      const updated = await apiFetch<TransactionRow>(`/api/transactions/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category: newCategory }),
      });
      setRows((prev) => prev.map((r) => (r.id === id ? updated : r)));
      onActivity();
    } catch (err: unknown) {
      if (err instanceof ApiClientError) {
        setError(`${err.code}: ${err.message}`);
      } else {
        setError("Failed to update category.");
      }
    } finally {
      setSavingId(null);
    }
  };

  const availableMonths = Array.from(
    new Set(rows.map((r) => r.txn_date.slice(0, 7))),
  ).sort();

  return (
    <section className="transactions-section">
      <div className="section-header">
        <div>
          <h2>Transactions</h2>
          <p className="muted">
            Showing {rows.length} of {totalCount} transactions
          </p>
        </div>
      </div>

      <div className="filter-bar">
        <input
          type="search"
          placeholder="Search narration or category..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search transactions"
        />
        <select
          value={month}
          onChange={(e) => setMonth(e.target.value)}
          aria-label="Filter by month"
        >
          <option value="">All months</option>
          {availableMonths.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          aria-label="Filter by category"
        >
          <option value="">All categories</option>
          {ALLOWED_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <select
          value={txType}
          onChange={(e) => setTxType(e.target.value as "" | "debit" | "credit")}
          aria-label="Filter by type"
        >
          <option value="">All types</option>
          <option value="debit">Debits only</option>
          <option value="credit">Credits only</option>
        </select>
      </div>

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      {loading ? (
        <p className="muted">Loading transactions...</p>
      ) : rows.length === 0 ? (
        <p className="muted">No transactions match the selected filters.</p>
      ) : (
        <div className="table-wrap">
          <table className="tx-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Narration</th>
                <th>Category</th>
                <th className="num">Debit</th>
                <th className="num">Credit</th>
                <th className="num">Balance</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((tx) => (
                <tr key={tx.id}>
                  <td className="nowrap">{tx.txn_date}</td>
                  <td className="narration-cell">{tx.narration}</td>
                  <td>
                    <select
                      value={tx.category}
                      disabled={savingId === tx.id}
                      onChange={(e) => void handleCategoryChange(tx.id, e.target.value)}
                      aria-label={`Category for ${tx.narration}`}
                    >
                      {ALLOWED_CATEGORIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="num negative">
                    {Number(tx.debit) > 0 ? tx.debit : "-"}
                  </td>
                  <td className="num positive">
                    {Number(tx.credit) > 0 ? tx.credit : "-"}
                  </td>
                  <td className="num">{tx.balance}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
