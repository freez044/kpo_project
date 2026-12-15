// Общий список задач для всех страниц: Главная и «Задачи» читают одно и то же состояние,
// поэтому задача, созданная на одной странице, сразу видна на другой, без повторной загрузки.
// Провайдер стоит внутри закрытой части сайта и пересоздаётся при выходе из аккаунта.

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError } from '../api/client';
import * as api from '../api/tasks';
import type { Category, PlannerStorage, Task, TaskCreateInput, TaskPatch } from '../api/types';

interface TasksValue {
  /** null — ещё загружаются */
  tasks: Task[] | null;
  loadError: string | null;
  reload: () => Promise<void>;
  storage: PlannerStorage | null;
  storageError: string | null;
  reloadStorage: () => Promise<void>;
  categories: Category[] | null;
  categoryNames: Readonly<Record<string, string>>;
  categoriesError: string | null;
  reloadCategories: () => Promise<void>;
  createTask: (input: TaskCreateInput) => Promise<Task>;
  updateTask: (id: string, patch: TaskPatch) => Promise<Task>;
  removeTask: (id: string) => Promise<void>;
}

const TasksContext = createContext<TasksValue | null>(null);

export function TasksProvider({ children }: { children: ReactNode }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [storage, setStorage] = useState<PlannerStorage | null>(null);
  const [storageError, setStorageError] = useState<string | null>(null);
  const [categories, setCategories] = useState<Category[] | null>(null);
  const [categoriesError, setCategoriesError] = useState<string | null>(null);
  const categoryNames = useMemo(() => Object.fromEntries((categories ?? []).map(({ id, name }) => [id, name])), [categories]);

  const reload = useCallback(async () => {
    setLoadError(null);
    try {
      setTasks(await api.listTasks());
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : 'Не удалось загрузить задачи');
    }
  }, []);

  const reloadStorage = useCallback(async () => {
    setStorageError(null);
    try {
      setStorage(await api.getTaskStorage());
    } catch (err) {
      setStorageError(err instanceof ApiError ? err.message : 'Не удалось определить режим хранения.');
    }
  }, []);

  const reloadCategories = useCallback(async () => {
    setCategoriesError(null);
    try {
      setCategories(await api.listCategories());
    } catch (err) {
      setCategoriesError(err instanceof ApiError ? err.message : 'Не удалось загрузить категории.');
    }
  }, []);

  useEffect(() => {
    void reload();
    void reloadStorage();
  }, [reload, reloadStorage]);

  useEffect(() => {
    if (storage === 'postgresql') void reloadCategories();
  }, [storage, reloadCategories]);

  const value = useMemo<TasksValue>(
    () => ({
      tasks,
      loadError,
      reload,
      storage,
      storageError,
      reloadStorage,
      categories,
      categoryNames,
      categoriesError,
      reloadCategories,
      async createTask(input) {
        const task = await api.createTask(input);
        setTasks((prev) => [...(prev ?? []), task]);
        return task;
      },
      async updateTask(id, patch) {
        const task = await api.updateTask(id, patch);
        setTasks((prev) => (prev ?? []).map((t) => (t.id === task.id ? task : t)));
        return task;
      },
      async removeTask(id) {
        await api.deleteTask(id);
        setTasks((prev) => (prev ?? []).filter((t) => t.id !== id));
      },
    }),
    [tasks, loadError, reload, storage, storageError, reloadStorage, categories, categoryNames, categoriesError, reloadCategories],
  );

  return <TasksContext.Provider value={value}>{children}</TasksContext.Provider>;
}

export function useTasks(): TasksValue {
  const value = useContext(TasksContext);
  if (!value) throw new Error('useTasks нужно вызывать внутри <TasksProvider>');
  return value;
}
