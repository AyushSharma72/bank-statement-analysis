import { ChangeEvent, DragEvent, FormEvent, useRef, useState } from "react";
import { ApiClientError, apiFetch } from "../api/client";

export type BankOption = "sbi" | "hdfc";

export interface ReconciliationMismatch {
  row_index: number;
  reason: string;
  expected_balance: string;
  actual_balance: string;
  txn_date?: string | null;
}

export interface ReconciliationReport {
  status: "matched" | "mismatch";
  total_debits: string;
  total_credits: string;
  transaction_count: number;
  mismatch?: ReconciliationMismatch | null;
}

export interface UploadResult {
  status: string;
  page_count: number;
  was_encrypted: boolean;
  bank?: string | null;
  transaction_count?: number;
  reconciliation?: ReconciliationReport | null;
}

const MAX_BYTES = 10 * 1024 * 1024;

interface UploadPageProps {
  onUploadSuccess?: () => void;
}

export function UploadPage({ onUploadSuccess }: UploadPageProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [bank, setBank] = useState<BankOption | "">("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);

  const selectFile = (candidate: File | null) => {
    setError(null);
    setResult(null);
    if (!candidate) {
      setFile(null);
      return;
    }
    if (candidate.type && candidate.type !== "application/pdf") {
      setError("Please select a PDF file.");
      return;
    }
    if (candidate.size > MAX_BYTES) {
      setError("File exceeds the 10 MB upload limit.");
      return;
    }
    setFile(candidate);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    const dropped = e.dataTransfer.files?.[0] ?? null;
    selectFile(dropped);
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] ?? null;
    selectFile(picked);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError("Choose a bank statement PDF first.");
      return;
    }
    if (!bank) {
      setError("Please select your bank (SBI or HDFC).");
      return;
    }

    setIsSubmitting(true);
    setError(null);
    setResult(null);

    const formData = new FormData();
    formData.append("file", file);
    formData.append("bank", bank);
    if (password) {
      formData.append("password", password);
    }

    try {
      const data = await apiFetch<UploadResult>("/api/upload", {
        method: "POST",
        body: formData,
      });
      setResult(data);
      setPassword("");
      onUploadSuccess?.();
    } catch (err: unknown) {
      if (err instanceof ApiClientError) {
        setError(`${err.code}: ${err.message}`);
      } else {
        setError("Upload failed. Please check your connection and try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section className="upload-section">
      <h2>Upload Bank Statement</h2>
      <p className="muted">
        Supports text-based SBI or HDFC PDFs up to 10 MB (100 pages max). Password-protected PDFs
        are unlocked in memory and never saved to disk.
      </p>

      <form onSubmit={handleSubmit} className="upload-form">
        <div
          className={isDragging ? "dropzone dragging" : "dropzone"}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          onClick={() => inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
        >
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf,.pdf"
            onChange={handleFileChange}
            hidden
          />
          {file ? (
            <div>
              <strong>{file.name}</strong>
              <p className="muted">{(file.size / 1024).toFixed(1)} KB · Click or drop to replace</p>
            </div>
          ) : (
            <div>
              <strong>Drop your PDF here</strong>
              <p className="muted">or click to browse</p>
            </div>
          )}
        </div>

        <div className="field">
          <label htmlFor="bank-select">
            Bank <span className="required-mark">*</span>
          </label>
          <select
            id="bank-select"
            value={bank}
            onChange={(e) => setBank(e.target.value as BankOption | "")}
            required
          >
            <option value="" disabled>
              Select your bank...
            </option>
            <option value="sbi">SBI (State Bank of India)</option>
            <option value="hdfc">HDFC Bank</option>
          </select>
        </div>

        <div className="field">
          <label htmlFor="pdf-password">PDF Password (optional)</label>
          <div className="password-row">
            <input
              id="pdf-password"
              type={showPassword ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password if statement is locked"
              autoComplete="off"
            />
            <button
              type="button"
              className="secondary-btn"
              onClick={() => setShowPassword((prev) => !prev)}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>
        </div>

        {error && (
          <div className="error-banner" role="alert">
            {error}
          </div>
        )}

        {result && (
          <div className="success-banner" role="status">
            <div>
              Statement validated and unlocked ({result.page_count} page
              {result.page_count === 1 ? "" : "s"}
              {result.was_encrypted ? ", password-protected" : ""}
              {result.bank ? `, ${result.bank}` : ""}
              {typeof result.transaction_count === "number"
                ? `, ${result.transaction_count} transactions`
                : ""}
              ).
            </div>
            {result.reconciliation && (
              <div className="reconcile-summary">
                <strong>
                  Reconciliation:{" "}
                  {result.reconciliation.status === "matched" ? "Matched" : "Mismatch"}
                </strong>{" "}
                · Debits: ₹{result.reconciliation.total_debits} · Credits: ₹
                {result.reconciliation.total_credits}
                {result.reconciliation.mismatch && (
                  <div className="reconcile-mismatch">
                    Failed at row {result.reconciliation.mismatch.row_index + 1} (
                    {result.reconciliation.mismatch.reason}): expected ₹
                    {result.reconciliation.mismatch.expected_balance}, got ₹
                    {result.reconciliation.mismatch.actual_balance}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        <button type="submit" className="primary-btn" disabled={!file || !bank || isSubmitting}>
          {isSubmitting ? "Validating & Unlocking..." : "Upload & Unlock"}
        </button>
      </form>
    </section>
  );
}
