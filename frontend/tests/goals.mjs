import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

// Vite already includes esbuild; compile the actual shared modules in memory.
const bundled = await build({
  stdin: { contents: `export {goalProgress} from './src/goals/helpers'; export {isoToZonedInput,zonedToIso} from './src/lib/dates'; export {mockFetch,mockSettings} from './src/api/mock/server';`, resolveDir: fileURLToPath(new URL('../', import.meta.url)), loader: 'ts' },
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const { goalProgress, isoToZonedInput, zonedToIso, mockFetch, mockSettings } = await import('data:text/javascript;base64,' + Buffer.from(bundled.outputFiles[0].text).toString('base64'));
mockSettings.latencyMs = 0;

test('Progress counts completed tasks and excludes cancelled and unrelated tasks', () => {
  const result = goalProgress([{goalId:'g',status:'DONE'}, {goalId:'g',status:'BACKLOG'}, {goalId:'g',status:'CANCELLED'}, {goalId:'other',status:'DONE'}], 'g');
  assert.equal(result.total, 2); assert.equal(result.done, 1); assert.equal(result.percent, 50); assert.equal(result.linked.length, 3);
  assert.equal(goalProgress([], 'g').percent, 0);
  assert.equal(goalProgress([{goalId:'g',status:'CANCELLED'}], 'g').percent, 0);
});

test('Editing a task displays its deadline in the profile timezone', () => {
  assert.equal(isoToZonedInput('2026-12-15T18:30:00Z','Europe/Moscow'), '2026-12-15T21:30');
  assert.equal(zonedToIso('2026-12-15T21:30','Europe/Moscow'), '2026-12-15T18:30:00.000Z');
  assert.equal(isoToZonedInput('2026-12-15T23:30:00Z','Asia/Tokyo'), '2026-12-16T08:30');
});

test('Mock mode supports goals, linking, ownership and deleting without losing tasks', async () => {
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
  const study = await (await call('/tasks','POST',{title:'Study task',category:'Учебная',plannedDate:'2026-12-17'},token)).json();
  assert.equal(study.category, 'Учебная');
  assert.equal(study.plannedDate, '2026-12-17');
  const updatedStudy = await (await call('/tasks/'+study.id,'PATCH',{category:'Другая',plannedDate:null},token)).json();
  assert.equal(updatedStudy.category, 'Другая');
  assert.equal(updatedStudy.plannedDate, null);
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
