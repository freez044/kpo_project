import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../api/client';
import { exportAIHistory, listAIProposals } from '../api/assistant';
import type { AIProposal, TextProposal } from '../api/assistant';
import { applySchedule, generateSchedule, rejectSchedule } from '../api/schedule';
import type { ScheduleProposal, UnscheduledReason } from '../api/schedule';
import { useAuth } from '../auth/AuthContext';
import { useGoals } from '../goals/GoalsContext';
import { dayKey, formatDayMonth, formatTime, isoToZonedInput } from '../lib/dates';
import { formatScheduleRange, planningWindow } from '../lib/schedule';
import { useTasks } from '../tasks/TasksContext';
import { AssistantActions, proposalStatuses as STATUSES } from './AssistantActions';
import './Assistant.css';

const TRIGGERS: Record<ScheduleProposal['trigger'], string> = {
  USER_REQUEST: 'Ручной запрос', TASK_CREATED: 'После создания задачи', GOAL_CREATED: 'После создания цели',
};

const REASONS: Record<UnscheduledReason, string> = {
  INACTIVE: 'Задача завершена, отменена или приостановлена.',
  DURATION_REQUIRED: 'Укажите длительность задачи.',
  NO_FREE_SLOT: 'В выбранном периоде нет подходящего свободного интервала.',
};

function initialWindow(timezone: string) {
  const step = 15 * 60 * 1000;
  const start = (Math.floor(Date.now() / step) + 1) * step;
  return {
    from: isoToZonedInput(new Date(start).toISOString(), timezone),
    until: isoToZonedInput(new Date(start + 24 * 60 * 60 * 1000).toISOString(), timezone),
  };
}

export default function Assistant() {
  const { storage, storageError, reloadStorage } = useTasks();
  return (
    <div>
      <h1>AI-помощник</h1>
      {storage === 'postgresql' && <ScheduleAssistant />}
      {storage === 'local-sqlite' && <p className="card">Планирование ИИ доступно при запуске с PostgreSQL.</p>}
      {storage === null && (storageError
        ? <p className="form-error" role="alert">{storageError} <button className="btn btn-small" onClick={() => void reloadStorage()}>Повторить</button></p>
        : <p className="empty" role="status">Проверяем режим хранения…</p>)}
    </div>
  );
}

