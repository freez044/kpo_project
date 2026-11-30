import { request } from './client';
import type { Goal, GoalInput, DeletionPreview } from './types';

export const listGoals = () => request<Goal[]>('/goals');
export const createGoal = (input: string | GoalInput) => request<Goal>('/goals', { method: 'POST', body: typeof input === 'string' ? { title: input } : input });
export const updateGoal = (id: string, input: Partial<GoalInput>) => request<Goal>(`/goals/${id}`, { method: 'PATCH', body: input });
export const goalDeletionPreview = async (id: string) => {
  const preview = await request<DeletionPreview & { tasksDetached?: number }>(`/goals/${id}/deletion-preview`);
  return { ...preview, tasks: preview.tasks ?? preview.tasksDetached ?? 0 };
};
export const renameGoal = (id: string, title: string) => request<Goal>(`/goals/${id}`, { method: 'PATCH', body: { title } });
export const deleteGoal = (id: string) => request<void>(`/goals/${id}`, { method: 'DELETE' });
