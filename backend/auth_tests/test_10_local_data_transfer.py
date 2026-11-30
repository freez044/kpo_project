"""The Docker migration preserves snapshots and keys and refuses overwrites."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from tools.import_container_data import import_data


def local_data(path: Path, *, orioks=False):
    path.mkdir()
    with closing(sqlite3.connect(path / 'accounts.sqlite3')) as db:
        db.execute('CREATE TABLE goals(id TEXT PRIMARY KEY,title TEXT)')
        db.execute("INSERT INTO goals VALUES('goal-1','Сохранённая цель')")
        if orioks:
            db.execute('CREATE TABLE orioks_connections(id TEXT)')
            db.execute("INSERT INTO orioks_connections VALUES('connection-1')")
        db.commit()
    (path / 'jwt.key').write_text('test-signing-key-' + 'a'*48)
    return path


def test_tc_move_01_import_preserves_database_and_keys_without_touching_source(tmp_path):
    """TC-MOVE-01 | CD-01 | Перенос сохраняет БД и ключи без изменения источника."""
    source = local_data(tmp_path / 'source', orioks=True)
    (source / 'orioks.key').write_bytes(b'test-key-' + b'x'*23)
    before = {path.name:path.read_bytes() for path in source.iterdir()}
    target = tmp_path / 'volume'
    import_data(source, target)
    with closing(sqlite3.connect(target / 'accounts.sqlite3')) as db:
        assert db.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        assert db.execute('SELECT * FROM goals').fetchone() == ('goal-1','Сохранённая цель')
    assert (target / 'jwt.key').read_bytes() == before['jwt.key']
    assert (target / 'orioks.key').read_bytes() == before['orioks.key']
    assert {path.name:path.read_bytes() for path in source.iterdir()} == before
    assert sorted(path.name for path in target.iterdir()) == ['accounts.sqlite3','jwt.key','orioks.key']


def test_tc_move_02_import_refuses_existing_volume_and_preserves_it(tmp_path):
    """TC-MOVE-02 | CD-01 | Непустое назначение переноса не перезаписывается."""
    source = local_data(tmp_path / 'source')
    target = tmp_path / 'volume'
    import_data(source, target)
    before = {path.name:path.read_bytes() for path in target.iterdir()}
    with pytest.raises(ValueError, match='not empty'):
        import_data(source, target)
    assert {path.name:path.read_bytes() for path in target.iterdir()} == before


def test_tc_move_03_import_requires_orioks_key_for_saved_connections(tmp_path):
    """TC-MOVE-03 | CD-01 | Для переноса подключений необходим ключ шифрования ОРИОКС."""
    source = local_data(tmp_path / 'source', orioks=True)
    target = tmp_path / 'volume'
    with pytest.raises(ValueError, match='orioks.key'):
        import_data(source, target)
    assert not target.exists()


def test_tc_move_04_import_requires_jwt_key_and_separate_target(tmp_path):
    """TC-MOVE-04 | CD-01 | Перенос требует JWT-ключ и отдельную папку назначения."""
    source = local_data(tmp_path / 'source')
    with pytest.raises(ValueError, match='separate'):
        import_data(source, source)
    with pytest.raises(ValueError, match='separate'):
        import_data(source, source / 'nested')
    (source / 'jwt.key').unlink()
    with pytest.raises(ValueError, match='jwt.key'):
        import_data(source, tmp_path / 'volume')


def test_tc_move_05_imported_app_keeps_goals_tasks_sessions_and_orioks_key(tmp_path):
    """TC-MOVE-05 | CD-01 | После переноса работают цели задачи сессии и расшифрование ОРИОКС."""
    from fastapi.testclient import TestClient
    from app.accounts import AuthSettings
    from app.main import create_app
    from test_01_authentication import register, bearer
    from test_08_orioks_connection import FakeOrioks, connect

    source = tmp_path / 'local-data'
    target = tmp_path / 'docker-volume'
    def settings(directory):
        return AuthSettings(_env_file=None, database_path=directory / 'accounts.sqlite3', secret_path=directory / 'jwt.key', orioks_key_path=directory / 'orioks.key')

    with TestClient(create_app(settings(source), orioks_client=FakeOrioks())) as client:
        auth = register(client).json()
        client.headers.update(bearer(auth['accessToken']))
        cookie = client.cookies.get('refresh_token')
        goal_response = client.post('/api/v1/goals', json={'title':'Цель после переноса'})
        assert goal_response.status_code == 201
        goal = goal_response.json()
        task = client.post('/api/v1/tasks', json={'title':'Шаг после переноса','goalId':goal['id']}).json()
        assert connect(client).status_code == 200

    import_data(source, target)
    with TestClient(create_app(settings(target), orioks_client=FakeOrioks())) as imported:
        imported.headers.update(bearer(auth['accessToken']))
        assert imported.get('/api/v1/goals').json() == [goal]
        assert imported.get('/api/v1/tasks/'+task['id']).json() == task
        # Decryption would fail if the ORIOKS encryption key had been lost.
        assert imported.post('/api/v1/orioks/sync', json={}).status_code == 200
        imported.cookies.set('refresh_token', cookie, path='/api/v1/auth')
        assert imported.post('/api/v1/auth/refresh').status_code == 200
