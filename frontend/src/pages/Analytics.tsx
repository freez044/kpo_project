import { useMemo } from 'react';
import { useTasks } from '../tasks/TasksContext';
import { groupTasksByCategory } from '../tasks/helpers';
import './Analytics.css';

export default function Analytics() {
  const { tasks, storage, categoryNames, categoriesError, reloadCategories } = useTasks();
  const stats = useMemo(() => {
    const all = tasks ?? [];
    const open = all.filter((task) => !['DONE', 'CANCELLED'].includes(task.status));
    return [
      { value: String(all.length), label: 'всего задач' },
      { value: String(all.filter((task) => task.status === 'DONE').length), label: 'выполнено' },
      { value: String(open.length), label: 'открыто' },
      { value: String(all.filter((task) => task.isOverdue).length), label: 'просрочено' },
    ];
  }, [tasks]);
  const groups = useMemo(() => groupTasksByCategory(tasks ?? [], storage, categoryNames), [tasks, storage, categoryNames]);
  return (
    <div>
      <h1>Аналитика</h1>

      <div className="stat-grid">
        {stats.map((s) => (
          <div className="stat-card" key={s.label}>
            <div className="stat-value">{s.value}</div>
            <div className="stat-label">{s.label}</div>
          </div>
        ))}
      </div>

      <section className="card">
        <div className="card-header"><h3>Распределение по категориям</h3></div>
        {categoriesError && <p className="form-error" role="alert">{categoriesError} <button type="button" className="btn btn-small" onClick={() => void reloadCategories()}>Повторить</button></p>}
        {groups.length ? <ul className="task-list">{groups.map(({ key, name, count }) => <li className="task-item" key={key === null ? 'none' : `category-${key}`}><span className="task-title">{name}</span><span className="task-time">{count}</span></li>)}</ul> : <p className="empty">Добавьте задачи, чтобы увидеть статистику.</p>}
      </section>
    </div>
  );
}
