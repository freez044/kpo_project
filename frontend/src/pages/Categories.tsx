import { useState, type FormEvent } from 'react';
import { saveCategory, deleteCategory } from '../api/categories';
import { useCategories } from '../categories/CategoriesContext';
import { useTasks } from '../tasks/TasksContext';
import { useGoals } from '../goals/GoalsContext';
import type { Category } from '../api/types';

export default function Categories() {
  const { categories, error: loadError, reload } = useCategories();
  const { reload: reloadTasks } = useTasks();
  const { reload: reloadGoals } = useGoals();
  const [editing, setEditing] = useState<Category | null>(null);
  const [name, setName] = useState('');
  const [color, setColor] = useState('#7c6cf2');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function refresh() { await Promise.all([reload(), reloadTasks(), reloadGoals()]); }
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { await saveCategory({ name: name.trim(), color }, editing?.id); setEditing(null); setName(''); await refresh(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось сохранить категорию'); }
    finally { setBusy(false); }
  }
  async function remove(category: Category) {
    if (!window.confirm(`Удалить категорию «${category.name}»? Задачи и цели сохранятся без этой категории.`)) return;
    setBusy(true); setError('');
    try { await deleteCategory(category.id); if (editing?.id === category.id) { setEditing(null); setName(''); } await refresh(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Не удалось удалить категорию'); }
    finally { setBusy(false); }
  }
  return <div><h1>Категории</h1>
    {(error || loadError) && <p className="form-error" role="alert">{error || loadError} <button className="btn btn-small" onClick={() => void refresh()}>Повторить загрузку</button></p>}
    <form className="card" onSubmit={save}><h3>{editing ? 'Изменить категорию' : 'Новая категория'}</h3>
      <div className="field"><label htmlFor="category-name">Название</label><input id="category-name" required maxLength={100} value={name} onChange={e => setName(e.target.value)} /></div>
      <div className="field"><label htmlFor="category-color">Цвет</label><input id="category-color" type="color" value={color} onChange={e => setColor(e.target.value)} /></div>
      <button className="btn btn-primary" disabled={busy}>Сохранить</button>{' '}{editing && <button className="btn" type="button" onClick={() => { setEditing(null); setName(''); }}>Отмена</button>}
    </form>
    <section className="card"><ul className="task-list">{categories.map(category => <li className="task-item" key={category.id}>
      <span className="priority-dot" style={{ background: category.color || 'var(--border)' }} /> <span className="task-title">{category.name}</span>
      <button className="btn btn-small" disabled={busy} onClick={() => { setEditing(category); setName(category.name); setColor(category.color || '#7c6cf2'); }}>Изменить</button>
      <button className="btn btn-small" disabled={busy} onClick={() => void remove(category)}>Удалить</button>
    </li>)}</ul>{categories.length === 0 && <p className="empty">Категорий пока нет.</p>}</section>
  </div>;
}
