import type { Assignment } from '../api/planner';
import type { Task, TaskPriority } from '../api/types';
import { isOpen, taskSection } from '../tasks/helpers';
import { addDays, dayKey, weekdayIndex } from './dates';

const WEIGHTS: Record<TaskPriority, number> = { LOW: 1, MEDIUM: 2, HIGH: 3, URGENT: 4 };
const DAY_MS = 24 * 60 * 60 * 1000;

type StudyTask = Pick<Task, 'id' | 'source' | 'title' | 'description' | 'status' | 'priority' | 'deadline' | 'orioks'>;
export type StudyItem = {
  task: StudyTask;
  date: string;
  time: number;
  day: string;
  discipline: string;
  stage: 'planned' | 'grace' | 'overdue';
};
type Options = {
  categories?: Readonly<Record<string, string>>;
  assignments?: Assignment[];
};

function fromAssignment(row: Assignment): StudyTask {
  return {
    id: 'assignment:' + row.id, source: 'ORIOKS', title: row.discipline + ' — ' + row.title,
    description: row.controlType, status: 'BACKLOG', priority: 'MEDIUM', deadline: row.deadline,
    orioks: { discipline: row.discipline },
  };
}

function effectiveDate(task: StudyTask, now: number) {
  const planned = task.orioks?.plannedDueAt;
  const deadline = task.deadline;
  const plannedMs = Date.parse(planned ?? '');
  const deadlineMs = Date.parse(deadline ?? '');
  // Ручная правка крайнего срока может сделать его раньше расчётной даты.
  if (planned && plannedMs >= now && (!Number.isFinite(deadlineMs) || plannedMs <= deadlineMs)) {
    return { date: planned, time: plannedMs, stage: 'planned' } as const;
  }
  // По одной прошедшей плановой дате нельзя утверждать, что льготный срок истёк.
  if (!deadline || !Number.isFinite(deadlineMs)) return null;
  const stage = deadlineMs < now ? 'overdue' : plannedMs < now ? 'grace' : 'planned';
  return { date: deadline, time: deadlineMs, stage } as const;
}

export function studyWeek(items: StudyItem[], start: string) {
  const end = addDays(start, 7);
  return items.filter(item => item.day >= start && item.day < end);
}

function weekStats(items: StudyItem[], start: string) {
  const due = studyWeek(items, start);
  const points = due.reduce((sum, item) => sum + WEIGHTS[item.task.priority], 0);
  const important = due.filter(item => WEIGHTS[item.task.priority] >= WEIGHTS.HIGH).length;
  const level = points === 0 ? 'Нет заданий' : points <= 5 ? 'Низкая' : points <= 10 ? 'Средняя' : 'Высокая';
  return { start, due, points, important, level };
}

// Первое окно из трёх и более сроков. Границы считаются по реальному времени, без разбиения по неделям.
function closeDeadlines(items: StudyItem[]) {
  for (let first = 0; first + 2 < items.length; first++) {
    const limit = items[first].time + DAY_MS;
    if (items[first + 2].time > limit) continue;
    let end = first + 3;
    while (end < items.length && items[end].time <= limit) end++;
    return items.slice(first, end);
  }
  return [];
}

function isLab({ task }: StudyItem) {
  return /лаборатор|(?:^|[^а-яё])л\.?\s*р(?:$|[.\s№\d])/i.test(task.description + ' ' + task.title);
}

function sameClass(items: StudyItem[]) {
  const groups = new Map<string, StudyItem[]>();
  for (const item of items) {
    const { task, discipline, time } = item;
    if (!discipline || task.source !== 'ORIOKS' || !isLab(item)) continue;
    const key = discipline + '\0' + time;
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  return [...groups.values()].find(group => group.length > 1);
}

function recommend(upcoming: StudyItem[], current: ReturnType<typeof weekStats>, next: ReturnType<typeof weekStats>, free: boolean) {
  const heavier = next.points > current.points;
  const canStart = ({ task }: StudyItem) => task.status === 'PLANNED' || task.status === 'BACKLOG';
  const available = upcoming.filter(canStart);
  const labs = current.due.some(isLab) ? [] : available.filter(isLab);
  const emptyWeek = current.due.length === 0;
  if (!labs.length && !emptyWeek && !heavier && !free) return null;
  const candidates = labs.length ? labs : heavier && !emptyWeek ? next.due.filter(canStart) : available;
  if (!candidates.length) return null;
  // В ближайший день выбираем самое важное, при равном приоритете — самый ранний срок.
  const item = candidates.filter(entry => entry.day === candidates[0].day)
    .sort((a, b) => WEIGHTS[b.task.priority] - WEIGHTS[a.task.priority] || a.time - b.time)[0];
  const reason = labs.length ? 'На этой неделе нет предстоящих лабораторных.' :
    emptyWeek ? 'На этой неделе больше нет сдач.' :
    heavier ? 'На следующей неделе нагрузка выше.' : 'В ближайшие сутки сдач нет.';
  return { item, heavier, reason };
}

export function studyLoad(tasks: Task[], timezone: string, now = new Date(), options: Options = {}) {
  const today = dayKey(now, timezone);
  const start = addDays(today, -weekdayIndex(today));
  const open: StudyTask[] = tasks.filter(task => isOpen(task) && taskSection(task, options.categories) === 'STUDY');
  // У импортированных мероприятий используем статус, сроки и приоритет задачи планировщика.
  for (const row of options.assignments ?? []) {
    if (row.taskId === null) open.push(fromAssignment(row));
  }

  const dated: StudyItem[] = [];
  const undated: StudyTask[] = [];
  for (const task of open) {
    const due = effectiveDate(task, now.getTime());
    if (!due) { undated.push(task); continue; }
    const discipline = task.orioks?.discipline || (task.title.includes(' — ') ? task.title.split(' — ')[0] : '');
    dated.push({ task, ...due, discipline, day: dayKey(due.date, timezone) });
  }
  dated.sort((a, b) => a.time - b.time || WEIGHTS[b.task.priority] - WEIGHTS[a.task.priority]
    || a.task.title.localeCompare(b.task.title, 'ru'));
  const overdue = dated.filter(item => item.stage === 'overdue');
  const upcoming = dated.filter(item => item.stage !== 'overdue');
  const current = weekStats(upcoming, start);
  const next = weekStats(upcoming, addDays(start, 7));
  const free = !overdue.length && upcoming.length > 0 && upcoming[0].time > now.getTime() + DAY_MS;
  const recommendation = recommend(upcoming, current, next, free);

  return {
    dated, overdue, upcoming, undated, unknown: undated.length, current, next,
    planned: current.due.filter(item => item.stage === 'planned'),
    grace: current.due.filter(item => item.stage === 'grace'),
    busy: sameClass(upcoming), close: closeDeadlines(upcoming), recommendation,
  };
}

