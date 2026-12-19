import { useState } from 'react';
import { Link } from 'react-router-dom';
import Modal from '../components/Modal';
import NewTaskModal from '../components/NewTaskModal';
import { formatDayMonth, formatTime } from '../lib/dates';
import { useStudyLoad, type StudyState } from '../lib/useStudyLoad';
import { useTasks } from '../tasks/TasksContext';
import { PRIORITY_LABEL, taskSection } from '../tasks/helpers';
import './StudyLoad.css';

export function studyDate(date: string, timezone: string) {
  return formatDayMonth(date, timezone) + ', ' + formatTime(date, timezone);
}

export function StudyNotice({ state }: { state: StudyState }) {
  if (state.error) return <p className="form-error" role="alert">
    Данные неполные. {state.error} <button type="button" className="btn btn-small" onClick={state.retry}>Повторить</button>
  </p>;
  return state.loading ? <p className="muted" role="status">Загружаем задания ОРИОКС…</p> : null;
}

export function StudyDialog({ id, state, timezone, close }: {
  id: string | null; state: StudyState; timezone: string; close: () => void;
}) {
  const { tasks, categoryNames } = useTasks();
  if (!id) return null;
  const task = tasks?.find(t => t.id === id);
  if (task) return <NewTaskModal open title="Редактирование задачи" timezone={timezone} task={task}
    defaults={{ section: taskSection(task, categoryNames), priority: task.priority, deadline: '' }} onClose={close} />;
  const { dated, undated } = state.summary;
  const entry = dated.find(item => item.task.id === id);
  const assignment = entry?.task ?? undated.find(t => t.id === id);
  if (!assignment) return null;
  return <Modal open title="Задание ОРИОКС" onClose={close}>
    <strong>{assignment.title}</strong>
    <p>{assignment.description} · {entry ? studyDate(entry.date, timezone) : 'Срок неизвестен'}</p>
    <p>Задание ещё не добавлено в планировщик. Импорт доступен в разделе ОРИОКС.</p>
    <Link className="btn btn-primary" to="/orioks">Перейти в ОРИОКС</Link>
  </Modal>;
}

export default function StudyList({ timezone }: { timezone: string }) {
  const state = useStudyLoad(timezone);
  const { tasks, loadError, reload } = useTasks();
  const [orioksOnly, setOrioksOnly] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const entries = [
    ...state.summary.dated,
    ...state.summary.undated.map(task => ({ task, date: null, stage: 'unknown' })),
  ].filter(({ task }) => !orioksOnly || task.source === 'ORIOKS');

  return <section className="card study-list">
    <div className="card-header">
      <h1>Невыполненные учебные задания</h1>
      <Link className="btn btn-small" to="/tasks">Все задачи</Link>
    </div>
    <label><input type="checkbox" checked={orioksOnly} onChange={event => setOrioksOnly(event.target.checked)} /> Только ОРИОКС</label>
    <StudyNotice state={state} />
    {loadError && <p role="alert">{loadError} <button className="btn btn-small" onClick={() => void reload()}>Повторить</button></p>}
    {!tasks && !loadError && <p>Загружаем задачи…</p>}
    {tasks && !entries.length && !state.loading && !state.error && !loadError && <p>Нет открытых заданий.</p>}
    <ul className="task-list">{entries.map(({ task, date, stage }) =>
      <li key={task.id}>
        <button type="button" className={'study-row study-' + stage} onClick={() => setSelected(task.id)}>
          <span><strong>{task.title}</strong>
            <small>{task.source === 'ORIOKS' && 'ОРИОКС · '}
              {task.id.startsWith('assignment:') ? 'Не импортировано' : 'Важность — ' + PRIORITY_LABEL[task.priority].toLowerCase()}
            </small>
          </span>
          <span>{stage === 'overdue' ? 'Просрочено · ' : stage === 'grace' ? 'Без снижения до ' : ''}
            {date ? studyDate(date, timezone) : 'Срок неизвестен'}
          </span>
        </button>
      </li>)}
    </ul>
    <StudyDialog id={selected} state={state} timezone={timezone} close={() => setSelected(null)} />
  </section>;
}
