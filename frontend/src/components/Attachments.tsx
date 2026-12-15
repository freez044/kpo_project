import { useEffect, useRef, useState } from 'react';
import { downloadAttachment, getAttachments, removeAttachment, uploadAttachment } from '../api/planner';
import type { Attachment } from '../api/planner';
import { saveDownload } from '../lib/download';

export default function Attachments({ kind, id }: { kind: 'tasks' | 'goals'; id: string }) {
  const [files, setFiles] = useState<Attachment[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let current = true;
    getAttachments(kind, id).then(result => { if (current) setFiles(result); }).catch(err => {
      if (current) setError(err instanceof Error ? err.message : 'Не удалось загрузить вложения.');
    });
    return () => { current = false; };
  }, [kind, id, revision]);

  async function act(action: () => Promise<void>) {
    setBusy(true); setError('');
    try { await action(); } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось выполнить операцию с файлом.'); }
    finally { setBusy(false); }
  }

  function upload(file: File) {
    if (file.size === 0 || file.size > 10 * 1024 * 1024) {
      setError('Размер файла должен быть от 1 байта до 10 МБ.');
      return;
    }
    void act(async () => {
      const item = await uploadAttachment(kind, id, file);
      setFiles(previous => [...(previous ?? []), item]);
    });
  }

  return <section className="attachment-panel" aria-label="Вложения">
    <h3>Вложения</h3>
    <p className="muted">PDF, PNG, JPEG, DOCX или TXT (UTF-8), до 10 МБ на файл.</p>
    {error && <p className="form-error" role="alert">{error} {files === null &&
      <button type="button" className="btn btn-small" onClick={() => { setError(''); setRevision(i => i + 1); }}>Повторить</button>}</p>}
    {!files && !error && <p role="status">Загружаем вложения…</p>}
    {files && files.length === 0 && <p className="empty">Вложений пока нет.</p>}
    <ul className="task-list">{files?.map(file => {
      const inherited = kind === 'tasks' && file.taskId !== id;
      return <li className="attachment-row" key={file.id}>
        <span>{file.originalName}{inherited && <small className="muted"> · Файл цели</small>}</span>
        <div className="schedule-buttons">
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => void act(async () => {
            saveDownload(await downloadAttachment(file.id), file.originalName);
          })}>Скачать</button>
          {!inherited && <button type="button" className="btn btn-small" disabled={busy} onClick={() => {
            if (window.confirm(`Удалить файл «${file.originalName}»?`)) void act(async () => {
              await removeAttachment(file.id);
              setFiles(previous => previous?.filter(item => item.id !== file.id) ?? []);
            });
          }}>Удалить файл</button>}
        </div>
      </li>;
    })}</ul>
    <input ref={input} type="file" hidden accept=".pdf,.png,.jpg,.jpeg,.docx,.txt" onChange={event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) upload(file);
    }} />
    <button type="button" className="btn btn-small" disabled={busy || !files} onClick={() => input.current?.click()}>Прикрепить файл</button>
  </section>;
}
