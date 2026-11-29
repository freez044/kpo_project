from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.accounts import AuthSettings
from app.desktop_sync import DesktopStore, SyncConflict
from app.main import create_app


def test_desktop_and_web_sync(engine, tmp_path):
    app = create_app(AuthSettings(secret_path=tmp_path / 'key'), postgres_engine=engine)
    with TestClient(app) as client:
        def register():
            response = client.post('/api/v1/auth/register', json=dict(
                email=f'{uuid4().hex}@example.org', password='test-passphrase',
                firstName='Тест', lastName='Синхронизация',
            ))
            assert response.status_code == 201, response.text
            user = response.json()
            return user['user']['id'], {'Authorization': 'Bearer ' + user['accessToken']}

        account, headers = register()
        _, other_headers = register()

        class Transport:
            def pull(self):
                response = client.get('/api/v1/sync', headers=headers)
                assert response.status_code == 200, response.text
                return response.json()

            def push(self, changes, revision, account_id):
                response = client.post('/api/v1/sync', json={'accountId': account_id, 'changes': changes},
                                       headers={**headers, 'If-Match': revision})
                assert response.status_code == 200, response.text
                return response.json()

        transport = Transport()
        desktop = DesktopStore(tmp_path / 'desktop.sqlite3', account)
        desktop_id, goal_id = str(uuid4()), str(uuid4())
        desktop.edit('goals', goal_id, {'title': 'Цель'})
        desktop.edit('tasks', desktop_id, {'title': 'На устройстве', 'goalId': goal_id})
        web = client.post('/api/v1/notes', headers=headers, json={'title': 'Из браузера'})
        assert web.status_code == 201, web.text
        note_id = web.json()['id']
        assert desktop.synchronize(transport)['notes'][note_id]['title'] == 'Из браузера'
        assert client.get(f'/api/v1/tasks/{desktop_id}', headers=headers).json()['goalId'] == goal_id
        assert client.get('/api/v1/sync', headers=other_headers).json()['records']['tasks'] == []

        stale = transport.pull()['revision']
        changed = client.patch(f'/api/v1/tasks/{desktop_id}', headers=headers, json={'title': 'Веб'})
        assert changed.status_code == 200
        desktop.edit('tasks', desktop_id,
                     {**desktop.records()['tasks'][desktop_id], 'title': 'Локально'})
        with pytest.raises(SyncConflict) as disagreement:
            desktop.synchronize(transport)
        assert desktop.records()['tasks'][desktop_id]['title'] == 'Локально'
        batch = {'accountId': account, 'changes': [{'entity': 'notes', 'id': note_id, 'operation': 'delete'}]}
        wrong_account = client.post('/api/v1/sync', json=batch, headers={**other_headers, 'If-Match': stale})
        assert wrong_account.status_code == 403
        rejected = client.post('/api/v1/sync', json=batch, headers={**headers, 'If-Match': stale})
        assert rejected.status_code == 412
        assert client.get(f'/api/v1/notes/{note_id}', headers=headers).status_code == 200

        conflict = disagreement.value.records[0]
        desktop.resolve(conflict, conflict['local'])
        desktop.edit('goals', goal_id, None)
        desktop.synchronize(transport)
        assert client.get(f'/api/v1/goals/{goal_id}', headers=headers).status_code == 404
        task = client.get(f'/api/v1/tasks/{desktop_id}', headers=headers).json()
        assert task['goalId'] is None
        assert task['title'] == 'Локально'

        good = str(uuid4())
        revision = transport.pull()['revision']
        invalid = client.post('/api/v1/sync', headers={**headers, 'If-Match': revision}, json={
            'accountId': account,
            'changes': [
                {'entity': 'notes', 'id': good, 'operation': 'create', 'data': {'title': 'Откат'}},
                {'entity': 'tasks', 'id': str(uuid4()), 'operation': 'create', 'data': {'title': ''}},
            ],
        })
        assert invalid.status_code == 422
        assert client.get(f'/api/v1/notes/{good}', headers=headers).status_code == 404

