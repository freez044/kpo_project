import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { getCalendar, type CalendarData } from '../api/schedule';
import NewTaskModal from '../components/NewTaskModal';
import LabSchedule from '../components/LabSchedule';
import TaskCard from '../components/TaskCard';
import { useAuth } from '../auth/AuthContext';
import CalendarEditor from './CalendarEditor';
import type { CalendarDraft } from './CalendarEditor';
import { addDays, dayKey, formatDayMonth, formatTime, todayKey, weekdayIndex } from '../lib/dates';
import { calendarRows, calendarWeek, entriesForDay } from '../lib/schedule';
import { useTasks } from '../tasks/TasksContext';
import './Calendar.css';

const DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const LABELS = { task: 'Задача', event: 'Событие', lesson: 'Занятие' };

function calendarDate(value: string | null, fallback: string) {
  if (!value || !/^[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}$/.test(value)) return fallback;
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === value ? value : fallback;
}

export default function Calendar() {
  const { user } = useAuth();
  const timezone = user?.timezone ?? 'Europe/Moscow';
  const { storage, storageError, reloadStorage } = useTasks();
  const [params, setParams] = useSearchParams();
  const today = todayKey(timezone);
  const day = calendarDate(params.get('date'), today);
  const monday = addDays(day, -weekdayIndex(day));
  const singleDay = storage === 'postgresql' && params.get('view') === 'day';

  const goTo = (date: string, isDay = singleDay) => setParams(isDay ? { date, view: 'day' } : { date });
  return (
    <div>
      <div className="card-header">
        <h1>Календарь</h1>
        <div className="calendar-actions">
          {storage === 'postgresql' && <>
            <button className="btn btn-small" aria-pressed={singleDay} onClick={() => goTo(day, true)}>День</button>
            <button className="btn btn-small" aria-pressed={!singleDay} onClick={() => goTo(day, false)}>Неделя</button>
          </>}
          <button className="btn btn-small" onClick={() => goTo(addDays(singleDay ? day : monday, singleDay ? -1 : -7))}>← {singleDay ? 'Предыдущий' : 'Прошлая'}</button>
          <button className="btn btn-small" onClick={() => goTo(today)}>Сегодня</button>
          <button className="btn btn-small" onClick={() => goTo(addDays(singleDay ? day : monday, singleDay ? 1 : 7))}>{singleDay ? 'Следующий' : 'Следующая'} →</button>
        </div>
      </div>
      {storage === 'postgresql' && <PlannerWeek day={day} timezone={timezone} singleDay={singleDay} />}
      {storage === 'local-sqlite' && <LocalWeek monday={monday} timezone={timezone} />}
      {storage === null && (storageError
        ? <p className="form-error" role="alert">{storageError} <button className="btn btn-small" onClick={() => void reloadStorage()}>Повторить</button></p>
        : <p className="empty" role="status">Загрузка календаря…</p>)}
    </div>
  );
}

