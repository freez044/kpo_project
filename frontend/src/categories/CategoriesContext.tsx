import { createContext, useContext, type ReactNode } from 'react';
import type { Category } from '../api/types';
import { useTasks } from '../tasks/TasksContext';

const Context = createContext<{ categories: Category[]; error: string; reload: () => Promise<void> } | null>(null);
export function CategoriesProvider({ children }: { children: ReactNode }) {
  const { categories, categoriesError, reloadCategories } = useTasks();
  return <Context.Provider value={{ categories: categories ?? [], error: categoriesError ?? '', reload: reloadCategories }}>{children}</Context.Provider>;
}
export function useCategories() {
  const value = useContext(Context);
  if (!value) throw new Error('CategoriesProvider отсутствует');
  return value;
}
