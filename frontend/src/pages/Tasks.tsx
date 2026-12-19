import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import NewTaskModal from '../components/NewTaskModal';
import type { NewTaskDefaults } from '../components/NewTaskModal';
import TaskCard from '../components/TaskCard';
import { ApiError } from '../api/client';
import type { Task, TaskStatus } from '../api/types';
import { taskDeletionPreview } from '../api/tasks';
import { useAuth } from '../auth/AuthContext';
import { useGoals } from '../goals/GoalsContext';
import { addDays, todayKey } from '../lib/dates';
import { BOARD_COLUMNS, isStudyCategory, matchesFilters, sortForView } from '../tasks/helpers';
import type { SectionFilter, TaskView } from '../tasks/helpers';
import { useTasks } from '../tasks/TasksContext';
import './Tasks.css';
import StudyList from './StudyList';

const VIEWS: { key: TaskView; label: string }[] = [
  { key: 'all', label: 'Все' },
  { key: 'today', label: 'Сегодня' },
  { key: 'week', label: 'На неделе' },
  { key: 'important', label: 'Важные' },
  { key: 'done', label: 'Выполненные' },
];

const SECTIONS: { key: SectionFilter; label: string }[] = [
  { key: 'all', label: 'Все' },
  { key: 'STUDY', label: 'Учебные' },
  { key: 'PERSONAL', label: 'Мои' },
];

const EMPTY_TEXT: Record<TaskView, string> = {
  all: 'Задач пока нет. Добавьте первую кнопкой «+ Новая задача».',
  today: 'На сегодня задач нет.',
  week: 'На ближайшие 7 дней задач нет.',
  important: 'Важных задач нет.',
  done: 'Выполненных задач пока нет.',
};


export default function Tasks() {
  const [params] = useSearchParams();
  const { user } = useAuth();
  const tz = user?.timezone ?? 'Europe/Moscow';
  return params.get('view') === 'load' ? <StudyList timezone={tz} /> : <TaskBoard tz={tz} />;
}

