import { useEffect, useState } from 'react';
import { listNotes, removeNote, saveNote } from '../api/planner';
import type { Note } from '../api/planner';
import { useTasks } from '../tasks/TasksContext';

export default function Notes() {
  const { storage } = useTasks();
  const [notes, setNotes] = useState<Note[]>([]);
  const [selected, setSelected] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function act(action: () => Promise<void>) {
    setBusy(true); setError('');
    try { await action(); } catch (err) { setError(err instanceof Error ? err.message : 'Не удалось выполнить действие.'); }
    finally { setBusy(false); }
  }

  const reload = () => act(async () => setNotes(await listNotes()));
  useEffect(() => { if (storage === 'postgresql') void reload(); }, [storage]);
  return <div><h1>Заметки</h1>
    {storage === 'local-sqlite' ? <p className="card">Заметки доступны в PostgreSQL-режиме.</p> : storage === 'postgresql' && <>
      <div className="schedule-buttons"><button type="button" className="btn btn-primary" disabled={busy} onClick={() => setSelected({ id: '', title: '', body: '' })}>Новая заметка</button>
        <button type="button" className="btn" disabled={busy} onClick={() => void reload()}>Обновить список</button></div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {selected && <form className="card" onSubmit={event => {
        event.preventDefault();
        void act(async () => {
          const saved = await saveNote({ title: selected.title, body: selected.body }, selected.id || undefined);
          setNotes(previous => [saved, ...previous.filter(note => note.id !== saved.id)]); setSelected(null);
        });
      }}><label className="field">Название<input required maxLength={200} value={selected.title} onChange={e => setSelected({ ...selected, title: e.target.value })} /></label>
        <label className="field">Текст<textarea rows={6} maxLength={10000} value={selected.body} onChange={e => setSelected({ ...selected, body: e.target.value })} /></label>
        <div className="schedule-buttons"><button className="btn btn-primary" disabled={busy || !selected.title.trim()}>Сохранить заметку</button>
          <button type="button" className="btn" disabled={busy} onClick={() => setSelected(null)}>Закрыть</button></div>
      </form>}
      {!busy && notes.length === 0 && <p className="empty">Заметок пока нет.</p>}
      {notes.map(note => <section className="card" key={note.id}>
        <h2>{note.title}</h2><p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{note.body}</p>
        <div className="schedule-buttons"><button type="button" className="btn btn-small" disabled={busy} onClick={() => setSelected(note)}>Изменить заметку</button>
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => {
            if (window.confirm(`Удалить заметку «${note.title}»?`)) void act(async () => {
              await removeNote(note.id); setNotes(previous => previous.filter(item => item.id !== note.id));
              if (selected?.id === note.id) setSelected(null);
            });
          }}>Удалить заметку</button></div>
      </section>)}
    </>}
  </div>;
}
