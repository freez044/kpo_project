import { useRef, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { Goal, Task } from '../api/types';
import { goalDeletionPreview } from '../api/goals';
import Attachments from '../components/Attachments';
import Modal from '../components/Modal';
import NewTaskModal from '../components/NewTaskModal';
import TaskCard from '../components/TaskCard';
import { useAuth } from '../auth/AuthContext';
import { useGoals } from '../goals/GoalsContext';
import { goalProgress } from '../goals/helpers';
import { isoToZonedInput, zonedToIso } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';
import { taskSection } from '../tasks/helpers';
import './Goals.css';

const GOAL_STATUS = { ACTIVE: 'Активна', IN_HOLD: 'Приостановлена', COMPLETED: 'Достигнута', CANCELLED: 'Отменена' };

function GoalEditor({ goal, onClose }: { goal: Goal | null; onClose: () => void }) {
  const { createGoal, renameGoal } = useGoals();
  const { storage, categories } = useTasks();
  const { user } = useAuth();
  const zone = user?.timezone ?? 'Europe/Moscow';
  const [title, setTitle] = useState(goal?.title ?? '');
  const [description, setDescription] = useState(goal?.description ?? '');
  const [goalStatus, setGoalStatus] = useState<NonNullable<Goal['status']>>(goal?.status ?? 'ACTIVE');
  const initialDeadline = goal?.deadline ? isoToZonedInput(goal.deadline, zone) : '';
  const [deadline, setDeadline] = useState(initialDeadline);
  const [duration, setDuration] = useState(goal?.durationMinutes?.toString() ?? '');
  const [category, setCategory] = useState(goal?.categoryId ?? '');
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent) {
    event.preventDefault();
    if (pending.current || !title.trim()) return;
    pending.current = true; setBusy(true); setError('');
    try {
      const options = storage === 'postgresql' ? { description, status: goalStatus,
        deadline: deadline === initialDeadline ? goal?.deadline ?? null : deadline ? zonedToIso(deadline, zone) : null,
        durationMinutes: duration ? Number(duration) : null, ...(categories ? { categoryId: category || null } : {}) } : undefined;
      if (goal) await renameGoal(goal.id, title.trim(), options);
      else await createGoal(title.trim(), options);
      onClose();
    } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось сохранить цель.'); }
    finally { pending.current = false; setBusy(false); }
  }
  return <Modal open title={goal ? 'Изменить цель' : 'Новая цель'} onClose={() => { if (!pending.current) onClose(); }}>
    <form onSubmit={save}>
      <div className="field"><label htmlFor="goal-title">Название</label><input id="goal-title" autoFocus required maxLength={200} disabled={busy} value={title} onChange={event => setTitle(event.target.value)} /></div>
      {storage === 'postgresql' && <>
        <label className="field">Описание<textarea maxLength={10000} rows={3} disabled={busy} value={description} onChange={e => setDescription(e.target.value)} /></label>
        <label className="field">Статус<select disabled={busy} value={goalStatus} onChange={e => setGoalStatus(e.target.value as NonNullable<Goal['status']>)}>
          {Object.entries(GOAL_STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label className="field">Срок<input type="datetime-local" disabled={busy} value={deadline} onChange={e => setDeadline(e.target.value)} /></label>
        <label className="field">Длительность, минуты<input type="number" min={1} max={2147483647} disabled={busy} value={duration} onChange={e => setDuration(e.target.value)} /></label>
        <label className="field">Категория<select disabled={busy || !categories} value={category} onChange={e => setCategory(e.target.value)}>
          <option value="">Без категории</option>{categories?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
      </>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="goal-actions"><button className="btn btn-primary" disabled={busy || !title.trim()}>{busy ? 'Сохраняем…' : 'Сохранить'}</button><button className="btn" type="button" disabled={busy} onClick={onClose}>Отмена</button></div>
    </form>
  </Modal>;
}

export function GoalsSummary() {
  const { goals, loadError, reload } = useGoals();
  const { tasks } = useTasks();
  return <section className="card goals-summary">
    <div className="card-header"><h3>Мои цели</h3><Link className="btn btn-small" to="/goals">Все цели</Link></div>
    {loadError ? <><p className="form-error" role="alert">{loadError}</p><button className="btn btn-small" onClick={() => void reload()}>Повторить</button></> : goals === null ? <p className="empty">Загрузка целей…</p> : goals.length === 0 ? <p className="empty">Добавьте первую цель в разделе «Цели».</p> : goals.slice(0, 3).map(goal => {
      const progress = tasks ? goalProgress(tasks, goal.id) : null;
      return <Link to="/goals" className="goal-summary-link" key={goal.id}><strong>{goal.title}</strong><span className="muted">{progress ? `${progress.done} из ${progress.total} выполнено` : 'Загрузка задач…'}</span></Link>;
    })}
  </section>;
}

export default function Goals() {
  const { user } = useAuth();
  const timezone = user?.timezone ?? 'Europe/Moscow';
  const { goals, loadError, reload, removeGoal } = useGoals();
  const { tasks, loadError: tasksError, reload: reloadTasks, updateTask, storage, categoryNames } = useTasks();
  const [params, setParams] = useSearchParams();
  const [editor, setEditor] = useState<{ goal: Goal | null } | null>(() => params.has('new') ? { goal: null } : null);
  const [deleting, setDeleting] = useState<Goal | null>(null);
  const [creatingTaskFor, setCreatingTaskFor] = useState<string | null>(null);
  const [editingTask, setEditingTask] = useState<Task | null>(null);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState('');
  const [deleteError, setDeleteError] = useState('');
  const [deletion, setDeletion] = useState<{ tasksDetached: number; files: number } | null>(null);
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const available = (tasks ?? []).filter(task => !task.goalId);

  async function run(action: () => Promise<unknown>, report: (value: string) => void = setError) {
    if (pending.current) return;
    pending.current = true; setBusy(true); report('');
    try { await action(); }
    catch (err) { report(err instanceof Error ? err.message : 'Не удалось сохранить изменения.'); }
    finally { pending.current = false; setBusy(false); }
  }

  return <div className="goals-page">
    <div className="card-header"><h1>Мои цели</h1><button className="btn btn-primary" disabled={goals === null || busy} onClick={() => setEditor({ goal: null })}>+ Создать цель</button></div>
    <p className="muted">Объединяйте задачи в цели и следите за выполнением. Отменённые задачи не учитываются в прогрессе.</p>
    {loadError && <div role="alert"><p className="form-error">{loadError}</p><button className="btn" onClick={() => void reload()}>Повторить загрузку целей</button></div>}
    {tasksError && <div role="alert"><p className="form-error">{tasksError}</p><button className="btn" onClick={() => void reloadTasks()}>Повторить загрузку задач</button></div>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {goals === null ? !loadError && <p className="empty">Загрузка целей…</p> : goals.length === 0 ? <section className="card"><p className="empty">Целей пока нет. Создайте первую и добавьте задачи, которые помогут её достичь.</p></section> : <div className="goals-list">{goals.map(goal => {
      const progress = tasks ? goalProgress(tasks, goal.id) : null;
      return <details className="card goal-card" key={goal.id} onToggle={event => {
        const open = event.currentTarget.open;
        setOpened(previous => { const next = new Set(previous); if (open) next.add(goal.id); else next.delete(goal.id); return next; });
      }}>
        <summary><span className="goal-heading">{goal.title}</span><span className="muted">{progress ? `${progress.done} из ${progress.total} (${progress.percent}%)` : 'Загрузка задач…'}</span></summary>
        {progress && <progress className="goal-progress" max={100} value={progress.percent} aria-label={`Прогресс цели ${goal.title}`} />}
        {goal.description && <p style={{ whiteSpace: 'pre-wrap' }}>{goal.description}</p>}
        {goal.status && <p className="muted">{GOAL_STATUS[goal.status]}{goal.categoryId && categoryNames[goal.categoryId] ? ` · ${categoryNames[goal.categoryId]}` : ''}
          {goal.deadline && ` · до ${new Date(goal.deadline).toLocaleString('ru-RU', { timeZone: timezone })}`}
          {goal.durationMinutes && ` · ${goal.durationMinutes} мин.`}</p>}
        <div className="goal-actions"><button className="btn btn-small" disabled={busy} onClick={() => setEditor({ goal })}>{storage === 'postgresql' ? 'Изменить цель' : 'Переименовать'}</button>
          <button className="btn btn-small" disabled={busy} onClick={() => void run(async () => {
            setDeletion(storage === 'postgresql' ? await goalDeletionPreview(goal.id) : null);
            setDeleteError(''); setDeleting(goal);
          })}>Удалить цель</button></div>
        {progress && (progress.linked.length ? <ul className="task-list">{progress.linked.map(task => <li className="goal-task" key={task.id}>
          <ul className="task-list"><TaskCard task={task} timezone={timezone} showDate busy={busy} onEdit={() => setEditingTask(task)} onToggle={() => void run(() => updateTask(task.id, { status: task.status === 'DONE' ? 'BACKLOG' : 'DONE' }))} /></ul>
          {task.status === 'CANCELLED' && <span className="muted">Отменена — не учитывается в прогрессе</span>}
          <button className="btn btn-small" disabled={busy} onClick={() => void run(() => updateTask(task.id, { goalId: null }))}>Убрать из цели</button>
        </li>)}</ul> : <p className="empty">В этой цели пока нет задач.</p>)}
        <div className="goal-actions"><button className="btn" disabled={busy || tasks === null} onClick={() => setCreatingTaskFor(goal.id)}>+ Задача в цели</button>
          {storage === 'postgresql' && <Link className="btn" to={`/assistant?${new URLSearchParams({ goalId: goal.id })}`}>Разбить с ИИ</Link>}
        </div>
        <div className="field"><label htmlFor={`goal-task-${goal.id}`}>Добавить существующую задачу</label><select id={`goal-task-${goal.id}`} value="" disabled={busy || tasks === null || available.length === 0} onChange={event => { if (event.target.value) void run(() => updateTask(event.target.value, { goalId: goal.id })); }}>
          <option value="">{available.length ? 'Выбрать задачу' : 'Нет задач без цели'}</option>{available.map(task => <option key={task.id} value={task.id}>{task.title}</option>)}
        </select></div>
        {storage === 'postgresql' && opened.has(goal.id) && <Attachments kind="goals" id={goal.id} />}
      </details>;
    })}</div>}
    {editor && <GoalEditor goal={editor.goal} onClose={() => {
      setEditor(null);
      if (params.has('new')) setParams({}, { replace: true });
    }} />}
    {deleting && <Modal open title="Удалить цель?" onClose={() => { if (!pending.current) setDeleting(null); }}>
      <p>Цель «{deleting.title}» будет удалена. Все связанные задачи останутся в планировщике без цели.</p>
      {deletion && <p>Файлов цели будет удалено {deletion.files}. Задач без привязки к цели останется {deletion.tasksDetached}.</p>}
      {deleteError && <p className="form-error" role="alert">{deleteError}</p>}
      <div className="goal-actions"><button className="btn" disabled={busy} onClick={() => setDeleting(null)}>Отмена</button><button className="btn btn-primary" disabled={busy} onClick={() => void run(async () => { await removeGoal(deleting.id); setDeleting(null); }, setDeleteError)}>{busy ? 'Удаляем…' : 'Удалить цель'}</button></div>
    </Modal>}
    <NewTaskModal open={creatingTaskFor !== null} title="Новая задача в цели" timezone={timezone} defaults={{ priority: 'MEDIUM', section: 'PERSONAL', deadline: '', goalId: creatingTaskFor ?? undefined }} onClose={() => setCreatingTaskFor(null)} />
    <NewTaskModal open={editingTask !== null} title="Редактирование задачи" timezone={timezone} task={editingTask ?? undefined} defaults={{ priority: editingTask?.priority ?? 'MEDIUM', section: editingTask ? taskSection(editingTask) : 'PERSONAL', deadline: '' }} onClose={() => setEditingTask(null)} />
  </div>;
}
