import { request } from './client';

export interface ScheduleSlot { disciplineId: number | null; scheduleName: string; weekType: number; weekday: number; pair: number; start: string; end: string; teacher: string; classroom: string; blockEnd?: string; pairCount?: number }
export interface LabSchedule { semesterStart: string; semesterEnd: string | null; slots: ScheduleSlot[]; updatedAt: string }
export interface ScheduleState { schedule: LabSchedule | null; settings: { semesterStart: string; semesterEnd: string; rules: { disciplineId: number; excludedDates: string[]; scheduleName?: string | null }[] } | null }
export const getPlanning = () => request<ScheduleState>('/orioks/planning');
export const importSchedule = () => request<ScheduleState>('/orioks/planning/schedule', { method: 'POST', body: {} });
