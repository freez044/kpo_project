import { useState } from 'react';
import { removeCalendarEntry, saveCalendarEntry } from '../api/schedule';
import Modal from '../components/Modal';
import { isoToZonedInput, zonedToIso } from '../lib/dates';
import type { CalendarRow } from '../lib/schedule';
import { useTasks } from '../tasks/TasksContext';

export type CalendarDraft = { kind: 'event' | 'task'; entry?: CalendarRow };

export default function CalendarEditor({ draft, day, timezone, onClose, onSave }: {
  draft: CalendarDraft; day: string; timezone: string; onClose: () => void; onSave: () => void;
}) {
  const { tasks } = useTasks();
  const { entry, kind } = draft;
  const initialFrom = entry ? isoToZonedInput(entry.startAt, timezone) : `${day}T09:00`;
  const initialTo = entry ? isoToZonedInput(entry.endAt, timezone) : `${day}T10:00`;
  const [title, setTitle] = useState(entry?.title ?? '');
  const [description, setDescription] = useState(entry?.description ?? '');
  const [taskId, setTaskId] = useState(entry?.taskId ?? '');
  const [from, setFrom] = useState(initialFrom);
  const [to, setTo] = useState(initialTo);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function act(operation: () => Promise<unknown>) {
    setBusy(true); setError('');
    try { await operation(); onSave(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось сохранить календарь.'); }
    finally { setBusy(false); }
  }

  return <Modal open title={kind === 'event' ? (entry ? 'Изменить событие' : 'Новое личное событие') : (entry ? 'Изменить интервал задачи' : 'Новый интервал задачи')}
    onClose={() => { if (!busy) onClose(); }}>
    <form onSubmit={event => {
      event.preventDefault();
      void act(async () => {
        const startAt = entry && from === initialFrom ? entry.startAt : zonedToIso(from, timezone);
        const endAt = entry && to === initialTo ? entry.endAt : zonedToIso(to, timezone);
        if (Date.parse(startAt) >= Date.parse(endAt)) throw new Error('Конец должен быть позже начала.');
        await saveCalendarEntry(kind, { title: title.trim(), startAt, endAt, ...(kind === 'task' ? { taskId } : { description }) }, entry?.id);
      });
    }}>
      {kind === 'task' && <label className="field">Задача<select value={taskId} required disabled={busy} onChange={e => {
        setTaskId(e.target.value);
        if (!title) setTitle(tasks?.find(task => task.id === e.target.value)?.title ?? '');
      }}><option value="">Выберите задачу</option>{tasks?.map(task => <option key={task.id} value={task.id}>{task.title}</option>)}</select></label>}
      <label className="field">Название<input maxLength={200} required value={title} disabled={busy} onChange={e => setTitle(e.target.value)} /></label>
      {kind === 'event' && <label className="field">Описание<textarea maxLength={10000} rows={3} value={description} disabled={busy} onChange={e => setDescription(e.target.value)} /></label>}
      <label className="field">Начало<input type="datetime-local" value={from} required disabled={busy} onChange={e => setFrom(e.target.value)} /></label>
      <label className="field">Конец<input type="datetime-local" value={to} required disabled={busy} onChange={e => setTo(e.target.value)} /></label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="schedule-buttons"><button className="btn btn-primary" disabled={busy || !title.trim()}>Сохранить</button>
        {entry && <button className="btn" type="button" disabled={busy} onClick={() => {
          if (window.confirm(`Удалить «${entry.title}» из календаря?`)) void act(() => removeCalendarEntry(kind, entry.id));
        }}>Удалить из календаря</button>}</div>
    </form>
  </Modal>;
}
