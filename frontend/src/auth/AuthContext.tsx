import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import * as authApi from '../api/auth';
import { API_MODE, ApiError, CONNECTION_LOST, PLANNER_CHANGED, connectionUnavailable, onSessionLost, refreshSession, setAccessToken } from '../api/client';
import type { RegisterInput, User } from '../api/types';
import { OWNER_KEY, bindOfflineOwner, clearOfflineSnapshot, localOwner, markLogout, pendingLogout, readOfflineSnapshot, updateOfflineSnapshot } from '../services/offlineSnapshot';
import type { OfflineSnapshot } from '../services/offlineSnapshot';
import { getTaskStorage } from '../api/tasks';

type Status = 'loading' | 'authenticated' | 'anonymous' | 'offline';

interface AuthValue {
  status: Status;
  user: User | null;
  offline: OfflineSnapshot | null;
  retryConnection: () => void;
  login: (email: string, password: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  logout: () => Promise<void>;
  setUser: (user: User) => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading');
  const [user, setUserState] = useState<User | null>(null);
  const [offline, setOffline] = useState<OfflineSnapshot | null>(null);
  const revision = useRef(0);
  const statusNow = useRef<Status>('loading');
  const activeUser = useRef<User | null>(null);
  const restoring = useRef(false);

  const changeStatus = useCallback((next: Status) => {
    statusNow.current = next;
    setStatus(next);
  }, []);

  const changeUser = useCallback((next: User | null) => {
    activeUser.current = next;
    setUserState(next);
  }, []);

  const signedOut = useCallback((clear = true) => {
    revision.current += 1;
    setAccessToken(null);
    if (clear && API_MODE === 'real') void clearOfflineSnapshot();
    setOffline(null);
    changeUser(null);
    changeStatus('anonymous');
  }, [changeStatus, changeUser]);

  const goOffline = useCallback(async () => {
    if (API_MODE !== 'real' || pendingLogout() || statusNow.current === 'anonymous') return;
    const started = revision.current;
    const copy = await readOfflineSnapshot();
    if (revision.current !== started) return;
    const known = activeUser.current?.id;
    setOffline(copy && (!known || known === copy.accountId) ? copy : null);
    changeStatus('offline');
  }, [changeStatus]);

  const restored = useCallback(async (u: User) => {
    const started = ++revision.current;
    if (API_MODE === 'real') await bindOfflineOwner(u.id);
    if (revision.current !== started) return;
    changeUser(u);
    setOffline(null);
    changeStatus('authenticated');
  }, [changeStatus, changeUser]);

  const restore = useCallback(async () => {
    if (restoring.current) return;
    restoring.current = true;
    const started = revision.current;
    try {
      if (API_MODE === 'real' && !navigator.onLine && !pendingLogout()) {
        await goOffline();
        return;
      }
      if (API_MODE === 'real' && pendingLogout()) {
        await authApi.logout();
        markLogout(false);
        signedOut();
        return;
      }
      const result = await refreshSession();
      if (revision.current === started) await restored(result.user);
      else if (statusNow.current === 'anonymous') setAccessToken(null);
    } catch (error) {
      if (revision.current !== started) return;
      if (API_MODE === 'real' && connectionUnavailable(error) && !pendingLogout()) await goOffline();
      else signedOut();
    } finally { restoring.current = false; }
  }, [goOffline, restored, signedOut]);

  useEffect(() => {
    onSessionLost(() => signedOut());
    const offlineListener = () => { void goOffline(); };
    const retry = () => {
      if (statusNow.current === 'offline' || (API_MODE === 'real' && pendingLogout())) void restore();
    };
    const accountChanged = (event: StorageEvent) => {
      if (event.key !== OWNER_KEY || API_MODE !== 'real') return;
      if (statusNow.current === 'offline' || (activeUser.current && activeUser.current.id !== localOwner())) signedOut(false);
    };
    void restore();
    window.addEventListener('offline', offlineListener);
    window.addEventListener(CONNECTION_LOST, offlineListener);
    window.addEventListener('online', retry);
    window.addEventListener('storage', accountChanged);
    const interval = window.setInterval(retry, 15000);
    return () => {
      onSessionLost(null);
      window.clearInterval(interval);
      window.removeEventListener('offline', offlineListener);
      window.removeEventListener(CONNECTION_LOST, offlineListener);
      window.removeEventListener('online', retry);
      window.removeEventListener('storage', accountChanged);
    };
  }, [goOffline, restore, signedOut]);

  useEffect(() => {
    if (API_MODE !== 'real' || status !== 'authenticated' || !user) return;
    const accountId = user.id;
    let active = true, running = false, scheduled = false;
    let supported: boolean | undefined;
    async function synchronize() {
      if (!active || supported === false) return;
      if (running) { scheduled = true; return; }
      running = true;
      try {
        if (supported === undefined) supported = (await getTaskStorage()) === 'postgresql';
        if (active && supported) await updateOfflineSnapshot(accountId);
      }
      catch (error) { if (error instanceof ApiError && error.status === 404) supported = false; }
      finally {
        running = false;
        if (scheduled) { scheduled = false; void synchronize(); }
      }
    }
    void synchronize();
    window.addEventListener('focus', synchronize);
    window.addEventListener(PLANNER_CHANGED, synchronize);
    const windowTimer = window.setInterval(synchronize, 60000);
    return () => {
      active = false;
      window.clearInterval(windowTimer);
      window.removeEventListener('focus', synchronize);
      window.removeEventListener(PLANNER_CHANGED, synchronize);
    };
  }, [status, user?.id]);

  const value = useMemo<AuthValue>(
    () => ({
      status,
      user,
      offline,
      retryConnection: () => void restore(),
      async login(email, password) {
        const u = await authApi.login(email, password);
        if (API_MODE === 'real') markLogout(false);
        await restored(u);
      },
      async register(input) {
        const u = await authApi.register(input);
        if (API_MODE === 'real') markLogout(false);
        await restored(u);
      },
      async logout() {
        if (API_MODE === 'real') markLogout(true);
        signedOut();
        try {
          await authApi.logout();
          if (API_MODE === 'real') markLogout(false);
        } catch { /* Retry server-side logout after connectivity returns. */ }
      },
      setUser: changeUser,
    }),
    [status, user, offline, restore, restored, signedOut, changeUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth нужно вызывать внутри <AuthProvider>');
  return value;
}
