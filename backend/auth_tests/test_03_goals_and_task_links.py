"""Перенос целей: CRUD, сохранение связей, изоляция и совместимая миграция."""
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_01_authentication import settings, client, register, bearer


@pytest.fixture
def authorized(client):
    auth = register(client).json()
    client.headers.update(bearer(auth['accessToken']))
    return client


def create_goal(client, title='Закрыть семестр'):
    result = client.post('/api/v1/goals', json={'title': title})
    assert result.status_code == 201, result.text
    return result.json()


def test_tc_goal_01_goal_create_rename_and_delete_keeps_linked_tasks(authorized):
    """TC-GOAL-01 | SD-05, SD-11, AD-01 | Создание переименование и удаление цели сохраняют её задачи."""
    goal = create_goal(authorized, '  Закрыть семестр  ')
    assert goal['title'] == 'Закрыть семестр'
    assert authorized.get('/api/v1/goals').json() == [goal]
    response = authorized.post('/api/v1/tasks', json={'title':'Подготовиться', 'goalId':goal['id'], 'description':'Сохранить заметки', 'status':'DONE', 'deadline':'2026-12-15T21:59:59+03:00'})
    assert response.status_code == 201
    task = response.json()
    assert task['goalId'] == goal['id']
    renamed = authorized.patch('/api/v1/goals/' + goal['id'], json={'title':'Закрыть семестр без долгов'})
    assert renamed.status_code == 200
    assert authorized.get('/api/v1/goals').json() == [renamed.json()]
    assert authorized.delete('/api/v1/goals/' + goal['id']).status_code == 204
    assert authorized.get('/api/v1/goals').json() == []
    remaining = authorized.get('/api/v1/tasks/' + task['id']).json()
    assert remaining == {**task, 'goalId':None}


def test_tc_goal_02_link_unlink_move_and_omitted_patch_preserves_goal(authorized):
    """TC-GOAL-02 | SD-05, SD-11, AD-01 | Задачу можно связать перенести и убрать из цели."""
    first = create_goal(authorized)
    second = create_goal(authorized, 'Личный проект')
    task = authorized.post('/api/v1/tasks', json={'title':'Сделать шаг'}).json()
    path = '/api/v1/tasks/' + task['id']
    assert authorized.patch(path, json={'goalId':first['id']}).json()['goalId'] == first['id']
    assert authorized.patch(path, json={'title':'Новый шаг'}).json()['goalId'] == first['id']
    assert authorized.patch(path, json={'goalId':second['id']}).json()['goalId'] == second['id']
    assert authorized.patch(path, json={'goalId':None}).json()['goalId'] is None
    assert authorized.get(path).json()['goalId'] is None


def test_tc_goal_03_foreign_goal_and_foreign_task_are_inaccessible(authorized, settings):
    """TC-GOAL-03 | SD-05, SD-11, AD-01 | Чужую цель и задачу нельзя читать изменять или связывать."""
    goal = create_goal(authorized)
    task = authorized.post('/api/v1/tasks', json={'title':'Моя задача','goalId':goal['id']}).json()
    with TestClient(create_app(settings)) as other:
        auth = register(other, email='other@example.com').json()
        other.headers.update(bearer(auth['accessToken']))
        assert other.get('/api/v1/goals').json() == []
        assert other.patch('/api/v1/goals/'+goal['id'], json={'title':'Чужое изменение'}).status_code == 404
        assert other.delete('/api/v1/goals/'+goal['id']).status_code == 404
        assert other.post('/api/v1/tasks', json={'title':'Чужая связь','goalId':goal['id']}).status_code == 404
        own_task = other.post('/api/v1/tasks', json={'title':'Своя задача'}).json()
        assert other.patch('/api/v1/tasks/'+own_task['id'], json={'goalId':goal['id']}).status_code == 404
        own_goal = create_goal(other, 'Другая цель')
        assert other.patch('/api/v1/tasks/'+task['id'], json={'goalId':own_goal['id']}).status_code == 404
        assert other.get('/api/v1/tasks/'+own_task['id']).json()['goalId'] is None
    assert authorized.get('/api/v1/tasks/'+task['id']).json()['goalId'] == goal['id']


@pytest.mark.parametrize('title', ['', '   ', 'x'*201, None])
def test_tc_goal_04_invalid_goal_titles(authorized, title):
    """TC-GOAL-04 | SD-05, SD-11, AD-01 | Пустое слишком длинное и null-название цели отклоняются."""
    assert authorized.post('/api/v1/goals', json={'title':title}).status_code == 422


def test_tc_goal_05_unknown_goal_and_invalid_id_do_not_change_task(authorized):
    """TC-GOAL-05 | SD-05, SD-11, AD-01 | Неизвестный или некорректный goalId не изменяет задачу."""
    task = authorized.post('/api/v1/tasks', json={'title':'Шаг'}).json()
    path = '/api/v1/tasks/'+task['id']
    assert authorized.patch(path, json={'goalId':str(uuid4())}).status_code == 404
    assert authorized.patch(path, json={'goalId':'not-a-uuid'}).status_code == 422
    assert authorized.get(path).json() == task


def test_tc_goal_06_goal_routes_require_login(client):
    """TC-GOAL-06 | SD-05, SD-11, AD-01 | Операции с целями требуют входа."""
    path = '/api/v1/goals/'+str(uuid4())
    assert client.get('/api/v1/goals').status_code == 401
    assert client.post('/api/v1/goals', json={'title':'Цель'}).status_code == 401
    assert client.patch(path, json={'title':'Новое название'}).status_code == 401
    assert client.delete(path).status_code == 401


def test_tc_goal_07_goals_and_task_links_survive_app_restart(settings):
    """TC-GOAL-07 | SD-05, SD-11, AD-01 | Цели и связи задач переживают перезапуск приложения."""
    with TestClient(create_app(settings)) as first:
        auth = register(first).json()
        first.headers.update(bearer(auth['accessToken']))
        goal = create_goal(first)
        task = first.post('/api/v1/tasks', json={'title':'Сохранённый шаг','goalId':goal['id']}).json()
    with TestClient(create_app(settings)) as restarted:
        restarted.headers.update(bearer(auth['accessToken']))
        assert restarted.get('/api/v1/goals').json() == [goal]
        assert restarted.get('/api/v1/tasks/'+task['id']).json() == task


def test_tc_goal_08_migration_preserves_existing_task_and_is_repeatable(settings):
    """TC-GOAL-08 | SD-05, SD-11, AD-01 | Повторная инициализация SQLite сохраняет старые задачи."""
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(settings.database_path) as db:
        db.execute('''CREATE TABLE tasks(id TEXT PRIMARY KEY,user_id TEXT,title TEXT,description TEXT,deadline TEXT,planned_date TEXT,category TEXT,priority TEXT,status TEXT,completed_at TEXT,created_at TEXT,updated_at TEXT)''')
        db.execute("INSERT INTO tasks VALUES('legacy','owner','Старая задача','Заметки',NULL,NULL,'Учёба','MEDIUM','BACKLOG',NULL,'2026-11-29T00:00:00+00:00','2026-11-29T00:00:00+00:00')")
    for _ in range(2):
        with TestClient(create_app(settings)):
            pass
    with sqlite3.connect(settings.database_path) as db:
        row = db.execute("SELECT title,description,goal_id FROM tasks WHERE id='legacy'").fetchone()
        assert row == ('Старая задача','Заметки',None)
        assert any(row[2]=='goals' and row[3]=='goal_id' and row[6]=='SET NULL' for row in db.execute('PRAGMA foreign_key_list(tasks)'))
