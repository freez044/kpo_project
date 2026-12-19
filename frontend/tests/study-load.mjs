import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const bundle = await build({ entryPoints: [fileURLToPath(new URL('../src/lib/studyLoad.ts', import.meta.url))], bundle: true, platform: 'node', format: 'esm', write: false });
const { studyLoad } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].text).toString('base64'));
const now = new Date('2026-12-16T10:00:00+03:00');
const lab = (id, planned, deadline, extra = {}) => ({ id, title: `Базы данных — ЛР.${id}`, description: 'Лабораторная работа', priority: 'MEDIUM', source: 'ORIOKS', status: 'PLANNED', deadline, orioks: { discipline: 'Базы данных', plannedDueAt: planned }, ...extra });
const zone = 'Europe/Moscow';
const fri = '2026-12-18T16:00:00+03:00';
const mon = '2026-12-21T12:00:00+03:00';
const past = '2026-12-11T12:00:00+03:00';
const assignment = (id, deadline = fri, extra = {}) => ({
  id, source: 'MANUAL', category: 'Учебная', status: 'BACKLOG', priority: 'MEDIUM',
  title: 'Отчёт ' + id, description: '', deadline, ...extra,
});
const load = (tasks, options) => studyLoad(tasks, zone, now, options);
const ids = items => items.map(item => item.task.id);

test('one date per task, including grace, debts and unknown deadlines', () => {
  const result = load([
    lab('1', fri, mon), lab('2', past, fri), lab('3', past, past),
    lab('4', fri, mon, { status: 'DONE' }), lab('5', null, null),
  ]);
  assert.deepEqual(ids(result.planned), ['1']);
  assert.deepEqual(ids(result.grace), ['2']);
  assert.deepEqual(ids(result.overdue), ['3']);
  assert.equal(result.unknown, 1);
  assert.equal(result.next.points, 0);
  assert.equal(result.busy.length, 2);
});

test('profile timezone determines Monday, missing final date is not guessed', () => {
  const tasks = [lab('1', '2026-12-20T23:30:00Z', null), lab('2', past, null)];
  assert.deepEqual(ids(load(tasks).next.due), ['1']);
  assert.equal(load(tasks).unknown, 1);
  assert.deepEqual(ids(studyLoad(tasks, 'UTC', now).current.due), ['1']);
});

test('all ORIOKS event types are counted, labs alone trigger same-class warning', () => {
  const result = load(['Контрольная', 'Домашнее задание', 'Доклад'].map(title =>
    lab(title, null, fri, { title, description: '' })));
  assert.equal(result.current.points, 6);
  assert.equal(result.busy, undefined);
});

test('explicit study categories, legacy section and category dictionary agree with task filters', () => {
  const tasks = [' УчЕбНаЯ ', 'Учёба', 'Учеба', 'Дом', null].map((category, i) => assignment(String(i), fri, { category }));
  tasks.push(assignment('5', fri, { category: null, section: 'STUDY' }),
    assignment('6', fri, { categoryId: 'math', category: null }),
    assignment('7', fri, { categoryId: 'home' }),
    assignment('8', fri, { category: null, section: 'PERSONAL', title: 'Лабораторная работа' }));
  assert.deepEqual(ids(load(tasks, { categories: { math: 'Учебная', home: 'Дом' } }).dated), ['0', '1', '2', '5', '6']);
});

test('closed and cancelled tasks never contribute, in-progress and on-hold work still counts', () => {
  const tasks = ['DONE', 'CANCELLED', 'IN_PROGRESS', 'IN_HOLD'].map(status => assignment(status, fri, { status }));
  assert.deepEqual(ids(load(tasks).dated).sort(), ['IN_HOLD', 'IN_PROGRESS']);
  assert.equal(load(tasks).recommendation, null);
});

test('unimported assignments count once and linked rows never override user data', () => {
  const row = { id: 'a', taskId: null, discipline: 'КПО', title: 'Отчёт', controlType: 'ДЗ', deadline: fri };
  const assignments = [row, { ...row, id: 'b', taskId: 'b' }, { ...row, id: 'c', taskId: 'c' }];
  const result = load([lab('b', mon, null, { priority: 'URGENT' }), lab('c', fri, mon, { status: 'CANCELLED' })], { assignments });
  assert.equal(result.current.points, 2);
  assert.equal(result.next.points, 4);
  assert.deepEqual(ids(result.dated), ['assignment:a', 'b']);
});

test('deadline alone works, invalid dates and missing dates stay separate', () => {
  const result = load([lab('1', null, fri), lab('2', 'invalid', past), lab('3', null, 'invalid'),
    assignment('4', null, { plannedDate: '2026-12-17' }), lab('5', fri, null)]);
  assert.deepEqual(ids(result.planned), ['1', '5']);
  assert.deepEqual(ids(result.overdue), ['2']);
  assert.equal(result.unknown, 2);
});

