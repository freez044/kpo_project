import { useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../api/client';
import { updateProfile } from '../api/auth';
import { changeEmail, changePassword, exportData, removeAccount } from '../api/planner';
import { useAuth } from '../auth/AuthContext';
import Modal from '../components/Modal';
import { saveDownload } from '../lib/download';
import { timezoneOptions } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';
import './Profile.css';

export default function Profile() {
  const { user, setUser, logout } = useAuth();
  const { storage } = useTasks();
  const navigate = useNavigate();

  const [form, setForm] = useState({
    firstName: user?.firstName ?? '',
    lastName: user?.lastName ?? '',
    studyGroup: user?.studyGroup ?? '',
    timezone: user?.timezone ?? 'Europe/Moscow',
    aiHistoryEnabled: user?.aiHistoryEnabled ?? true,
    workdayStart: user?.workdayStart ?? '09:00',
    workdayEnd: user?.workdayEnd ?? '22:00',
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const timezones = useMemo(() => timezoneOptions(user?.timezone ?? ''), [user?.timezone]);

  if (!user) return null;

  const set = (name: 'firstName' | 'lastName' | 'studyGroup' | 'timezone' | 'workdayStart' | 'workdayEnd') => (e: { target: { value: string } }) => {
    setSaved(false);
    setForm((f) => ({ ...f, [name]: e.target.value }));
  };

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const updated = await updateProfile({
        firstName: form.firstName,
        lastName: form.lastName,
        studyGroup: form.studyGroup.trim() || null,
        timezone: form.timezone,
        ...(storage === 'postgresql' ? {
          aiHistoryEnabled: form.aiHistoryEnabled, workdayStart: form.workdayStart, workdayEnd: form.workdayEnd,
        } : {}),
      });
      setUser(updated);
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось сохранить изменения');
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    await logout();
    navigate('/login', { replace: true });
  }

  return (
    <div>
      <h1>Профиль</h1>

      <div className="two-col profile-grid">
        <form className="card" onSubmit={save}>
          <div className="card-header"><h3>Личные данные</h3></div>
          <div className="field">
            <label htmlFor="firstName">Имя</label>
            <input id="firstName" required maxLength={100} value={form.firstName} onChange={set('firstName')} />
          </div>
          <div className="field">
            <label htmlFor="lastName">Фамилия</label>
            <input id="lastName" required maxLength={100} value={form.lastName} onChange={set('lastName')} />
          </div>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" type="email" value={user.email} disabled />
          </div>
          <div className="field">
            <label htmlFor="studyGroup">Группа</label>
            <input id="studyGroup" maxLength={50} value={form.studyGroup} onChange={set('studyGroup')} />
          </div>
          <div className="field">
            <label htmlFor="timezone">Часовой пояс</label>
            <select id="timezone" value={form.timezone} onChange={set('timezone')}>
              {timezones.map((tz) => (
                <option key={tz} value={tz}>{tz}</option>
              ))}
            </select>
          </div>
          {storage === 'postgresql' && <>
            <div className="field">
              <label htmlFor="workday-start">Начало рабочего дня для ИИ</label>
              <input id="workday-start" type="time" required value={form.workdayStart} onChange={set('workdayStart')} />
            </div>
            <div className="field">
              <label htmlFor="workday-end">Конец рабочего дня для ИИ</label>
              <input id="workday-end" type="time" required value={form.workdayEnd} onChange={set('workdayEnd')} />
            </div>
          </>}
          {storage === 'postgresql' && <label className="field"><span>История ИИ</span><span>
            <input type="checkbox" checked={form.aiHistoryEnabled} onChange={e => {
              setSaved(false); setForm(previous => ({ ...previous, aiHistoryEnabled: e.target.checked }));
            }} /> Сохранять новые запросы и предложения</span>
          </label>}
          {error && <p className="form-error">{error}</p>}
          {saved && <p className="form-success">Изменения сохранены</p>}
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? 'Сохраняем…' : 'Сохранить изменения'}
          </button>
        </form>

        <section className="card">
          <div className="card-header"><h3>Подключения</h3></div>
          <ul className="task-list">
            <li className="task-item">
              <span className="priority-dot" style={{ background: 'var(--border)' }}></span>
              <span className="task-title">ОРИОКС (журнал, расписание)</span>
              <span className="task-time">доступен в меню</span>
            </li>
            <li className="task-item">
              <span className="priority-dot" style={{ background: 'var(--border)' }}></span>
              <span className="task-title">Уведомления на почту</span>
              <span className="task-time">в разработке</span>
            </li>
          </ul>
          <div className="logout-block">
            <button className="btn btn-block" onClick={signOut}>Выйти из аккаунта</button>
          </div>
        </section>
      </div>
      {storage === 'postgresql' && <AccountActions email={user.email} />}
    </div>
  );
}

const ACCOUNT_ACTIONS = { email: 'Изменить email', password: 'Изменить пароль', delete: 'Удалить аккаунт' };

function AccountActions({ email }: { email: string }) {
  const { logout, setUser } = useAuth();
  const navigate = useNavigate();
  const [action, setAction] = useState<keyof typeof ACCOUNT_ACTIONS | null>(null);
  const [password, setPassword] = useState('');
  const [replacement, setReplacement] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  function begin(next: keyof typeof ACCOUNT_ACTIONS) {
    setPassword(''); setReplacement(next === 'email' ? email : ''); setError(''); setNotice(''); setAction(next);
  }

  async function act(operation: () => Promise<void>) {
    setBusy(true); setError('');
    try { await operation(); } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось выполнить действие.'); }
    finally { setBusy(false); }
  }

  return <section className="card"><h2>Данные аккаунта</h2>
    <div className="schedule-buttons">
      <button type="button" className="btn" disabled={busy} onClick={() => void act(async () => saveDownload(await exportData(), 'planner.zip'))}>Скачать данные аккаунта</button>
      {Object.entries(ACCOUNT_ACTIONS).map(([name, label]) => <button type="button" className="btn" key={name} disabled={busy}
        onClick={() => begin(name as keyof typeof ACCOUNT_ACTIONS)}>{label}</button>)}
    </div>
    {notice && <p className="form-success" role="status">{notice}</p>}
    {!action && error && <p className="form-error" role="alert">{error}</p>}
    {action && <Modal open title={ACCOUNT_ACTIONS[action]} onClose={() => { if (!busy) setAction(null); }}>
      <form onSubmit={event => {
        event.preventDefault();
        void act(async () => {
          if (action === 'delete') { await removeAccount(password); await logout(); navigate('/login', { replace: true }); }
          if (action === 'email') { setUser(await changeEmail(password, replacement.trim())); setNotice('Email изменён.'); }
          if (action === 'password') { await changePassword(password, replacement); setNotice('Пароль изменён. Остальные сеансы завершены.'); }
          setPassword(''); setReplacement(''); setAction(null);
        });
      }}>
        {action === 'delete' && <p>Аккаунт, задачи, цели и их файлы будут удалены. Для подтверждения введите текущий пароль.</p>}
        <label className="field">Текущий пароль<input type="password" autoComplete="current-password" required maxLength={128} value={password} disabled={busy} onChange={e => setPassword(e.target.value)} /></label>
        {action === 'email' && <label className="field">Новый email<input type="email" required maxLength={254} value={replacement} disabled={busy} onChange={e => setReplacement(e.target.value)} /></label>}
        {action === 'password' && <label className="field">Новый пароль<input type="password" autoComplete="new-password" required minLength={8} maxLength={128} value={replacement} disabled={busy} onChange={e => setReplacement(e.target.value)} /></label>}
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn btn-primary" disabled={busy}>{busy ? 'Подождите…' : ACCOUNT_ACTIONS[action]}</button>
      </form>
    </Modal>}
  </section>;
}
