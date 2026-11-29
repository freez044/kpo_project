import { request } from './client';

export interface CalendarEntry {
  id: string;
  title: string;
  startAt: string;
  endAt: string;
}

export interface ScheduleItem extends CalendarEntry {
  taskId: string;
}

export interface CalendarData {
  scheduleItems: ScheduleItem[];
  events: (CalendarEntry & { description: string | null })[];
  lessons: (CalendarEntry & { room: string | null })[];
  overlaps?: { firstId: string; secondId: string; overlapStart: string; overlapEnd: string }[];
}

export interface CalendarInput { title: string; startAt: string; endAt: string; description?: string; taskId?: string; }
export function saveCalendarEntry(kind: 'event' | 'task', value: CalendarInput, id?: string) {
  const route = kind === 'event' ? '/calendar-events' : '/schedule-items';
  return request<CalendarEntry>(id ? `${route}/${encodeURIComponent(id)}` : route, { body: value, method: id ? 'PATCH' : 'POST' });
}
export function removeCalendarEntry(kind: 'event' | 'task', id: string) {
  const route = kind === 'event' ? '/calendar-events' : '/schedule-items';
  return request<void>(`${route}/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export interface PlanningWindow {
  windowFrom: string;
  windowUntil: string;
}

export type UnscheduledReason = 'INACTIVE' | 'DURATION_REQUIRED' | 'NO_FREE_SLOT';

export interface ScheduleSlot {
  taskId: string;
  startAt: string;
  endAt: string;
  durationMinutes?: number;
}

export interface ScheduleProposal extends PlanningWindow {
  id: string;
  kind: 'SCHEDULE';
  status: 'PENDING' | 'ACCEPTED' | 'EDITED' | 'REJECTED';
  trigger: 'USER_REQUEST' | 'TASK_CREATED' | 'GOAL_CREATED';
  taskId: string | null;
  goalId: string | null;
  createdAt: string;
  result: {
    items: (ScheduleSlot & { reason: string })[];
    unscheduled: { taskId: string; reason: UnscheduledReason }[];
    durationEstimates?: { taskId: string; durationMinutes: number }[];
  };
  appliedItems: ScheduleItem[] | null;
  replacedItems?: ScheduleItem[];
}

export function getCalendar(from: string, to: string) {
  return request<CalendarData>(`/calendar?${new URLSearchParams({ from, to })}`);
}

export const listScheduleProposals = () => request<ScheduleProposal[]>('/ai/proposals?kind=SCHEDULE');
export const generateSchedule = (window: PlanningWindow, idempotencyKey: string) =>
  request<ScheduleProposal>('/ai/schedule-proposals', { method: 'POST', body: window, idempotencyKey });
export const applySchedule = (id: string, items?: ScheduleSlot[]) =>
  request<ScheduleProposal>(`/ai/proposals/${encodeURIComponent(id)}/apply`, {
    method: 'POST', body: items ? { finalData: { items } } : undefined,
  });
export const rejectSchedule = (id: string) =>
  request<ScheduleProposal>(`/ai/proposals/${encodeURIComponent(id)}/reject`, { method: 'POST' });
