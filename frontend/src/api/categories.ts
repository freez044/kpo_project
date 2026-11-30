import { request } from './client';
import type { Category } from './types';

export const listCategories = () => request<Category[]>('/categories');
export const saveCategory = (input: Omit<Category, 'id'>, id?: string) => request<Category>(id ? `/categories/${id}` : '/categories', { method: id ? 'PATCH' : 'POST', body: input });
export const deleteCategory = (id: string) => request<void>(`/categories/${id}`, { method: 'DELETE' });
