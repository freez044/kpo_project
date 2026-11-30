import sqlite3
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app import attachments
from test_01_authentication import settings, client, register, bearer, PASSWORD


@pytest.fixture
def authorized(client):
    client.headers.update(bearer(register(client).json()['accessToken']))
    return client


def task(client):
    return client.post('/api/v1/tasks', json={'title': 'Файлы лабораторной'}).json()['id']


def upload(client, task_id, name='отчёт.txt', content=b'hello\x00\xff'):
    return client.post(f'/api/v1/tasks/{task_id}/files', files={'file': (name, content, 'text/plain')})


def test_tc_file_01_upload_download_restart_and_delete(authorized, settings):
    """TC-FILE-01 | SD-12, SD-03 | Байты вложения сохраняются после загрузки и перезапуска."""
    task_id = task(authorized)
    response = upload(authorized, task_id)
    assert response.status_code == 201, response.text
    file = response.json()
    assert file['name'] == 'отчёт.txt' and file['size'] == 7
    assert 'content' not in file
    assert authorized.get(f'/api/v1/tasks/{task_id}/files').json() == [file]
    assert authorized.get(f'/api/v1/tasks/{task_id}/deletion-preview').json()['files'] == 1
    with TestClient(create_app(settings)) as restarted:
        restarted.headers.update({'Authorization': authorized.headers['Authorization']})
        downloaded = restarted.get('/api/v1/files/' + file['id'])
        assert downloaded.content == b'hello\x00\xff'
        assert downloaded.headers['content-disposition'].startswith("attachment; filename*=UTF-8''")
        assert downloaded.headers['content-type'] == 'application/octet-stream'
        assert restarted.delete('/api/v1/files/' + file['id']).status_code == 204
        assert restarted.get('/api/v1/files/' + file['id']).status_code == 404
    assert authorized.get(f'/api/v1/tasks/{task_id}/files').json() == []


def test_tc_file_02_files_require_authentication_and_task_ownership(authorized, settings):
    """TC-FILE-02 | SD-12, SD-03 | Чужие файлы и загрузка без входа недоступны."""
    task_id = task(authorized)
    file = upload(authorized, task_id).json()
    with TestClient(create_app(settings)) as other:
        assert other.get(f'/api/v1/tasks/{task_id}/files').status_code == 401
        assert other.get('/api/v1/files/' + file['id']).status_code == 401
        assert other.delete('/api/v1/files/' + file['id']).status_code == 401
        other.headers.update(bearer(register(other, email='other@example.com').json()['accessToken']))
        assert other.get(f'/api/v1/tasks/{task_id}/files').status_code == 404
        assert upload(other, task_id).status_code == 404
        assert other.get('/api/v1/files/' + file['id']).status_code == 404
        assert other.delete('/api/v1/files/' + file['id']).status_code == 404
    assert authorized.get('/api/v1/files/' + file['id']).status_code == 200


def test_tc_file_03_limits_and_malformed_upload_do_not_persist(authorized, monkeypatch):
    """TC-FILE-03 | SD-12, SD-03 | Ошибочная multipart-форма и превышение лимитов не сохраняют файл."""
    task_id = task(authorized)
    monkeypatch.setattr(attachments, 'MAX_FILE_BYTES', 8)
    assert upload(authorized, task_id, content=b'123456789').status_code == 413
    assert upload(authorized, task_id, content=b'x' * 70000).status_code == 413
    assert authorized.post(f'/api/v1/tasks/{task_id}/files', json={'file': 'text'}).status_code == 422
    assert authorized.post(f'/api/v1/tasks/{task_id}/files', files=[('file', ('one', b'a')), ('file', ('two', b'b'))]).status_code == 422
    assert authorized.get(f'/api/v1/tasks/{task_id}/files').json() == []
    monkeypatch.setattr(attachments, 'MAX_TASK_FILES', 1)
    assert upload(authorized, task_id).status_code == 201
    assert upload(authorized, task_id).status_code == 409
    assert len(authorized.get(f'/api/v1/tasks/{task_id}/files').json()) == 1


def test_tc_file_04_task_and_account_deletion_remove_blob_content(authorized, settings):
    """TC-FILE-04 | SD-12, SD-03 | Удаление задачи и аккаунта удаляет содержимое вложений."""
    first = task(authorized)
    file = upload(authorized, first).json()
    assert authorized.delete('/api/v1/tasks/' + first).status_code == 204
    assert authorized.get('/api/v1/files/' + file['id']).status_code == 404
    second = task(authorized)
    assert upload(authorized, second).status_code == 201
    assert authorized.request('DELETE', '/api/v1/me', json={'password': PASSWORD}).status_code == 204
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute('SELECT count(*) FROM task_files').fetchone()[0] == 0