function TaskBoard({ tz }: { tz: string }) {
  const [params] = useSearchParams();
  const { tasks, loadError, reload, updateTask, removeTask, storage, categories, categoryNames, categoriesError, reloadCategories } = useTasks();
  const { goals } = useGoals();

  const [view, setView] = useState<TaskView>('all');
  const [section, setSection] = useState<SectionFilter>(params.get('section') === 'study' ? 'STUDY' : 'all');
  const [categoryId, setCategoryId] = useState('all');
  const [goalId, setGoalId] = useState('all');
  const [priority, setPriority] = useState('all');
  const [modalOpen, setModalOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Task | null>(null);

  const visible = useMemo(
    () => sortForView((tasks ?? []).filter(t => matchesFilters(t, view, section, tz, categoryId, categoryNames, storage === 'postgresql') &&
      (priority === 'all' || t.priority === priority) && (goalId === 'all' || (t.goalId ?? 'none') === goalId)), view),
    [tasks, view, section, tz, categoryId, categoryNames, goalId, priority, storage],
  );

  // Новая задача по умолчанию подходит под выбранные фильтры, чтобы сразу появиться в списке.
  const defaults = useMemo<NewTaskDefaults>(() => {
    const today = todayKey(tz);
    return {
      section: section === 'PERSONAL' ? 'PERSONAL' : 'STUDY',
      priority: view === 'important' ? 'HIGH' : 'MEDIUM',
      categoryId: section === 'STUDY' && categoryId === 'all'
        ? categories?.find(category => isStudyCategory(category.name))?.id
        : categories?.find(category => category.id === categoryId)?.id,
      goalId: goals?.find(goal => goal.id === goalId)?.id,
      deadline:
        view === 'today' ? `${today}T23:59` : view === 'week' ? `${addDays(today, 1)}T23:59` : '',
    };
  }, [view, section, tz, categories, categoryId, goals, goalId]);

  // Если созданная задача не попала под текущие фильтры, показываем все задачи, чтобы её было видно.
  function handleCreated(task: Task) {
    if (!matchesFilters(task, view, section, tz, categoryId, categoryNames)) {
      setView('all');
      setSection('all');
      setCategoryId('all');
    }
    if (goalId !== 'all' && (task.goalId ?? 'none') !== goalId) setGoalId('all');
    if (priority !== 'all' && task.priority !== priority) setPriority('all');
  }

  async function toggle(task: Task) {
    setBusyId(task.id);
    setActionError(null);
    try {
      await updateTask(task.id, { status: task.status === 'DONE' ? 'BACKLOG' : 'DONE' });
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Не удалось изменить задачу');
    } finally {
      setBusyId(null);
    }
  }

  async function move(task: Task, status: TaskStatus) {
    if (task.status === status) return;
    setBusyId(task.id); setActionError(null);
    try { await updateTask(task.id, { status }); }
    catch (err) { setActionError(err instanceof Error ? err.message : 'Не удалось изменить статус.'); }
    finally { setBusyId(null); }
  }

  async function remove(task: Task) {
    const details = storage === 'postgresql' ? await taskDeletionPreview(task.id) : null;
    const impact = details ? ` Файлов будет удалено ${details.files}. Интервалов будет удалено ${details.scheduleItems}.` : '';
    if (window.confirm(`Удалить задачу «${task.title}»?${impact}`)) { await removeTask(task.id); setEditing(null); }
  }

  return (
    <div>
      <div className="card-header">
        <h1>Все задачи</h1>
        <button className="btn btn-primary" onClick={() => setModalOpen(true)}>+ Новая задача</button>
      </div>

      <div className="filter-group">
        <span className="filter-label">Срок</span>
        {VIEWS.map((v) => (
          <button
            key={v.key}
            className={v.key === view ? 'btn btn-small btn-primary' : 'btn btn-small'}
            onClick={() => setView(v.key)}
          >
            {v.label}
          </button>
        ))}
      </div>
      <div className="filter-group">
        <span className="filter-label">Тип</span>
        {SECTIONS.map((s) => (
          <button
            key={s.key}
            className={s.key === section ? 'btn btn-small btn-primary' : 'btn btn-small'}
            onClick={() => setSection(s.key)}
          >
            {s.label}
          </button>
        ))}
      </div>

      {storage === 'postgresql' && <div className="filter-group field">
        <label htmlFor="tasks-category-filter" className="filter-label">Категория</label>
        <select id="tasks-category-filter" value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
          <option value="all">Все категории</option>
          <option value="none">Без категории</option>
          {(categories ?? []).map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
        {categoriesError && <p className="form-error" role="alert">{categoriesError} <button type="button" className="btn btn-small" onClick={() => void reloadCategories()}>Повторить</button></p>}
      </div>}
      {storage === 'postgresql' && <div className="filter-group">
        <label className="task-filter-choice goal-filter">Цель <select aria-label="Цель задачи" value={goalId} onChange={event => setGoalId(event.target.value)}>
          <option value="all">Все цели</option><option value="none">Без цели</option>
          {goals?.map(goal => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
        </select></label>
        <label className="task-filter-choice priority-filter">Приоритет <select value={priority} onChange={event => setPriority(event.target.value)}>
          <option value="all">Все приоритеты</option><option value="URGENT">Срочный</option><option value="HIGH">Высокий</option><option value="MEDIUM">Средний</option><option value="LOW">Низкий</option>
        </select></label>
      </div>}

      <div className="task-legend" aria-label="Обозначения цветов">
        <span><i style={{ background: 'var(--section-study)' }}></i>учебная</span>
        <span><i style={{ background: 'var(--section-personal)' }}></i>моя</span>
        <span className="task-legend-sep">важность:</span>
        <span><i style={{ background: 'var(--prio-low)' }}></i>низкая</span>
        <span><i style={{ background: 'var(--prio-medium)' }}></i>средняя</span>
        <span><i style={{ background: 'var(--prio-high)' }}></i>высокая</span>
        <span><i style={{ background: 'var(--prio-urgent)' }}></i>срочная</span>
      </div>

      {actionError && <p className="form-error">{actionError}</p>}

      <section className="card">
        {tasks === null ? (
          loadError ? (
            <>
              <p className="form-error">{loadError}</p>
              <button className="btn" onClick={() => void reload()}>Повторить</button>
            </>
          ) : (
            <p className="empty">Загрузка задач…</p>
          )
        ) : storage === 'postgresql' ? (
          <div className="planner-board" aria-label="Канбан-доска">{BOARD_COLUMNS.map(([status, label]) => (
            <section key={status} onDragOver={event => event.preventDefault()} onDrop={event => {
              event.preventDefault();
              const target = tasks.find(item => item.id === event.dataTransfer.getData('application/x-planner-task'));
              if (target && !busyId) void move(target, status);
            }}><h2>{label}</h2><ul className="task-list">{visible.filter(task => task.status === status).map(task => (
              <TaskCard key={task.id} task={task} timezone={tz} showDate busy={busyId === task.id}
                onEdit={() => setEditing(task)} onToggle={() => void toggle(task)} onDragStart={event => {
                  event.dataTransfer.setData('application/x-planner-task', task.id);
                  event.dataTransfer.effectAllowed = 'move';
                }} />
            ))}</ul></section>
          ))}</div>
        ) : visible.length === 0 ? (
          <p className="empty">
            {categoryId !== 'all'
              ? 'В выбранной категории нет задач по текущим фильтрам.'
              : section !== 'all' && view === 'all'
                ? 'В этом разделе открытых задач нет.'
                : EMPTY_TEXT[view]}
          </p>
        ) : (
          <ul className="task-list">
            {visible.map((t) => (
              <TaskCard
                key={t.id}
                task={t}
                timezone={tz}
                showDate
                busy={busyId === t.id}
                onToggle={() => void toggle(t)}
                onEdit={() => setEditing(t)}
              />
            ))}
          </ul>
        )}
      </section>

      <NewTaskModal
        open={modalOpen}
        title="Новая задача"
        timezone={tz}
        defaults={defaults}
        onClose={() => setModalOpen(false)}
        onCreated={handleCreated}
      />
      <NewTaskModal
        open={editing !== null}
        title="Редактирование задачи"
        timezone={tz}
        defaults={{ priority: editing?.priority ?? 'MEDIUM', section: 'PERSONAL', deadline: '' }}
        task={editing ?? undefined}
        onClose={() => setEditing(null)}
        onDelete={editing ? () => remove(editing) : undefined}
      />
    </div>
  );
}
