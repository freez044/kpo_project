import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import * as api from '../api/goals';
import type { Goal, GoalInput } from '../api/types';
import { useTasks } from '../tasks/TasksContext';

interface GoalsValue {
  goals: Goal[] | null;
  loadError: string | null;
  reload: () => Promise<void>;
  createGoal: (title: string | GoalInput) => Promise<Goal>;
  renameGoal: (id: string, title: string) => Promise<Goal>;
  updateGoal: (id: string, input: Partial<GoalInput>) => Promise<Goal>;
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
    async createGoal(title) {
      const goal = await api.createGoal(title);
      setGoals(current => [...(current ?? []), goal]);
      return goal;
    },
    async renameGoal(id, title) {
      const goal = await api.renameGoal(id, title);
      setGoals(current => (current ?? []).map(item => item.id === id ? goal : item));
      return goal;
    },
    async updateGoal(id, input) {
      const goal = await api.updateGoal(id, input);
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
