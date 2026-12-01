import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { request } from '../api/client';
import { getPlanning, importSchedule, type ScheduleState } from '../api/orioks';
import { labsOnDate } from '../lib/schedule';

export default function LabSchedule({ days }: { days: { label: string; date: string }[] }) {
  const [state, setState] = useState<ScheduleState | null>(null);
  const [connected, setConnected] = useState<boolean | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true; setError('');
    (async () => {
      const connection = await request<{ connected: boolean }>('/orioks/connection');
      if (!active) return;
      setConnected(connection.connected);
      if (connection.connected) { const value = await getPlanning(); if (active) setState(value); }
    })().catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [attempt]);
  async function refresh() {
    setBusy(true); setError('');
    try { setState(await importSchedule()); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось загрузить расписание'); }
    finally { setBusy(false); }
  }
  return <section className="card"><div className="card-header"><h3>Лабораторные ОРИОКС</h3>{connected && <button className="btn btn-small" disabled={busy} onClick={() => void refresh()}>{busy ? 'Загрузка…' : 'Обновить расписание'}</button>}</div>
    <p className="muted">Время занятий — московское. Здесь показаны лабораторные из расписания, используемого для расчёта сроков.</p>
    {error && <p className="form-error" role="alert">{error} <button className="btn btn-small" onClick={() => setAttempt(value => value + 1)}>Повторить</button></p>}
    {connected === false && <p><Link to="/orioks">Подключите ОРИОКС</Link>, чтобы увидеть занятия.</p>}
    {connected === null && !error && <p>Проверка подключения…</p>}
    {connected && !state?.schedule && !error && <p>Загрузите расписание кнопкой «Обновить расписание».</p>}
    {state?.schedule && <><p className="muted">Обновлено: {new Date(state.schedule.updatedAt).toLocaleString('ru-RU')}{!state.schedule.semesterEnd && !state.settings?.semesterEnd ? ' · Конец семестра не задан; уточните его в настройках ОРИОКС.' : ''}</p>
      <div className="week-grid calendar-labs">{days.map(day => <section className="cell" key={day.date}><strong>{day.label} {day.date.slice(8)}</strong>{labsOnDate(state, day.date).map((slot, index) => <article className="schedule-lesson" key={`${slot.pair}-${index}`}>
        <strong>{slot.scheduleName}</strong><span>{slot.start.slice(0, 5)}–{(slot.blockEnd || slot.end).slice(0, 5)} · пара {slot.pair}</span>
        {slot.teacher && <span>{slot.teacher}</span>}{slot.classroom && <span>Аудитория: {slot.classroom}</span>}{slot.cancelled && <strong>Отменено в правилах планирования</strong>}
      </article>)}</section>)}</div></>}
  </section>;
}
