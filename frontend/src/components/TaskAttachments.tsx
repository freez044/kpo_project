import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { deleteTaskFile, downloadTaskFile, listTaskFiles, uploadTaskFile, MAX_FILE_BYTES, type TaskFile } from '../api/attachments';
import './TaskAttachments.css';

function fileSize(size: number) { return size < 1024 ? `${size} Б` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} КБ` : `${(size / (1024 * 1024)).toFixed(1)} МБ`; }

export default function TaskAttachments({ taskId }: { taskId: string }) {
  const [files, setFiles] = useState<TaskFile[] | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const operation = useRef(false);
  useEffect(() => {
    let active = true; setFiles(null); setError('');
    listTaskFiles(taskId).then(value => { if (active) setFiles(value); }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [taskId, attempt]);
  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? []); event.currentTarget.value = '';
    if (operation.current || !selected.length) return;
    if (selected.some(file => file.size > MAX_FILE_BYTES)) { setError('Размер каждого файла должен быть не более 10 МБ.'); return; }
    if ((files?.filter(file => file.taskId === taskId).length || 0) + selected.length > 20) { setError('К задаче можно прикрепить не более 20 файлов.'); return; }
    operation.current = true; setBusy(true); setError(''); setNotice('');
    let uploaded = 0;
    try {
      for (const file of selected) { const result = await uploadTaskFile(taskId, file); setFiles(current => [...(current ?? []), result]); uploaded++; }
      setNotice(`Прикреплено файлов: ${uploaded}.`);
    } catch (err) { setError(`${err instanceof Error ? err.message : 'Не удалось загрузить файл.'}${uploaded ? ` Уже прикреплено: ${uploaded}.` : ''}`); }
    finally { operation.current = false; setBusy(false); }
  }
  async function download(file: TaskFile) {
    if (operation.current) return;
    operation.current = true; setBusy(true); setError('');
    try {
      const blob = await downloadTaskFile(file.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a'); link.href = url; link.download = file.name;
      document.body.appendChild(link); link.click(); link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось скачать файл.'); }
    finally { operation.current = false; setBusy(false); }
  }
  async function remove(file: TaskFile) {
    if (operation.current || !window.confirm(`Удалить вложение «${file.name}»?`)) return;
    operation.current = true; setBusy(true); setError(''); setNotice('');
    try { await deleteTaskFile(file.id); setFiles(current => current?.filter(item => item.id !== file.id) ?? []); setNotice('Вложение удалено.'); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось удалить файл.'); }
    finally { operation.current = false; setBusy(false); }
  }
  return <section className="task-attachments" aria-label="Файлы задачи">
    <div className="card-header"><h3>Файлы задачи {files ? `(${files.length})` : ''}</h3></div>
    <p className="muted">До 20 файлов, каждый — не более 10 МБ.</p>
    <label className="attachment-upload"><span>Прикрепить файлы</span><input type="file" multiple disabled={busy || files === null} onChange={event => void upload(event)} aria-label="Прикрепить файлы к задаче" /></label>
    {error && <p className="form-error" role="alert">{error}{files === null && <button type="button" className="btn btn-small" onClick={() => setAttempt(value => value + 1)}>Повторить</button>}</p>}
    <p className="muted" role="status">{busy ? 'Обрабатываем файлы…' : notice}</p>
    {files === null && !error && <p className="muted">Загрузка вложений…</p>}
    {files?.length === 0 && <p className="muted">Вложений пока нет.</p>}
    <ul className="attachment-list">{files?.map(file => <li key={file.id}>
      <div className="attachment-info"><button type="button" className="attachment-name" disabled={busy} onClick={() => void download(file)}>{file.name}</button><span className="muted">{fileSize(file.size)}{file.taskId !== taskId ? ' · Файл цели' : ''}</span></div>
      <div className="attachment-actions"><button type="button" className="btn btn-small" disabled={busy} onClick={() => void download(file)} aria-label={`Скачать ${file.name}`}>Скачать</button>{file.taskId === taskId && <button type="button" className="btn btn-small" disabled={busy} onClick={() => void remove(file)} aria-label={`Удалить вложение ${file.name}`}>Удалить</button>}</div>
    </li>)}</ul>
  </section>;
}