function ScheduleAssistant() {
  const { user } = useAuth();
  const { tasks } = useTasks();
  const { goals } = useGoals();
  const timezone = user?.timezone ?? 'Europe/Moscow';
  const taskNames = useMemo(() => new Map((tasks ?? []).map(({ id, title }) => [id, title])), [tasks]);
  const taskName = (taskId: string) => taskNames.get(taskId) ?? `Задача ${taskId.slice(0, 8)}`;
  const goalNames = useMemo(() => new Map((goals ?? []).map(({ id, title }) => [id, title])), [goals]);

  const [period, setPeriod] = useState(() => initialWindow(timezone));
  const [proposals, setProposals] = useState<AIProposal[]>([]);
  const [selected, setSelected] = useState<ScheduleProposal | null>(null);
  const [textProposal, setTextProposal] = useState<TextProposal | null>(null);
  const [staleId, setStaleId] = useState<string | null>(null);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [action, setAction] = useState<'generate' | 'apply' | 'reject' | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const generation = useRef<{ window: string; key: string } | null>(null);

  useEffect(() => {
    let active = true;
    setHistoryLoading(true);
    setHistoryError(null);
    listAIProposals().then(
      (result) => {
        if (!active) return;
        setProposals(result);
        setSelected((current) => result.find((item): item is ScheduleProposal => item.kind === 'SCHEDULE' && item.id === current?.id) ?? current);
        setTextProposal((current) => result.find((item): item is TextProposal => item.kind !== 'SCHEDULE' && item.id === current?.id) ?? current);
        setHistoryLoading(false);
      },
      (err) => {
        if (!active) return;
        setHistoryError(err instanceof ApiError ? err.message : 'Не удалось загрузить предложения.');
        setHistoryLoading(false);
      },
    );
    return () => { active = false; };
  }, [historyRevision]);

  function selectProposal(proposal: AIProposal) {
    setActionError(null);
    setSelected(proposal.kind === 'SCHEDULE' ? proposal : null);
    setTextProposal(proposal.kind === 'SCHEDULE' ? null : proposal);
  }

  function showResult(proposal: AIProposal) {
    selectProposal(proposal);
    setProposals((current) => {
      const others = current.filter(({ id }) => id !== proposal.id);
      if (user?.aiHistoryEnabled === false && proposal.status !== 'PENDING') return others;
      return [proposal, ...others].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));
    });
  }

  async function downloadHistory() {
    setExporting(true); setActionError(null);
    try {
      const history = await exportAIHistory();
      const url = URL.createObjectURL(new Blob([JSON.stringify(history, null, 2)], { type: 'application/json' }));
      const link = document.createElement('a');
      link.href = url; link.download = 'ai-history.json'; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Не удалось выгрузить историю.');
    } finally { setExporting(false); }
  }

  async function generate(event: FormEvent) {
    event.preventDefault();
    if (action || historyLoading) return;
    setActionError(null);
    let input;
    try {
      input = planningWindow(period.from, period.until, timezone);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Укажите корректный период.');
      return;
    }

    setAction('generate');
    try {
      const window = JSON.stringify(input);
      if (generation.current?.window !== window) {
        const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('');
        generation.current = { window, key };
      }
      showResult(await generateSchedule(input, generation.current.key));
      generation.current = null;
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Не удалось составить расписание.');
    } finally {
      setAction(null);
    }
  }

  async function decide(choice: 'apply' | 'reject') {
    if (!selected || selected.status !== 'PENDING' || action || historyLoading) return;
    if (choice === 'apply' && (staleId === selected.id || selected.result.items.length === 0)) return;
    setActionError(null);
    setAction(choice);
    try {
      showResult(await (choice === 'apply' ? applySchedule(selected.id) : rejectSchedule(selected.id)));
    } catch (err) {
      if (err instanceof ApiError && err.code === 'AI_PROPOSAL_STALE') {
        setStaleId(selected.id);
      }
      setActionError(err instanceof ApiError ? err.message : 'Не удалось сохранить решение.');
    } finally {
      setAction(null);
    }
  }

  const intervals = selected?.appliedItems ?? selected?.result.items ?? [];
  const firstApplied = selected?.appliedItems?.[0]?.startAt;
  const busy = action !== null || historyLoading;

  return (
    <div className="schedule-assistant">
      <AssistantActions proposal={textProposal} timezone={timezone} onProposal={showResult} />
      <section className="card">
        <div className="card-header"><h2>Составить расписание</h2></div>
        <form onSubmit={generate}>
          <p className="muted">Часовой пояс профиля · {timezone}</p>
          <div className="schedule-window">
            <div className="field">
              <label htmlFor="schedule-from">Начало периода</label>
              <input id="schedule-from" type="datetime-local" required value={period.from} disabled={action !== null}
                onChange={(event) => setPeriod((value) => ({ ...value, from: event.target.value }))} />
            </div>
            <div className="field">
              <label htmlFor="schedule-until">Конец периода</label>
              <input id="schedule-until" type="datetime-local" required value={period.until} disabled={action !== null}
                onChange={(event) => setPeriod((value) => ({ ...value, until: event.target.value }))} />
            </div>
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy}>Составить расписание</button>
          {action === 'generate' && <p className="muted" role="status">ИИ составляет расписание…</p>}
        </form>
      </section>

      {actionError && <p className="form-error" role="alert">{actionError}</p>}

      {selected && <section className="card" aria-label="Предложение расписания">
        <div className="card-header"><h2>Предложение расписания</h2><span>{STATUSES[selected.status]}</span></div>
        <p className="muted">{formatScheduleRange(selected.windowFrom, selected.windowUntil, timezone)}</p>
        {intervals.length > 0 ? (
          <ul className="task-list schedule-result">
            {intervals.map((item) => (
              <li className="task-item" key={item.taskId}>
                <strong>{'title' in item ? item.title : taskName(item.taskId)}</strong>
                <span>{formatScheduleRange(item.startAt, item.endAt, timezone)}</span>
                {'reason' in item && <span className="muted">{item.reason}</span>}
              </li>
            ))}
          </ul>
        ) : <p className="empty">В предложении нет интервалов.</p>}
        {selected.result.unscheduled.length > 0 && <>
          <h3>Нераспределённые задачи</h3>
          <ul className="task-list schedule-result">
            {selected.result.unscheduled.map(({ taskId, reason }) => (
              <li className="task-item" key={taskId}>
                <strong>{taskName(taskId)}</strong><span className="muted">{REASONS[reason]}</span>
              </li>
            ))}
          </ul>
        </>}
        {selected.replacedItems && selected.replacedItems.length > 0 && <>
          <h3>Интервалы, которые будут заменены</h3>
          <ul className="task-list schedule-result">{selected.replacedItems.map(item => <li className="task-item" key={item.id}>
            <strong>{taskName(item.taskId)}</strong><span>{formatScheduleRange(item.startAt, item.endAt, timezone)}</span>
          </li>)}</ul>
        </>}
        {selected.status === 'PENDING' && <div className="schedule-buttons">
          <button type="button" className="btn btn-primary"
            disabled={busy || intervals.length === 0 || selected.id === staleId}
            onClick={() => void decide('apply')}>{action === 'apply' ? 'Применяем…' : 'Подтвердить расписание'}</button>
          <button type="button" className="btn" disabled={busy}
            onClick={() => void decide('reject')}>{action === 'reject' ? 'Отклоняем…' : 'Отклонить предложение'}</button>
        </div>}
        {firstApplied && <Link className="btn" to={`/calendar?date=${dayKey(firstApplied, timezone)}`}>Открыть в календаре</Link>}
      </section>}

      <section className="card">
        <div className="card-header">
          <h2>Предложения</h2>
          <div className="schedule-buttons">
            <button type="button" className="btn btn-small" disabled={busy}
              onClick={() => setHistoryRevision((value) => value + 1)}>Обновить список</button>
            <button type="button" className="btn btn-small" disabled={exporting} onClick={() => void downloadHistory()}>Выгрузить историю</button>
          </div>
        </div>
        {historyLoading && <p className="muted" role="status">Загружаем предложения…</p>}
        {historyError && <p className="form-error" role="alert">{historyError}</p>}
        {!historyLoading && !historyError && proposals.length === 0 && <p className="empty">Предложений пока нет.</p>}
        <ul className="task-list schedule-history">
          {proposals.map((proposal) => (
            <li key={proposal.id}>
              <button type="button" className="btn" disabled={busy} aria-pressed={selected?.id === proposal.id || textProposal?.id === proposal.id}
                onClick={() => selectProposal(proposal)}>
                <span>{proposal.kind === 'SCHEDULE' ? TRIGGERS[proposal.trigger] : proposal.kind === 'DECOMPOSE' ? 'Декомпозиция' : proposal.requestText || 'Текстовый запрос'}
                  {proposal.kind === 'SCHEDULE' && proposal.taskId && ` · ${taskName(proposal.taskId)}`}
                  {proposal.goalId && goalNames.has(proposal.goalId) && ` · ${goalNames.get(proposal.goalId)}`}
                  {' · '}{formatDayMonth(proposal.createdAt, timezone)}, {formatTime(proposal.createdAt, timezone)}</span>
                <span>{STATUSES[proposal.status]}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
