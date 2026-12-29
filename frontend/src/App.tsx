import { useEffect, useState } from "react";
import { ApiClientError, apiFetch } from "./api/client";

type Tab = "upload" | "summary" | "transactions" | "questions";

interface HealthResponse {
  status: string;
  service: string;
}

const TABS: { id: Tab; label: string }[] = [
  { id: "upload", label: "Upload" },
  { id: "summary", label: "Summary" },
  { id: "transactions", label: "Transactions" },
  { id: "questions", label: "Questions" },
];

export function App() {
  const [activeTab, setActiveTab] = useState<Tab>("upload");
  const [health, setHealth] = useState<string>("checking...");
  const [apiError, setApiError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<HealthResponse>("/health")
      .then((res) => {
        if (!cancelled) {
          setHealth(res.status === "ok" ? "Connected" : res.status);
          setApiError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setHealth("Offline");
          if (err instanceof ApiClientError) {
            setApiError(`${err.code}: ${err.message}`);
          } else {
            setApiError("Unable to reach backend service.");
          }
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <h1>Bank Statement Spend Analyzer</h1>
          <p className="subtitle">Temporary session analysis · SBI &amp; HDFC PDFs</p>
        </div>
        <div className="status-pill" aria-live="polite">
          API: {health}
        </div>
      </header>

      <nav className="tab-bar" aria-label="Main navigation">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={activeTab === tab.id ? "tab active" : "tab"}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {apiError && (
        <div className="error-banner" role="alert">
          {apiError}
        </div>
      )}

      <main className="panel">
        {activeTab === "upload" && (
          <section>
            <h2>Upload Statement</h2>
            <p>PDF upload and password unlock will be wired on Day 2.</p>
          </section>
        )}
        {activeTab === "summary" && (
          <section>
            <h2>Monthly Summary</h2>
            <p>Upload a statement to view reconciled monthly income and spend.</p>
          </section>
        )}
        {activeTab === "transactions" && (
          <section>
            <h2>Transactions</h2>
            <p>Extracted and categorised transactions will appear here.</p>
          </section>
        )}
        {activeTab === "questions" && (
          <section>
            <h2>Ask Questions</h2>
            <p>Ask natural-language questions over masked statement data.</p>
          </section>
        )}
      </main>
    </div>
  );
}
