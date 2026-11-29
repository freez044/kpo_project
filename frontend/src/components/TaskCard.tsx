import type { Task } from '../api/types';
import { formatDayMonth, formatTime } from '../lib/dates';
import { PRIORITY_LABEL, SECTION_LABEL, taskCategoryName, taskSection } from '../tasks/helpers';
import { useTasks } from '../tasks/TasksContext';
import './TaskCard.css';

interface Props {
  task: Task;
  timezone: string;
  /** true — «15 октября, 18:00», false — «до 18:00» (для блоков «Сегодня» и «Завтра») */
  showDate: boolean;
  busy?: boolean;
  /** Нажатие на кружок: выполнить задачу или вернуть выполненную в работу. */
  onToggle?: () => void;
  onEdit?: () => void;
}

function deadlineText(task: Task, tz: string, showDate: boolean): string {
  if (!task.deadline) return 'Без срока';
  const time = formatTime(task.deadline, tz);
  return showDate ? `${formatDayMonth(task.deadline, tz)}, ${time}` : `до ${time}`;
}

/**
 * Карточка делится диагональю на две части с плавным переходом:
 * слева цвет раздела (синий — учебная, жёлтый — моя), справа цвет важности.
 * Цвета продублированы подписями, чтобы смысл не зависел только от цвета.
 */
export default function TaskCard({ task, timezone, showDate, busy, onToggle, onEdit }: Props) {
  const done = task.status === 'DONE';
  const { categoryNames } = useTasks();
  const section = taskSection(task, categoryNames);
  const classes = [
    'task-card',
    section === 'STUDY' ? 'sec-study' : 'sec-personal',
    `prio-${task.priority.toLowerCase()}`,
    done ? 'is-done' : '',
  ].join(' ');

  return (
    <li className={classes}>
      {onToggle && (
        <button
          className={done ? 'task-check checked' : 'task-check'}
          title={done ? 'Вернуть в работу' : 'Отметить выполненной'}
          aria-label={`${done ? 'Вернуть в работу' : 'Выполнить'}: ${task.title}`}
          disabled={busy}
          onClick={onToggle}
        />
      )}
      <div className="task-card-body">
        <span className="task-card-title">{task.title}</span>
        <span className="task-card-meta">
          <span>{taskCategoryName(task, categoryNames) ?? SECTION_LABEL[section]}{task.source === 'ORIOKS' ? ' · ОРИОКС' : ''}</span>
          <span className={task.isOverdue ? 'overdue' : undefined}>
            {PRIORITY_LABEL[task.priority]} · {task.isOverdue ? 'просрочено, ' : ''}
            {task.orioks?.deadlineSource === 'WEEK_ESTIMATE' ? 'оценка по учебной неделе: ' : task.orioks?.deadlineSource === 'SCHEDULE_DAY_ESTIMATE' ? 'оценка до конца дня: ' : ''}{deadlineText(task, timezone, showDate)}
          </span>
        </span>
        {task.orioks?.reason && <span className="task-card-meta">{task.orioks.reason}</span>}
        {onEdit && <button type="button" className="task-edit" onClick={onEdit}>Изменить</button>}
      </div>
    </li>
  );
}
