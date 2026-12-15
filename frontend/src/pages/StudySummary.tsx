import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { PLANNER_CHANGED } from '../api/client';
import { getAssignments, getWorkload } from '../api/planner';
import type { Assignment, Workload } from '../api/planner';
import { getCalendar } from '../api/schedule';
import { formatDayMonth, formatTime, todayKey } from '../lib/dates';
import { calendarRows, calendarWeek } from '../lib/schedule';
import type { CalendarRow } from '../lib/schedule';

export function TodayPlan({ timezone }: { timezone: string }) {
  const today = todayKey(timezone);
  const day = calendarWeek(today, timezone).find(item => item.day === today)!;
  const [entries, setEntries] = useState<CalendarRow[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    const load = () => void getCalendar(day.start, day.end).then(value => {
      if (active) { setEntries(calendarRows(value)); setError(''); }
    }).catch(err => { if (active) setError(err instanceof Error ? err.message : 'Не удалось загрузить план.'); });
    load();
    window.addEventListener(PLANNER_CHANGED, load);
    return () => { active = false; window.removeEventListener(PLANNER_CHANGED, load); };
  }, [day.start, day.end]);
  return <section className="card">
    <div className="card-header"><h2>План на сегодня</h2><Link className="btn btn-small" to="/calendar?view=day">Открыть день</Link></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {entries?.length ? <ul className="task-list">{entries.map(item => <li key={`${item.kind}:${item.id}`} className="attachment-row">
      <span>{item.title}</span><span className="muted">{formatTime(item.startAt, timezone)} – {formatTime(item.endAt, timezone)}</span>
    </li>)}</ul> : !error && <p className="empty">{entries ? 'На сегодня нет событий и интервалов.' : 'Загружаем календарь…'}</p>}
  </section>;
}

export default function StudySummary({ timezone }: { timezone: string }) {
  const [assignments, setAssignments] = useState<Assignment[] | null>(null);
  const [workload, setWorkload] = useState<Workload | null>(null);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    let active = true;
    const load = () => void Promise.all([getAssignments(), getWorkload()]).then(([work, weeks]) => {
      if (active) { setAssignments(work); setWorkload(weeks); setError(''); }
    }).catch(err => { if (active) setError(err instanceof Error ? err.message : 'Не удалось загрузить учебные данные.'); });
    load();
    window.addEventListener(PLANNER_CHANGED, load);
    return () => { active = false; window.removeEventListener(PLANNER_CHANGED, load); };
  }, [timezone, retry]);
  const weeks = workload?.weeks ?? [];
  const volume = (week: Workload['weeks'][number]) => Math.max(week.tasksDue, week.assignmentsDue);
  const preparation = weeks.length >= 2 && weeks.slice(1).some(week => volume(week) > volume(weeks[0]));
  return <section className="card">
    <div className="card-header"><h2>Учебная нагрузка</h2><Link className="btn btn-small" to="/orioks">ОРИОКС</Link></div>
    {error && <p className="form-error" role="alert">{error} <button type="button" className="btn btn-small" onClick={() => setRetry(i => i + 1)}>Повторить</button></p>}
    {workload && <>
      <p className="muted">Просрочено в планировщике {workload.overdueTasks}. Просрочено в ОРИОКС {workload.overdueAssignments}.</p>
      <ul className="task-list">{weeks.map(week => <li className="attachment-row" key={week.weekStart}>
        <strong>С {week.weekStart}</strong>
        <span>Задач {week.tasksDue}, важных {week.highPriorityDue}, заданий ОРИОКС {week.assignmentsDue}.
          {(volume(week) >= 4 || week.highPriorityDue >= 3) && <strong className="calendar-conflict"> Повышенная нагрузка.</strong>}</span>
      </li>)}</ul>
      {preparation && !dismissed && <div className="schedule-buttons"><p>В одной из следующих недель сроков больше. Можно начать подготовку заранее.</p>
        <button type="button" className="btn btn-small" onClick={() => setDismissed(true)}>Скрыть рекомендацию</button>
        <Link className="btn btn-small" to="/tasks">Выбрать задачи</Link></div>}
    </>}
    <h3>Невыполненные учебные задания</h3>
    {assignments && (assignments.length ? <ul className="task-list">{assignments.map(item => <li className="attachment-row" key={item.id}>
      <span>{item.title} <small className="muted">· {item.discipline}</small></span>
      <span className={item.deadline && Date.parse(item.deadline) < Date.now() ? 'calendar-conflict' : ''}>
        {item.deadline ? `${formatDayMonth(item.deadline, timezone)}, ${formatTime(item.deadline, timezone)}` : 'Срок не указан'}</span>
    </li>)}</ul> : <p className="empty">Невыполненных заданий в последнем снимке нет.</p>)}
  </section>;
}
