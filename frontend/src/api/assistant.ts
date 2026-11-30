import { request } from './client';
import type { ScheduleProposal } from './schedule';
import type { TaskPriority, TaskStatus } from './types';

type ProposalStatus = ScheduleProposal['status'];
type ProposalBase = { id: string; status: ProposalStatus; goalId: string | null; requestText: string; createdAt: string; decidedAt: string | null };

export type CommandFields = {
  title?: string; description?: string | null; priority?: TaskPriority; status?: TaskStatus;
  deadline?: string | null; durationMinutes?: number | null; categoryId?: string | null; goalId?: string | null;
  startAt?: string; endAt?: string;
};

export type MutatingCommand = { action: 'CREATE' | 'UPDATE'; kind: 'TASK' | 'EVENT'; targetId?: string; fields: CommandFields };
type CommandResult = MutatingCommand | { action: 'CLARIFY' | 'UNSUPPORTED'; message: string } |
  { action: 'LIST'; tasks: { id: string; title: string; priority: TaskPriority; deadline: string | null }[] };

export type GoalTask = { title: string; description: string; order: number; priority: TaskPriority; durationMinutes: number };
export type Decomposition = { comment: string; tasks: GoalTask[] };
export type TextProposal = (ProposalBase & { kind: 'COMMAND'; result: CommandResult; finalData?: (MutatingCommand & { objectId: string }) | null }) |
  (ProposalBase & { kind: 'DECOMPOSE'; result: Decomposition; finalData?: (Decomposition & { taskIds: string[] }) | null });
export type AIProposal = ScheduleProposal | TextProposal;

export const listAIProposals = () => request<AIProposal[]>('/ai/proposals');
export const sendAICommand = (text: string) => request<AIProposal>('/ai/command', { method: 'POST', body: { text } });
export const decomposeGoal = (goalId: string) => request<TextProposal>('/ai/decompose', { method: 'POST', body: { goalId } });
export const decideTextProposal = (id: string, action: 'apply' | 'reject', finalData?: MutatingCommand | Decomposition) =>
  request<TextProposal>(`/ai/proposals/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: finalData ? { finalData } : undefined });
export const exportAIHistory = () => request<{ schemaVersion: number; proposals: AIProposal[] }>('/ai/proposals/export');
