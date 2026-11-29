import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import { setTimeout } from 'node:timers/promises';

function loopback(name) {
  const value = process.env[name];
  if (!value || !['127.0.0.1', 'localhost'].includes(new URL(value).hostname)) {
    throw new Error(`${name} must point at the disposable test stack on loopback.`);
  }
  return new URL(value).origin;
}

const ui = loopback('PLANNER_TEST_UI_URL');
const ai = loopback('PLANNER_TEST_AI_URL');
const health = await (await fetch(ai + '/health')).json();
assert.equal(health.mode, 'mock', 'This browser test only runs with the mock service.');
assert.equal(health.ready, true);
const { chromium } = createRequire(import.meta.url)('playwright-core');
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
const context = await browser.newContext({ timezoneId: 'Asia/Tokyo', viewport: { width: 1280, height: 860 } });
const page = await context.newPage();
page.setDefaultTimeout(12_000);
const api = '/api/v1';
const password = 'test-only-passphrase';
const suffix = randomUUID();
const day = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
const start = `${day}T00:00:00.000Z`;
const end = `${day}T03:00:00.000Z`;
const calendarPath = '/calendar?' + new URLSearchParams({ from: start, to: end });
const generatePath = '/ai/schedule-proposals';

function account(label) {
  return { email: `${label}-${suffix}@example.org`, password, firstName: 'Schedule', lastName: 'Test', timezone: 'Asia/Tokyo' };
}

