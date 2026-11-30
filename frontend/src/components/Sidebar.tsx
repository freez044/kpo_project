import { NavLink } from 'react-router-dom';
import './Sidebar.css';

const icons = [
  'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z',
  'm4 6 2 2 4-4M13 6h7M4 12h4m5 0h7M4 18h4m5 0h7',
  'M3 4h5v16H3ZM10 4h5v11h-5ZM17 4h4v8h-4Z',
  'M21 12a9 9 0 1 1-9-9m0 4a5 5 0 1 0 5 5m-5 0 9-9m-5 0h5v5',
  'M4 5h16v16H4ZM4 10h16M8 3v4m8-4v4',
  'M12 3v3m0 12v3M3 12h3m12 0h3M7 7l10 10M7 17 17 7M8 8h8v8H8Z',
  'M4 20h17M7 16v-5m5 5V4m5 12V8',
  'M4 4h16v16H4ZM8 8h8M8 12h8m-8 4h4',
];

const links = [
  { to: '/', label: 'Главная', end: true },
  { to: '/tasks', label: 'Задачи', end: false },
  { to: '/kanban', label: 'Канбан', end: false },
  { to: '/goals', label: 'Цели', end: false },
  { to: '/categories', label: 'Категории', end: false },
  { to: '/notes', label: 'Заметки', end: false },
  { to: '/calendar', label: 'Календарь', end: false },
  { to: '/assistant', label: 'AI-помощник', end: false },
  { to: '/analytics', label: 'Аналитика', end: false },
  { to: '/orioks', label: 'ОРИОКС', end: false },
];

export default function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="sidebar-logo"><span className="brand-mark" aria-hidden="true">s</span>StudyPlan</div>
      <div className="sidebar-caption">Рабочее пространство</div>
      <nav className="sidebar-nav" aria-label="Основная навигация">
        {links.map((l, index) => (
          <NavLink
            key={l.to}
            to={l.to}
            end={l.end}
            className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
          >
            <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[index % icons.length]} /></svg>
            {l.label}
          </NavLink>
        ))}
      </nav>
      <div className="sidebar-footer">Меньше суеты.<br />Больше ясности в планах.</div>
    </aside>
  );
}
