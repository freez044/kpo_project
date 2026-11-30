import type { CalendarData, CalendarEntry, PlanningWindow } from '../api/schedule';
import { addDays, dayKey, formatDayMonth, formatTime, isoToZonedInput, weekdayIndex, zonedToIso } from './dates';

const DAY_MS = 24 * 60 * 60 * 1000;

function startOfDay(day: string, timezone: string): string {
  const utcMidnight = Date.parse(`${day}T00:00:00Z`);
  const formatter = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit',
  });
  // Find the first instant of the civil day, including zones that skip midnight.
  let lower = utcMidnight - DAY_MS;
  let upper = utcMidnight + DAY_MS;
  while (lower < upper) {
    const middle = Math.floor((lower + upper) / 2);
    if (formatter.format(new Date(middle)) < day) lower = middle + 1;
    else upper = middle;
  }
  return new Date(lower).toISOString();
}

export function calendarWeek(day: string, timezone: string) {
  const firstDay = addDays(day, -weekdayIndex(day));
  const keys = Array.from({ length: 8 }, (_, index) => addDays(firstDay, index));
  const bounds = keys.map((key) => startOfDay(key, timezone));
  return keys.slice(0, 7).map((key, index) => ({
    day: key, start: bounds[index], end: bounds[index + 1],
  }));
}

export function planningWindow(from: string, until: string, timezone: string): PlanningWindow {
  const windowFrom = zonedToIso(from, timezone);
  const windowUntil = zonedToIso(until, timezone);
  if (isoToZonedInput(windowFrom, timezone) !== from || isoToZonedInput(windowUntil, timezone) !== until) {
    throw new Error('Выберите существующее время в часовом поясе профиля.');
  }
  const length = Date.parse(windowUntil) - Date.parse(windowFrom);
  if (length <= 0 || length > 31 * DAY_MS) throw new Error('Укажите период длительностью не более 31 дня.');
  return { windowFrom, windowUntil };
}

export type CalendarRow = CalendarEntry & { kind: 'task' | 'event' | 'lesson'; room?: string | null; taskId?: string; description?: string | null };

export function calendarRows(data: CalendarData): CalendarRow[] {
  return [
    ...data.scheduleItems.map((item) => ({ ...item, kind: 'task' as const })),
    ...data.events.map((item) => ({ ...item, kind: 'event' as const })),
    ...data.lessons.map((item) => ({ ...item, kind: 'lesson' as const })),
  ].sort((a, b) => Date.parse(a.startAt) - Date.parse(b.startAt));
}

export function entriesForDay(rows: CalendarRow[], start: string, end: string) {
  const from = Date.parse(start);
  const to = Date.parse(end);
  if (from === to) return [];
  return rows.filter((item) => Date.parse(item.startAt) < to && Date.parse(item.endAt) > from);
}

export function formatScheduleRange(start: string, end: string, timezone: string) {
  const first = `${formatDayMonth(start, timezone)}, ${formatTime(start, timezone)}`;
  const last = dayKey(start, timezone) === dayKey(end, timezone)
    ? formatTime(end, timezone)
    : `${formatDayMonth(end, timezone)}, ${formatTime(end, timezone)}`;
  return `${first} – ${last}`;
}

import type { ScheduleState } from '../api/orioks';


export function labsOnDate(state: ScheduleState, date: string) {
  const schedule = state.schedule;
  if (!schedule || date < schedule.semesterStart) return [];
  const semesterEnd = state.settings?.semesterStart === schedule.semesterStart ? state.settings.semesterEnd : schedule.semesterEnd;
  if (semesterEnd && date > semesterEnd) return [];
  const days = Math.round((Date.parse(date + 'T00:00:00Z') - Date.parse(schedule.semesterStart + 'T00:00:00Z')) / 86400000);
  const weekType = Math.floor(days / 7) % 4;
  return schedule.slots.filter(slot => slot.weekType === weekType && slot.weekday === weekdayIndex(date))
    .map(slot => ({ ...slot, cancelled: Boolean(state.settings?.rules.some(rule => (rule.scheduleName ? rule.scheduleName === slot.scheduleName : rule.disciplineId === slot.disciplineId) && rule.excludedDates.includes(date))) }))
    .sort((a, b) => a.start.localeCompare(b.start));
}
