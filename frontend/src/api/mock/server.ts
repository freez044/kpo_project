// Мок-сервер: отвечает на запросы так же, как будет отвечать настоящий бэкенд (docs/contracts.md):
// те же пути, коды, формат ошибок и поля camelCase. Данные лежат в памяти страницы и пропадают
// при перезагрузке. Включён, пока VITE_API_MODE не равен «real» (см. src/api/client.ts).
//
// Тестовый вход: demo@example.com / demo12345

import type { Category, Goal, Task, TaskPriority, TaskSection, TaskStatus, User } from '../types';
import { dayKey, addDays } from '../../lib/dates';

export const mockSettings = { latencyMs: 150 };

const STATUSES: TaskStatus[] = ['BACKLOG', 'PLANNED', 'IN_PROGRESS', 'IN_HOLD', 'DONE', 'CANCELLED'];
const PRIORITIES: TaskPriority[] = ['LOW', 'MEDIUM', 'HIGH', 'URGENT'];
const SECTIONS: TaskSection[] = ['STUDY', 'PERSONAL'];
const MAX_FAILED_LOGINS = 5;
const LOCK_MINUTES = 15;

interface StoredUser extends User {
  password: string;
  failedLogins: number;
  lockedUntil: number | null;
}
type StoredTask = Task & { userId: string };

const users: StoredUser[] = [
  {
    id: 'u-demo',
    email: 'demo@example.com',
    password: 'demo12345',
    firstName: 'Иван',
    lastName: 'Иванов',
    studyGroup: 'ПИН-31',
    timezone: 'Europe/Moscow',
    aiHistoryEnabled: true,
    failedLogins: 0,
    lockedUntil: null,
  },
];
const tasks: StoredTask[] = [];
const attachments: { id: string; taskId: string; userId: string; name: string; size: number; contentType: string; createdAt: string; content: Blob }[] = [];
const categories: (Category & { userId: string })[] = [];
const goals: (Goal & { userId: string })[] = [];

function ownedGoalId(value: unknown, userId: string): string | null {
  if (value === null) return null;
  if (typeof value !== 'string') throw new HttpError(422, 'VALIDATION_ERROR', 'Выберите корректную цель', 'goalId');
  if (!goals.some(goal => goal.id === value && goal.userId === userId)) throw new HttpError(404, 'NOT_FOUND', 'Цель не найдена.');
  return value;
}
function ownedCategoryId(value: unknown, userId: string): string | null {
  if (value === null) return null;
  if (typeof value !== 'string' || !categories.some(item => item.id === value && item.userId === userId)) throw new HttpError(404, 'NOT_FOUND', 'Категория не найдена.');
  return value;
}
function sortOrder(value: unknown): number | null {
  if (value === null) return null;
  if (!Number.isInteger(value) || Number(value) < 0) throw new HttpError(422, 'VALIDATION_ERROR', 'Порядок должен быть целым неотрицательным числом', 'sortOrder');
  return value as number;
}
function plannedDate(value: unknown): string | null {
  if (value === null) return null;
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(Date.parse(value)) || new Date(value).toISOString().slice(0, 10) !== value) throw new HttpError(422, 'VALIDATION_ERROR', 'Укажите корректную дату плана', 'plannedDate');
  return value;
}
// «Cookie» с refresh-токеном: одно устройство, живёт до перезагрузки страницы.
let refreshOwner: string | null = null;

class HttpError extends Error {
  constructor(public status: number, public code: string, message: string, public field?: string) {
    super(message);
  }
}

const reply = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

let counter = 0;
const newId = () =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `id-${Date.now()}-${++counter}`;

const publicUser = ({ password: _p, failedLogins: _f, lockedUntil: _l, ...user }: StoredUser): User => user;

function authResult(user: StoredUser) {
  return { accessToken: `mock-access.${user.id}`, expiresIn: 900, user: publicUser(user) };
}

function currentUser(headers: Record<string, string>): StoredUser {
  const match = /^Bearer mock-access\.(.+)$/.exec(headers.Authorization ?? '');
  const user = match && users.find((u) => u.id === match[1]);
  if (!user) throw new HttpError(401, 'UNAUTHORIZED', 'Требуется вход в учётную запись');
  return user;
}

