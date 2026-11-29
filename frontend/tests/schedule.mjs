import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const bundle = await build({
  stdin: {
    contents: `
      export { calendarRows, calendarWeek, entriesForDay, planningWindow } from './src/lib/schedule';
      export { groupTasksByCategory, matchesFilters } from './src/tasks/helpers';
      export { listCategories, createTask, updateTask } from './src/api/tasks';
      export { applySchedule, generateSchedule, getCalendar, listScheduleProposals, rejectSchedule } from './src/api/schedule';
      export { setAccessToken } from './src/api/client';
    `,
    resolveDir: fileURLToPath(new URL('../', import.meta.url)),
  },
  bundle: true,
  platform: 'node',
  format: 'esm',
  write: false,
  define: { 'import.meta.env': '{ "VITE_API_MODE": "real" }' },
});
const app = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].text).toString('base64'));

test('PostgreSQL category filters and analytics use IDs and resolve labels', () => {
  const names = { study: 'Учебная', other: 'Личное' };
  const study = { categoryId: 'study', source: 'MANUAL', status: 'BACKLOG' };
  const personal = { categoryId: 'other', source: 'AI', status: 'BACKLOG' };
  const uncategorized = { categoryId: null, source: 'MANUAL', status: 'BACKLOG' };
  assert.equal(app.matchesFilters(study, 'all', 'STUDY', 'UTC', 'study', names), true);
  assert.equal(app.matchesFilters(personal, 'all', 'all', 'UTC', 'study', names), false);
  assert.equal(app.matchesFilters(uncategorized, 'all', 'all', 'UTC', 'none', names), true);
  assert.deepEqual(app.groupTasksByCategory([study, study, personal, uncategorized], 'postgresql', names), [
    { key: 'study', name: 'Учебная', count: 2 },
    { key: 'other', name: 'Личное', count: 1 },
    { key: null, name: 'Без категории', count: 1 },
  ]);
  assert.deepEqual(app.groupTasksByCategory([{ category: 'Строка SQLite' }], 'local-sqlite', names), [
    { key: 'Строка SQLite', name: 'Строка SQLite', count: 1 },
  ]);
});

test('calendar uses the profile timezone, real intervals and half-open day boundaries', () => {
  const days = app.calendarWeek('2026-03-29', 'Europe/Berlin');
  assert.equal(days[0].start, '2026-03-22T23:00:00.000Z');
  assert.equal(days[6].start, '2026-03-28T23:00:00.000Z');
  assert.equal(days[6].end, '2026-03-29T22:00:00.000Z');

  const rows = app.calendarRows({
    scheduleItems: [{ id: 'task', startAt: '2026-03-28T22:30:00Z', endAt: '2026-03-29T00:30:00Z' }],
    events: [{ id: 'event', startAt: '2026-03-28T22:00:00Z', endAt: '2026-03-28T23:00:00Z' }],
    lessons: [{ id: 'lesson', startAt: '2026-03-29T08:00:00Z', endAt: '2026-03-29T10:00:00Z' }],
  });
  assert.deepEqual(app.entriesForDay(rows, days[5].start, days[5].end).map(({ kind }) => kind), ['event', 'task']);
  assert.deepEqual(app.entriesForDay(rows, days[6].start, days[6].end).map(({ kind }) => kind), ['task', 'lesson']);
});

test('planning period converts local inputs and catches invalid or skipped times', () => {
  assert.deepEqual(app.planningWindow('2026-12-02T09:00', '2026-12-02T12:00', 'Europe/Moscow'), {
    windowFrom: '2026-12-02T06:00:00.000Z',
    windowUntil: '2026-12-02T09:00:00.000Z',
  });
  assert.throws(() => app.planningWindow('2026-03-29T02:30', '2026-03-29T10:00', 'Europe/Berlin'));
  assert.throws(() => app.planningWindow('2026-12-02T12:00', '2026-12-02T09:00', 'UTC'));
  assert.throws(() => app.planningWindow('2026-12-02T12:00', '2027-01-03T09:00', 'UTC'));
});

test('frontend uses the existing authenticated Planner API for tasks, calendar and decisions', async (t) => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    calls.push({ path, ...options });
    return Response.json({});
  });
  app.setAccessToken('synthetic-access-token');
  t.after(() => app.setAccessToken(null));
  const window = {
    windowFrom: '2026-12-02T06:00:00.000Z',
    windowUntil: '2026-12-02T09:00:00.000Z',
  };
  await app.listCategories();
  await app.createTask({ title: 'Task', categoryId: 'category', durationMinutes: 45 });
  await app.updateTask('task', { categoryId: null, durationMinutes: 60 });
  await app.listScheduleProposals();
  await app.generateSchedule(window, 'one-window-key');
  await app.rejectSchedule('draft-1');
  await app.applySchedule('draft-2');
  await app.getCalendar(window.windowFrom, window.windowUntil);

  assert.deepEqual(calls.map(({ method, path }) => [method, path.split('?')[0]]), [
    ['GET', '/api/v1/categories'],
    ['POST', '/api/v1/tasks'],
    ['PATCH', '/api/v1/tasks/task'],
    ['GET', '/api/v1/ai/proposals'],
    ['POST', '/api/v1/ai/schedule-proposals'],
    ['POST', '/api/v1/ai/proposals/draft-1/reject'],
    ['POST', '/api/v1/ai/proposals/draft-2/apply'],
    ['GET', '/api/v1/calendar'],
  ]);
  assert.deepEqual(JSON.parse(calls[1].body), { title: 'Task', categoryId: 'category', durationMinutes: 45 });
  assert.deepEqual(JSON.parse(calls[2].body), { categoryId: null, durationMinutes: 60 });
  assert.deepEqual(JSON.parse(calls[4].body), window);
  assert.equal(calls[4].headers['Idempotency-Key'], 'one-window-key');
  assert.equal(calls[5].body, undefined);
  assert.equal(calls[6].body, undefined);
  assert.ok(calls.every((call) => call.headers.Authorization === 'Bearer synthetic-access-token'));
  assert.equal(new URL(calls[7].path, 'http://localhost').searchParams.get('from'), window.windowFrom);
});
