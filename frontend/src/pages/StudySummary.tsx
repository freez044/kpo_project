import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { PLANNER_CHANGED } from '../api/client';
import { getCalendar } from '../api/schedule';
import { formatTime, todayKey } from '../lib/dates';
import type { StudyState } from '../lib/useStudyLoad';
import { StudyDialog, StudyNotice, studyDate } from './StudyList';
import { studyWeek, type StudyItem } from '../lib/studyLoad';
import { calendarRows, calendarWeek } from '../lib/schedule';
import type { CalendarRow } from '../lib/schedule';

export function TodayPlan({ timezone }: { timezone: string }) {
  const today = todayKey(timezone);
  const day = calendarWeek(today, timezone).find(item => item.day === today)!;
  const [entries, setEntries] = useState<CalendarRow[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    const load = () => void getCalendar(day.start, day.end).then(value => {
      if (active) { setEntries(calendarRows(value)); setError(''); }
    }).catch(err => { if (active) setError(err instanceof Error ? err.message : 'Не удалось загрузить план.'); });
    load();
    window.addEventListener(PLANNER_CHANGED, load);
    return () => { active = false; window.removeEventListener(PLANNER_CHANGED, load); };
  }, [day.start, day.end]);
  return <section className="card">
    <div className="card-header"><h2>План на сегодня</h2><Link className="btn btn-small" to="/calendar?view=day">Открыть день</Link></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {entries?.length ? <ul className="task-list">{entries.map(item => <li key={`${item.kind}:${item.id}`} className="attachment-row">
      <span>{item.title}</span><span className="muted">{formatTime(item.startAt, timezone)} – {formatTime(item.endAt, timezone)}</span>
    </li>)}</ul> : !error && <p className="empty">{entries ? 'На сегодня нет событий и интервалов.' : 'Загружаем календарь…'}</p>}
  </section>;
}

function countLabel(count: number, forms: [string, string, string]) {
  const mod = count % 10;
  const index = count % 100 >= 11 && count % 100 <= 14 ? 2 : mod === 1 ? 0 : mod >= 2 && mod <= 4 ? 1 : 2;
  return count + ' ' + forms[index];
}

function WeekSummary({ title, week }: { title: string; week: StudyState['summary']['current'] }) {
  return <div className="study-week">
    <strong>{title}</strong>
    <span className="study-level">{week.level}</span>
    <span>Заданий — {week.due.length} · Важных — {week.important}</span>
    <span>{countLabel(week.points, ['балл', 'балла', 'баллов'])}</span>
  </div>;
}

export default function StudySummary({ timezone, state, weekStart, weekLabel }: {
  timezone: string; state: StudyState; weekStart: string; weekLabel: string;
}) {
  const { current, next, overdue, unknown, busy, close, dated } = state.summary;
  const [selected, setSelected] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const fallback = overdue[0]?.task ?? state.summary.undated[0];
  const due = studyWeek(dated, weekStart);
  const display = (title: string, items: StudyItem[]) => items.length > 0 && <div>
    <h3>{title} · {items.length}</h3>
    <ul className="task-list">{items.slice(0, 3).map(item =>
      <li key={item.task.id}><button className={'study-row study-' + item.stage} type="button" onClick={() => setSelected(item.task.id)}>
        <span>{item.task.title}</span><span>{studyDate(item.date, timezone)}</span>
      </button></li>)}
    </ul>
    {items.length > 3 && <small>Ещё {items.length - 3} в полном списке</small>}
  </div>;

  return <>
    <section className="card study-summary">
      <h2>Учебная нагрузка</h2>
      <StudyNotice state={state} />
      <div className="study-weeks">
        <WeekSummary title="Текущая неделя" week={current} />
        <WeekSummary title="Следующая неделя" week={next} />
      </div>
      <div className="study-totals">
        <strong className={overdue.length ? 'study-debt' : ''}>Просрочено — {overdue.length}</strong>
        <span>Без срока — {unknown}</span>
      </div>
      {close.length > 0 && <div className="study-warning">
        <strong>Повышенная нагрузка</strong>
        <p>{countLabel(close.length, ['задание', 'задания', 'заданий'])} за 24 часа, начиная с {studyDate(close[0].date, timezone)}. Начните подготовку заранее.</p>
      </div>}
      {busy && <div className="study-warning">
        <strong>Сдачи на одном занятии</strong>
        <p>{busy[0].discipline} · {studyDate(busy[0].date, timezone)}. Может понадобиться сдать {countLabel(busy.length, ['лабораторную', 'лабораторные', 'лабораторных'])}.</p>
      </div>}
      <strong className="study-period">Сроки за неделю · {weekLabel}</strong>
      {!due.length && !state.loading && !state.error && <span className="muted">На эту неделю сдач нет.</span>}
      {display('Просрочено', due.filter(item => item.stage === 'overdue'))}
      {display('По плану', due.filter(item => item.stage === 'planned'))}
      {display('Ещё можно сдать без снижения', due.filter(item => item.stage === 'grace'))}
      {due.some(item => item.task.source === 'ORIOKS') && <small>Расчётные даты и условия сдачи уточняйте у преподавателя.</small>}
      {!state.loading && !state.summary.upcoming.length && dismissed !== (fallback?.id ?? 'empty') && <div className="study-advice">
        <strong>Что можно сделать сейчас</strong>
        <p>{overdue.length ? 'Разберите долги, начиная с «' + overdue[0].task.title + '».' :
          unknown ? 'Уточните срок сдачи «' + state.summary.undated[0].title + '» у преподавателя.' :
          'Проверьте новые задания в ОРИОКС или добавьте учебную задачу со сроком сдачи.'}</p>
        <div className="study-actions">
          {fallback ? <button type="button" className="btn btn-small" onClick={() => setSelected(fallback.id)}>Открыть задание</button>
            : <Link className="btn btn-small" to="/orioks">Перейти в ОРИОКС</Link>}
          <button type="button" className="btn btn-small" onClick={() => setDismissed(fallback?.id ?? 'empty')}>Отклонить</button>
        </div>
      </div>}
      <Link className="btn btn-small" to="/tasks?section=study&view=load">Посмотреть все учебные задания</Link>
    </section>
    <StudyDialog id={selected} state={state} timezone={timezone} close={() => setSelected(null)} />
  </>;
}