// ── проверки (те же правила, что в контракте и в базе) ──────────────────────

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function text(body: any, key: string, label: string, max: number, required = true): string | null {
  const value = body?.[key];
  if (value === undefined || value === null || (typeof value === 'string' && value.trim() === '')) {
    if (required) throw new HttpError(422, 'VALIDATION_ERROR', label, key);
    return null;
  }
  if (typeof value !== 'string' || value.trim().length > max) throw new HttpError(422, 'VALIDATION_ERROR', label, key);
  return value.trim();
}

function timezone(value: unknown): string {
  try {
    new Intl.DateTimeFormat('en', { timeZone: String(value) });
    return String(value);
  } catch {
    throw new HttpError(422, 'VALIDATION_ERROR', 'Неизвестный часовой пояс', 'timezone');
  }
}

function deadline(value: unknown): string | null {
  if (value === null) return null;
  const bad = () => new HttpError(422, 'VALIDATION_ERROR', 'Укажите срок в формате даты и времени с часовым поясом', 'deadline');
  if (typeof value !== 'string' || !/(Z|[+-]\d{2}:?\d{2})$/.test(value) || Number.isNaN(Date.parse(value))) throw bad();
  return new Date(value).toISOString();
}

function duration(value: unknown): number | null {
  if (value === null) return null;
  if (!Number.isInteger(value) || (value as number) < 1 || (value as number) > 1440) {
    throw new HttpError(422, 'VALIDATION_ERROR', 'Длительность — от 1 до 1440 минут', 'durationMinutes');
  }
  return value as number;
}

function oneOf<T extends string>(value: unknown, list: T[], label: string, field: string): T {
  if (!list.includes(value as T)) throw new HttpError(422, 'VALIDATION_ERROR', label, field);
  return value as T;
}

const isOverdue = (t: Task) =>
  t.deadline !== null && Date.parse(t.deadline) < Date.now() && t.status !== 'DONE' && t.status !== 'CANCELLED';

const publicTask = ({ userId: _u, ...task }: StoredTask): Task => ({ ...task, isOverdue: isOverdue(task) });

// ── маршруты ────────────────────────────────────────────────────────────────

interface Ctx {
  method: string;
  path: string;
  query: URLSearchParams;
  body: any;
  headers: Record<string, string>;
}

function goalPatch(body: any, userId: string): Partial<Goal> {
  const patch: Partial<Goal> = {};
  if ('title' in body) patch.title = text(body, 'title', 'Укажите название цели', 200) as string;
  if ('description' in body) { if (typeof body.description !== 'string' || body.description.length > 10000) throw new HttpError(422, 'VALIDATION_ERROR', 'Проверьте описание'); patch.description = body.description; }
  if ('status' in body) patch.status = oneOf(body.status, ['ACTIVE','IN_HOLD','COMPLETED','CANCELLED'] as const, 'Проверьте статус цели', 'status');
  if ('deadline' in body) patch.deadline = deadline(body.deadline);
  if ('categoryId' in body) patch.categoryId = ownedCategoryId(body.categoryId, userId);
  if ('durationMinutes' in body) patch.durationMinutes = duration(body.durationMinutes);
  return patch;
}

function startSession(user: StoredUser, status: number) {
  refreshOwner = user.id;
  return reply(status, authResult(user));
}

