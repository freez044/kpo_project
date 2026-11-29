import { API_MODE, ApiError, request } from './client';
import type { Category, PlannerStorage, Task, TaskCreateInput, TaskPatch } from './types';

export const listTasks = () => request<Task[]>('/tasks');

export async function getTaskStorage(): Promise<PlannerStorage> {
  if (API_MODE === 'mock') return 'local-sqlite';
  const { accountsStorage } = await request<{ accountsStorage?: string }>('/health', { auth: false });
  if (accountsStorage === 'local-sqlite' || accountsStorage === 'postgresql') return accountsStorage;
  throw new ApiError(502, 'UNEXPECTED_RESPONSE', 'Сервер не сообщил режим хранения задач.');
}

export const listCategories = () => request<Category[]>('/categories');

export const createTask = (input: TaskCreateInput) =>
  request<Task>('/tasks', { method: 'POST', body: input });

export const updateTask = (id: string, patch: TaskPatch) =>
  request<Task>(`/tasks/${id}`, { method: 'PATCH', body: patch });

export const deleteTask = (id: string) => request<void>(`/tasks/${id}`, { method: 'DELETE' });
export const taskDeletionPreview = (id: string) => request<{scheduleItems: number; files: number}>(`/tasks/${id}/deletion-preview`);
export const saveCategory = (name: string, color: string | null, id?: string) => request<Category>(id ? `/categories/${id}` : '/categories', {
  method: id ? 'PATCH' : 'POST', body: { name, color },
});
export const deleteCategory = (id: string) => request<void>(`/categories/${id}`, { method: 'DELETE' });
