import { request, requestBlob } from './client';

export interface TaskFile { id: string; taskId: string | null; name: string; size: number; contentType: string; createdAt: string }
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
type FileResponse = TaskFile & { originalName?: string; sizeBytes?: number; mimeType?: string };
const normalizeFile = (file: FileResponse): TaskFile => ({ ...file,
  name: file.name ?? file.originalName ?? '', size: file.size ?? file.sizeBytes ?? 0,
  contentType: file.contentType ?? file.mimeType ?? 'application/octet-stream',
});
export const listTaskFiles = async (taskId: string) => (await request<FileResponse[]>(`/tasks/${taskId}/files`)).map(normalizeFile);
export function uploadTaskFile(taskId: string, file: File) {
  const body = new FormData(); body.append('file', file);
  return request<FileResponse>(`/tasks/${taskId}/files`, { method: 'POST', body }).then(normalizeFile);
}
export const downloadTaskFile = (id: string) => requestBlob(`/files/${id}`);
export const deleteTaskFile = (id: string) => request<void>(`/files/${id}`, { method: 'DELETE' });
