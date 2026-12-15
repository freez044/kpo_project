import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { TaskCardContent } from '../components/TaskCard';
import { addDays, formatTime, todayKey } from '../lib/dates';
import { calendarRows, calendarWeek, entriesForDay } from '../lib/schedule';
import { BOARD_COLUMNS } from '../tasks/helpers';
import './Calendar.css';

export default function Offline() {
  const { offline, logout, retryConnection } = useAuth();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const showCalendar = location.pathname === '/calendar';
  const singleDay = params.get('view') === 'day';
  const canView = showCalendar || location.pathname === '/tasks' || location.pathname === '/';
  const timezone = offline?.timezone ?? 'Europe/Moscow';
  const date = params.get('date');
  const today = todayKey(timezone);
  const chosen = date && /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date)) ? date : today;
  const categoryNames = Object.fromEntries((offline?.categories ?? []).map(category => [category.id, category.name]));
  const dayRows = offline ? calendarRows(offline.calendar) : [];
  const selectDate = (key: string, dayView = singleDay) => setParams(dayView ? { date: key, view: 'day' } : { date: key });
  return <main className="page offline-view">
    <section className="card" aria-label="Режим без сети">
      <h1>Нет связи с сервером</h1>
      <p>Канбан-доска и календарь доступны только для просмотра. Изменения, ИИ и ОРИОКС станут доступны после подключения.</p>
      {offline && <p>Последняя синхронизация {new Date(offline.generatedAt).toLocaleString('ru-RU', { timeZone: timezone })}.
        {' '}Календарь сохранён до {offline.calendarUntil} включительно.</p>}
      <div className="schedule-buttons">
        <Link className="btn btn-small" to="/tasks">Канбан-доска</Link>
        <Link className="btn btn-small" to="/calendar">Календарь</Link>
        <button type="button" className="btn btn-small" onClick={retryConnection}>Проверить соединение</button>
        <button type="button" className="btn btn-small" onClick={() => void logout()}>Выйти из аккаунта</button>
      </div>
    </section>
    {!offline && <p className="empty">На этом устройстве пока нет сохранённой копии.</p>}
    {offline && !canView && <p className="empty">Этот раздел доступен при подключении к серверу.</p>}
    {offline && canView && !showCalendar && <>
      <h2>Канбан-доска</h2>
      <div className="offline-board">{BOARD_COLUMNS.map(([status, label]) => <section className="card" key={status}>
        <h3>{label}</h3><ul className="task-list">{offline.tasks.filter(task => task.status === status).map(task =>
          <TaskCardContent key={task.id} task={task} timezone={timezone} categoryNames={categoryNames} showDate />)}</ul>
      </section>)}</div>
    </>}
    {offline && showCalendar && <>
      <div className="card-header"><h2>Календарь</h2><div className="calendar-actions">
        <button type="button" className="btn btn-small" aria-pressed={singleDay} onClick={() => selectDate(chosen, true)}>День</button>
        <button type="button" className="btn btn-small" aria-pressed={!singleDay} onClick={() => selectDate(chosen, false)}>Неделя</button>
        <button type="button" className="btn btn-small" onClick={() => selectDate(addDays(chosen, singleDay ? -1 : -7))}>← Назад</button>
        <button type="button" className="btn btn-small" onClick={() => selectDate(today)}>Сегодня</button>
        <button type="button" className="btn btn-small" onClick={() => selectDate(addDays(chosen, singleDay ? 1 : 7))}>Вперёд →</button>
      </div></div>
      <div className="calendar-scroll"><div className={singleDay ? 'calendar-day' : 'week-grid calendar-week'}>{calendarWeek(chosen, timezone).filter(day => !singleDay || day.day === chosen).map(day =>
        <section key={day.day} aria-label={day.day} className="cell"><h3>{day.day}</h3>
          {day.day < offline.calendarFrom || day.day > offline.calendarUntil ? <p className="empty">Дата вне сохранённого периода</p> :
            <ul className="calendar-entries">{entriesForDay(dayRows, day.start, day.end).map(entry =>
              <li key={entry.id} className={`event-chip ${entry.kind}`}><strong>{entry.title}</strong>
                <span>{formatTime(entry.startAt, timezone)} – {formatTime(entry.endAt, timezone)}</span></li>)}</ul>}
        </section>)}</div></div>
    </>}
  </main>;
}
