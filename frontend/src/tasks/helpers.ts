import type { PlannerStorage, Task, TaskPriority, TaskStatus } from '../api/types';
import { addDays, dayKey } from '../lib/dates';

export const PRIORITY_LABEL: Record<TaskPriority, string> = {
  LOW: 'Низкая',
  MEDIUM: 'Средняя',
  HIGH: 'Высокая',
  URGENT: 'Срочная',
};

export type TaskSection = 'STUDY' | 'PERSONAL';
export const SECTION_LABEL: Record<TaskSection, string> = {
  STUDY: 'Учебная',
  PERSONAL: 'Моя',
};

export const isOpen = (t: Task) => t.status !== 'DONE' && t.status !== 'CANCELLED';

export const BOARD_COLUMNS: [TaskStatus, string][] = [
  ['BACKLOG', 'Бэклог'], ['PLANNED', 'Запланированы'], ['IN_PROGRESS', 'В работе'],
  ['IN_HOLD', 'Приостановлены'], ['DONE', 'Выполнены'], ['CANCELLED', 'Отменены'],
];

/** По сроку: ближайшие первыми, задачи без срока в конце. */
export function byDeadline(a: Task, b: Task): number {
  const x = a.deadline ? Date.parse(a.deadline) : Infinity;
  const y = b.deadline ? Date.parse(b.deadline) : Infinity;
  if (x === y) return Date.parse(a.createdAt) - Date.parse(b.createdAt);
  return x < y ? -1 : 1;
}

// ── фильтры страницы «Задачи» ───────────────────────────────────────────────

export type TaskView = 'all' | 'today' | 'week' | 'important' | 'done';
export type SectionFilter = 'all' | TaskSection;

export function taskCategoryName(task: Task, names: Readonly<Record<string, string>> = {}): string | null {
  if (task.categoryId) return names[task.categoryId] ?? null;
  return task.category?.trim() || null;
}

export function groupTasksByCategory(tasks: Task[], storage: PlannerStorage | null, names: Readonly<Record<string, string>>) {
  const groups = new Map<string | null, { key: string | null; name: string; count: number }>();
  for (const task of tasks) {
    const name = taskCategoryName(task, names);
    const key = storage === 'postgresql' ? task.categoryId ?? null : name;
    const group = groups.get(key);
    if (group) group.count += 1;
    else groups.set(key, { key, name: name ?? (key ? 'Категория недоступна' : 'Без категории'), count: 1 });
  }
  return [...groups.values()];
}

export function isStudyCategory(name: string) {
  return /^(учебная|уч[её]ба)$/i.test(name.trim());
}

/** ОРИОКС и явно учебная категория относятся к учебным; остальные пользовательские категории — «Мои». */
export function taskSection(task: Task, names?: Readonly<Record<string, string>>): TaskSection {
  if (task.source === 'ORIOKS') return 'STUDY';
  const category = taskCategoryName(task, names);
  if (!category && !task.categoryId) return task.section ?? 'PERSONAL';
  return category && isStudyCategory(category) ? 'STUDY' : 'PERSONAL';
}

export function matchesFilters(task: Task, view: TaskView, section: SectionFilter, tz: string,
  categoryId = 'all', names?: Readonly<Record<string, string>>, includeClosed = false): boolean {
  if (categoryId !== 'all' && (task.categoryId ?? 'none') !== categoryId) return false;
  if (section !== 'all' && taskSection(task, names) !== section) return false;
  if (view === 'done') return task.status === 'DONE';
  if (view === 'all' && includeClosed) return true;
  if (!isOpen(task)) return false;
  if (view === 'all') return true;
  if (view === 'important') return task.priority === 'HIGH' || task.priority === 'URGENT';

  const date = task.plannedDate ?? task.deadline;
  if (!date) return false;
  const day = task.plannedDate ?? dayKey(date, tz);
  const today = dayKey(new Date(), tz);
  if (view === 'today') return day === today;
  // «На неделе» — ближайшие 7 дней, считая сегодняшний
  return day >= today && day <= addDays(today, 6);
}

export function sortForView(tasks: Task[], view: TaskView): Task[] {
  const list = [...tasks];
  if (view === 'done') {
    return list.sort((a, b) => Date.parse(b.completedAt ?? b.updatedAt) - Date.parse(a.completedAt ?? a.updatedAt));
  }
  return list.sort(byDeadline);
}
