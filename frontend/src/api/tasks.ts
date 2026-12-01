import { API_MODE, ApiError, request } from './client';
import type { Task, TaskCreateInput, TaskPatch, Dashboard, DeletionPreview, TaskStatus, TaskPriority } from './types';

import type { PlannerStorage, Category } from './types';

export async function getTaskStorage(): Promise<PlannerStorage> {
  if (API_MODE === 'mock') return 'local-sqlite';
  const { accountsStorage } = await request<{ accountsStorage?: string }>('/health', { auth: false });
  if (accountsStorage === 'local-sqlite' || accountsStorage === 'postgresql') return accountsStorage;
  throw new ApiError(502, 'UNEXPECTED_RESPONSE', 'Сервер не сообщил режим хранения задач.');
}

export const listCategories = () => request<Category[]>('/categories');


export interface TaskFilters { status?: TaskStatus; priority?: TaskPriority; goalId?: string; categoryId?: string; overdue?: boolean }
export const listTasks = (filters: TaskFilters = {}) => {
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== undefined && value !== '').map(([key, value]) => [key, String(value)]));
  return request<Task[]>('/tasks' + (params.size ? '?' + params : ''));
};
export const getTask = (id: string) => request<Task>(`/tasks/${id}`);
export const getDashboard = () => request<Dashboard>('/dashboard');
export const taskDeletionPreview = (id: string) => request<DeletionPreview>(`/tasks/${id}/deletion-preview`);

export const createTask = (input: TaskCreateInput) =>
  request<Task>('/tasks', { method: 'POST', body: input });

export const updateTask = (id: string, patch: TaskPatch) =>
  request<Task>(`/tasks/${id}`, { method: 'PATCH', body: patch });

export const deleteTask = (id: string) => request<void>(`/tasks/${id}`, { method: 'DELETE' });
