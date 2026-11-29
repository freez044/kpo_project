import { request } from './client';
import type { Goal, GoalOptions } from './types';

export const listGoals = () => request<Goal[]>('/goals');
export const createGoal = (title: string, options?: GoalOptions) => request<Goal>('/goals', { method: 'POST', body: { title, ...options } });
export const renameGoal = (id: string, title: string, options?: GoalOptions) => request<Goal>(`/goals/${id}`, { method: 'PATCH', body: { title, ...options } });
export const deleteGoal = (id: string) => request<void>(`/goals/${id}`, { method: 'DELETE' });
export const goalDeletionPreview = (id: string) => request<{tasksDetached: number; files: number}>(`/goals/${id}/deletion-preview`);
