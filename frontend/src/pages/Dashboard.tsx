import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import NewTaskModal from '../components/NewTaskModal';
import type { NewTaskDefaults } from '../components/NewTaskModal';
import TaskCard from '../components/TaskCard';
import { ApiError, PLANNER_CHANGED, request } from '../api/client';
import type { Task } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import {
  addDays,
  dayKey,
  daysInMonth,
  formatTime,
  monthTitle,
  weekdayIndex,
} from '../lib/dates';
import { useStudyLoad } from '../lib/useStudyLoad';
import { byDeadline, isOpen } from '../tasks/helpers';
import { useTasks } from '../tasks/TasksContext';
import './Dashboard.css';
import { GoalsSummary } from './Goals';
import StudySummary, { TodayPlan } from './StudySummary';

const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

type BlockKey = 'overdue' | 'today' | 'tomorrow' | 'future';

interface Block {
  key: BlockKey;
  title: string;
  tasks: Task[];
  /** Показывать дату срока (а не только время). */
  showDate: boolean;
  /** Параметры окна «Новая задача»; null — в этом блоке задачи не добавляют. */
  defaults: NewTaskDefaults | null;
}

// Нагрузка дня по числу невыполненных задач со сроком в этот день.
function loadLevel(count: number): 'none' | 'low' | 'mid' | 'high' {
  if (count === 0) return 'none';
  if (count === 1) return 'low';
  if (count <= 3) return 'mid';
  return 'high';
}

function pluralTasks(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} задача`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} задачи`;
  return `${n} задач`;
}

