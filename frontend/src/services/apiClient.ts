import type { ErrorDetail } from "@/types/api";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: Record<string, unknown> | null;
  readonly retryAfterSeconds: number | null;

  constructor({
    status,
    code,
    message,
    requestId = null,
    details = null,
    retryAfterSeconds = null,
  }: {
    status: number;
    code: string;
    message: string;
    requestId?: string | null;
    details?: Record<string, unknown> | null;
    retryAfterSeconds?: number | null;
  }) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === "string" && configured.trim()) {
    return configured.trim().replace(/\/+$/, "");
  }
  return "/api/v1";
}

function createRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
  idempotencyKey?: string;
}

const RETRYABLE_STATUS_CODES = new Set([502, 503, 504]);

function isIdempotentSafeMethod(method: "GET" | "POST", idempotencyKey?: string): boolean {
  return method === "GET" || Boolean(idempotencyKey);
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    headers = {},
    signal,
    timeoutMs = 25_000,
    idempotencyKey,
  } = options;

  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;
  const clientRequestId = createRequestId();

  const finalHeaders: Record<string, string> = {
    Accept: "application/json",
    "X-Request-ID": clientRequestId,
    ...headers,
  };
  if (body !== undefined) {
    finalHeaders["Content-Type"] = "application/json";
  }
  if (idempotencyKey) {
    finalHeaders["Idempotency-Key"] = idempotencyKey;
  }

  const maxAttempts = isIdempotentSafeMethod(method, idempotencyKey) ? 2 : 1;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const controller = new AbortController();
    const timeoutHandle = window.setTimeout(() => controller.abort(), timeoutMs);
    const onExternalAbort = () => controller.abort();
    if (signal) {
      if (signal.aborted) {
        controller.abort();
      } else {
        signal.addEventListener("abort", onExternalAbort, { once: true });
      }
    }

    try {
      const response = await fetch(url, {
        method,
        headers: finalHeaders,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });

      const responseReqId = response.headers.get("X-Request-ID") ?? clientRequestId;
      const retryAfterHeader = response.headers.get("Retry-After");
      const retryAfterSeconds = retryAfterHeader ? Number.parseInt(retryAfterHeader, 10) : null;

      if (!response.ok) {
        let parsedError: ErrorDetail | null = null;
        try {
          const errJson = (await response.json()) as { error?: ErrorDetail; detail?: string };
          if (errJson && errJson.error) {
            parsedError = errJson.error;
          } else if (errJson && typeof errJson.detail === "string") {
            parsedError = { code: `HTTP_${response.status}`, message: errJson.detail };
          }
        } catch {
          // Response not JSON
        }

        const apiErr = new ApiError({
          status: response.status,
          code: parsedError?.code ?? `HTTP_${response.status}`,
          message:
            parsedError?.message ??
            (response.status === 429
              ? "Rate limit exceeded. Wait briefly before retrying."
              : `Request failed with status ${response.status}.`),
          requestId: responseReqId,
          details: parsedError?.details ?? null,
          retryAfterSeconds: Number.isFinite(retryAfterSeconds) ? retryAfterSeconds : null,
        });

        if (
          attempt < maxAttempts &&
          RETRYABLE_STATUS_CODES.has(response.status) &&
          !signal?.aborted
        ) {
          await new Promise((resolve) => window.setTimeout(resolve, 350));
          continue;
        }
        throw apiErr;
      }

      return (await response.json()) as T;
    } catch (err) {
      if (err instanceof ApiError) {
        throw err;
      }
      if (signal?.aborted) {
        throw new ApiError({
          status: 0,
          code: "REQUEST_ABORTED",
          message: "Request cancelled.",
          requestId: clientRequestId,
        });
      }
      const isAbortTimeout = err instanceof DOMException && err.name === "AbortError";
      if (attempt < maxAttempts && !isAbortTimeout) {
        await new Promise((resolve) => window.setTimeout(resolve, 350));
        continue;
      }
      throw new ApiError({
        status: 0,
        code: isAbortTimeout ? "REQUEST_TIMEOUT" : "NETWORK_ERROR",
        message: isAbortTimeout
          ? "Request timed out waiting for the ResearchPilot backend."
          : "Unable to reach the ResearchPilot backend API.",
        requestId: clientRequestId,
      });
    } finally {
      window.clearTimeout(timeoutHandle);
      if (signal) {
        signal.removeEventListener("abort", onExternalAbort);
      }
    }
  }

  throw new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: "Request failed after retries.",
    requestId: clientRequestId,
  });
}
