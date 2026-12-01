import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import Modal from './Modal';
import { ApiError } from '../api/client';
import type { Task, TaskPriority, TaskStatus } from '../api/types';
import type { TaskSection } from '../tasks/helpers';
import { isoToZonedInput, zonedToIso } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';
import { useGoals } from '../goals/GoalsContext';
import './NewTaskModal.css';
import { useCategories } from '../categories/CategoriesContext';
import DeleteTaskButton from './DeleteTaskButton';
import TaskAttachments from './TaskAttachments';
import { Link } from 'react-router-dom';

export interface NewTaskDefaults {
  priority: TaskPriority;
  section: TaskSection;
  status?: TaskStatus;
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
    <Modal open={open} title={title} onClose={onClose} className="task-editor-modal">
      <NewTaskForm key={task?.id || 'new'} timezone={timezone} defaults={defaults} onClose={onClose} onCreated={onCreated} task={task} onSaved={onSaved} />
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
  const { createTask, updateTask, storage, storageError } = useTasks();
  const isPostgres = storage === 'postgresql';
  const { categories, error: categoriesError } = useCategories();
  const [categoryId, setCategoryId] = useState(task?.categoryId ?? '');
  const [sortOrder, setSortOrder] = useState(task?.sortOrder?.toString() ?? '');
  const { goals, loadError: goalsError, reload: reloadGoals } = useGoals();
  const [goalId, setGoalId] = useState(task?.goalId ?? defaults.goalId ?? '');
  const [title, setTitle] = useState(task?.title ?? '');
  const [section, setSection] = useState<TaskSection>(defaults.section);
  const [priority, setPriority] = useState<TaskPriority>(task?.priority ?? defaults.priority);
  const [status, setStatus] = useState<TaskStatus>(task?.status ?? defaults.status ?? 'PLANNED');
  const [duration, setDuration] = useState(task?.durationMinutes?.toString() ?? '');
  const [description, setDescription] = useState(task?.description ?? '');
  const [category, setCategory] = useState(task?.category ?? (defaults.section === 'STUDY' ? 'Учебная' : ''));
  const [plannedDate, setPlannedDate] = useState(task?.plannedDate ?? defaults.plannedDate ?? '');
  const initialDeadline = task?.deadline ? isoToZonedInput(task.deadline, timezone) : defaults.deadline;
  const [deadline, setDeadline] = useState(initialDeadline);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const formId = useId();
  const [filesOpen, setFilesOpen] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!storage) { setError(storageError || 'Подождите завершения загрузки.'); return; }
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
        ...(!isPostgres ? { category: category.trim() || (section === 'STUDY' ? 'Учебная' : null), plannedDate: plannedDate || null } : {}),
        priority,
        status,
        categoryId: categoryId || null,
        sortOrder: goalId && sortOrder !== '' ? Number(sortOrder) : null,
        durationMinutes: duration ? Number(duration) : null,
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
    <div className="task-editor">
      <form id={formId} onSubmit={submit}>
        <fieldset className="task-editor-fields" disabled={busy}>
          <div className="field">
            <label htmlFor="task-title">Название</label>
            <input id="task-title" required maxLength={200} autoFocus placeholder="Что нужно сделать" value={title} onChange={e => setTitle(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="task-description">Описание <span className="task-editor-optional">необязательно</span></label>
            <textarea id="task-description" rows={2} maxLength={10000} placeholder="Детали, заметки или ссылки" value={description} onChange={e => setDescription(e.target.value)} />
          </div>
          <div className="task-editor-row">
            <div className="field">
              <label htmlFor="task-status">Статус</label>
              <select id="task-status" value={status} onChange={e => setStatus(e.target.value as TaskStatus)}>
                <option value="BACKLOG">Без плана</option><option value="PLANNED">Запланировано</option><option value="IN_PROGRESS">В работе</option><option value="IN_HOLD">На паузе</option><option value="DONE">Выполнено</option><option value="CANCELLED">Отменено</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="task-priority">Важность</label>
              <select id="task-priority" value={priority} onChange={e => setPriority(e.target.value as TaskPriority)}>
                <option value="URGENT">Срочная</option><option value="HIGH">Высокая</option><option value="MEDIUM">Средняя</option><option value="LOW">Низкая</option>
              </select>
            </div>
          </div>
          <div className="task-editor-row">
            <div className="field">
              <label htmlFor="task-deadline">{task?.orioks ? 'Сдать без снижения до' : 'Срок выполнения'}</label>
              <input id="task-deadline" type="datetime-local" value={deadline} onChange={e => setDeadline(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="task-planned">Дата в плане</label>
              <input disabled={isPostgres} id="task-planned" type="date" value={plannedDate} onChange={e => setPlannedDate(e.target.value)} />
            </div>
          </div>
          {isPostgres && <p className="task-editor-hint">Время выполнения задаётся в календаре.</p>}
          <div className="field"><label htmlFor="task-duration">Длительность, мин.</label><input id="task-duration" type="number" min={1} max={isPostgres ? 2147483647 : 1440} value={duration} onChange={e => setDuration(e.target.value)} /></div>
          {task?.orioks && <p className="task-editor-hint">Изменение срока сдачи будет отмечено как ручное уточнение.</p>}
          <details className="task-editor-section">
            <summary><span>Категория и цель</span><small>{category || 'Без категории'}{goalId ? ' · ' + ((goals ?? []).find(goal => goal.id === goalId)?.title || 'Есть цель') : ''}</small></summary>
            <div className="task-editor-section-body">
              <div className="task-editor-row">
                <div className="field">
                  <label htmlFor="task-section">Тип задачи</label>
                  <select disabled={isPostgres} id="task-section" value={section} onChange={e => setSection(e.target.value as TaskSection)}>
                    {SECTION_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="task-category-select">Категория</label>
                  <select id="task-category-select" value={categoryId} onChange={e => { setCategoryId(e.target.value); const selected = categories.find(item => item.id === e.target.value); setCategory(selected?.name || ''); }}>
                    <option value="">{isPostgres ? 'Без категории' : 'Указать вручную'}</option>{categories.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
                  </select>
                </div>
              </div>
              {!isPostgres && !categoryId && <div className="field"><label htmlFor="task-category">Название категории <span className="task-editor-optional">необязательно</span></label><input id="task-category" maxLength={100} placeholder="Например: Учёба или Дом" value={category} onChange={e => setCategory(e.target.value)} /></div>}
              {categoriesError && <p className="form-error" role="alert">{categoriesError}</p>}
              <div className={goalId ? 'task-editor-row' : undefined}>
                <div className="field">
                  <label htmlFor="task-goal">Цель</label>
                  <select id="task-goal" value={goalId} disabled={goals === null} onChange={e => { setGoalId(e.target.value); setSortOrder(''); }}>
                    <option value="">Без цели</option>
                    {goalId && !(goals ?? []).some(goal => goal.id === goalId) && <option value={goalId}>Текущая цель</option>}
                    {(goals ?? []).map(goal => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
                  </select>
                </div>
                {goalId && <div className="field"><label htmlFor="task-order">Порядок внутри цели <span className="task-editor-optional">необязательно</span></label><input id="task-order" type="number" min={0} step={1} placeholder="Автоматически" value={sortOrder} onChange={e => setSortOrder(e.target.value)} /></div>}
              </div>
              {goalsError && <p className="form-error" role="alert">{goalsError} <button type="button" className="btn btn-small" onClick={() => void reloadGoals()}>Повторить</button></p>}
              <Link className="task-editor-manage" to="/categories" onClick={onClose}>Управление категориями</Link>
            </div>
          </details>
        </fieldset>
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
      {task && <details className="task-editor-section" onToggle={event => setFilesOpen(event.currentTarget.open)}>
        <summary><span>Файлы задачи</span><small>Прикрепить или скачать</small></summary>
        {filesOpen && <TaskAttachments key={task.id} taskId={task.id} />}
      </details>}
      <footer className="task-editor-actions">
        {task && <div className="task-editor-delete"><DeleteTaskButton task={task} onDeleted={onClose} /></div>}
        <div className="task-editor-save"><button type="button" className="btn" disabled={busy} onClick={onClose}>Отмена</button><button type="submit" form={formId} className="btn btn-primary" disabled={busy}>{busy ? 'Сохраняем…' : task ? 'Сохранить' : 'Добавить задачу'}</button></div>
      </footer>
    </div>
  );
}
