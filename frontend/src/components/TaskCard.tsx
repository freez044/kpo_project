import type { Task } from '../api/types';
import { formatDayMonth, formatTime } from '../lib/dates';
import { PRIORITY_LABEL, SECTION_LABEL, taskSection } from '../tasks/helpers';
import './TaskCard.css';
import { Link } from 'react-router-dom';
import { useCategories } from '../categories/CategoriesContext';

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
 * Категория отмечена боковой линией, приоритет — точкой и подписью.
 */
export function TaskCardContent({ task, timezone, showDate, busy, onToggle, onEdit, categoryNames = {}, categoryColors = {}, readOnly = true }: Props & { categoryNames?: Readonly<Record<string,string>>; categoryColors?: Readonly<Record<string,string | null>>; readOnly?: boolean }) {
  const color = task.categoryId ? categoryColors[task.categoryId] : task.categoryColor;
  const done = task.status === 'DONE';
  const section = taskSection(task);
  const classes = [
    'task-card',
    section === 'STUDY' ? 'sec-study' : 'sec-personal',
    `prio-${task.priority.toLowerCase()}`,
    done ? 'is-done' : '',
  ].join(' ');

  return (
    <li className={classes} style={color ? { borderLeftColor: color } : undefined}>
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
        <>{readOnly ? <span className="task-card-title">{task.title}</span> : <Link className="task-card-title" to={`/tasks/${task.id}`}>{task.title}</Link>}</>
        <span className="task-card-meta">
          <span>{(task.categoryId && categoryNames[task.categoryId]) || task.category || SECTION_LABEL[section]}{task.source === 'ORIOKS' ? ' · ОРИОКС' : ''}</span>
          <span className={task.isOverdue ? 'overdue' : undefined}>
            <span className="task-priority">{PRIORITY_LABEL[task.priority]}</span> · {task.isOverdue ? 'просрочено, ' : ''}
            {task.orioks?.deadlineSource === 'WEEK_ESTIMATE' ? 'оценка по учебной неделе: ' : task.orioks?.deadlineSource === 'SCHEDULE_DAY_ESTIMATE' ? 'оценка до конца дня: ' : ''}{deadlineText(task, timezone, showDate)}
          </span>
        </span>
        {task.orioks && <div className="task-card-meta orioks-task-summary">
          <span>Плановая сдача: {task.orioks.plannedDueAt ? `${formatDayMonth(task.orioks.plannedDueAt, timezone)}, ${formatTime(task.orioks.plannedDueAt, timezone)}` : 'Не определена'}</span>
          <span>Без снижения до: {deadlineText(task, timezone, true)}</span>
          <strong>{({ BEFORE_FIRST: 'До плановой сдачи', GRACE: 'Можно сдать без снижения баллов', PENALTY: 'Расчётный срок без снижения прошёл', FINISHED: 'Работа с задачей завершена', UNKNOWN: 'Срок требует уточнения' } as Record<string, string>)[task.orioks.stage || 'UNKNOWN']}</strong>
          {task.orioks.deadlineSource === 'MANUAL' && <span>Срок уточнён вручную</span>}
        </div>}
        {task.orioks?.reason && <span className="task-card-meta">{task.orioks.reason}</span>}
        {onEdit && <button type="button" className="task-edit" onClick={onEdit}>Изменить</button>}
      </div>
    </li>
  );
}

export default function TaskCard(props: Props) {
  const { categories } = useCategories();
  return <TaskCardContent {...props} readOnly={false}
    categoryNames={Object.fromEntries(categories.map(item => [item.id,item.name]))}
    categoryColors={Object.fromEntries(categories.map(item => [item.id,item.color]))} />;
}
