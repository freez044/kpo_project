from fastapi.testclient import TestClient
from sqlalchemy import text

from app.accounts import AuthSettings
from app.main import create_app


def test_postgres_planner_flow(engine, tmp_path):
    settings = AuthSettings(secret_path=tmp_path / 'jwt.key', attachment_path=tmp_path / 'attachments')
    app = create_app(settings, postgres_engine=engine)
    with TestClient(app) as client:
        def register(email):
            response = client.post('/api/v1/auth/register', json=dict(
                email=email, password='test-passphrase', firstName='Test', lastName='Planner',
            ))
            assert response.status_code == 201, response.text
            return {'Authorization': 'Bearer ' + response.json()['accessToken']}

        first = register('planner-one@example.org')
        second = register('planner-two@example.org')
        login = client.post('/api/v1/auth/login', json={
            'email': 'planner-one@example.org', 'password': 'test-passphrase',
        })
        assert login.status_code == 200, login.text
        refreshed = client.post('/api/v1/auth/refresh')
        assert refreshed.status_code == 200, refreshed.text
        first = {'Authorization': 'Bearer ' + refreshed.json()['accessToken']}
        profile = client.patch('/api/v1/me', headers=first, json={'aiHistoryEnabled': False})
        assert profile.status_code == 200, profile.text
        assert profile.json()['aiHistoryEnabled'] is False

        def create(path, data):
            response = client.post('/api/v1' + path, headers=first, json=data)
            assert response.status_code == 201, response.text
            assert response.headers['X-Request-ID']
            return response.json()['id']

        category = create('/categories', {'name': 'Учёба'})
        goal = create('/goals', {'title': 'Цель', 'categoryId': category})
        task = create('/tasks', {'title': 'Задача', 'goalId': goal, 'durationMinutes': 30})
        note = create('/notes', {'title': 'Заметка', 'body': 'Текст'})
        interval = create('/schedule-items', dict(taskId=task, title='Интервал',
                          startAt='2026-11-27T10:00:00Z', endAt='2026-11-27T10:30:00Z'))
        upload = client.post(f'/api/v1/tasks/{task}/files', headers=first,
                             files={'file': ('test.txt', b'hello', 'text/plain')})
        assert upload.status_code == 201, upload.text
        file_id = upload.json()['id']
        assert client.get(f'/api/v1/files/{file_id}', headers=first).content == b'hello'
        assert client.get('/api/v1/me/export', headers=first).content.startswith(b'PK')
        for path in (f'/tasks/{task}', f'/notes/{note}', f'/goals/{goal}', f'/files/{file_id}'):
            assert client.get('/api/v1' + path, headers=second).status_code == 404
        updated = client.patch(f'/api/v1/tasks/{task}', headers=first, json={'status': 'DONE'})
        assert updated.status_code == 200, updated.text
        assert updated.json()['completedAt']
        assert client.get('/api/v1/offline-snapshot', headers=first).status_code == 200
        assert client.delete(f'/api/v1/goals/{goal}', headers=first).status_code == 204
        assert client.get(f'/api/v1/tasks/{task}', headers=first).json()['goalId'] is None
        assert client.delete(f'/api/v1/tasks/{task}', headers=first).status_code == 204
        with engine.connect() as db:
            assert db.scalar(text('SELECT 1 FROM planner.schedule_items WHERE id=:id'), {'id': interval}) is None
    with engine.begin() as db:
        db.execute(text("DELETE FROM planner.users WHERE email IN ('planner-one@example.org','planner-two@example.org')"))