test('transition occurs only after the exact due instant', () => {
  const tasks = [lab('1', now.toISOString(), fri), assignment('2', now.toISOString())];
  assert.equal(load(tasks).planned.length, 2);
  const later = studyLoad(tasks, zone, new Date(+now + 1));
  assert.deepEqual(ids(later.grace), ['1']);
  assert.deepEqual(ids(later.overdue), ['2']);
});

test('earlier manual deadline wins even when server overdue flag is stale', () => {
  assert.deepEqual(ids(load([lab('1', fri, past, { isOverdue: false })]).overdue), ['1']);
  assert.equal(load([lab('2', mon, fri)]).current.points, 2);
});

for (const [points, priorities, level] of [
  [0, [], 'Нет заданий'], [1, ['LOW'], 'Низкая'], [5, ['URGENT', 'LOW'], 'Низкая'],
  [6, ['HIGH', 'HIGH'], 'Средняя'], [7, ['MEDIUM', 'MEDIUM', 'HIGH'], 'Средняя'],
  [10, ['HIGH', 'HIGH', 'URGENT'], 'Средняя'], [11, ['HIGH', 'URGENT', 'URGENT'], 'Высокая'],
]) {
  test('weekly score ' + points + ' — ' + level, () => {
    const tasks = priorities.map((priority, i) => assignment(String(i), fri, { priority, durationMinutes: 1000 }));
    const result = load([...tasks, assignment('debt', past), assignment('unknown', null)]);
    assert.equal(result.current.points, points);
    assert.equal(result.current.level, level);
    assert.equal(result.current.important, priorities.filter(p => ['HIGH', 'URGENT'].includes(p)).length);
  });
}

test('rolling window spans Sunday to Monday, includes exactly 24h and all matching tasks', () => {
  const result = load([assignment('early', fri), assignment('1', '2026-12-20T12:00:00+03:00'),
    assignment('2', '2026-12-20T15:00:00+03:00'), lab('3', mon, null), assignment('4', mon)]);
  assert.deepEqual(ids(result.close), ['1', '2', '3', '4']);
  assert.equal(result.busy, undefined);
});

test('24 hours plus one millisecond, adjacent pairs and past deadlines are insufficient', () => {
  const tasks = [assignment('1', '2026-12-20T12:00:00+03:00'), assignment('2', '2026-12-20T18:00:00+03:00'),
    assignment('3', new Date(Date.parse(mon) + 1).toISOString()), ...[4, 5, 6].map(id => assignment(String(id), past))];
  assert.equal(load(tasks).close.length, 0);
});

test('matching labs use instant and discipline, not the timestamp string', () => {
  const tasks = [lab('1', fri, mon), lab('2', '2026-12-18T13:00:00Z', null),
    lab('3', fri, mon, { orioks: { discipline: 'КПО', plannedDueAt: fri } })];
  assert.deepEqual(ids(load(tasks).busy), ['1', '2']);
});

test('heavier following week uses score, nearest day, priority then time without mutations', () => {
  const tasks = [assignment('1', now.toISOString()), assignment('2', mon),
    assignment('3', '2026-12-21T13:00:00+03:00', { priority: 'HIGH' }),
    assignment('4', '2026-12-22T13:00:00+03:00', { priority: 'URGENT' })];
  const initial = structuredClone(tasks);
  const advice = load(tasks).recommendation;
  assert.equal(advice.item.task.id, '3');
  assert.equal(advice.heavier, true);
  assert.deepEqual(tasks, initial);
});

test('no imminent work permits an early start even beyond the next week', () => {
  const future = assignment('1', '2027-01-01T10:00:00Z');
  assert.equal(load([future]).recommendation.item.task.id, '1');
  assert.equal(load([future, assignment('2', past)]).recommendation.item.task.id, '1');
});

test('no labs this week suggests the nearest lab even beyond next week with other work due today', () => {
  const tasks = [assignment('today', now.toISOString()), lab('later', '2027-01-08T10:00:00Z', null),
    lab('paused', mon, null, { status: 'IN_HOLD' }), lab('first', '2027-01-01T10:00:00Z', null)];
  assert.equal(load(tasks).recommendation.item.task.id, 'first');
});

test('started labs still count but only unstarted labs are recommended', () => {
  const started = lab('1', mon, null, { status: 'IN_PROGRESS' });
  assert.equal(load([started]).recommendation, null);
  assert.equal(load([started]).next.due.length, 1);
  assert.equal(load([started, lab('2', '2027-01-08T10:00:00Z', null)]).recommendation.item.task.id, '2');
});

test('no advice for equal weeks with imminent work, or no future tasks', () => {
  assert.equal(load([assignment('1', now.toISOString()), assignment('2', mon)]).recommendation, null);
  assert.equal(load([]).recommendation, null);
});

test('chronological list uses planned dates, then deadline for grace', () => {
  const result = load([lab('3', past, mon), lab('2', fri, mon), assignment('1', past)]);
  assert.deepEqual(ids(result.dated), ['1', '2', '3']);
});
