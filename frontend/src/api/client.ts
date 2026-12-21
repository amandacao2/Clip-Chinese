import type { Problem, TokenResponse } from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail ?? problem.title);
    this.name = "ApiError";
    this.status = problem.status;
    this.problem = problem;
  }
}

type TokenListener = (token: string | null) => void;

/**
 * Thin fetch wrapper: keeps the short-lived access token in memory, transparently
 * refreshes it once on 401 using the httpOnly refresh cookie, and turns problem+json
 * responses into ApiError.
 */
export class ApiClient {
  private token: string | null = null;
  private refreshing: Promise<string | null> | null = null;
  private listeners = new Set<TokenListener>();

  private readonly base: string;

  constructor(base = "/api/v1") {
    this.base = base;
  }

  get accessToken(): string | null {
    return this.token;
  }

  setToken(token: string | null): void {
    this.token = token;
    this.listeners.forEach((l) => {
      l(token);
    });
  }

  onToken(listener: TokenListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  async refresh(): Promise<string | null> {
    this.refreshing ??= (async () => {
      try {
        const res = await fetch(`${this.base}/auth/refresh`, {
          method: "POST",
          credentials: "include",
        });
        if (!res.ok) {
          this.setToken(null);
          return null;
        }
        const body = (await res.json()) as TokenResponse;
        this.setToken(body.access_token);
        return body.access_token;
      } finally {
        this.refreshing = null;
      }
    })();
    return this.refreshing;
  }

  async request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
    const headers = new Headers(init.headers);
    if (this.token) headers.set("Authorization", `Bearer ${this.token}`);
    if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const res = await fetch(`${this.base}${path}`, { ...init, headers, credentials: "include" });
    if (res.status === 401 && retry && !path.startsWith("/auth/")) {
      const fresh = await this.refresh();
      if (fresh) return this.request<T>(path, init, false);
    }
    if (!res.ok) throw new ApiError(await toProblem(res));
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }

  async blob(path: string): Promise<Blob> {
    const headers = new Headers();
    if (this.token) headers.set("Authorization", `Bearer ${this.token}`);
    let res = await fetch(`${this.base}${path}`, { headers, credentials: "include" });
    if (res.status === 401 && (await this.refresh())) {
      headers.set("Authorization", `Bearer ${this.token ?? ""}`);
      res = await fetch(`${this.base}${path}`, { headers, credentials: "include" });
    }
    if (!res.ok) throw new ApiError(await toProblem(res));
    return res.blob();
  }

  get<T>(path: string): Promise<T> {
    return this.request<T>(path);
  }

  post<T>(path: string, body?: unknown): Promise<T> {
    if (body === undefined) return this.request<T>(path, { method: "POST" });
    return this.request<T>(path, {
      method: "POST",
      body: body instanceof FormData ? body : JSON.stringify(body),
    });
  }

  patch<T>(path: string, body: unknown): Promise<T> {
    return this.request<T>(path, { method: "PATCH", body: JSON.stringify(body) });
  }

  delete(path: string): Promise<void> {
    return this.request<undefined>(path, { method: "DELETE" });
  }
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

async function toProblem(res: Response): Promise<Problem> {
  try {
    const body = (await res.json()) as Partial<Problem>;
    return { type: "about:blank", title: res.statusText, status: res.status, ...body };
  } catch {
    return { type: "about:blank", title: res.statusText || "Request failed", status: res.status };
  }
}

export const api = new ApiClient();

/** Upload with progress (fetch has no upload progress events). */
export function uploadWithProgress<T>(
  path: string,
  form: FormData,
  onProgress: (fraction: number) => void,
  client: ApiClient = api,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/v1${path}`);
    xhr.withCredentials = true;
    if (client.accessToken) xhr.setRequestHeader("Authorization", `Bearer ${client.accessToken}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      const body = parseJson(xhr.responseText);
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else
        reject(
          new ApiError({
            type: "about:blank",
            title: xhr.statusText || "Upload failed",
            status: xhr.status,
            ...(body as Partial<Problem> | null),
          }),
        );
    };
    xhr.onerror = () => {
      reject(new ApiError({ type: "about:blank", title: "Network error", status: 0 }));
    };
    xhr.send(form);
  });
}
