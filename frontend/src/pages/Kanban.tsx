import { useMemo, useRef, useState, type DragEvent } from 'react';
import type { Task, TaskPriority, TaskStatus } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useTasks } from '../tasks/TasksContext';
import TaskCard from '../components/TaskCard';
import NewTaskModal from '../components/NewTaskModal';
import { PRIORITY_LABEL, taskSection } from '../tasks/helpers';
import './Kanban.css';

const COLUMNS: { status: TaskStatus; title: string }[] = [
  { status: 'BACKLOG', title: 'Без плана' },
  { status: 'PLANNED', title: 'Запланировано' },
  { status: 'IN_PROGRESS', title: 'В работе' },
  { status: 'IN_HOLD', title: 'На паузе' },
  { status: 'DONE', title: 'Выполнено' },
  { status: 'CANCELLED', title: 'Отменено' },
];

export default function Kanban() {
  const { user } = useAuth();
  const { tasks, loadError, reload, updateTask } = useTasks();
  const timezone = user?.timezone || 'Europe/Moscow';
  const [category, setCategory] = useState('');
  const [priority, setPriority] = useState('');
  const [creating, setCreating] = useState<TaskStatus | null>(null);
  const [editing, setEditing] = useState<Task | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [over, setOver] = useState<TaskStatus | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const dragged = useRef<string | null>(null);
  const saving = useRef(false);
  const categories = useMemo(() => [...new Set((tasks ?? []).map(task => task.category).filter((value): value is string => Boolean(value)))].sort((a, b) => a.localeCompare(b, 'ru')), [tasks]);
  const visible = useMemo(() => (tasks ?? []).filter(task => (!category || (category === 'none' ? !task.category : task.category === category.slice(5))) && (!priority || task.priority === priority)).sort((a, b) => (a.sortOrder ?? Infinity) - (b.sortOrder ?? Infinity) || Date.parse(a.createdAt) - Date.parse(b.createdAt)), [tasks, category, priority]);

  async function move(task: Task, status: TaskStatus) {
    if (saving.current || task.status === status) return;
    saving.current = true; setBusyId(task.id); setError(''); setNotice('');
    try {
      await updateTask(task.id, { status });
      setNotice(`«${task.title}» — ${COLUMNS.find(column => column.status === status)?.title}.`);
    } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось сохранить статус. Повторите перенос.'); }
    finally { saving.current = false; setBusyId(null); }
  }
  function finishDrag() { dragged.current = null; setDraggedId(null); setOver(null); }
  function startDrag(event: DragEvent<HTMLElement>, task: Task) {
    if (saving.current) { event.preventDefault(); return; }
    dragged.current = task.id; setDraggedId(task.id);
    event.dataTransfer.setData('text/plain', task.id);
    event.dataTransfer.effectAllowed = 'move';
  }
  function dragOver(event: DragEvent<HTMLElement>, status: TaskStatus) {
    if (!dragged.current || saving.current) return;
    event.preventDefault(); event.dataTransfer.dropEffect = 'move'; setOver(status);
  }
  function drop(event: DragEvent<HTMLElement>, status: TaskStatus) {
    event.preventDefault();
    const task = tasks?.find(item => item.id === dragged.current);
    finishDrag();
    if (task) void move(task, status);
  }

  if (!tasks) return <section className="card">{loadError ? <><p className="form-error" role="alert">{loadError}</p><button className="btn" onClick={() => void reload()}>Повторить</button></> : <p className="muted">Загрузка задач…</p>}</section>;

  return <div className="kanban-page">
    <div className="card-header"><div><h1>Канбан-доска</h1><p className="muted">Перетаскивайте карточки между колонками или выбирайте статус в карточке.</p></div><button className="btn btn-primary" disabled={busyId !== null} onClick={() => setCreating('BACKLOG')}>+ Новая задача</button></div>
    <div className="kanban-toolbar">
      <label>Категория<select value={category} onChange={event => setCategory(event.target.value)}><option value="">Все категории</option><option value="none">Без категории</option>{categories.map(name => <option key={name} value={'name:' + name}>{name}</option>)}</select></label>
      <label>Приоритет<select value={priority} onChange={event => setPriority(event.target.value)}><option value="">Все приоритеты</option>{Object.entries(PRIORITY_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      {(category || priority) && <button className="btn btn-small" onClick={() => { setCategory(''); setPriority(''); }}>Сбросить</button>}
      <span className="muted">Показано {visible.length} из {tasks.length}</span>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    <p className="kanban-notice" role="status">{busyId ? 'Сохраняем статус…' : notice}</p>
    {tasks.length === 0 && <p className="muted">Добавьте первую задачу в нужную колонку.</p>}
    {tasks.length > 0 && visible.length === 0 && <p className="muted">По выбранным фильтрам задач нет.</p>}
    <div className="kanban-board" aria-label="Доска задач по статусам">
      <div className="kanban-columns">{COLUMNS.map(column => {
        const cards = visible.filter(task => task.status === column.status);
        return <section key={column.status} className={`kanban-column status-${column.status.toLowerCase()}${over === column.status ? ' is-drop-target' : ''}`} aria-label={column.title} onDragOver={event => dragOver(event, column.status)} onDrop={event => drop(event, column.status)} onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(current => current === column.status ? null : current); }}>
          <div className="kanban-column-heading"><h2>{column.title}</h2><span className="kanban-count">{cards.length}</span><button className="btn btn-small" disabled={busyId !== null} aria-label={`Добавить задачу: ${column.title}`} onClick={() => setCreating(column.status)}>+</button></div>
          <div className="kanban-cards">{cards.map(task => <article key={task.id} className={`kanban-card${draggedId === task.id ? ' is-dragging' : ''}`} draggable={busyId === null} onDragStart={event => startDrag(event, task)} onDragEnd={finishDrag} aria-label={`Задача: ${task.title}`} aria-busy={busyId === task.id}>
            <span className="kanban-grip" aria-hidden="true">⠿</span>
            <ul className="task-list"><TaskCard task={task} timezone={timezone} showDate busy={busyId !== null} onEdit={() => setEditing(task)} /></ul>
            {task.description && <p className="kanban-description">{task.description}</p>}
            <label className="kanban-status-label">Статус<select aria-label={`Статус задачи: ${task.title}`} value={task.status} disabled={busyId !== null} onChange={event => void move(task, event.target.value as TaskStatus)}>{COLUMNS.map(item => <option key={item.status} value={item.status}>{item.title}</option>)}</select></label>
          </article>)}</div>
          {cards.length === 0 && <p className="kanban-empty">{draggedId ? 'Перенесите карточку сюда' : 'Нет задач'}</p>}
          <button className="btn kanban-add" disabled={busyId !== null} onClick={() => setCreating(column.status)}>+ Добавить задачу</button>
        </section>;
      })}</div>
    </div>
    <NewTaskModal open={creating !== null} title="Новая задача" timezone={timezone} defaults={{ status: creating ?? 'BACKLOG', priority: (priority || 'MEDIUM') as TaskPriority, section: 'PERSONAL', deadline: '' }} onCreated={() => { setCategory(''); setPriority(''); }} onClose={() => setCreating(null)} />
    <NewTaskModal open={editing !== null} title="Редактирование задачи" timezone={timezone} defaults={{ priority: editing?.priority || 'MEDIUM', section: editing ? taskSection(editing) : 'PERSONAL', deadline: '' }} task={editing ?? undefined} onClose={() => setEditing(null)} />
  </div>;
}
