import { useState } from 'react';
import type { FormEvent } from 'react';
import Modal from './Modal';
import { ApiError } from '../api/client';
import type { Task, TaskPriority, TaskStatus } from '../api/types';
import type { TaskSection } from '../tasks/helpers';
import { isoToZonedInput, zonedToIso } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';
import { useGoals } from '../goals/GoalsContext';
import './NewTaskModal.css';

export interface NewTaskDefaults {
  priority: TaskPriority;
  section: TaskSection;
  /** Срок по умолчанию, YYYY-MM-DDTHH:mm в часовом поясе пользователя; пустая строка — без срока. */
  deadline: string;
  plannedDate?: string;
  goalId?: string;
}

interface Props {
  open: boolean;
  title: string;
  timezone: string;
  defaults: NewTaskDefaults;
  onClose: () => void;
  onCreated?: (task: Task) => void;
  task?: Task;
  onSaved?: (task: Task) => void;
}

export default function NewTaskModal({ open, title, timezone, defaults, onClose, onCreated, task, onSaved }: Props) {
  // Форма внутри Modal: пока окно закрыто, она не смонтирована, поэтому поля каждый раз начинаются заново.
  return (
    <Modal open={open} title={title} onClose={onClose}>
      <NewTaskForm timezone={timezone} defaults={defaults} onClose={onClose} onCreated={onCreated} task={task} onSaved={onSaved} />
    </Modal>
  );
}

const SECTION_OPTIONS: { value: TaskSection; label: string }[] = [
  { value: 'STUDY', label: 'Учебная' },
  { value: 'PERSONAL', label: 'Моя' },
];

function NewTaskForm({
  timezone,
  defaults,
  onClose,
  onCreated,
  task,
  onSaved,
}: Pick<Props, 'timezone' | 'defaults' | 'onClose' | 'onCreated' | 'task' | 'onSaved'>) {
  const { createTask, updateTask } = useTasks();
  const { goals, loadError: goalsError, reload: reloadGoals } = useGoals();
  const [goalId, setGoalId] = useState(task?.goalId ?? defaults.goalId ?? '');
  const [title, setTitle] = useState(task?.title ?? '');
  const [section, setSection] = useState<TaskSection>(defaults.section);
  const [priority, setPriority] = useState<TaskPriority>(task?.priority ?? defaults.priority);
  const [status, setStatus] = useState<TaskStatus>(task?.status ?? 'PLANNED');
  const [description, setDescription] = useState(task?.description ?? '');
  const [category, setCategory] = useState(task?.category ?? (defaults.section === 'STUDY' ? 'Учебная' : ''));
  const [plannedDate, setPlannedDate] = useState(task?.plannedDate ?? defaults.plannedDate ?? '');
  const initialDeadline = task?.deadline ? isoToZonedInput(task.deadline, timezone) : defaults.deadline;
  const [deadline, setDeadline] = useState(initialDeadline);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) {
      setError('Укажите название задачи');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const input = {
        title: title.trim(),
        description,
        category: category.trim() || (section === 'STUDY' ? 'Учебная' : null),
        priority,
        status,
        plannedDate: plannedDate || null,
        deadline: task && deadline === initialDeadline ? task.deadline : deadline ? zonedToIso(deadline, timezone) : null,
        goalId: goalId || null,
      };
      const saved = task ? await updateTask(task.id, input) : await createTask(input);
      onCreated?.(saved);
      onSaved?.(saved);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось сохранить задачу');
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="field">
        <label htmlFor="task-title">Название</label>
        <input
          id="task-title"
          type="text"
          placeholder="Что нужно сделать"
          maxLength={200}
          autoFocus
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="task-description">Описание</label>
        <textarea id="task-description" rows={3} maxLength={10000} value={description} onChange={(e) => setDescription(e.target.value)} />
      </div>
      <div className="field">
        <span className="field-label" id="task-section-label">Тип задачи</span>
        <div className="segmented" role="radiogroup" aria-labelledby="task-section-label">
          {SECTION_OPTIONS.map((o) => (
            <button
              key={o.value}
              type="button"
              role="radio"
              aria-checked={section === o.value}
              className={`segmented-option ${o.value === 'STUDY' ? 'sec-study' : 'sec-personal'}${
                section === o.value ? ' active' : ''
              }`}
              onClick={() => setSection(o.value)}
            >
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <label htmlFor="task-category">Категория</label>
        <input id="task-category" maxLength={100} placeholder="Например: Учёба или Дом" value={category} onChange={(e) => setCategory(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="task-goal">Цель</label>
        <select id="task-goal" value={goalId} disabled={busy || goals === null} onChange={e => setGoalId(e.target.value)}>
          <option value="">Без цели</option>
          {goalId && !(goals ?? []).some(goal => goal.id === goalId) && <option value={goalId}>Текущая цель</option>}
          {(goals ?? []).map(goal => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
        </select>
        {goalsError && <p className="form-error" role="alert">{goalsError} <button type="button" className="btn btn-small" onClick={() => void reloadGoals()}>Повторить</button></p>}
      </div>
      <div className="field">
        <label htmlFor="task-priority">Важность</label>
        <select id="task-priority" value={priority} onChange={(e) => setPriority(e.target.value as TaskPriority)}>
          <option value="URGENT">Срочная</option>
          <option value="HIGH">Высокая</option>
          <option value="MEDIUM">Средняя</option>
          <option value="LOW">Низкая</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor="task-status">Статус</label>
        <select id="task-status" value={status} onChange={(e) => setStatus(e.target.value as TaskStatus)}>
          <option value="BACKLOG">Без плана</option><option value="PLANNED">Запланировано</option><option value="IN_PROGRESS">В работе</option><option value="IN_HOLD">На паузе</option><option value="DONE">Выполнено</option><option value="CANCELLED">Отменено</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor="task-planned">Дата в плане</label>
        <input id="task-planned" type="date" value={plannedDate} onChange={(e) => setPlannedDate(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="task-deadline">Срок</label>
        <input
          id="task-deadline"
          type="datetime-local"
          value={deadline}
          onChange={(e) => setDeadline(e.target.value)}
        />
      </div>
      {error && <p className="form-error">{error}</p>}
      <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
        {busy ? 'Сохраняем…' : task ? 'Сохранить' : 'Добавить'}
      </button>
    </form>
  );
}
