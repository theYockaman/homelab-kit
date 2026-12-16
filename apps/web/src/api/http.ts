/**
 * One way to call the Homelab Kit API (apps/api). Every typed client goes through `request`, so they share
 * sign-in and error messages.
 *
 * The page is served by the API itself (or by Vite's proxy in development), so requests are same-origin and
 * signed in with the HttpOnly session cookie. Every request also sends `X-Requested-With: homelab_kit`, which the
 * API requires before a cookie may change anything.
 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const CSRF = { "X-Requested-With": "homelab_kit" } as const;

type Listener = () => void;
const signedOutListeners = new Set<Listener>();

/** Call `listener` whenever a library request comes back 401 (the session ended); returns an unsubscribe. */
export function onSignedOut(listener: Listener): () => void {
  signedOutListeners.add(listener);
  return () => {
    signedOutListeners.delete(listener);
  };
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
}

/** Send a request to `/api<path>` and parse the answer. 204 resolves to undefined; failures throw ApiError. */
export async function request<T>(path: string, options: RequestOptions = {}, fetcher: typeof fetch = fetch): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json", ...CSRF };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetcher(`/api${path}`, {
      method: options.method ?? "GET",
      headers,
      credentials: "same-origin",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "Can't reach Homelab Kit. Check your connection and try again.");
  }
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) signedOutListeners.forEach((listener) => listener());
    throw new ApiError(response.status, await errorMessage(response));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** FastAPI's `detail` (a string, or a list of validation errors), or a plain message for the status. */
export async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) {
      return body.detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join("; ");
    }
  } catch {
    // not JSON: fall through
  }
  if (response.status >= 500) return "Something went wrong on the server. Try again in a moment.";
  return `Request failed (${response.status})`;
}

/** `?a=1&b=2` from the values that are set. */
export function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}
