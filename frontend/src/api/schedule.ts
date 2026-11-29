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
}

export interface PlanningWindow {
  windowFrom: string;
  windowUntil: string;
}

export type UnscheduledReason = 'INACTIVE' | 'DURATION_REQUIRED' | 'NO_FREE_SLOT';

export interface ScheduleProposal extends PlanningWindow {
  id: string;
  kind: 'SCHEDULE';
  status: 'PENDING' | 'ACCEPTED' | 'EDITED' | 'REJECTED';
  trigger: 'USER_REQUEST' | 'TASK_CREATED' | 'GOAL_CREATED';
  taskId: string | null;
  goalId: string | null;
  createdAt: string;
  result: {
    items: { taskId: string; startAt: string; endAt: string; reason: string }[];
    unscheduled: { taskId: string; reason: UnscheduledReason }[];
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
export const applySchedule = (id: string) =>
  request<ScheduleProposal>(`/ai/proposals/${encodeURIComponent(id)}/apply`, { method: 'POST' });
export const rejectSchedule = (id: string) =>
  request<ScheduleProposal>(`/ai/proposals/${encodeURIComponent(id)}/reject`, { method: 'POST' });
