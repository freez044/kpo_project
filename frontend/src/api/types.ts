// Типы ответов API (docs/contracts.md): поля в camelCase, как приходят с сервера.

export type TaskStatus = 'BACKLOG' | 'PLANNED' | 'IN_PROGRESS' | 'IN_HOLD' | 'DONE' | 'CANCELLED';
export type TaskPriority = 'LOW' | 'MEDIUM' | 'HIGH' | 'URGENT';
/** Legacy mock compatibility only; real API uses category and source. */
export type TaskSection = 'STUDY' | 'PERSONAL';
/**
 * Раздел задачи: учебная или «моя» (не связана с учёбой).
 * Этого поля пока нет в docs/contracts.md — его нужно согласовать с бэкендом (см. src/api/README.md).
 */

export interface User {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  studyGroup: string | null;
  timezone: string;
  /** Not supplied by the local FastAPI server. */
  aiHistoryEnabled?: boolean;
  workdayStart?: string;
  workdayEnd?: string;
}

export interface AuthResult {
  accessToken: string;
  expiresIn: number;
  user: User;
}

export interface RegisterInput {
  email: string;
  password: string;
  firstName: string;
  lastName: string;
  studyGroup?: string | null;
  timezone: string;
}

export interface ProfilePatch {
  firstName?: string;
  lastName?: string;
  studyGroup?: string | null;
  timezone?: string;
  aiHistoryEnabled?: boolean;
  workdayStart?: string;
  workdayEnd?: string;
}

export type PlannerStorage = 'local-sqlite' | 'postgresql';

export interface Category {
  id: string;
  name: string;
  color: string | null;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: TaskPriority;
  deadline: string | null;
  plannedDate?: string | null;
  category?: string | null;
  goalId?: string | null;
  source: 'MANUAL' | 'ORIOKS' | 'AI';
  completedAt: string | null;
  isOverdue: boolean;
  orioks?: { discipline?: string; plannedDueAt?: string | null; deadlineSource?: string | null; stage?: string; reason?: string | null } | null;
  /** Deprecated mock-only fields; never sent to real API. */
  section?: TaskSection;
  categoryId?: string | null;
  durationMinutes?: number | null;
  sortOrder?: number | null;
  createdAt: string;
  updatedAt: string;
}

export interface TaskCreateInput {
  title: string;
  description?: string;
  status?: TaskStatus;
  priority?: TaskPriority;
  deadline?: string | null;
  plannedDate?: string | null;
  category?: string | null;
  categoryId?: string | null;
  goalId?: string | null;
  durationMinutes?: number | null;
}

export interface Goal {
  id: string;
  title: string;
  description?: string;
  status?: 'ACTIVE' | 'IN_HOLD' | 'COMPLETED' | 'CANCELLED';
  deadline?: string | null;
  durationMinutes?: number | null;
  categoryId?: string | null;
}

export type GoalOptions = Omit<Goal, 'id' | 'title'>;

export type TaskPatch = Partial<Omit<TaskCreateInput, 'title'>> & { title?: string };
