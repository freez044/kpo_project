import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import RequireAuth from './auth/RequireAuth';
import { TasksProvider } from './tasks/TasksContext';
import Login from './pages/Login';
import Register from './pages/Register';
import Dashboard from './pages/Dashboard';
import Tasks from './pages/Tasks';
import Calendar from './pages/Calendar';
import Assistant from './pages/Assistant';
import Analytics from './pages/Analytics';
import Profile from './pages/Profile';
import Feedback from './pages/Feedback';
import PasswordRecovery from './pages/PasswordRecovery';
import OrioksPage from './pages/OrioksPage';
import Goals from './pages/Goals';
import Notes from './pages/Notes';
import Categories from './pages/Categories';
import { GoalsProvider } from './goals/GoalsContext';
import { useAuth } from './auth/AuthContext';
import { CategoriesProvider } from './categories/CategoriesContext';
import TaskDetails from './pages/TaskDetails';
import Kanban from './pages/Kanban';

// Общий каркас: боковое меню + шапка + место, куда подставляется текущая страница
function Layout() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  // фоновая картинка и цветовая тема зависят от страницы
  const bg =
    pathname === '/' || pathname.startsWith('/tasks') || pathname === '/kanban'
      ? 'bg-home'
      : pathname.startsWith('/feedback')
        ? 'bg-help'
        : '';
  return (
    // Список задач общий для всех страниц и сбрасывается при выходе из аккаунта
    <TasksProvider key={user?.id}>
      <GoalsProvider><CategoriesProvider>
      <div className={`app-shell ${bg}`}>
        <Sidebar />
        <div className="app-main">
          <Header />
          <main className={`page${pathname === '/kanban' ? ' page-kanban' : ''}`}>
            <Outlet />
          </main>
        </div>
      </div>
      </CategoriesProvider></GoalsProvider>
    </TasksProvider>
  );
}

export default function App() {
  return (
    <Routes>
      <Route path="login" element={<Login />} />
      <Route path="register" element={<Register />} />
      <Route path="password-recovery" element={<PasswordRecovery />} />

      {/* всё остальное — только для вошедшего пользователя */}
      <Route element={<RequireAuth />}>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="tasks" element={<Tasks />} />
          <Route path="kanban" element={<Kanban />} />
          <Route path="tasks/:id" element={<TaskDetails />} />
          <Route path="categories" element={<Categories />} />
          <Route path="goals" element={<Goals />} />
          <Route path="notes" element={<Notes />} />
          <Route path="calendar" element={<Calendar />} />
          <Route path="assistant" element={<Assistant />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="profile" element={<Profile />} />
          <Route path="feedback" element={<Feedback />} />
          <Route path="orioks" element={<OrioksPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Route>
    </Routes>
  );
}