function PlannerWeek({ day, timezone, singleDay }: { day: string; timezone: string; singleDay: boolean }) {
  const days = useMemo(() => calendarWeek(day, timezone).filter(item => !singleDay || item.day === day), [day, timezone, singleDay]);
  const from = days[0].start;
  const to = days[days.length - 1].end;
  const [retry, setRetry] = useState(0);
  const [draft, setDraft] = useState<CalendarDraft | null>(null);
  const [result, setResult] = useState<{ from: string; to: string; data?: CalendarData; error?: string } | null>(null);

  useEffect(() => {
    let active = true;
    let revision = 0;
    async function load() {
      const requestNumber = ++revision;
      try {
        const data = await getCalendar(from, to);
        if (active && requestNumber === revision) setResult({ from, to, data });
      } catch (err) {
        if (active && requestNumber === revision) {
          setResult({ from, to, error: err instanceof ApiError ? err.message : 'Не удалось загрузить календарь.' });
        }
      }
    }
    void load();
    window.addEventListener('focus', load);
    return () => {
      active = false;
      window.removeEventListener('focus', load);
    };
  }, [from, to, retry]);

  const current = result?.from === from && result?.to === to ? result : null;
  const rows = current?.data ? calendarRows(current.data) : [];
  const overlaps = current?.data?.overlaps ?? [];
  const conflicts = new Set(overlaps.flatMap(overlap => [overlap.firstId, overlap.secondId]));
  const names = new Map(rows.map(row => [row.id, row.title]));
  return (
    <>
      <p className="muted calendar-legend">{formatDayMonth(from, timezone)}{!singleDay && ` – ${formatDayMonth(days[days.length - 1].start, timezone)}`} · {timezone}</p>
      <div className="schedule-buttons">
        <button type="button" className="btn btn-primary" onClick={() => setDraft({ kind: 'event' })}>Новое событие</button>
        <button type="button" className="btn" onClick={() => setDraft({ kind: 'task' })}>Запланировать задачу</button>
      </div>
      {current?.error && (
        <p className="form-error" role="alert">{current.error} <button className="btn btn-small" onClick={() => { setResult(null); setRetry((count) => count + 1); }}>Повторить</button></p>
      )}
      {!current && <p className="empty" role="status">Загрузка календаря…</p>}
      {current?.data && (
        <div className="calendar-scroll">
          <div className={singleDay ? 'calendar-day' : 'week-grid calendar-week'} aria-label={singleDay ? 'Расписание на день' : 'Расписание на неделю'}>
            {days.map(({ day: date, start, end }) => {
              const items = entriesForDay(rows, start, end);
              return (
                <section className="cell" key={date} aria-label={date}>
                  <h2>{DAYS[weekdayIndex(date)]} {date.slice(8)}</h2>
                  {items.length === 0 ? <p className="empty">Свободно</p> : (
                    <ul className="calendar-entries">
                      {items.map((item) => (
                        <li className={`event-chip ${item.kind}`} key={`${item.kind}:${item.id}`}>
                          <span>{LABELS[item.kind]}</span>
                          <strong>{item.title}</strong>
                          <span>{formatTime(Date.parse(item.startAt) < Date.parse(start) ? start : item.startAt, timezone)}
                            {' – '}{Date.parse(item.endAt) >= Date.parse(end) ? '24:00' : formatTime(item.endAt, timezone)}</span>
                          {item.room && <span>{item.room}</span>}
                          {conflicts.has(item.id) && <span className="calendar-conflict">Пересечение</span>}
                          {item.kind !== 'lesson' && <button type="button" className="btn btn-small" aria-label={`Изменить ${item.title}`}
                            onClick={() => setDraft({ kind: item.kind as 'task' | 'event', entry: item })}>Изменить</button>}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              );
            })}
          </div>
        </div>
      )}
      {overlaps.length > 0 && <section className="card"><h2>Конфликты времени</h2><ul>
        {overlaps.map((overlap, index) => <li key={`${overlap.firstId}:${overlap.secondId}:${index}`}>
          {names.get(overlap.firstId)} и {names.get(overlap.secondId)} · {formatDayMonth(overlap.overlapStart, timezone)}, {formatTime(overlap.overlapStart, timezone)}
        </li>)}
      </ul></section>}
      {draft && <CalendarEditor draft={draft} day={day} timezone={timezone} onClose={() => setDraft(null)} onSave={() => {
        setDraft(null); setRetry(count => count + 1);
      }} />}
    </>
  );
}

function LocalWeek({ monday, timezone }: { monday: string; timezone: string }) {
  const { tasks } = useTasks();
  const [adding, setAdding] = useState<string | null>(null);
  return (
    <>
      <p className="muted calendar-legend">Локальный план и сроки задач.</p>
      <LabSchedule days={DAYS.map((label, index) => ({ label, date: addDays(monday, index) }))} />
      <div className="calendar-scroll">
        <div className="week-grid calendar-week calendar-tasks">
          {DAYS.map((label, index) => {
            const date = addDays(monday, index);
            const planned = (tasks ?? []).filter((task) => task.plannedDate === date);
            const deadlines = (tasks ?? []).filter((task) =>
              !task.plannedDate && task.deadline && dayKey(task.deadline, timezone) === date);
            return (
              <section className="cell" key={date}>
                <h2>{label} {date.slice(8)}</h2>
                <button className="btn btn-small" onClick={() => setAdding(date)}>+ задача</button>
                {planned.length > 0 && <ul className="task-list">{planned.map((task) => <TaskCard key={task.id} task={task} timezone={timezone} showDate={false} />)}</ul>}
                {deadlines.length > 0 && <>
                  <h3>Сроки задач</h3>
                  <ul className="task-list">{deadlines.map((task) => <TaskCard key={task.id} task={task} timezone={timezone} showDate={false} />)}</ul>
                </>}
                {planned.length === 0 && deadlines.length === 0 && <p className="empty">{tasks === null ? 'Загрузка…' : 'Нет задач'}</p>}
              </section>
            );
          })}
        </div>
      </div>
      <NewTaskModal open={adding !== null} title="Новая задача" timezone={timezone}
        defaults={{ priority: 'MEDIUM', section: 'PERSONAL', deadline: '', plannedDate: adding ?? undefined }}
        onClose={() => setAdding(null)} />
    </>
  );
}
