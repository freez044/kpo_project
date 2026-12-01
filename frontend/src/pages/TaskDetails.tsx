import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { getTask } from '../api/tasks';
import type { Task } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useTasks } from '../tasks/TasksContext';
import TaskCard from '../components/TaskCard';
import NewTaskModal from '../components/NewTaskModal';
import DeleteTaskButton from '../components/DeleteTaskButton';
import TaskAttachments from '../components/TaskAttachments';
import { taskSection } from '../tasks/helpers';

export default function TaskDetails() {
  const { id } = useParams();
  const { user } = useAuth();
  const { tasks } = useTasks();
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true; setTask(null); setError('');
    if (id) getTask(id).then(value => { if (active) setTask(value); }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [id, attempt]);
  useEffect(() => { const updated = tasks?.find(item => item.id === id); if (updated) setTask(updated); }, [tasks, id]);
  const timezone = user?.timezone || 'Europe/Moscow';
  return <div><Link to="/tasks">← Все задачи</Link><h1>Задача</h1>
    {error && <p className="form-error" role="alert">{error} <button className="btn" onClick={() => setAttempt(value => value + 1)}>Повторить</button></p>}
    {!task && !error && <p>Загрузка задачи…</p>}
    {task && <><section className="card"><ul className="task-list"><TaskCard task={task} timezone={timezone} showDate onEdit={() => setEditing(true)} /></ul>
      <p style={{ whiteSpace: 'pre-wrap' }}>{task.description || 'Без описания'}</p>
      <p>Дата в плане: {task.plannedDate || 'Не задана'}.{task.goalId && task.sortOrder !== null && task.sortOrder !== undefined ? ` Порядок в цели: ${task.sortOrder}.` : ''}</p>
      <p className="muted">Создана: {new Date(task.createdAt).toLocaleString('ru-RU', { timeZone: timezone })}{task.completedAt ? ` · Выполнена: ${new Date(task.completedAt).toLocaleString('ru-RU', { timeZone: timezone })}` : ''}</p>
      <DeleteTaskButton task={task} navigateAfter />
      <TaskAttachments key={task.id + String(editing)} taskId={task.id} />
    </section><NewTaskModal open={editing} title="Редактирование задачи" timezone={timezone} defaults={{ priority: task.priority, section: taskSection(task), deadline: '' }} task={task} onClose={() => setEditing(false)} onSaved={setTask} /></>}
  </div>;
}
