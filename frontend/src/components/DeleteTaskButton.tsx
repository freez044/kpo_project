import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { taskDeletionPreview } from '../api/tasks';
import { useTasks } from '../tasks/TasksContext';
import type { Task, DeletionPreview } from '../api/types';
import Modal from './Modal';

export default function DeleteTaskButton({ task, onDeleted, navigateAfter = false }: { task: Task; onDeleted?: () => void; navigateAfter?: boolean }) {
  const { removeTask } = useTasks();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<DeletionPreview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function inspect() {
    setOpen(true); setPreview(null); setError(''); setBusy(true);
    try { setPreview(await taskDeletionPreview(task.id)); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось проверить удаление'); }
    finally { setBusy(false); }
  }
  async function remove() {
    setBusy(true); setError('');
    try { await removeTask(task.id); setOpen(false); onDeleted?.(); if (navigateAfter) navigate('/tasks'); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось удалить задачу'); }
    finally { setBusy(false); }
  }
  return <><button className="btn" onClick={() => void inspect()}>Удалить задачу</button>
    <Modal open={open} title="Удалить задачу?" onClose={() => { if (!busy) setOpen(false); }}>
      <p>Задача «{task.title}» будет удалена без возможности восстановления.</p>
      {preview && <p>Связанных интервалов: {preview.scheduleItems ?? 0}. Файлов: {preview.files}.</p>}
      {error && <p className="form-error" role="alert">{error} <button className="btn" onClick={() => void inspect()}>Повторить проверку</button></p>}
      <button className="btn btn-primary" disabled={busy || !preview} onClick={() => void remove()}>Удалить</button>
    </Modal>
  </>;
}
