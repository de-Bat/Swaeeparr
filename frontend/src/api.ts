export const API_BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** The decoded JSON error body, when there was one. */
    public body?: unknown,
  ) {
    super(message);
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler = () => {
  if (window.location.pathname !== "/login") window.location.assign("/login");
};

/** The router registers a handler so a 401 navigates without a full reload. */
export function setUnauthorizedHandler(handler: UnauthorizedHandler): void {
  onUnauthorized = handler;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["X-Sweeparr-Request"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    credentials: "include",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && path !== "/auth/state" && window.location.pathname !== "/login") {
    onUnauthorized();
  }
  if (!res.ok) {
    let message = res.statusText;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    let data: any;
    try {
      data = await res.json();
      if (typeof data?.detail === "string") message = data.detail;
      else if (Array.isArray(data?.detail)) {
        // FastAPI validation errors: [{msg: "Value error, scan time must be HH:MM", ...}]
        const msgs = data.detail
          .map((d: { msg?: unknown }) => (typeof d?.msg === "string" ? d.msg.replace(/^Value error, /, "") : ""))
          .filter(Boolean);
        if (msgs.length) message = msgs.join("; ");
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, message, data);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>("GET", path);
}

export function apiSend<T>(method: string, path: string, body?: unknown): Promise<T> {
  return request<T>(method.toUpperCase(), path, body);
}

/** A tool action's 409 answer: confirm texts to send back, or why the tool is read-only. */
export interface Conflict {
  needsConfirm?: string[];
  readOnly?: string;
}

export function conflictOf(e: unknown): Conflict | undefined {
  if (!(e instanceof ApiError) || e.status !== 409 || typeof e.body !== "object" || e.body === null) return undefined;
  let body = e.body as Record<string, unknown>;
  if (typeof body.detail === "object" && body.detail !== null) body = body.detail as Record<string, unknown>;
  const needsConfirm = Array.isArray(body.needsConfirm) ? (body.needsConfirm as string[]) : undefined;
  const readOnly = typeof body.readOnly === "string" ? body.readOnly : undefined;
  return needsConfirm || readOnly ? { needsConfirm, readOnly } : undefined;
}
