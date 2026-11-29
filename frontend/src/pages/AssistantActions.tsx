import { useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { decideTextProposal, decomposeGoal, sendAICommand } from '../api/assistant';
import type { AIProposal, CommandFields, GoalTask, MutatingCommand, TextProposal } from '../api/assistant';
import type { TaskPriority, TaskStatus } from '../api/types';
import { useGoals } from '../goals/GoalsContext';
import { isoToZonedInput, zonedToIso } from '../lib/dates';
import { useTasks } from '../tasks/TasksContext';

const priorities: Record<TaskPriority, string> = { LOW: 'Низкий', MEDIUM: 'Средний', HIGH: 'Высокий', URGENT: 'Срочный' };
const statuses: Record<TaskStatus, string> = { BACKLOG: 'Без плана', PLANNED: 'Запланирована', IN_PROGRESS: 'В работе', IN_HOLD: 'На паузе', DONE: 'Выполнена', CANCELLED: 'Отменена' };
export const proposalStatuses: Record<AIProposal['status'], string> = {
  PENDING: 'Ожидает решения', ACCEPTED: 'Применено', EDITED: 'Применено с правками', REJECTED: 'Отклонено',
};

export function AssistantActions({ proposal, timezone, onProposal }: {
  proposal: TextProposal | null; timezone: string; onProposal: (proposal: AIProposal) => void;
}) {
  const { goals } = useGoals();
  const [params] = useSearchParams();
  const [prompt, setPrompt] = useState('');
  const [goalId, setGoalId] = useState(params.get('goalId') ?? '');
  const [progress, setProgress] = useState<'command' | 'goal' | null>(null);
  const [error, setError] = useState('');

  async function generate(event: FormEvent, kind: 'command' | 'goal') {
    event.preventDefault();
    setProgress(kind); setError('');
    try {
      onProposal(await (kind === 'command' ? sendAICommand(prompt.trim()) : decomposeGoal(goalId)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось получить ответ ИИ.');
    } finally {
      setProgress(null);
    }
  }

  return <>
    <section className="card">
      <div className="card-header"><h2>Запрос к помощнику</h2></div>
      <form onSubmit={event => void generate(event, 'command')}>
        <div className="field"><label htmlFor="assistant-command">Что нужно сделать?</label>
          <textarea id="assistant-command" rows={3} maxLength={2000} required disabled={progress !== null}
            placeholder="Например, составь расписание на следующую неделю" value={prompt} onChange={e => setPrompt(e.target.value)} />
        </div>
        <p className="muted">Модель получает текст запроса и подходящие названия. При декомпозиции она получает название и описание выбранной цели. Не вводите пароли и другие секреты.</p>
        <button className="btn btn-primary" type="submit" disabled={progress !== null || !prompt.trim()}>Отправить запрос</button>
      </form>
      <form className="assistant-goal-form" onSubmit={event => void generate(event, 'goal')}>
        <div className="field"><label htmlFor="assistant-goal">Цель для декомпозиции</label>
          <select id="assistant-goal" value={goalId} required disabled={progress !== null || !goals?.length} onChange={e => setGoalId(e.target.value)}>
            <option value="">Выберите цель</option>{goals?.map(goal => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
          </select>
        </div>
        <button className="btn" type="submit" disabled={progress !== null || !goals?.some(goal => goal.id === goalId)}>Разбить цель на задачи</button>
      </form>
      {progress && <p className="muted" role="status">{progress === 'command' ? 'ИИ разбирает запрос…' : 'ИИ готовит список задач…'}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
    {proposal && <ProposalReview key={proposal.id} proposal={proposal} timezone={timezone} onProposal={onProposal} />}
  </>;
}

function isMutation(result: TextProposal['result']): result is MutatingCommand {
  return 'action' in result && (result.action === 'CREATE' || result.action === 'UPDATE');
}

function ProposalReview({ proposal, timezone, onProposal }: { proposal: TextProposal; timezone: string; onProposal: (proposal: AIProposal) => void }) {
  const { reload, tasks, categories } = useTasks();
  const { goals } = useGoals();
  const original = proposal.result;
  const command = isMutation(original) ? original : null;
  const [fields, setFields] = useState<CommandFields>(command?.fields ?? {});
  const [steps, setSteps] = useState<GoalTask[]>(proposal.kind === 'DECOMPOSE' ? proposal.result.tasks : []);
  const [action, setAction] = useState<'apply' | 'reject' | null>(null);
  const [error, setError] = useState('');
  const pending = proposal.status === 'PENDING';

  async function decide(choice: 'apply' | 'reject') {
    setAction(choice); setError('');
    try {
      let finalData;
      if (choice === 'apply') {
        if (proposal.kind === 'DECOMPOSE') {
          if (!steps.length || steps.some(step => !step.title.trim() || step.durationMinutes < 1 || step.durationMinutes > 1440)) {
            throw new Error('Укажите названия задач и длительность от 1 до 1440 минут.');
          }
          finalData = { comment: proposal.result.comment, tasks: steps.map((step, index) => ({ ...step, order: index + 1 })) };
        } else if (command) {
          finalData = { ...command, fields };
        }
      }
      onProposal(await decideTextProposal(proposal.id, choice, finalData));
      if (choice === 'apply') await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось сохранить решение.');
    } finally {
      setAction(null);
    }
  }

  function editStep(index: number, patch: Partial<GoalTask>) {
    setSteps(steps.map((item, i) => i === index ? { ...item, ...patch } : item));
  }

  function moveStep(index: number, delta: number) {
    const copy = [...steps];
    [copy[index], copy[index + delta]] = [copy[index + delta], copy[index]];
    setSteps(copy);
  }

  function setField(key: keyof CommandFields, value: CommandFields[keyof CommandFields]) {
    setFields(previous => ({ ...previous, [key]: value }));
  }

  function setDate(key: 'deadline' | 'startAt' | 'endAt', value: string) {
    try {
      setField(key, value ? zonedToIso(value, timezone) : null);
      setError('');
    } catch (err) { setError(err instanceof Error ? err.message : 'Проверьте дату и время.'); }
  }

  const reviewFields = pending ? fields : proposal.kind === 'COMMAND' ? (proposal.finalData?.fields ?? fields) : {};
  const reviewSteps = pending ? steps : proposal.kind === 'DECOMPOSE' ? (proposal.finalData?.tasks ?? steps) : [];
  const readOnly = proposal.kind === 'COMMAND' && !command;

  return <section className="card" aria-label={proposal.kind === 'DECOMPOSE' ? 'Предложение декомпозиции' : 'Ответ помощника'}>
    <div className="card-header"><h2>{proposal.kind === 'DECOMPOSE' ? 'Декомпозиция цели' : 'Ответ помощника'}</h2>
      {!readOnly && <span>{proposalStatuses[proposal.status]}</span>}</div>
    {proposal.requestText && <p className="muted">{proposal.requestText}</p>}
    {proposal.kind === 'COMMAND' && ('message' in proposal.result
      ? <p>{proposal.result.message}</p>
      : proposal.result.action === 'LIST' && (proposal.result.tasks.length ? <ul className="task-list">
        {proposal.result.tasks.map(task => <li className="task-item" key={task.id}>
          <span>{task.title}</span><span>{priorities[task.priority]}{task.deadline && ` · ${new Date(task.deadline).toLocaleString('ru-RU', { timeZone: timezone })}`}</span>
        </li>)}</ul> : <p className="empty">Активных задач нет.</p>))}
    {command && <fieldset disabled={!pending || action !== null}>
      <legend>{command.action === 'CREATE' ? 'Создание' : 'Изменение'} {command.kind === 'TASK' ? 'задачи' : 'личного события'}
        {command.targetId && command.kind === 'TASK' && ` «${tasks?.find(task => task.id === command.targetId)?.title ?? 'Задача'}»`}</legend>
      <div className="schedule-window">
        {(command.action === 'CREATE' || 'title' in reviewFields) && <label className="field">Название
          <input maxLength={200} value={reviewFields.title ?? ''} onChange={e => setField('title', e.target.value)} /></label>}
        {(command.action === 'CREATE' || 'description' in reviewFields) && <label className="field">Описание
          <textarea rows={2} maxLength={10000} value={reviewFields.description ?? ''} onChange={e => setField('description', e.target.value)} /></label>}
        {command.kind === 'TASK' && <>
          {(command.action === 'CREATE' || 'priority' in reviewFields) && <label className="field">Приоритет
            <select value={reviewFields.priority ?? 'MEDIUM'} onChange={e => setField('priority', e.target.value as TaskPriority)}>
              {Object.entries(priorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>}
          {'status' in reviewFields && <label className="field">Статус
            <select value={reviewFields.status} onChange={e => setField('status', e.target.value as TaskStatus)}>
              {Object.entries(statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>}
          {(command.action === 'CREATE' || 'durationMinutes' in reviewFields) && <label className="field">Длительность, мин.
            <input type="number" min={1} value={reviewFields.durationMinutes ?? ''} onChange={e => setField('durationMinutes', e.target.value ? Number(e.target.value) : null)} /></label>}
          {(command.action === 'CREATE' || 'categoryId' in reviewFields) && <label className="field">Категория
            <select value={reviewFields.categoryId ?? ''} onChange={e => setField('categoryId', e.target.value || null)}><option value="">Без категории</option>
              {categories?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
          {(command.action === 'CREATE' || 'goalId' in reviewFields) && <label className="field">Цель
            <select value={reviewFields.goalId ?? ''} onChange={e => setField('goalId', e.target.value || null)}><option value="">Без цели</option>
              {goals?.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>}
        </>}
        {(['deadline', 'startAt', 'endAt'] as const).filter(key => key in reviewFields || (command.action === 'CREATE' &&
          (command.kind === 'TASK' ? key === 'deadline' : key !== 'deadline'))).map(key => (
          <label className="field" key={key}>{{ deadline: 'Дедлайн', startAt: 'Начало', endAt: 'Конец' }[key]}
            <input type="datetime-local" value={reviewFields[key] ? isoToZonedInput(reviewFields[key]!, timezone) : ''}
              onChange={e => setDate(key, e.target.value)} /></label>))}
      </div>
    </fieldset>}
    {proposal.kind === 'DECOMPOSE' && <fieldset disabled={!pending || action !== null}>
      {proposal.result.comment && <p>{proposal.result.comment}</p>}
      <ol className="assistant-steps">{reviewSteps.map((step, index) => <li key={index}>
        <label className="field">Название задачи<input maxLength={200} value={step.title} onChange={e => editStep(index, { title: e.target.value })} /></label>
        <label className="field">Описание<textarea rows={2} maxLength={1000} value={step.description} onChange={e => editStep(index, { description: e.target.value })} /></label>
        <div className="schedule-window"><label className="field">Приоритет<select value={step.priority} onChange={e => editStep(index, { priority: e.target.value as TaskPriority })}>
          {Object.entries(priorities).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label><label className="field">Длительность, мин.<input type="number" min={1} max={1440} value={step.durationMinutes || ''}
          onChange={e => editStep(index, { durationMinutes: Number(e.target.value) })} /></label></div>
        {pending && <div className="schedule-buttons">
          <button type="button" className="btn btn-small" disabled={index === 0} onClick={() => moveStep(index, -1)}>Выше</button>
          <button type="button" className="btn btn-small" disabled={index === steps.length - 1} onClick={() => moveStep(index, 1)}>Ниже</button>
          <button type="button" className="btn btn-small" onClick={() => setSteps(steps.filter((_, i) => i !== index))}>Убрать задачу</button>
        </div>}
      </li>)}</ol>
      {pending && <button className="btn btn-small" type="button" disabled={steps.length >= 20} onClick={() => setSteps([...steps,
        { title: '', description: '', order: steps.length + 1, priority: 'MEDIUM', durationMinutes: 30 }])}>Добавить задачу</button>}
    </fieldset>}
    {pending && <div className="schedule-buttons">
      <button type="button" className="btn btn-primary" disabled={action !== null} onClick={() => void decide('apply')}>Подтвердить изменения</button>
      <button type="button" className="btn" disabled={action !== null} onClick={() => void decide('reject')}>Отклонить</button>
    </div>}
    {action && <p className="muted" role="status">Сохраняем решение…</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>;
}
