import type { Task } from '../api/types';

export function goalProgress(tasks: Task[], goalId: string) {
  const linked = tasks.filter(task => task.goalId === goalId);
  const total = linked.filter(task => task.status !== 'CANCELLED').length;
  const done = linked.filter(task => task.status === 'DONE').length;
  return { linked, total, done, percent: total ? Math.round(done / total * 100) : 0 };
}
