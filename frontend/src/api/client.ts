// HTTP-клиент: единственное место, где браузер ходит на сервер.
//
// Access-токен живёт только в памяти страницы (не в localStorage). Refresh-токен — в HttpOnly-cookie,
// его JavaScript не видит: после перезагрузки страницы сеанс восстанавливает refreshSession().
// Получив 401 UNAUTHORIZED, клиент один раз обновляет сеанс и повторяет запрос.

import { mockFetch } from './mock/server';
import type { AuthResult } from './types';

const BASE = '/api/v1';
const REFRESH_ATTEMPT_KEY = 'planner-refresh-attempt';
export const CONNECTION_LOST = 'planner-connection-lost';
export const PLANNER_CHANGED = 'planner-data-changed';

/**
 * mock — ответы даёт src/api/mock/server.ts, сервер не нужен, данные не сохраняются;
 * real — запросы идут на настоящий бэкенд (в разработке Vite проксирует /api на 127.0.0.1:8000).
 * Переключается переменной VITE_API_MODE (см. frontend/.env.example); по умолчанию — mock.
 */
export const API_MODE: 'mock' | 'real' = import.meta.env?.VITE_API_MODE === 'real' ? 'real' : 'mock';

const transport: (url: string, init: RequestInit) => Promise<Response> =
  API_MODE === 'mock' ? mockFetch : (url, init) => fetch(url, init);

export class ApiError extends Error {
  status: number;
  code: string;
  field?: string;

  constructor(status: number, code: string, message: string, field?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.field = field;
  }
}

let accessToken: string | null = null;
let sessionLostHandler: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

/** Вызывается, когда сервер отклонил обновление сеанса: пользователя нужно отправить на вход. */
export function onSessionLost(handler: (() => void) | null) {
  sessionLostHandler = handler;
}

function connectionError() {
  if (typeof window !== 'undefined' && API_MODE === 'real') window.dispatchEvent(new Event(CONNECTION_LOST));
  return new ApiError(0, 'NETWORK_ERROR', 'Нет связи с сервером. Проверьте подключение.');
}

async function send(path: string, method: string, body: unknown, withToken: boolean, idempotencyKey?: string): Promise<Response> {
  const headers: Record<string, string> = {};
  const form = typeof FormData !== 'undefined' && body instanceof FormData;
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json';
  if (withToken && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey;
  try {
    return await transport(BASE + path, {
      method,
      headers,
      credentials: 'same-origin',
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
      signal: ['/auth/refresh', '/auth/logout', '/health'].includes(path) ? AbortSignal.timeout(6000) : undefined,
    });
  } catch {
    throw connectionError();
  }
}

async function readError(res: Response): Promise<ApiError> {
  let code = 'INTERNAL_ERROR';
  let message = 'Что-то пошло не так. Попробуйте ещё раз.';
  let field: string | undefined;
  try {
    const data = await res.json();
    if (data?.error) {
      code = data.error.code ?? code;
      message = data.error.message ?? message;
      field = data.error.field ?? undefined;
    }
  } catch {
    // тело не JSON — оставляем сообщение по умолчанию
  }
  return new ApiError(res.status, code, message, field);
}

let refreshing: Promise<AuthResult> | null = null;

type SessionPath = '/auth/login' | '/auth/register' | '/auth/logout' | '/auth/refresh';

export async function sessionRequest<T>(path: SessionPath, body?: unknown): Promise<T> {
  const realBrowser = API_MODE === 'real' && typeof window !== 'undefined';
  async function sendSessionRequest() {
    const storage = realBrowser ? window.localStorage : undefined;
    const pending = storage?.getItem(REFRESH_ATTEMPT_KEY) ?? undefined;
    let key = path === '/auth/refresh' || path === '/auth/logout' ? pending : undefined;
    if (path === '/auth/refresh' && storage && !key) {
      key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
      storage.setItem(REFRESH_ATTEMPT_KEY, key);
    }
    const res = await send(path, 'POST', body, false, key);
    if (!res.ok) {
      if (path === '/auth/refresh' && res.status === 401 && storage?.getItem(REFRESH_ATTEMPT_KEY) === key) {
        storage?.removeItem(REFRESH_ATTEMPT_KEY);
      }
      throw await readError(res);
    }
    let result: T;
    try {
      result = res.status === 204 ? undefined as T : (await res.json()) as T;
    } catch {
      // Заголовки уже могли прийти, а тело ответа — оборваться. Ключ попытки нужен для повтора.
      throw connectionError();
    }
    if (path !== '/auth/refresh' || storage?.getItem(REFRESH_ATTEMPT_KEY) === key) {
      storage?.removeItem(REFRESH_ATTEMPT_KEY);
    }
    return result;
  }
  // Вкладки одного сайта используют общую cookie и один ключ текущей попытки.
  return realBrowser && navigator.locks
    ? navigator.locks.request('planner-auth-session', sendSessionRequest)
    : sendSessionRequest();
}

/** Параллельные вызовы в одной вкладке делят один запрос обновления. */
export function refreshSession(): Promise<AuthResult> {
  if (!refreshing) {
    refreshing = sessionRequest<AuthResult>('/auth/refresh').then(data => {
      accessToken = data.accessToken;
      return data;
    }).finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  /** false — запрос без токена (вход, регистрация, выход). */
  auth?: boolean;
  idempotencyKey?: string;
}

export function connectionUnavailable(error: unknown) {
  return error instanceof ApiError && (error.status === 0 || error.code === 'STORAGE_UNAVAILABLE' ||
    (error.code === 'INTERNAL_ERROR' && [502, 503, 504].includes(error.status)));
}

export async function requestResponse(path: string, options: RequestOptions = {}): Promise<Response> {
  const { method = 'GET', body, auth = true, idempotencyKey } = options;

  let res = await send(path, method, body, auth, idempotencyKey);

  if (res.status === 401 && auth) {
    const error = await readError(res);
    if (error.code !== 'UNAUTHORIZED') throw error;
    try {
      await refreshSession();
    } catch (refreshError) {
      accessToken = null;
      // Выходим только если сервер отказал; при обрыве сети сеанс остаётся, можно повторить позже.
      if (refreshError instanceof ApiError && refreshError.status === 401) sessionLostHandler?.();
      throw connectionUnavailable(refreshError) ? refreshError : error;
    }
    res = await send(path, method, body, auth, idempotencyKey);
  }

  if (!res.ok) {
    const error = await readError(res);
    const plannerUnavailable = connectionUnavailable(error) &&
      (error.code !== 'STORAGE_UNAVAILABLE' || ['/health', '/offline-snapshot'].includes(path));
    if (typeof window !== 'undefined' && API_MODE === 'real' && plannerUnavailable) {
      window.dispatchEvent(new Event(CONNECTION_LOST));
    }
    throw error;
  }
  if (typeof window !== 'undefined' && API_MODE === 'real' && method !== 'GET' && !path.startsWith('/auth/')) {
    window.dispatchEvent(new Event(PLANNER_CHANGED));
  }
  return res;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await requestResponse(path, options);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
