// Общий HTTP-клиент: один адрес API, одна роль, один разбор ошибок для всех модулей.

/** NEXT_PUBLIC_API_URL можно задать и как корень сервера, и сразу с /api/v1. */
export function apiBase(url: string | undefined): string {
  const root = (url ?? "").trim().replace(/\/+$/, "");
  return root.endsWith("/api/v1") ? root : `${root}/api/v1`;
}

// по умолчанию адрес относительный: Next переписывает /api/* на бэкенд (next.config.ts)
export const API_BASE = apiBase(process.env.NEXT_PUBLIC_API_URL);

/** Роли демо-режима (раздел 14.1 ТЗ): уходят в заголовке X-Demo-Role. */
export type DemoRole = "farmer" | "avp";

export class ApiError extends Error {
  status: number;
  type: string;
  constructor(message: string, status: number, type = "about:blank") {
    super(message);
    this.status = status;
    this.type = type;
  }
}

interface Problem {
  type?: string;
  title?: string;
  detail?: string;
  errors?: { msg: string }[];
}

/** Ошибки API — RFC 9457 (application/problem+json); для пользователя берём самое подробное. */
export function problemMessage(problem: Problem | null, status: number): string {
  const errors = problem?.errors?.map((e) => e.msg.replace(/^Value error, /, "")).join(". ");
  return errors || problem?.detail || problem?.title || `HTTP ${status}`;
}

export async function request<T>(
  path: string,
  init: RequestInit = {},
  role: DemoRole = "farmer",
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    ...init,
    headers: { "Content-Type": "application/json", "X-Demo-Role": role, ...init.headers },
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => null)) as Problem | null;
    throw new ApiError(problemMessage(problem, response.status), response.status, problem?.type);
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}