export default function Dashboard() {
  const { user } = useAuth();
  const tz = user?.timezone ?? 'Europe/Moscow';

  const { tasks, loadError, reload, updateTask, storage } = useTasks();
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  // блок, для которого открыто окно «Новая задача» (null — окно закрыто)
  const [modalBlock, setModalBlock] = useState<Block | null>(null);
  const [weekOffset, setWeekOffset] = useState(0);
  const [studyOnly, setStudyOnly] = useState(true);
  const study = useStudyLoad(tz);
  const [semesterStart, setSemesterStart] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      if (storage !== 'postgresql') return;
      void request<{ settings: { semesterStart: string } | null; schedule: { semesterStart: string } | null }>('/orioks/planning')
        .then(data => { if (active) setSemesterStart(data.settings?.semesterStart || data.schedule?.semesterStart || null); })
        .catch(() => { if (active) setSemesterStart(null); });
    };
    load();
    window.addEventListener(PLANNER_CHANGED, load);
    return () => { active = false; window.removeEventListener(PLANNER_CHANGED, load); };
  }, [storage]);

  const today = dayKey(study.now, tz);
  const tomorrow = addDays(today, 1);

  const open = useMemo(() => (tasks ?? []).filter(isOpen), [tasks]);

  const blocks = useMemo<Block[]>(() => {
    const withDeadline = open.filter(t => t.deadline && Number.isFinite(Date.parse(t.deadline)))
      .map(t => ({ ...t, isOverdue: Date.parse(t.deadline!) < study.now.getTime() })).sort(byDeadline);
    const day = (t: Task) => dayKey(t.deadline as string, tz);
    return [
      {
        key: 'overdue',
        title: 'Просрочено',
        tasks: withDeadline.filter((t) => t.isOverdue),
        showDate: true,
        defaults: null,
      },
      {
        key: 'today',
        title: 'Сегодня',
        tasks: withDeadline.filter((t) => !t.isOverdue && day(t) === today),
        showDate: false,
        defaults: { priority: 'MEDIUM', section: 'STUDY', deadline: `${today}T23:59` },
      },
      {
        key: 'tomorrow',
        title: 'Завтра',
        tasks: withDeadline.filter((t) => !t.isOverdue && day(t) === tomorrow),
        showDate: false,
        defaults: { priority: 'MEDIUM', section: 'STUDY', deadline: `${tomorrow}T23:59` },
      },
      {
        key: 'future',
        title: 'Важное на будущее',
        tasks: withDeadline.filter(
          (t) => !t.isOverdue && day(t) > tomorrow && (t.priority === 'HIGH' || t.priority === 'URGENT'),
        ),
        showDate: true,
        defaults: { priority: 'HIGH', section: 'STUDY', deadline: `${addDays(today, 7)}T12:00` },
      },
    ];
  }, [open, tz, today, tomorrow, study.now]);

  // Просроченные показываем, только когда они есть; остальные блоки — всегда.
  const visibleBlocks = blocks.filter((b) => b.key !== 'overdue' || b.tasks.length > 0);

  const byDay = useMemo(() => {
    const days = new Map<string, { title: string; date: string }[]>();
    const add = (day: string, title: string, date: string) => {
      const entries = days.get(day);
      if (entries) entries.push({ title, date });
      else days.set(day, [{ title, date }]);
    };
    if (studyOnly) {
      for (const item of study.summary.dated) add(item.day, item.task.title, item.date);
    } else {
      for (const task of [...open].sort(byDeadline)) {
        if (task.deadline && Number.isFinite(Date.parse(task.deadline))) add(dayKey(task.deadline, tz), task.title, task.deadline);
      }
    }
    return days;
  }, [open, tz, studyOnly, study.summary]);

  const weekStart = addDays(today, -weekdayIndex(today) + 7 * weekOffset);
  const semesterMonday = semesterStart ? addDays(semesterStart, -weekdayIndex(semesterStart)) : null;
  const weekNumber = semesterMonday ? Math.floor((Date.parse(`${weekStart}T00:00:00Z`) - Date.parse(`${semesterMonday}T00:00:00Z`)) / 604800000) + 1 : null;
  const weekType = weekNumber && weekNumber >= 1 && weekNumber <= 18
    ? ['1 числитель', '1 знаменатель', '2 числитель', '2 знаменатель'][(weekNumber - 1) % 4] : null;
  const dateLabel = (key: string) => new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(`${key}T00:00:00Z`));
  const weekLabel = dateLabel(weekStart) + ' – ' + dateLabel(addDays(weekStart, 6));
  const week = WEEKDAYS.map((label, i) => {
    const key = addDays(weekStart, i);
    const tasks = byDay.get(key) ?? [];
    const tooltip = [`${label}: ${pluralTasks(tasks.length)}`, ...tasks.map(task => `${formatTime(task.date, tz)} — ${task.title}`)].join('\n');
    return { label, key, count: tasks.length, tooltip };
  });
  const weekMax = Math.max(1, ...week.map((d) => d.count));

  const [year, month] = today.split('-').map(Number);
  const monthPrefix = `${year}-${String(month).padStart(2, '0')}`;
  const leadingBlanks = weekdayIndex(`${monthPrefix}-01`);
  const monthDays = Array.from({ length: daysInMonth(year, month) }, (_, i) => {
    const d = i + 1;
    const key = `${monthPrefix}-${String(d).padStart(2, '0')}`;
    return { d, key, count: byDay.get(key)?.length ?? 0 };
  });

  async function complete(task: Task) {
    setBusyId(task.id);
    setActionError(null);
    try {
      await updateTask(task.id, { status: 'DONE' });
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Не удалось отметить задачу выполненной');
    } finally {
      setBusyId(null);
    }
  }

  if (tasks === null) {
    return loadError ? (
      <div className="card">
        <p className="form-error">{loadError}</p>
        <button className="btn" onClick={() => void reload()}>Повторить</button>
      </div>
    ) : (
      <div className="muted">Загрузка задач…</div>
    );
  }

  return (
    <div className="dashboard-grid">
      {/* левая колонка: блоки задач */}
      <div className="tasks-column">
        <div className="schedule-buttons">
          <Link className="btn btn-small" to="/tasks">Канбан-доска</Link>
          <Link className="btn btn-small" to="/calendar">Календарь</Link>
          <Link className="btn btn-small" to="/goals?new=1">Создать цель</Link>
        </div>
        {storage === 'postgresql' && <TodayPlan timezone={tz} />}
        {actionError && <p className="form-error">{actionError}</p>}
        {visibleBlocks.map((block) => (
          <section className="card" key={block.key}>
            <div className="card-header">
              <h3>{block.title}</h3>
              {block.defaults && (
                <button className="btn btn-small" onClick={() => setModalBlock(block)}>
                  + Новая задача
                </button>
              )}
            </div>
            {block.tasks.length === 0 ? (
              <p className="empty">Нет задач</p>
            ) : (
              <ul className="task-list">
                {block.tasks.map((t) => (
                  <TaskCard
                    key={t.id}
                    task={t}
                    timezone={tz}
                    showDate={block.showDate}
                    busy={busyId === t.id}
                    onToggle={() => void complete(t)}
                  />
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>

      {/* правая колонка: график + мини-календарь */}
      <div className="side-column">
        <GoalsSummary />
        <section className="card">
          <div className="card-header load-header">
            <h3>Загруженность на неделю</h3>
            <label><input type="checkbox" checked={studyOnly} onChange={event => setStudyOnly(event.target.checked)} /> Только учёба</label>
          </div>
          <div className="load-week-navigation">
            <button type="button" className="btn btn-small" aria-label="Предыдущая неделя" onClick={() => setWeekOffset(value => value - 1)}>‹</button>
            <div className="load-week-label" aria-live="polite">
              <strong>{weekLabel}</strong>
              {weekType && <span>{weekNumber}-я учебная неделя · {weekType}</span>}
            </div>
            <button type="button" className="btn btn-small" aria-label="Следующая неделя" onClick={() => setWeekOffset(value => value + 1)}>›</button>
          </div>
          {weekOffset !== 0 && <button type="button" className="btn btn-small load-current-week" onClick={() => setWeekOffset(0)}>Текущая неделя</button>}
          <div className="load-chart">
            {week.map((d) => (
              <div className="load-bar-wrap" key={d.key} title={d.tooltip} aria-label={d.tooltip} tabIndex={0}>
                <span className="load-count">{d.count > 0 ? d.count : ''}</span>
                <div className="load-bar" style={{ height: `${(d.count / weekMax) * 100}%` }}></div>
                <span>{d.label}</span>
              </div>
            ))}
          </div>
          <small className="muted">{studyOnly ? 'Учебные сроки по дням, включая долги.' : 'Крайние сроки всех открытых задач планировщика.'}</small>
        </section>

        <StudySummary timezone={tz} state={study} weekStart={weekStart} weekLabel={weekLabel} />
        <section className="card">
          <div className="card-header">
            <h3>{studyOnly ? 'Учебные сроки' : 'Календарь загруженности'}</h3>
            <span className="muted calendar-month">{monthTitle(year, month)}</span>
          </div>
          <div className="mini-calendar">
            {WEEKDAYS.map((w) => (
              <div className="weekday" key={w}>{w}</div>
            ))}
            {Array.from({ length: leadingBlanks }, (_, i) => (
              <div className="day-dot blank" key={`blank-${i}`}></div>
            ))}
            {monthDays.map((d) => (
              <div
                className={`day-dot load-${loadLevel(d.count)}${d.key === today ? ' today' : ''}`}
                key={d.key}
                title={d.count > 0 ? pluralTasks(d.count) : 'Нет задач'}
              >
                {d.d}
              </div>
            ))}
          </div>
          <div className="legend">
            <span><i style={{ background: 'var(--border)' }}></i>нет задач</span>
            <span><i style={{ background: '#9fd6b6' }}></i>1 задача</span>
            <span><i style={{ background: 'var(--warning)' }}></i>2–3</span>
            <span><i style={{ background: 'var(--danger)' }}></i>4 и больше</span>
          </div>
        </section>
      </div>

      <NewTaskModal
        open={modalBlock !== null}
        title={`Новая задача — ${modalBlock?.title ?? ''}`}
        timezone={tz}
        defaults={modalBlock?.defaults ?? { priority: 'MEDIUM', section: 'STUDY', deadline: '' }}
        onClose={() => setModalBlock(null)}
      />
    </div>
  );
}
