"""Проверки возможностей, подключённых к действующему API и интерфейсу."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_01_authentication import settings, client, register, bearer, PASSWORD
from test_08_orioks_connection import integration, connect, TOKEN


@pytest.fixture
def authorized(client):
    auth = register(client).json()
    client.headers.update(bearer(auth['accessToken']))
    return client


def category(client, name='Учёба'):
    response = client.post('/api/v1/categories', json={'name': name, 'color': '#123abc'})
    assert response.status_code == 201, response.text
    return response.json()


def test_tc_link_01_categories_rename_delete_and_owner_isolation(authorized, settings):
    """TC-LINK-01 | SD-14 | Категории уникальны изолированы и корректно отвязываются при удалении."""
    cat = category(authorized)
    assert authorized.post('/api/v1/categories', json={'name': 'УЧЁБА'}).status_code == 409
    assert authorized.post('/api/v1/categories', json={'name': ' ', 'color': '#fff'}).status_code == 422
    task = authorized.post('/api/v1/tasks', json={'title': 'Задача', 'categoryId': cat['id']}).json()
    goal = authorized.post('/api/v1/goals', json={'title': 'Цель', 'categoryId': cat['id']}).json()
    with TestClient(create_app(settings)) as other:
        auth = register(other, email='other@example.com').json()
        other.headers.update(bearer(auth['accessToken']))
        assert other.get('/api/v1/categories').json() == []
        assert other.patch('/api/v1/categories/' + cat['id'], json={'name': 'Чужое'}).status_code == 404
        assert other.delete('/api/v1/categories/' + cat['id']).status_code == 404
        assert other.post('/api/v1/tasks', json={'title': 'Чужая связь', 'categoryId': cat['id']}).status_code == 404
        assert other.post('/api/v1/goals', json={'title': 'Чужая цель', 'categoryId': cat['id']}).status_code == 404
    assert authorized.patch('/api/v1/categories/' + cat['id'], json={'name': 'Наука', 'color': '#abcdef'}).status_code == 200
    assert authorized.get('/api/v1/tasks/' + task['id']).json()['category'] == 'Наука'
    assert authorized.delete('/api/v1/categories/' + cat['id']).status_code == 204
    remaining = authorized.get('/api/v1/tasks/' + task['id']).json()
    assert remaining['categoryId'] is remaining['category'] is None
    assert authorized.get('/api/v1/goals').json()[0] == {**goal, 'categoryId': None}


def test_tc_link_02_goal_fields_persist_and_patch_preserves_omitted_values(authorized, settings):
    """TC-LINK-02 | SD-05 | Поля цели сохраняются а пропущенные поля PATCH не меняются."""
    cat = category(authorized)
    fields = {'title': 'Диплом', 'description': 'Текст', 'status': 'IN_HOLD', 'deadline': '2030-01-01T12:00:00+03:00', 'categoryId': cat['id'], 'durationMinutes': 120}
    response = authorized.post('/api/v1/goals', json=fields)
    assert response.status_code == 201, response.text
    goal = response.json()
    assert all(goal[key] == value for key, value in fields.items())
    changed = authorized.patch('/api/v1/goals/' + goal['id'], json={'description': 'Новый текст', 'deadline': None}).json()
    assert changed == {**goal, 'description': 'Новый текст', 'deadline': None}
    assert authorized.patch('/api/v1/goals/' + goal['id'], json={'status': None}).status_code == 422
    assert authorized.patch('/api/v1/goals/' + goal['id'], json={'durationMinutes': 0}).status_code == 422
    with TestClient(create_app(settings)) as restarted:
        restarted.headers.update({'Authorization': authorized.headers['Authorization']})
        assert restarted.get('/api/v1/goals').json() == [changed]


def test_tc_link_03_task_fields_server_filters_and_order(authorized):
    """TC-LINK-03 | SD-02, UC-01 | Поля фильтры и порядок задач обрабатываются сервером."""
    cat = category(authorized)
    goal = authorized.post('/api/v1/goals', json={'title': 'Цель'}).json()
    first = authorized.post('/api/v1/tasks', json={'title': 'Первая', 'sortOrder': 2, 'durationMinutes': 90, 'categoryId': cat['id'], 'goalId': goal['id'], 'priority': 'HIGH', 'status': 'IN_HOLD', 'deadline': (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}).json()
    second = authorized.post('/api/v1/tasks', json={'title': 'Вторая', 'sortOrder': 0}).json()
    assert [task['id'] for task in authorized.get('/api/v1/tasks').json()] == [second['id'], first['id']]
    for query in [{'status': 'IN_HOLD'}, {'priority': 'HIGH'}, {'goalId': goal['id']}, {'categoryId': cat['id']}, {'overdue': True}]:
        assert authorized.get('/api/v1/tasks', params=query).json() == [first]
    assert authorized.get('/api/v1/tasks', params={'status': 'IN_HOLD', 'overdue': False}).json() == []
    changed = authorized.patch('/api/v1/tasks/' + first['id'], json={'durationMinutes': None, 'sortOrder': None, 'categoryId': None}).json()
    assert changed['durationMinutes'] is changed['sortOrder'] is changed['categoryId'] is changed['category'] is None
    for fields in [{'durationMinutes': 0}, {'sortOrder': -1}, {'sortOrder': 0.5}]:
        assert authorized.post('/api/v1/tasks', json={'title': 'Ошибка', **fields}).status_code == 422


def test_tc_link_04_previews_are_owned_and_count_actual_links(authorized, settings):
    """TC-LINK-04 | SD-03, SD-11 | Предпросмотр удаления считает связи только собственных объектов."""
    goal = authorized.post('/api/v1/goals', json={'title': 'Цель'}).json()
    task = authorized.post('/api/v1/tasks', json={'title': 'Задача', 'goalId': goal['id']}).json()
    goal_path = '/api/v1/goals/' + goal['id'] + '/deletion-preview'
    task_path = '/api/v1/tasks/' + task['id'] + '/deletion-preview'
    assert authorized.get(goal_path).json() == {'tasks': 1, 'files': 0}
    assert authorized.get(task_path).json() == {'scheduleItems': 0, 'files': 0}
    with TestClient(create_app(settings)) as other:
        assert other.get(task_path).status_code == 401
        auth = register(other, email='other@example.com').json()
        other.headers.update(bearer(auth['accessToken']))
        assert other.get(goal_path).status_code == 404
        assert other.get(task_path).status_code == 404


def test_tc_link_05_ai_setting_and_account_deletion_remove_data_and_sessions(authorized, settings):
    """TC-LINK-05 | AD-05 | Настройка истории сохраняется а удаление аккаунта отзывает данные и сессии."""
    assert authorized.patch('/api/v1/me', json={'aiHistoryEnabled': False}).json()['aiHistoryEnabled'] is False
    assert authorized.patch('/api/v1/me', json={'firstName': 'Пётр'}).json()['aiHistoryEnabled'] is False
    cat = category(authorized)
    goal = authorized.post('/api/v1/goals', json={'title': 'Цель', 'categoryId': cat['id']}).json()
    authorized.post('/api/v1/tasks', json={'title': 'Шаг', 'goalId': goal['id'], 'categoryId': cat['id']})
    assert authorized.request('DELETE', '/api/v1/me', json={'password': 'wrong-password'}).status_code == 401
    assert authorized.get('/api/v1/tasks').json()
    assert authorized.request('DELETE', '/api/v1/me', json={'password': PASSWORD}).status_code == 204
    assert authorized.get('/api/v1/me').status_code == 401
    assert authorized.post('/api/v1/auth/refresh').status_code == 401
    with sqlite3.connect(settings.database_path) as db:
        for table in ('users', 'sessions', 'categories', 'goals', 'tasks', 'orioks_operations'):
            assert db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0


def test_tc_link_06_account_deletion_revokes_orioks_key(integration, settings):
    """TC-LINK-06 | AD-05, SD-13 | Удаление аккаунта отзывает внешний ключ ОРИОКС."""
    local, upstream, user_id = integration
    assert connect(local).status_code == 200
    assert local.request('DELETE', '/api/v1/me', json={'password': PASSWORD}).status_code == 204
    assert any(path == '/student/tokens/' + TOKEN and options.get('method') == 'DELETE' for path, options in upstream.calls)
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute('SELECT count(*) FROM orioks_connections WHERE user_id=?', (user_id,)).fetchone()[0] == 0
