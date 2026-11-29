import { useState } from 'react';
import { deleteCategory, saveCategory } from '../api/tasks';
import type { Category } from '../api/types';
import { useGoals } from '../goals/GoalsContext';
import { useTasks } from '../tasks/TasksContext';

export default function Categories() {
  const { storage, categories, reload, reloadCategories, categoriesError } = useTasks();
  const { reload: reloadGoals } = useGoals();
  const [selected, setSelected] = useState<Category | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function act(action: () => Promise<void>) {
    setBusy(true); setError('');
    try { await action(); await reloadCategories(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось сохранить категорию.'); }
    finally { setBusy(false); }
  }

  return <div><h1>Категории</h1>
    {storage === 'local-sqlite' ? <p className="card">Справочник категорий доступен в PostgreSQL-режиме.</p> : storage === 'postgresql' && <>
      <button type="button" className="btn btn-primary" disabled={busy} onClick={() => setSelected({ id: '', name: '', color: null })}>Новая категория</button>
      {(error || categoriesError) && <p className="form-error" role="alert">{error || categoriesError}
        {categoriesError && <button type="button" className="btn btn-small" onClick={() => void reloadCategories()}>Повторить</button>}</p>}
      {selected && <form className="card" onSubmit={event => {
        event.preventDefault();
        void act(async () => { await saveCategory(selected.name.trim(), selected.color, selected.id || undefined); setSelected(null); });
      }}><label className="field">Название<input required maxLength={100} value={selected.name} onChange={e => setSelected({ ...selected, name: e.target.value })} /></label>
        <label className="field">Цвет<input type="color" value={selected.color ?? '#4268b0'} onChange={e => setSelected({ ...selected, color: e.target.value })} /></label>
        <div className="schedule-buttons"><button type="button" className="btn" disabled={busy || !selected.color} onClick={() => setSelected({ ...selected, color: null })}>Убрать цвет</button>
          <button className="btn btn-primary" disabled={busy || !selected.name.trim()}>Сохранить категорию</button></div>
      </form>}
      <ul className="task-list">{categories?.map(item => <li className="card attachment-row" key={item.id}>
        <span>{item.color && <span className="priority-dot" style={{ backgroundColor: item.color, display: 'inline-block' }} />} {item.name}</span>
        <div className="schedule-buttons"><button type="button" className="btn btn-small" disabled={busy} onClick={() => setSelected(item)}>Изменить категорию</button>
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => {
            if (window.confirm(`Удалить категорию «${item.name}»? Связанные задачи и цели останутся без категории.`)) void act(async () => {
              await deleteCategory(item.id); if (selected?.id === item.id) setSelected(null);
              await Promise.all([reload(), reloadGoals()]);
            });
          }}>Удалить категорию</button></div>
      </li>)}</ul>
    </>}
  </div>;
}
