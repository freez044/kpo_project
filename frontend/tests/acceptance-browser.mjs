import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFile } from 'node:fs/promises';
import { setTimeout } from 'node:timers/promises';

// Run against the isolated acceptance stack with the production frontend build.
const base = process.env.PLANNER_TEST_UI_URL;
assert.ok(base && ['127.0.0.1', 'localhost'].includes(new URL(base).hostname));
const { chromium } = createRequire(import.meta.url)('playwright-core');
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 360, height: 800 } });
const page = await context.newPage();
page.on('pageerror', error => console.error('Page error:', error.message));
page.setDefaultTimeout(15000);
const password = 'synthetic-browser-password';

async function registered(label) {
  const email = `${label}-${crypto.randomUUID()}@example.org`;
  const response = await fetch(base + '/api/v1/auth/register', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, firstName: 'Browser', lastName: 'Test', timezone: 'Europe/Moscow' }) });
  assert.equal(response.status, 201);
  const session = await response.json();
  return { email, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${session.accessToken}` }, id: session.user.id };
}

async function create(user, path, fields) {
  const response = await fetch(`${base}/api/v1${path}`, { method: 'POST', headers: user.headers, body: JSON.stringify(fields) });
  assert.equal(response.status, 201);
  return response.json();
}

async function login(account, returnPath = '/') {
  await page.goto(base + '/login');
  await page.locator('input[type=email]').fill(account.email);
  await page.locator('input[type=password]').fill(password);
  await page.getByRole('button', { name: 'Войти', exact: true }).click();
  await page.waitForURL(base + returnPath);
}

async function waitForSnapshot(id, title) {
  const deadline = Date.now() + 15000;
  do {
    const ready = await page.evaluate(([owner, taskTitle]) => new Promise(resolve => {
      const open = indexedDB.open('planner-offline');
      open.onupgradeneeded = () => open.result.createObjectStore('snapshot');
      open.onerror = () => resolve(false);
      open.onsuccess = () => {
        const db = open.result;
        const read = db.transaction('snapshot').objectStore('snapshot').get('current');
        read.onsuccess = () => {
          const copy = read.result?.data;
          resolve(owner === null ? !copy : copy?.accountId === owner && copy.tasks.some(task => task.title === taskTitle));
          db.close();
        };
        read.onerror = () => { db.close(); resolve(false); };
      };
    }), [id, title]);
    if (ready) return;
    await setTimeout(50);
  } while (Date.now() < deadline);
  assert.fail('Timed out waiting for the offline snapshot.');
}

try {
  const first = await registered('offline-first');
  const second = await registered('offline-second');
  const goal = await create(first, '/goals', { title: 'Тестовая учебная цель', description: 'Детали цели' });
  const task = await create(first, '/tasks', { title: 'Задача первого аккаунта', goalId: goal.id, durationMinutes: 30 });
  await create(second, '/tasks', { title: 'Задача второго аккаунта' });
  const date = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  await create(first, '/calendar-events', { title: 'Событие без сети', startAt: `${date}T09:00:00+03:00`, endAt: `${date}T11:00:00+03:00` });
  await create(first, '/schedule-items', { taskId: task.id, title: 'Интервал без сети', startAt: `${date}T10:00:00+03:00`, endAt: `${date}T10:30:00+03:00` });

  await login(first);
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller));
  await waitForSnapshot(first.id, task.title);

  const refreshUrl = base + '/api/v1/auth/refresh';
  const oldCookie = (await context.cookies(refreshUrl)).find(cookie => cookie.name === 'refresh_token')?.value;
  assert.ok(oldCookie);
  let lostResponse;
  await page.route(refreshUrl, async route => {
    const { cookie, 'idempotency-key': key } = await route.request().allHeaders();
    // Let the API commit the rotation without delivering the new cookie to the browser.
    const result = await fetch(refreshUrl, { method: 'POST', headers: { Cookie: cookie, 'Idempotency-Key': key } });
    await result.arrayBuffer();
    lostResponse = { status: result.status, setCookie: result.headers.has('set-cookie'), key };
    await context.setOffline(true);
    await route.abort('internetdisconnected');
  }, { times: 1 });
  await page.goto(base + '/tasks', { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Нет связи с сервером' }).waitFor();
  assert.ok(lostResponse?.status === 200 && lostResponse.setCookie && lostResponse.key);
  assert.ok((await context.cookies(refreshUrl)).find(cookie => cookie.name === 'refresh_token')?.value === oldCookie);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByText(task.title, { exact: true }).waitFor();
  const reconnect = page.waitForResponse(res => res.url() === refreshUrl);
  await context.setOffline(false);
  const restored = await reconnect;
  assert.equal(restored.status(), 200);
  assert.ok((await restored.request().allHeaders())['idempotency-key'] === lostResponse.key);
  await page.getByRole('heading', { name: 'Все задачи', exact: true }).waitFor();
  assert.equal(page.url(), base + '/tasks');
  await waitForSnapshot(first.id, task.title);

  await page.goto(base + '/goals');
  await page.getByText(goal.title, { exact: true }).click();
  const panel = page.getByRole('region', { name: 'Вложения' });
  await panel.getByRole('button', { name: 'Прикрепить файл' }).waitFor();
  await panel.locator('input[type=file]').setInputFiles({ name: 'goal.txt', mimeType: 'text/plain', buffer: Buffer.from('synthetic goal file') });
  await panel.getByText('goal.txt', { exact: true }).waitFor();

  await page.goto(base + '/tasks');
  await page.locator('.task-card').filter({ hasText: task.title }).getByRole('button', { name: 'Изменить' }).click();
  await page.getByText('Файл цели', { exact: false }).waitFor();
  const downloading = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Скачать', exact: true }).click();
  const download = await downloading;
  assert.equal(download.suggestedFilename(), 'goal.txt');
  assert.equal(await readFile(await download.path(), 'utf8'), 'synthetic goal file');

  await page.goto(`${base}/calendar?view=day&date=${date}`);
  await page.getByRole('heading', { name: 'Конфликты времени' }).waitFor();
  await page.getByRole('button', { name: 'Изменить Событие без сети' }).click();
  await page.getByLabel('Начало').fill(`${date}T11:00`);
  await page.getByLabel('Конец').fill(`${date}T12:00`);
  const saved = page.waitForResponse(res => res.url().includes('/calendar-events/') && res.request().method() === 'PATCH');
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  assert.equal((await saved).status(), 200);
  await page.getByRole('heading', { name: 'Конфликты времени' }).waitFor({ state: 'hidden' });

  await page.goto(base + '/notes');
  await page.getByRole('button', { name: 'Новая заметка' }).click();
  await page.getByLabel('Название').fill('Заметка для проверки');
  await page.getByLabel('Текст').fill('Сохранено через Planner API');
  await page.getByRole('button', { name: 'Сохранить заметку' }).click();
  await page.getByRole('heading', { name: 'Заметка для проверки' }).waitFor();

  await page.goto(base + '/tasks');
  await waitForSnapshot(first.id, task.title);
  await context.setOffline(true);
  await page.reload({ waitUntil: 'domcontentloaded' });
  try {
    await page.getByRole('heading', { name: 'Нет связи с сервером' }).waitFor();
  } catch (error) {
    console.error('Offline shell state:', await page.evaluate(async () => ({
      path: location.pathname, online: navigator.onLine, controlled: Boolean(navigator.serviceWorker?.controller),
      headings: [...document.querySelectorAll('h1')].map(node => node.textContent),
      cacheCount: 'caches' in window ? (await caches.keys()).length : null,
    })).catch(() => null));
    throw error;
  }
  await page.getByText(task.title, { exact: true }).waitFor();
  await page.getByText('Последняя синхронизация', { exact: false }).waitFor();
  assert.equal(await page.getByRole('button', { name: '+ Новая задача' }).count(), 0);
  await page.goto(`${base}/calendar?view=day&date=${date}`);
  await page.getByText('Событие без сети', { exact: true }).waitFor();
  await page.getByText('Интервал без сети', { exact: true }).waitFor();
  await page.goto(base + '/assistant');
  await page.getByText('Этот раздел доступен при подключении к серверу.').waitFor();

  await context.setOffline(false);
  await page.getByRole('heading', { name: 'AI-помощник' }).waitFor();
  await page.goto(base + '/tasks');
  await waitForSnapshot(first.id, task.title);
  await context.setOffline(true);
  await page.getByRole('button', { name: 'Выйти из аккаунта' }).click();
  await page.waitForURL('**/login');
  await waitForSnapshot(null, null);
  const revoke = page.waitForResponse(res => res.url().endsWith('/auth/logout'));
  await context.setOffline(false);
  await revoke;
  await login(second, '/tasks');
  await waitForSnapshot(second.id, 'Задача второго аккаунта');
  await page.goto(base + '/tasks');
  await context.setOffline(true);
  await page.getByText('Задача второго аккаунта', { exact: true }).waitFor();
  assert.equal(await page.getByText(task.title, { exact: true }).count(), 0);
  console.log('Edge acceptance passed: lost refresh response, offline reload, read-only, reconnection, logout, account isolation, attachments, calendar conflicts and notes.');
} finally {
  await browser.close();
}
