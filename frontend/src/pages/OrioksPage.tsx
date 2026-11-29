import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, request } from '../api/client';
import OrioksPlanning from '../OrioksPlanning';

type Connection = { connected: boolean; needsReconnect: boolean; lastError: string | null; snapshot: { student: { full_name: string; group: string; year: string | null }; disciplines: { id: number; name: string; events: { type: string }[] }[]; syncedAt: string } | null };
export default function OrioksPage() {
  const [connection, setConnection] = useState<Connection | null>(null); const [login, setLogin] = useState(''); const [password, setPassword] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState<string | null>(null);
  const load = async () => { try { setConnection(await request<Connection>('/orioks/connection')); } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось загрузить подключение'); } };
  useEffect(() => { void load(); }, []);
  async function connect(e: FormEvent) { e.preventDefault(); setBusy(true); setError(null); try { setConnection(await request<Connection>('/orioks/connection', { method: 'POST', body: { login, password } })); setPassword(''); } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось подключить ОРИОКС'); } finally { setBusy(false); } }
  async function sync() { setBusy(true); setError(null); try { setConnection(await request<Connection>('/orioks/sync', { method: 'POST', body: {} })); } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось обновить данные'); } finally { setBusy(false); } }
  async function disconnect() { if (!window.confirm('Отключить ОРИОКС? Ваши созданные задачи сохранятся.')) return; setBusy(true); try { await request('/orioks/connection', { method: 'DELETE' }); await load(); } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось отключить ОРИОКС'); } finally { setBusy(false); } }
  return <div>
    <div className="card-header"><h1>ОРИОКС</h1><span className="muted">{connection?.connected ? 'Подключено' : 'Не подключено'}</span></div>
    {error && <p className="form-error">{error}</p>}
    {connection === null ? <p className="empty">Загружаем состояние подключения…</p> : !connection.connected ?
      <form className="card" onSubmit={connect}>
        <p>Пароль передаётся только серверу для подключения и не сохраняется в браузере.</p>
        <div className="field"><label htmlFor="orioks-login">Логин ОРИОКС</label><input id="orioks-login" required maxLength={200} value={login} onChange={e => setLogin(e.target.value)} /></div>
        <div className="field"><label htmlFor="orioks-password">Пароль ОРИОКС</label><input id="orioks-password" required type="password" maxLength={1024} value={password} onChange={e => setPassword(e.target.value)} /></div>
        <button disabled={busy} className="btn btn-primary">{busy ? 'Подключаем…' : 'Подключить'}</button>
      </form> : <>
        <section className="card">
          <div className="card-header"><h3>{connection.snapshot?.student.full_name || 'Подключение сохранено'}</h3><div>
            <button className="btn btn-small" disabled={busy || connection.needsReconnect} onClick={() => void sync()}>Обновить</button>{' '}
            <button className="btn btn-small" disabled={busy} onClick={() => void disconnect()}>Отключить</button>
          </div></div>
          {connection.needsReconnect && <p className="form-error">Нужно переподключить ОРИОКС.</p>}
          {connection.lastError && <p className="form-error">{connection.lastError}</p>}
          {connection.snapshot ? <>
            <p className="muted">Последнее обновление: {new Date(connection.snapshot.syncedAt).toLocaleString('ru-RU')}</p>
            <ul className="task-list">{connection.snapshot.disciplines.map(d => <li className="task-item" key={d.id}><span className="task-title">{d.name}</span><span className="task-time">Мероприятий: {d.events.length}</span></li>)}</ul>
          </> : <p className="empty">Нажмите «Обновить», чтобы загрузить дисциплины.</p>}
        </section>
        {connection.snapshot && !busy && <OrioksPlanning key={connection.snapshot.syncedAt} subjects={connection.snapshot.disciplines} />}
      </>}
  </div>;
}
