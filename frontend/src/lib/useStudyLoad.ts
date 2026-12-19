import { useEffect, useMemo, useState } from 'react';
import { PLANNER_CHANGED } from '../api/client';
import { getAssignments, type Assignment } from '../api/planner';
import { useTasks } from '../tasks/TasksContext';
import { studyLoad } from './studyLoad';

export function useStudyLoad(timezone: string) {
  const { tasks, storage, storageError, reloadStorage, categories, categoryNames, categoriesError, reloadCategories } = useTasks();
  const [now, setNow] = useState(() => new Date());
  const [assignments, setAssignments] = useState<Assignment[] | null>(null);
  const [error, setError] = useState('');
  const [revision, retry] = useState(0);

  useEffect(() => {
    const refresh = () => setNow(new Date());
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener('focus', refresh);
    return () => { window.clearInterval(timer); window.removeEventListener('focus', refresh); };
  }, []);

  useEffect(() => {
    if (storage !== 'postgresql') return;
    let active = true;
    const reload = () => retry(value => value + 1);
    void getAssignments().then(rows => {
      if (!active) return;
      if (rows.some(row => row.taskId === undefined)) {
        throw new Error('Для загрузки заданий ОРИОКС обновите сервер планировщика.');
      }
      setAssignments(rows);
      setError('');
    }).catch(err => {
      if (!active) return;
      setAssignments(null);
      setError(err instanceof Error ? err.message : 'Не удалось загрузить задания ОРИОКС.');
    });
    window.addEventListener(PLANNER_CHANGED, reload);
    return () => { active = false; window.removeEventListener(PLANNER_CHANGED, reload); };
  }, [storage, revision]);

  const summary = useMemo(() => studyLoad(tasks ?? [], timezone, now, {
    categories: categoryNames, assignments: assignments ?? [],
  }), [tasks, timezone, now, categoryNames, assignments]);
  const loadError = storageError || error || categoriesError;
  return {
    summary, now,
    loading: !loadError && (!storage || (storage === 'postgresql' && (assignments === null || categories === null))),
    error: loadError,
    retry: () => {
      if (storageError) void reloadStorage();
      if (categoriesError) void reloadCategories();
      if (error) retry(value => value + 1);
    },
  };
}

export type StudyState = ReturnType<typeof useStudyLoad>;
