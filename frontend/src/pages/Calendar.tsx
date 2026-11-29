import { useMemo, useState } from 'react';
import NewTaskModal from '../components/NewTaskModal';
import TaskCard from '../components/TaskCard';
import { useAuth } from '../auth/AuthContext';
import { addDays, todayKey, weekdayIndex } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';
import './Calendar.css';

const DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
export default function Calendar() {
  const { user } = useAuth(); const tz = user?.timezone ?? 'Europe/Moscow';
  const { tasks } = useTasks(); const [offset, setOffset] = useState(0); const [adding, setAdding] = useState<string | null>(null);
  const start = addDays(todayKey(tz), -weekdayIndex(todayKey(tz)) + offset * 7);
  const days = DAYS.map((label, i) => ({ label, date: addDays(start, i) }));
  const grouped = useMemo(() => Object.fromEntries(days.map(({ date }) => [date, (tasks ?? []).filter(t => t.plannedDate === date || (!t.plannedDate && t.deadline?.slice(0, 10) === date))])), [days, tasks]);
  return <div>
    <div className="card-header"><h1>Календарь задач</h1><div className="calendar-actions"><button className="btn btn-small" onClick={() => setOffset(v => v - 1)}>← Прошлая</button><button className="btn btn-small" onClick={() => setOffset(0)}>Сегодня</button><button className="btn btn-small" onClick={() => setOffset(v => v + 1)}>Следующая →</button></div></div>
    <p className="muted">Показываются дата в плане и, если её нет, дата дедлайна. Расписание пар ОРИОКС здесь не хранится.</p>
    <div className="week-grid calendar-tasks">{days.map(({ label, date }) => <section className="cell" key={date}><strong>{label} {date.slice(8)}</strong><button className="btn btn-small" onClick={() => setAdding(date)}>+ задача</button>{grouped[date].length ? <ul className="task-list">{grouped[date].map(t => <TaskCard key={t.id} task={t} timezone={tz} showDate={false} />)}</ul> : <p className="empty">Нет задач</p>}</section>)}</div>
    <NewTaskModal open={adding !== null} title="Новая задача" timezone={tz} defaults={{ priority: 'MEDIUM', section: 'PERSONAL', deadline: '', plannedDate: adding ?? undefined }} onClose={() => setAdding(null)} />
  </div>;
}
