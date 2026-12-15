import { request } from '../api/client';
import type { CalendarData } from '../api/schedule';
import type { Category, Task } from '../api/types';

export interface OfflineSnapshot {
  accountId: string;
  timezone: string;
  generatedAt: string;
  calendarFrom: string;
  calendarUntil: string;
  categories: Category[];
  tasks: Task[];
  calendar: CalendarData;
}

export const OWNER_KEY = 'planner-offline-owner';
export const LOGOUT_KEY = 'planner-pending-logout';
const DB_NAME = 'planner-offline';
const STORE = 'snapshot';
const ENTRY = 'current';

function connection(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open(DB_NAME, 1);
    open.onupgradeneeded = () => open.result.createObjectStore(STORE);
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}

async function inStore<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const database = await connection();
  try {
    return await new Promise((resolve, reject) => {
      const txn = database.transaction(STORE, mode);
      const result = action(txn.objectStore(STORE));
      txn.oncomplete = () => resolve(result.result);
      txn.onabort = () => reject(txn.error);
    });
  } finally { database.close(); }
}

export const localOwner = () => localStorage.getItem(OWNER_KEY)?.split(':')[0] ?? null;
export const pendingLogout = () => localStorage.getItem(LOGOUT_KEY) === '1';
export function markLogout(pending: boolean) {
  if (pending) localStorage.setItem(LOGOUT_KEY, '1');
  else localStorage.removeItem(LOGOUT_KEY);
}

export function clearOfflineSnapshot() {
  localStorage.removeItem(OWNER_KEY);
  return inStore('readwrite', store => store.delete(ENTRY)).catch(() => undefined);
}

export async function bindOfflineOwner(accountId: string) {
  if (localOwner() === accountId) return;
  const clear = clearOfflineSnapshot();
  localStorage.setItem(OWNER_KEY, `${accountId}:${crypto.getRandomValues(new Uint32Array(2)).join('-')}`);
  await clear;
}

export async function readOfflineSnapshot(): Promise<OfflineSnapshot | null> {
  const owner = localStorage.getItem(OWNER_KEY);
  if (!owner || pendingLogout()) return null;
  try {
    const saved = await inStore<{ owner: string; data: OfflineSnapshot } | undefined>('readonly', store => store.get(ENTRY));
    return saved?.owner === owner && saved.data.accountId === localOwner() && owner === localStorage.getItem(OWNER_KEY) && !pendingLogout()
      ? saved.data : null;
  } catch { return null; }
}

export async function updateOfflineSnapshot(accountId: string): Promise<void> {
  const owner = localStorage.getItem(OWNER_KEY);
  if (!owner || localOwner() !== accountId || pendingLogout()) return;
  const snapshot = await request<OfflineSnapshot>('/offline-snapshot');
  if (snapshot.accountId !== accountId || localStorage.getItem(OWNER_KEY) !== owner || pendingLogout()) return;
  const { timezone, generatedAt, calendarFrom, calendarUntil, categories, tasks, calendar } = snapshot;
  const data: OfflineSnapshot = { accountId, timezone, generatedAt, calendarFrom, calendarUntil, categories, tasks, calendar };
  const database = await connection();
  try {
    if (localStorage.getItem(OWNER_KEY) !== owner || pendingLogout()) return;
    await new Promise<void>((resolve, reject) => {
      const txn = database.transaction(STORE, 'readwrite');
      txn.objectStore(STORE).put({ owner, data }, ENTRY);
      txn.oncomplete = () => resolve();
      txn.onabort = () => reject(txn.error);
    });
  } finally { database.close(); }
}
