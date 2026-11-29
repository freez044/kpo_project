import { request } from './client';
import type { Goal } from './types';

export const listGoals = () => request<Goal[]>('/goals');
export const createGoal = (title: string) => request<Goal>('/goals', { method: 'POST', body: { title } });
export const renameGoal = (id: string, title: string) => request<Goal>(`/goals/${id}`, { method: 'PATCH', body: { title } });
export const deleteGoal = (id: string) => request<void>(`/goals/${id}`, { method: 'DELETE' });
