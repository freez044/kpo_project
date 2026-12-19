import { request, requestResponse } from './client';
import type { User } from './types';

export interface Attachment {
  id: string; taskId: string | null; goalId: string | null; originalName: string; mimeType: string; sizeBytes: number;
}

export const getAttachments = (kind: 'tasks' | 'goals', id: string) =>
  request<{ files: Attachment[] }>(`/${kind}/${encodeURIComponent(id)}`).then(value => value.files);

export async function uploadAttachment(kind: 'tasks' | 'goals', id: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return request<Attachment>(`/${kind}/${encodeURIComponent(id)}/files`, { method: 'POST', body });
}

export const removeAttachment = (id: string) => request<void>(`/files/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const downloadAttachment = (id: string) => requestResponse(`/files/${encodeURIComponent(id)}`).then(response => response.blob());
export const exportData = () => requestResponse('/me/export').then(response => response.blob());
export const removeAccount = (password: string) => request<void>('/me', { method: 'DELETE', body: { password } });
export const changePassword = (password: string, newPassword: string) => request<void>('/me/password', {
  method: 'POST', body: { password, newPassword },
});
export const changeEmail = (password: string, email: string) => request<User>('/me/email', {
  method: 'POST', body: { password, email },
});

export interface Note { id: string; title: string; body: string }
export const listNotes = () => request<Note[]>('/notes');
export const saveNote = (data: Omit<Note, 'id'>, id?: string) => request<Note>(id ? `/notes/${encodeURIComponent(id)}` : '/notes', {
  method: id ? 'PATCH' : 'POST', body: data,
});
export const removeNote = (id: string) => request<void>(`/notes/${encodeURIComponent(id)}`, { method: 'DELETE' });

export interface Assignment {
  id: string;
  taskId: string | null;
  title: string;
  discipline: string;
  controlType: string;
  deadline: string | null;
}
export interface Workload {
  weeks: {weekStart: string; tasksDue: number; highPriorityDue: number; assignmentsDue: number}[];
  overdueTasks: number;
  overdueAssignments: number;
}
export const getAssignments = () => request<Assignment[]>('/assignments');
export const getWorkload = () => request<Workload>('/workload');
