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
  source: 'MANUAL' | 'ORIOKS';
  completedAt: string | null;
  isOverdue: boolean;
  orioks?: { plannedDueAt?: string | null; noPenaltyUntil?: string | null; deadlineSource?: string | null; stage?: string; reason?: string | null } | null;
  categoryColor?: string | null;
  /** Legacy section is only used by old mocks. */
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
  goalId?: string | null;
  categoryId?: string | null;
  durationMinutes?: number | null;
  sortOrder?: number | null;
}

export type GoalStatus = 'ACTIVE' | 'IN_HOLD' | 'COMPLETED' | 'CANCELLED';
export interface GoalInput {
  title: string;
  description?: string;
  status?: GoalStatus;
  deadline?: string | null;
  categoryId?: string | null;
  durationMinutes?: number | null;
}

export interface Goal {
  id: string;
  title: string;
  description?: string;
  status?: GoalStatus;
  deadline?: string | null;
  categoryId?: string | null;
  durationMinutes?: number | null;
}

export interface Category { id: string; name: string; color: string | null }
export interface Dashboard { date: string; today: Task[]; overdue: Task[]; upcoming: Task[]; completedCount: number }
export interface DeletionPreview { tasks?: number; scheduleItems?: number; files: number }
export type TaskPatch = Partial<Omit<TaskCreateInput, 'title'>> & { title?: string };

export type PlannerStorage = 'local-sqlite' | 'postgresql';
export type GoalOptions = Omit<Goal, 'id' | 'title'>;
