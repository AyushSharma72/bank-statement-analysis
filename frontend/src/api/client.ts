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

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: "include",
    ...init,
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
