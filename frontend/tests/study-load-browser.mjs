import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { preview } from 'vite';

// Use a production build with VITE_API_MODE=real. All API responses are synthetic.
const { chromium } = createRequire(import.meta.url)('playwright-core');
const server = await preview({ preview: { host: '127.0.0.1', port: 0, open: false } });
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
const page = await browser.newPage({ serviceWorkers: 'block', viewport: { width: 1280, height: 900 } });
page.setDefaultTimeout(7000);
await page.clock.setFixedTime(new Date('2026-12-16T07:00:00Z'));

const task = (id, title, deadline, extra) => ({
  id, title, deadline, description: '', priority: 'MEDIUM', status: 'BACKLOG',
  source: 'MANUAL', categoryId: 'study', ...extra,
});
const data = {
  '/auth/refresh': { user: { id: 'student', timezone: 'Europe/Moscow', firstName: 'Иван', lastName: 'Иванов' }, accessToken: 'test' },
  '/health': { accountsStorage: 'postgresql' },
  '/tasks': [
    task('debt', 'Прошлый отчёт', '2026-12-15T13:00:00Z'),
    task('lab', 'КПО — ЛР № 4', '2026-12-25T13:00:00Z', {
      source: 'ORIOKS', orioks: { discipline: 'КПО', plannedDueAt: '2026-12-20T13:00:00Z' },
    }),
    task('exam', 'Контрольная по математике', '2026-12-21T07:00:00Z', { priority: 'URGENT' }),
    task('private', 'Дом', '2026-12-20T13:00:00Z', { categoryId: null }),
  ],
  '/assignments': [
    { id: '1', taskId: 'lab', title: 'Дубликат', discipline: 'КПО', deadline: '2026-12-25T13:00:00Z' },
    { id: '2', taskId: null, title: 'Доклад', discipline: 'Базы данных', deadline: '2026-12-21T10:00:00Z' },
    { id: '3', taskId: null, title: 'Эссе', discipline: 'История', deadline: null },
  ],
  '/goals': [], '/categories': [{ id: 'study', name: 'Учебная' }],
  '/calendar': { lessons: [], events: [], scheduleItems: [] },
  '/orioks/planning': {}, '/offline-snapshot': {}, '/tasks/exam': { files: [] },
};
const writes = [];
const errors = [];
page.on('pageerror', err => errors.push(err.message));
await page.route('**/*', route => {
  const request = route.request();
  const url = new URL(request.url());
  if (url.hostname !== '127.0.0.1') return route.abort();
  if (!url.pathname.startsWith('/api/v1/')) return route.continue();
  const path = url.pathname.slice('/api/v1'.length);
  if (path !== '/auth/refresh' && request.method() !== 'GET') writes.push(path);
  return route.fulfill({ json: data[path] ?? {} });
});

try {
  await page.goto('http://127.0.0.1:' + server.httpServer.address().port);
  const summary = page.locator('.study-summary');
  await summary.getByText('Повышенная нагрузка').waitFor();
  assert.match(await summary.innerText(), /Просрочено — 1/);
  assert.match(await summary.innerText(), /Без срока — 1/);
  assert.deepEqual(await summary.locator('.study-level').allTextContents(), ['Низкая', 'Средняя']);
  assert.deepEqual(await page.locator('.load-count').allTextContents(), ['', '1', '', '', '', '', '1']);
  assert.equal(await summary.locator('.study-overdue').count(), 1);
  await page.getByLabel('Только учёба').uncheck();
  assert.equal(await page.locator('.load-count').last().textContent(), '1');
  await page.getByLabel('Только учёба').check();
  await page.getByRole('button', { name: 'Следующая неделя' }).click();
  assert.equal(await summary.locator('.study-row').count(), 2);
  assert.equal(await page.locator('.load-count').first().textContent(), '2');
  assert.equal(await summary.getByText('Можно начать заранее').count(), 0);
  await summary.getByText('Контрольная по математике').click();
  assert.equal(await page.locator('#task-title').inputValue(), 'Контрольная по математике');
  await page.setViewportSize({ width: 360, height: 640 });
  assert.ok(await page.locator('.modal').evaluate(el => el.clientHeight <= innerHeight));
  await page.locator('.modal-close').click();
  assert.equal(await page.locator('.study-advice').count(), 0);
  await page.getByRole('button', { name: 'Текущая неделя' }).click();
  assert.equal(await page.locator('.study-advice').count(), 0);
  await page.setViewportSize({ width: 360, height: 800 });
  assert.ok(await summary.evaluate(el => el.scrollWidth <= el.clientWidth));
  await summary.getByRole('link', { name: 'Посмотреть все учебные задания' }).click();
  const list = page.locator('.study-list');
  await list.getByText('История — Эссе').waitFor();
  assert.equal(await list.locator('.study-row').count(), 5);
  assert.match(await list.locator('.study-row').first().innerText(), /Просрочено/);
  await list.getByLabel('Только ОРИОКС').check();
  assert.equal(await list.locator('.study-row').count(), 3);
  assert.ok(await list.evaluate(el => el.scrollWidth <= el.clientWidth));
  await list.getByText('Базы данных — Доклад').click();
  await page.getByText('Задание ОРИОКС').waitFor();
  data['/tasks'] = [task('future', 'КПО — ЛР № 7', '2027-01-08T10:00:00Z', { source: 'ORIOKS' })];
  data['/assignments'] = [];
  await page.goto('http://127.0.0.1:' + server.httpServer.address().port);
  await summary.getByText('На эту неделю сдач нет.').waitFor();
  assert.deepEqual(await summary.locator('.study-level').allTextContents(), ['Нет заданий', 'Нет заданий']);
  assert.equal(await summary.locator('.study-advice').count(), 0);
  data['/tasks'] = [];
  await page.reload();
  await summary.getByText('Что можно сделать сейчас').waitFor();
  await summary.getByText('Отклонить').click();
  assert.equal(await summary.locator('.study-advice').count(), 0);
  data['/tasks'] = ['КПО', 'Базы данных'].map((discipline, i) =>
    task('demo' + i, discipline + ' — ЛР (демо)', '2026-12-20T13:00:00Z', {
      source: 'ORIOKS', orioks: { discipline, plannedDueAt: '2026-12-15T09:00:00Z' },
    }));
  await page.reload();
  await summary.getByText('Ещё можно сдать без снижения · 2').waitFor();
  assert.equal(await summary.locator('.study-grace').count(), 2);
  assert.equal(await summary.getByText('Как считается нагрузка').count(), 0);
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  console.log('Study load: weekly navigation, summary, mobile list and ORIOKS passed.');
} finally {
  await browser.close();
  await server.close();
}