async function request(path, { method = 'GET', token, body, status = 200 } = {}) {
  const headers = new Headers();
  if (token) headers.set('Authorization', 'Bearer ' + token);
  if (body !== undefined) headers.set('Content-Type', 'application/json');
  const response = await fetch(ui + api + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  assert.equal(response.status, status, `${method} ${path}`);
  return response.status === 204 ? null : await response.json();
}

async function waitForDrafts(token, predicate) {
  const deadline = Date.now() + 12_000;
  while (Date.now() < deadline) {
    const drafts = await request('/ai/proposals', { token });
    if (predicate(drafts)) return;
    await setTimeout(150);
  }
  assert.fail('Expected automatic drafts were not persisted.');
}

async function createTask(title, { category, duration } = {}) {
  await page.getByRole('button', { name: '+ Новая задача', exact: true }).click();
  const dialog = page.locator('.modal');
  await dialog.getByLabel('Название', { exact: true }).fill(title);
  if (category) await dialog.getByLabel('Категория', { exact: true }).selectOption(category);
  if (duration) await dialog.getByLabel('Длительность, минуты').fill(String(duration));
  await dialog.getByRole('button', { name: 'Добавить', exact: true }).click();
  await page.getByText(title, { exact: true }).waitFor();
}

function observe(method, path) {
  return page.waitForResponse((response) => new URL(response.url()).pathname === api + path && response.request().method() === method);
}

async function openAssistant() {
  await page.goto(ui + '/assistant');
  await page.getByLabel('Начало периода').fill(`${day}T09:00`);
  await page.getByLabel('Конец периода').fill(`${day}T12:00`);
}

async function generate({ checkWaiting = false } = {}) {
  let release;
  if (checkWaiting) {
    const gate = new Promise((resolve) => { release = resolve; });
    await page.route('**/api/v1/ai/schedule-proposals', async (route) => {
      await gate;
      await route.continue();
    }, { times: 1 });
  }
  const response = observe('POST', generatePath);
  try {
    await page.getByRole('button', { name: 'Составить расписание', exact: true }).click();
    if (checkWaiting) await page.getByText('ИИ составляет расписание…', { exact: true }).waitFor();
  } finally {
    release?.();
  }
  const reply = await response;
  assert.equal(reply.status(), 201);
  return reply.json();
}

try {
  console.log('Checking task creation, categories and automatic drafts.');
  assert.equal((await request('/health')).accountsStorage, 'postgresql');
  const registered = await context.request.post(ui + api + '/auth/register', { data: account('browser') });
  assert.equal(registered.status(), 201);
  const { accessToken: token } = await registered.json();
  const { accessToken: stranger } = await request('/auth/register', { method: 'POST', body: account('stranger'), status: 201 });
  const category = await request('/categories', { token, method: 'POST', body: { name: 'Учебная' }, status: 201 });
  const goal = await request('/goals', { token, method: 'POST', body: { title: 'Цель браузерного теста' }, status: 201 });
  const event = { title: 'Занятость браузерного теста', startAt: start, endAt: `${day}T00:45:00.000Z` };
  await request('/calendar-events', { token, method: 'POST', body: event, status: 201 });

  await page.goto(ui + '/tasks');
  await createTask('Задача с длительностью', { category: category.id, duration: 45 });
  await createTask('Задача без длительности');
  const tasks = await request('/tasks', { token });
  const task = tasks.find(({ title }) => title === 'Задача с длительностью');
  const withoutDuration = tasks.find(({ title }) => title === 'Задача без длительности');
  assert.equal(task.durationMinutes, 45);
  assert.equal(task.categoryId, category.id);
  await page.locator('#tasks-category-filter').selectOption(category.id);
  await page.getByText(task.title, { exact: true }).waitFor();
  await page.getByText('Задача без длительности', { exact: true }).waitFor({ state: 'hidden' });
  await page.locator('.task-card').filter({ hasText: task.title }).getByRole('button', { name: 'Изменить' }).click();
  await page.getByLabel('Длительность, минуты').fill('60');
  const edited = observe('PATCH', `/tasks/${task.id}`);
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  const savedTask = await (await edited).json();
  assert.equal(savedTask.durationMinutes, 60);
  assert.equal(savedTask.categoryId, category.id);
  await request(`/tasks/${task.id}`, { token, method: 'PATCH', body: { priority: 'HIGH' } });
  await waitForDrafts(token, (drafts) =>
    drafts.some((draft) => draft.trigger === 'TASK_CREATED' && draft.taskId === task.id && draft.status === 'PENDING') &&
    drafts.some((draft) => draft.trigger === 'TASK_CREATED' && draft.taskId === withoutDuration.id && draft.result.durationEstimates?.length === 1));
  assert.ok(!(await request('/ai/proposals', { token })).some((draft) => draft.goalId === goal.id));
  await page.goto(ui + '/analytics');
  await page.getByText(category.name, { exact: true }).waitFor();

  console.log('Checking preview, rejection and account isolation.');
  await openAssistant();
  const preview = page.getByRole('region', { name: 'Предложение расписания' });
  const rejected = await generate({ checkWaiting: true });
  await preview.getByText(task.title, { exact: true }).waitFor();
  assert.equal(await preview.getByLabel('Оценка длительности, мин').inputValue(), '30');
  assert.equal((await request(calendarPath, { token })).scheduleItems.length, 0);
  assert.equal((await request(`/ai/proposals/${rejected.id}`, { token: stranger, status: 404 })).error.code, 'NOT_FOUND');
  await request(`/ai/proposals/${rejected.id}/apply`, { method: 'POST', token: stranger, status: 404 });
  await page.getByRole('button', { name: 'Отклонить предложение' }).click();
  await preview.getByText('Отклонено', { exact: true }).waitFor();
  assert.equal((await request(calendarPath, { token })).scheduleItems.length, 0);
  assert.equal((await request(`/tasks/${withoutDuration.id}`, { token })).durationMinutes, null);

  console.log('Checking confirmation, idempotency and calendar display.');
  const accepted = await generate();
  await preview.getByText(task.title, { exact: true }).waitFor();
  await preview.getByLabel('Оценка длительности, мин').fill('40');
  const confirmation = observe('POST', `/ai/proposals/${accepted.id}/apply`);
  await page.getByRole('button', { name: 'Подтвердить расписание' }).click();
  await preview.getByText('Применено с правками', { exact: true }).waitFor();
  const body = (await confirmation).request().postDataJSON();
  const applied = await request(`/ai/proposals/${accepted.id}/apply`, { method: 'POST', token, body });
  assert.equal(applied.status, 'EDITED');
  assert.equal(applied.appliedItems.length, 2);
  assert.equal((await request(`/tasks/${withoutDuration.id}`, { token })).durationMinutes, 40);
  const calendar = await request(calendarPath, { token });
  assert.equal(calendar.scheduleItems.length, 2);
  assert.equal(calendar.scheduleItems[0].id, applied.appliedItems[0].id);
  await page.getByRole('link', { name: 'Открыть в календаре' }).click();
  await page.getByText(task.title, { exact: true }).waitFor();
  await page.getByText(event.title, { exact: true }).waitFor();
  await page.getByText('09:45 – 10:45', { exact: true }).waitFor();

  console.log('Checking stale input and service failure.');
  const changing = await request('/tasks', { token, method: 'POST', body: { title: 'Изменяемая задача', durationMinutes: 30 }, status: 201 });
  await openAssistant();
  const stale = await generate();
  assert.ok(stale.result.items.some(({ taskId }) => taskId === changing.id));
  await request(`/tasks/${changing.id}`, { token, method: 'PATCH', body: { durationMinutes: 40 } });
  await page.getByRole('button', { name: 'Подтвердить расписание' }).click();
  await page.getByRole('alert').filter({ hasText: 'Задачи или их интервалы изменились' }).waitFor();
  await page.getByRole('button', { name: 'Составить заново' }).waitFor();
  assert.equal((await request(calendarPath, { token })).scheduleItems.length, 2);

  await page.route('**/api/v1/ai/schedule-proposals', (route) => route.fulfill({
    status: 503,
    json: { error: { code: 'AI_UNAVAILABLE', message: 'Сервис ИИ недоступен.' } },
  }), { times: 1 });
  await page.getByRole('button', { name: 'Составить расписание', exact: true }).click();
  await page.getByRole('alert').filter({ hasText: 'Сервис ИИ недоступен' }).waitFor();
  assert.equal((await request(calendarPath, { token })).scheduleItems.length, 2);
  console.log('Browser flow passed: categories, duration, automatic and manual drafts, rejection, application, calendar, retry, stale data, unavailable AI and account isolation.');
} finally {
  await browser.close();
}