function route({ method, path, query, body, headers }: Ctx): Response {
  // --- вход и выход -------------------------------------------------------
  if (method === 'POST' && path === '/auth/register') {
    const email = (text(body, 'email', 'Укажите корректный email', 254) as string).toLowerCase();
    if (!EMAIL.test(email)) throw new HttpError(422, 'VALIDATION_ERROR', 'Укажите корректный email', 'email');
    if (typeof body.password !== 'string' || body.password.length < 8 || body.password.length > 128) {
      throw new HttpError(422, 'VALIDATION_ERROR', 'Пароль должен быть не короче 8 символов', 'password');
    }
    const user: StoredUser = {
      id: newId(),
      email,
      password: body.password,
      firstName: text(body, 'firstName', 'Укажите имя', 100) as string,
      lastName: text(body, 'lastName', 'Укажите фамилию', 100) as string,
      studyGroup: text(body, 'studyGroup', 'Группа не длиннее 50 символов', 50, false),
      timezone: timezone(body.timezone),
      aiHistoryEnabled: true,
      failedLogins: 0,
      lockedUntil: null,
    };
    if (users.some((u) => u.email === email)) {
      throw new HttpError(409, 'EMAIL_TAKEN', 'Этот email уже зарегистрирован', 'email');
    }
    users.push(user);
    return startSession(user, 201);
  }

  if (method === 'POST' && path === '/auth/login') {
    const user = users.find((u) => u.email === String(body?.email ?? '').trim().toLowerCase());
    if (!user) throw new HttpError(401, 'INVALID_CREDENTIALS', 'Неверный email или пароль');
    if (user.lockedUntil && user.lockedUntil > Date.now()) {
      const minutes = Math.max(1, Math.ceil((user.lockedUntil - Date.now()) / 60000));
      throw new HttpError(429, 'TOO_MANY_ATTEMPTS', `Слишком много неудачных попыток входа. Повторите через ${minutes} мин.`);
    }
    if (user.password !== body?.password) {
      user.failedLogins += 1;
      if (user.failedLogins >= MAX_FAILED_LOGINS) {
        user.failedLogins = 0;
        user.lockedUntil = Date.now() + LOCK_MINUTES * 60000;
        throw new HttpError(429, 'TOO_MANY_ATTEMPTS', `Слишком много неудачных попыток входа. Повторите через ${LOCK_MINUTES} мин.`);
      }
      throw new HttpError(401, 'INVALID_CREDENTIALS', 'Неверный email или пароль');
    }
    user.failedLogins = 0;
    user.lockedUntil = null;
    return startSession(user, 200);
  }

  if (method === 'POST' && path === '/auth/refresh') {
    const user = users.find((u) => u.id === refreshOwner);
    if (!user) throw new HttpError(401, 'UNAUTHORIZED', 'Требуется вход в учётную запись');
    return startSession(user, 200);
  }

  if (method === 'POST' && path === '/auth/logout') {
    refreshOwner = null;
    return reply(204);
  }

  // --- дальше нужен вход --------------------------------------------------
  const user = currentUser(headers);

  if (path === '/orioks/connection' && method === 'GET') return reply(200, { connected: false, needsReconnect: false, lastError: null, snapshot: null });
  if (path.startsWith('/orioks')) throw new HttpError(503, 'ORIOKS_UNAVAILABLE', 'Подключение ОРИОКС доступно с настоящим сервером.');

  if (path === '/me' && method === 'DELETE') {
    if (body?.password !== user.password) throw new HttpError(401, 'INVALID_CREDENTIALS', 'Неверный пароль.');
    for (const list of [tasks, goals, categories, attachments]) for (let i = list.length - 1; i >= 0; i--) if (list[i].userId === user.id) list.splice(i, 1);
    users.splice(users.indexOf(user), 1);
    if (refreshOwner === user.id) refreshOwner = null;
    return reply(204);
  }
  if (path === '/me' && method === 'GET') return reply(200, publicUser(user));

  if (path === '/me' && method === 'PATCH') {
    const patch: Partial<User> = {};
    if ('firstName' in body) patch.firstName = text(body, 'firstName', 'Укажите имя', 100) as string;
    if ('lastName' in body) patch.lastName = text(body, 'lastName', 'Укажите фамилию', 100) as string;
    if ('studyGroup' in body) patch.studyGroup = text(body, 'studyGroup', 'Группа не длиннее 50 символов', 50, false);
    if ('timezone' in body) patch.timezone = timezone(body.timezone);
    if ('aiHistoryEnabled' in body) { if (typeof body.aiHistoryEnabled !== 'boolean') throw new HttpError(422, 'VALIDATION_ERROR', 'Укажите настройку истории ИИ'); patch.aiHistoryEnabled = body.aiHistoryEnabled; }
    Object.assign(user, patch);
    return reply(200, publicUser(user));
  }

  if (path === '/dashboard' && method === 'GET') {
    const all = tasks.filter(task => task.userId === user.id).map(publicTask);
    const todayDate = dayKey(new Date(), user.timezone);
    const today = all.filter(task => task.plannedDate === todayDate && task.status !== 'CANCELLED');
    const byDeadline = (a: Task, b: Task) => Date.parse(a.deadline!) - Date.parse(b.deadline!);
    return reply(200, { date: todayDate, today, overdue: all.filter(task => task.isOverdue).sort(byDeadline), upcoming: all.filter(task => task.deadline && Date.parse(task.deadline) >= Date.now() && Date.parse(task.deadline) <= Date.now() + 7 * 86400000 && !['DONE','CANCELLED'].includes(task.status)).sort(byDeadline), completedCount: today.filter(task => task.status === 'DONE').length });
  }
  if (path === '/categories' && method === 'GET') return reply(200, categories.filter(item => item.userId === user.id).map(({ userId: _, ...item }) => item));
  const categoryMatch = /^\/categories\/([^/]+)$/.exec(path);
  if ((path === '/categories' && method === 'POST') || categoryMatch) {
    const existing = categoryMatch ? categories.find(item => item.id === categoryMatch[1] && item.userId === user.id) : undefined;
    if (categoryMatch && !existing) throw new HttpError(404, 'NOT_FOUND', 'Категория не найдена.');
    if (method === 'DELETE' && existing) {
      categories.splice(categories.indexOf(existing), 1);
      tasks.filter(item => item.userId === user.id && item.categoryId === existing.id).forEach(item => { item.categoryId = null; item.category = null; });
      goals.filter(item => item.userId === user.id && item.categoryId === existing.id).forEach(item => { item.categoryId = null; });
      return reply(204);
    }
    if (method === 'POST' || method === 'PATCH') {
      const name = text(body, 'name', 'Укажите название категории', 100) as string;
      if (categories.some(item => item.userId === user.id && item.id !== existing?.id && item.name.toLocaleLowerCase() === name.toLocaleLowerCase())) throw new HttpError(409, 'CATEGORY_EXISTS', 'Категория с таким названием уже существует.');
      const color = body.color ?? null;
      if (color !== null && (typeof color !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(color))) throw new HttpError(422, 'VALIDATION_ERROR', 'Укажите цвет #RRGGBB');
      const category = existing || { id: newId(), userId: user.id, name, color };
      Object.assign(category, { name, color });
      if (!existing) categories.push(category);
      tasks.filter(item => item.userId === user.id && item.categoryId === category.id).forEach(item => { item.category = name; });
      return reply(existing ? 200 : 201, { id: category.id, name, color });
    }
  }
  const taskFilesMatch = /^\/tasks\/([^/]+)\/files$/.exec(path);
  const fileMatch = /^\/files\/([^/]+)$/.exec(path);
  const publicFile = ({ userId: _owner, content: _content, ...file }: typeof attachments[number]) => file;
  if (taskFilesMatch) {
    const task = tasks.find(item => item.id === taskFilesMatch[1] && item.userId === user.id);
    if (!task) throw new HttpError(404, 'NOT_FOUND', 'Задача не найдена.');
    const list = attachments.filter(item => item.taskId === task.id && item.userId === user.id);
    if (method === 'GET') return reply(200, list.map(publicFile));
    if (method === 'POST') {
      const file = body instanceof FormData ? body.get('file') : null;
      if (!(file instanceof File) || [...body.entries()].length !== 1) throw new HttpError(422, 'VALIDATION_ERROR', 'Выберите один файл.');
      if (file.size > 10 * 1024 * 1024) throw new HttpError(413, 'FILE_TOO_LARGE', 'Максимальный размер файла — 10 МБ.');
      if (list.length >= 20) throw new HttpError(409, 'FILE_LIMIT', 'К задаче можно прикрепить не более 20 файлов.');
      const name = file.name.split(/[/\\]/).pop()?.trim() || '';
      if (!name || name.length > 255 || /[\x00-\x1f\x7f]/.test(name)) throw new HttpError(422, 'VALIDATION_ERROR', 'Недопустимое имя файла.');
      const attachment = { id: newId(), taskId: task.id, userId: user.id, name, size: file.size, contentType: file.type || 'application/octet-stream', createdAt: new Date().toISOString(), content: file };
      attachments.push(attachment);
      return reply(201, publicFile(attachment));
    }
  }
  if (fileMatch) {
    const file = attachments.find(item => item.id === fileMatch[1] && item.userId === user.id);
    if (!file) throw new HttpError(404, 'NOT_FOUND', 'Файл не найден.');
    if (method === 'GET') return new Response(file.content, { headers: { 'Content-Type': 'application/octet-stream', 'Content-Disposition': "attachment; filename*=UTF-8''" + encodeURIComponent(file.name) } });
    if (method === 'DELETE') { attachments.splice(attachments.indexOf(file), 1); return reply(204); }
  }
  const deletionMatch = /^\/(tasks|goals)\/([^/]+)\/deletion-preview$/.exec(path);
  if (deletionMatch && method === 'GET') {
    const [_, kind, id] = deletionMatch;
    const list = kind === 'tasks' ? tasks : goals;
    if (!list.some(item => item.id === id && item.userId === user.id)) throw new HttpError(404, 'NOT_FOUND', 'Запись не найдена.');
    return reply(200, kind === 'tasks' ? { scheduleItems: 0, files: attachments.filter(item => item.taskId === id && item.userId === user.id).length } : { tasks: tasks.filter(task => task.userId === user.id && task.goalId === id).length, files: 0 });
  }

  // --- задачи -------------------------------------------------------------
  if (path === '/goals' && method === 'GET') return reply(200, goals.filter(goal => goal.userId === user.id).map(({ userId: _owner, ...goal }) => goal));
  if (path === '/goals' && method === 'POST') {
    const goal = { id: newId(), title: text(body, 'title', 'Укажите название цели', 200) as string, userId: user.id, description: '', status: 'ACTIVE' as const, deadline: null, categoryId: null, durationMinutes: null, ...goalPatch(body, user.id) };
    goals.push(goal);
    const { userId: _, ...result } = goal; return reply(201, result);
  }
  const goalMatch = /^\/goals\/([^/]+)$/.exec(path);
  if (goalMatch) {
    const goal = goals.find(item => item.id === goalMatch[1] && item.userId === user.id);
    if (!goal) throw new HttpError(404, 'NOT_FOUND', 'Цель не найдена.');
    if (method === 'PATCH') {
      Object.assign(goal, goalPatch(body, user.id));
      const { userId: _, ...result } = goal; return reply(200, result);
    }
    if (method === 'DELETE') {
      goals.splice(goals.indexOf(goal), 1);
      tasks.filter(task => task.userId === user.id && task.goalId === goal.id).forEach(task => { task.goalId = null; });
      return reply(204);
    }
  }

  if (path === '/tasks' && method === 'GET') {
    let list = tasks.filter((t) => t.userId === user.id).map(publicTask);
    const status = query.get('status');
    const priority = query.get('priority');
    const section = query.get('section');
    const overdue = query.get('overdue');
    if (status) list = list.filter((t) => t.status === status);
    if (priority) list = list.filter((t) => t.priority === priority);
    if (section) list = list.filter((t) => t.section === section);
    if (query.get('goalId')) list = list.filter((t) => t.goalId === query.get('goalId'));
    if (query.get('categoryId')) list = list.filter((t) => t.categoryId === query.get('categoryId'));
    if (overdue) list = list.filter((t) => t.isOverdue === (overdue === 'true'));
    return reply(200, list);
  }

  if (path === '/tasks' && method === 'POST') {
    const now = new Date().toISOString();
    const status = 'status' in body && body.status !== null ? oneOf(body.status, STATUSES, 'Недопустимый статус', 'status') : 'BACKLOG';
    const task: StoredTask = {
      id: newId(),
      userId: user.id,
      title: text(body, 'title', 'Укажите название задачи', 200) as string,
      description: typeof body.description === 'string' ? body.description : '',
      status,
      priority: 'priority' in body && body.priority !== null ? oneOf(body.priority, PRIORITIES, 'Недопустимый приоритет', 'priority') : 'MEDIUM',
      section: 'section' in body && body.section !== null ? oneOf(body.section, SECTIONS, 'Недопустимый раздел', 'section') : 'STUDY',
      deadline: 'deadline' in body ? deadline(body.deadline) : null,
      goalId: 'goalId' in body ? ownedGoalId(body.goalId, user.id) : null,
      categoryId: 'categoryId' in body ? ownedCategoryId(body.categoryId, user.id) : null,
      category: body.categoryId ? categories.find(item => item.id === body.categoryId && item.userId === user.id)?.name : body.category ?? null,
      plannedDate: 'plannedDate' in body ? plannedDate(body.plannedDate) : dayKey(new Date(), user.timezone),
      durationMinutes: 'durationMinutes' in body ? duration(body.durationMinutes) : null,
      sortOrder: 'sortOrder' in body ? sortOrder(body.sortOrder) : null,
      source: 'MANUAL',
      completedAt: status === 'DONE' ? now : null,
      isOverdue: false,
      createdAt: now,
      updatedAt: now,
    };
    tasks.push(task);
    return reply(201, publicTask(task));
  }

  const match = /^\/tasks\/([^/]+)$/.exec(path);
  if (match) {
    const task = tasks.find((t) => t.id === match[1] && t.userId === user.id);
    if (!task) throw new HttpError(404, 'NOT_FOUND', 'Задача не найдена');

    if (method === 'GET') return reply(200, publicTask(task));

    if (method === 'DELETE') {
      tasks.splice(tasks.indexOf(task), 1);
      for (let i = attachments.length - 1; i >= 0; i--) if (attachments[i].taskId === task.id && attachments[i].userId === user.id) attachments.splice(i, 1);
      return reply(204);
    }

    if (method === 'PATCH') {
      // Меняются только переданные поля; null очищает необязательное поле.
      const patch: Partial<Task> = {};
      if ('categoryId' in body) { patch.categoryId = ownedCategoryId(body.categoryId, user.id); patch.category = patch.categoryId ? categories.find(item => item.id === patch.categoryId)?.name : body.category ?? null; }
      else if ('category' in body) { patch.category = body.category; patch.categoryId = null; }
      if ('plannedDate' in body) patch.plannedDate = plannedDate(body.plannedDate);
      if ('sortOrder' in body) patch.sortOrder = sortOrder(body.sortOrder);
      if ('goalId' in body) patch.goalId = ownedGoalId(body.goalId, user.id);
      if ('title' in body) patch.title = text(body, 'title', 'Укажите название задачи', 200) as string;
      if ('description' in body) patch.description = typeof body.description === 'string' ? body.description : '';
      if ('status' in body) patch.status = oneOf(body.status, STATUSES, 'Недопустимый статус', 'status');
      if ('priority' in body) patch.priority = oneOf(body.priority, PRIORITIES, 'Недопустимый приоритет', 'priority');
      if ('section' in body) patch.section = oneOf(body.section, SECTIONS, 'Недопустимый раздел', 'section');
      if ('deadline' in body) patch.deadline = deadline(body.deadline);
      if ('durationMinutes' in body) patch.durationMinutes = duration(body.durationMinutes);
      Object.assign(task, patch, { updatedAt: new Date().toISOString() });
      // Как триггер в базе (ФТ-30): DONE ставит completedAt, выход из DONE очищает.
      if (patch.status) task.completedAt = patch.status === 'DONE' ? task.completedAt ?? task.updatedAt : null;
      return reply(200, publicTask(task));
    }
  }

  throw new HttpError(404, 'NOT_FOUND', 'Не найдено');
}

/** Вместо fetch: принимает те же аргументы, что client.ts передаёт настоящему fetch. */
export async function mockFetch(url: string, init: RequestInit = {}): Promise<Response> {
  await new Promise((resolve) => setTimeout(resolve, mockSettings.latencyMs));
  const [pathWithPrefix, queryString = ''] = url.split('?');
  const ctx: Ctx = {
    method: init.method ?? 'GET',
    path: pathWithPrefix.replace(/^\/api\/v1/, ''),
    query: new URLSearchParams(queryString),
    body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body instanceof FormData ? init.body : {},
    headers: (init.headers ?? {}) as Record<string, string>,
  };
  try {
    return route(ctx);
  } catch (error) {
    if (error instanceof HttpError) {
      return reply(error.status, {
        error: { code: error.code, message: error.message, ...(error.field ? { field: error.field } : {}) },
      });
    }
    throw error;
  }
}
