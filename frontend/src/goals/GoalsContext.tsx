import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import * as api from '../api/goals';
import type { Goal, GoalOptions } from '../api/types';
import { useTasks } from '../tasks/TasksContext';

interface GoalsValue {
  goals: Goal[] | null;
  loadError: string | null;
  reload: () => Promise<void>;
  createGoal: (title: string, options?: GoalOptions) => Promise<Goal>;
  renameGoal: (id: string, title: string, options?: GoalOptions) => Promise<Goal>;
  removeGoal: (id: string) => Promise<void>;
}

const GoalsContext = createContext<GoalsValue | null>(null);

export function GoalsProvider({ children }: { children: ReactNode }) {
  const [goals, setGoals] = useState<Goal[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const { reload: reloadTasks } = useTasks();
  const reload = useCallback(async () => {
    setLoadError(null);
    try { setGoals(await api.listGoals()); }
    catch (error) { setLoadError(error instanceof Error ? error.message : 'Не удалось загрузить цели.'); }
  }, []);
  useEffect(() => { void reload(); }, [reload]);

  const value = useMemo<GoalsValue>(() => ({
    goals, loadError, reload,
    async createGoal(title, options) {
      const goal = await api.createGoal(title, options);
      setGoals(current => [...(current ?? []), goal]);
      return goal;
    },
    async renameGoal(id, title, options) {
      const goal = await api.renameGoal(id, title, options);
      setGoals(current => (current ?? []).map(item => item.id === id ? goal : item));
      return goal;
    },
    async removeGoal(id) {
      await api.deleteGoal(id);
      setGoals(current => (current ?? []).filter(goal => goal.id !== id));
      await reloadTasks();
    },
  }), [goals, loadError, reload, reloadTasks]);
  return <GoalsContext.Provider value={value}>{children}</GoalsContext.Provider>;
}

export function useGoals() {
  const value = useContext(GoalsContext);
  if (!value) throw new Error('useGoals нужно вызывать внутри GoalsProvider');
  return value;
}
