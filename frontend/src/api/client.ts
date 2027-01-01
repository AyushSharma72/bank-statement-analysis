export interface ApiErrorPayload {
  code: string;
  message: string;
  request_id?: string;
}

export class ApiClientError extends Error {
  public readonly code: string;
  public readonly status: number;
  public readonly requestId?: string;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = payload.code;
    this.requestId = payload.request_id;
  }
}

export const ALLOWED_CATEGORIES = [
  "Food & Dining",
  "Groceries",
  "Utilities & Bills",
  "Travel & Fuel",
  "Shopping",
  "Health & Medical",
  "Entertainment",
  "Transfers",
  "Rent",
  "ATM/Cash",
  "Salary/Income",
  "Fees/Interest",
  "Uncategorised",
] as const;

function readCookie(name: string): string | null {
  const prefix = `${name}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const headers = new Headers(init?.headers);

  if (method === "POST" || method === "PATCH" || method === "DELETE") {
    const csrfToken = readCookie("bsa_csrf");
    if (csrfToken && !headers.has("X-CSRF-Token")) {
      headers.set("X-CSRF-Token", csrfToken);
    }
  }

  const response = await fetch(url, {
    credentials: "include",
    ...init,
    headers,
  });

  if (!response.ok) {
    let payload: ApiErrorPayload = {
      code: `HTTP_${response.status}`,
      message: "Request failed. Please try again.",
    };
    try {
      const data = await response.json();
      if (data?.error?.code && data?.error?.message) {
        payload = data.error as ApiErrorPayload;
      }
    } catch {
      // Fall back to generic error payload if response is not JSON.
    }
    throw new ApiClientError(response.status, payload);
  }

  return (await response.json()) as T;
}
