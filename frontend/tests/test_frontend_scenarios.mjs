import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

// Vite already includes esbuild; compile the actual shared modules in memory.
const bundled = await build({
  stdin: { contents: `export {goalProgress} from './src/goals/helpers'; export {isoToZonedInput,zonedToIso} from './src/lib/dates'; export {labsOnDate} from './src/lib/schedule'; export {mockFetch,mockSettings} from './src/api/mock/server';`, resolveDir: fileURLToPath(new URL('../', import.meta.url)), loader: 'ts' },
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const { goalProgress, isoToZonedInput, zonedToIso, labsOnDate, mockFetch, mockSettings } = await import('data:text/javascript;base64,' + Buffer.from(bundled.outputFiles[0].text).toString('base64'));
mockSettings.latencyMs = 0;

test('TC-FE-01 | Вложения mock сохраняют байты проверяют владельца и удаляются с задачей', async () => {
  const call = (path, method='GET', body, token) => mockFetch('/api/v1'+path, { method, headers: token ? {Authorization:'Bearer '+token} : {}, ...(body === undefined ? {} : {body:body instanceof FormData ? body : JSON.stringify(body)}) });
  const auth = await (await call('/auth/register','POST',{email:'files@example.com',password:'test12345',firstName:'Test',lastName:'Files',timezone:'Europe/Moscow'})).json();
  const token = auth.accessToken;
  const task = await (await call('/tasks','POST',{title:'Attachments'},token)).json();
  const body = new FormData(); body.append('file',new File(['hello\x00'], 'отчёт.txt', {type:'text/plain'}));
  const response = await call('/tasks/'+task.id+'/files','POST',body,token);
  assert.equal(response.status,201);
  const file = await response.json();
  assert.equal(file.name,'отчёт.txt'); assert.equal(file.size,6);
  assert.equal(await (await call('/files/'+file.id,'GET',undefined,token)).text(),'hello\x00');
  assert.equal((await (await call('/tasks/'+task.id+'/deletion-preview','GET',undefined,token)).json()).files,1);
  const other = await (await call('/auth/login','POST',{email:'demo@example.com',password:'demo12345'})).json();
  assert.equal((await call('/files/'+file.id,'GET',undefined,other.accessToken)).status,404);
  assert.equal((await call('/files/'+file.id,'DELETE',undefined,other.accessToken)).status,404);
  assert.equal((await call('/tasks/'+task.id+'/files','POST',body,other.accessToken)).status,404);
  await call('/tasks/'+task.id,'DELETE',undefined,token);
  assert.equal((await call('/files/'+file.id,'GET',undefined,token)).status,404);
});

test('TC-FE-02 | Прогресс цели учитывает DONE и исключает отменённые задачи', () => {
  const result = goalProgress([{goalId:'g',status:'DONE'}, {goalId:'g',status:'BACKLOG'}, {goalId:'g',status:'CANCELLED'}, {goalId:'other',status:'DONE'}], 'g');
  assert.equal(result.total, 2); assert.equal(result.done, 1); assert.equal(result.percent, 50); assert.equal(result.linked.length, 3);
  assert.equal(goalProgress([], 'g').percent, 0);
  assert.equal(goalProgress([{goalId:'g',status:'CANCELLED'}], 'g').percent, 0);
});

test('TC-FE-03 | Лабораторные повторяются по циклу с границами семестра и исключениями', () => {
  const slot = { disciplineId: 1, scheduleName: 'Lab', weekday: 0, weekType: 0, pair: 1, start: '09:00', end: '10:30' };
  const state = { schedule: { semesterStart: '2026-09-01', semesterEnd: '2026-12-31', slots: [slot] }, settings: { semesterStart: '2026-09-01', semesterEnd: '2026-12-30', rules: [{ disciplineId: 1, excludedDates: ['2026-09-07'] }] } };
  assert.equal(labsOnDate(state, '2026-08-31').length, 0);
  assert.equal(labsOnDate(state, '2026-09-07')[0].cancelled, true);
  assert.equal(labsOnDate(state, '2026-09-14').length, 0);
  assert.equal(labsOnDate(state, '2026-10-05')[0].cancelled, false);
  assert.equal(labsOnDate(state, '2027-01-25').length, 0);
});

test('TC-FE-04 | Mock поддерживает категории поля целей задач главную и удаление аккаунта', async () => {
  const call = (path, method='GET', body, token) => mockFetch('/api/v1'+path, { method, headers: token ? {Authorization:'Bearer '+token} : {}, ...(body === undefined ? {} : {body:JSON.stringify(body)}) });
  const auth = await (await call('/auth/register', 'POST', {email:'parity@example.com',password:'test12345',firstName:'Test',lastName:'User',timezone:'Europe/Moscow'})).json();
  const token = auth.accessToken;
  const cat = await (await call('/categories', 'POST', {name:'Наука',color:'#abcdef'},token)).json();
  assert.equal((await call('/categories','POST',{name:'НАУКА'},token)).status, 409);
  const goal = await (await call('/goals','POST',{title:'Goal',description:'Details',status:'IN_HOLD',categoryId:cat.id,durationMinutes:120},token)).json();
  assert.equal(goal.status,'IN_HOLD'); assert.equal(goal.description,'Details');
  const date = new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  const task = await (await call('/tasks','POST',{title:'Step',goalId:goal.id,categoryId:cat.id,durationMinutes:60,sortOrder:0,plannedDate:date},token)).json();
  assert.equal(task.category,'Наука'); assert.equal(task.sortOrder,0);
  const summary = await (await call('/dashboard','GET',undefined,token)).json();
  assert.equal(summary.today.length,1); assert.equal(summary.today[0].id,task.id);
  assert.equal((await (await call('/tasks?categoryId='+cat.id,'GET',undefined,token)).json()).length,1);
  assert.equal((await (await call('/goals/'+goal.id+'/deletion-preview','GET',undefined,token)).json()).tasks,1);
  assert.deepEqual(await (await call('/tasks/'+task.id+'/deletion-preview','GET',undefined,token)).json(),{scheduleItems:0,files:0});
  await call('/categories/'+cat.id,'PATCH',{name:'Research',color:'#123456'},token);
  assert.equal((await (await call('/tasks/'+task.id,'GET',undefined,token)).json()).category,'Research');
  await call('/categories/'+cat.id,'DELETE',undefined,token);
  assert.equal((await (await call('/tasks/'+task.id,'GET',undefined,token)).json()).categoryId,null);
  await call('/me','PATCH',{aiHistoryEnabled:false},token);
  assert.equal((await (await call('/me','GET',undefined,token)).json()).aiHistoryEnabled,false);
  assert.equal((await call('/me','DELETE',{password:'wrong12345'},token)).status,401);
  assert.equal((await call('/me','DELETE',{password:'test12345'},token)).status,204);
  assert.equal((await call('/me','GET',undefined,token)).status,401);
});

test('TC-FE-05 | Дедлайн редактируется в часовом поясе профиля', () => {
  assert.equal(isoToZonedInput('2026-12-15T18:30:00Z','Europe/Moscow'), '2026-12-15T21:30');
  assert.equal(zonedToIso('2026-12-15T21:30','Europe/Moscow'), '2026-12-15T18:30:00.000Z');
  assert.equal(isoToZonedInput('2026-12-15T23:30:00Z','Asia/Tokyo'), '2026-12-16T08:30');
});

test('TC-FE-06 | Mock поддерживает цели связи изоляцию и сохранение задач при удалении цели', async () => {
  const call = (path, method='GET', body, token) => mockFetch('/api/v1'+path, { method, headers: token ? {Authorization:'Bearer '+token} : {}, ...(body === undefined ? {} : {body:JSON.stringify(body)}) });
  const auth = await (await call('/auth/login','POST',{email:'demo@example.com',password:'demo12345'})).json();
  const token = auth.accessToken;
  assert.equal((await call('/goals')).status, 401);
  assert.equal((await call('/goals','POST',{title:'   '},token)).status, 422);
  const created = await call('/goals','POST',{title:'  Test goal  '},token);
  assert.equal(created.status, 201);
  const goal = await created.json();
  assert.equal(goal.title, 'Test goal');
  const task = await (await call('/tasks','POST',{title:'Test task',goalId:goal.id},token)).json();
  assert.equal(task.goalId, goal.id);
  const renamed = await (await call('/goals/'+goal.id,'PATCH',{title:'Renamed goal'},token)).json();
  assert.equal(renamed.title, 'Renamed goal');
  const other = await (await call('/auth/register','POST',{email:'other@example.com',password:'test12345',firstName:'Test',lastName:'User',timezone:'Europe/Moscow'})).json();
  assert.deepEqual(await (await call('/goals','GET',undefined,other.accessToken)).json(), []);
  assert.equal((await call('/goals/'+goal.id,'DELETE',undefined,other.accessToken)).status, 404);
  assert.equal((await call('/tasks','POST',{title:'Forbidden',goalId:goal.id},other.accessToken)).status, 404);
  assert.equal((await call('/tasks/'+task.id,'PATCH',{goalId:null},token)).status, 200);
  assert.equal((await call('/tasks/'+task.id,'PATCH',{goalId:goal.id},token)).status, 200);
  assert.equal((await call('/goals/'+goal.id,'DELETE',undefined,token)).status, 204);
  const remaining = await (await call('/tasks/'+task.id,'GET',undefined,token)).json();
  assert.equal(remaining.title, 'Test task'); assert.equal(remaining.goalId, null);
});
