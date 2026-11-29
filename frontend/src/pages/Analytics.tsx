import { useMemo } from 'react';
import { useTasks } from '../tasks/TasksContext';
import './Analytics.css';

export default function Analytics() {
  const { tasks } = useTasks();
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
  const groups = useMemo(() => Object.entries((tasks ?? []).reduce<Record<string, number>>((result, task) => {
    const key = task.category || 'Без категории'; result[key] = (result[key] ?? 0) + 1; return result;
  }, {})), [tasks]);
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
        {groups.length ? <ul className="task-list">{groups.map(([name, count]) => <li className="task-item" key={name}><span className="task-title">{name}</span><span className="task-time">{count}</span></li>)}</ul> : <p className="empty">Добавьте задачи, чтобы увидеть статистику.</p>}
      </section>
    </div>
  );
}
