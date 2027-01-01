import { useCallback, useEffect, useState } from "react";
import { ApiClientError, apiFetch } from "./api/client";
import { SummaryPage } from "./pages/SummaryPage";
import { TransactionsPage } from "./pages/TransactionsPage";
import { UploadPage } from "./pages/UploadPage";

type Tab = "upload" | "summary" | "transactions" | "questions";

interface HealthResponse {
  status: string;
  service: string;
}

interface SessionStatusResponse {
  status: string;
  has_statement: boolean;
}

const SESSION_TTL_SECONDS = 15 * 60;

const TABS: { id: Tab; label: string }[] = [
  { id: "upload", label: "Upload" },
  { id: "summary", label: "Summary" },
  { id: "transactions", label: "Transactions" },
  { id: "questions", label: "Questions" },
];

function formatCountdown(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function App() {
  const [activeTab, setActiveTab] = useState<Tab>("upload");
  const [health, setHealth] = useState<string>("checking...");
  const [apiError, setApiError] = useState<string | null>(null);
  const [sessionActive, setSessionActive] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [refreshKey, setRefreshKey] = useState(0);
  const [isDeleting, setIsDeleting] = useState(false);

  const resetSessionTimer = useCallback(() => {
    setSessionActive(true);
    setSecondsLeft(SESSION_TTL_SECONDS);
  }, []);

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

    apiFetch<SessionStatusResponse>("/api/session")
      .then((res) => {
        if (!cancelled && res.status === "active") {
          setSessionActive(true);
          setSecondsLeft(SESSION_TTL_SECONDS);
        }
      })
      .catch(() => {
        // No active session yet; this is expected on initial visit.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!sessionActive) return;
    const timer = window.setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          setSessionActive(false);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [sessionActive]);

  const handleDeleteNow = async () => {
    setIsDeleting(true);
    setApiError(null);
    try {
      await apiFetch<{ status: string }>("/api/session", { method: "DELETE" });
      setSessionActive(false);
      setSecondsLeft(0);
      setRefreshKey((k) => k + 1);
      setActiveTab("upload");
    } catch (err: unknown) {
      if (err instanceof ApiClientError) {
        setApiError(`${err.code}: ${err.message}`);
      } else {
        setApiError("Failed to delete session.");
      }
    } finally {
      setIsDeleting(false);
    }
  };

  const handleUploadSuccess = () => {
    resetSessionTimer();
    setRefreshKey((k) => k + 1);
  };

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <h1>Bank Statement Spend Analyzer</h1>
          <p className="subtitle">Temporary session analysis · SBI &amp; HDFC PDFs</p>
        </div>
        <div className="header-actions">
          {sessionActive && (
            <>
              <span className="status-pill timer-pill" aria-live="polite">
                Session: {formatCountdown(secondsLeft)}
              </span>
              <button
                type="button"
                className="danger-button"
                disabled={isDeleting}
                onClick={() => void handleDeleteNow()}
              >
                {isDeleting ? "Deleting..." : "Delete now"}
              </button>
            </>
          )}
          <div className="status-pill" aria-live="polite">
            API: {health}
          </div>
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
        {activeTab === "upload" && <UploadPage onUploadSuccess={handleUploadSuccess} />}
        {activeTab === "summary" && (
          <SummaryPage refreshKey={refreshKey} onActivity={resetSessionTimer} />
        )}
        {activeTab === "transactions" && (
          <TransactionsPage refreshKey={refreshKey} onActivity={resetSessionTimer} />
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
