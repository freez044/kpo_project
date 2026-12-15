import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zlib import compress, crc32

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.accounts import AccountError, AuthSettings
from app.attachment_types import validated_mime
from app.main import create_app

API = '/api/v1'
PASSWORD = 'temporary-acceptance-password'


@pytest.fixture
def planner(engine, tmp_path):
    runtime = create_engine(engine.url, connect_args={'options': '-c role=planner_app'})
    settings = AuthSettings(secret_path=tmp_path / 'jwt.key', attachment_path=tmp_path / 'attachments', smtp_host='')
    owners = []
    try:
        with TestClient(create_app(settings, postgres_engine=runtime)) as client:
            def register():
                response = client.post(API + '/auth/register', json={
                    'email': f'acceptance-{uuid4().hex}@example.org', 'password': PASSWORD,
                    'firstName': 'Test', 'lastName': 'Account', 'timezone': 'Europe/Moscow',
                })
                assert response.status_code == 201, response.text
                account = response.json()
                owners.append(account['user']['id'])
                return {'Authorization': 'Bearer ' + account['accessToken']}, account['user']
            yield client, register, settings.attachment_path
    finally:
        runtime.dispose()
        with engine.begin() as db:
            for owner in owners:
                db.execute(text('DELETE FROM planner.users WHERE id=:id'), {'id': owner})


def create(client, auth, route, **fields):
    response = client.post(API + route, headers=auth, json=fields)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize('in_db', [False, True])
def test_attachments_inherit_goal_files_and_delete_the_owned_bytes(planner, in_db):
    client, register, storage = planner
    client.app.state.accounts.settings.attachments_in_db = in_db
    auth, _ = register()
    other, _ = register()
    goal = create(client, auth, '/goals', title='Goal')
    task = create(client, auth, '/tasks', title='Task', goalId=goal['id'])
    task_route = API + '/tasks/' + task['id']
    goal_route = API + '/goals/' + goal['id']
    parent = client.post(goal_route + '/files', headers=auth,
                         files={'file': ('goal.TXT', b'Goal file', 'application/octet-stream')})
    child = client.post(task_route + '/files', headers=auth,
                        files={'file': ('task.txt', b'Task file', 'application/pdf')})
    assert parent.status_code == child.status_code == 201
    assert child.json()['mimeType'] == 'text/plain'
    assert client.post(task_route + '/files', headers=other, files={'file': ('task.txt', b'Oops')}).status_code == 404
    assert {item['id'] for item in client.get(task_route, headers=auth).json()['files']} == {parent.json()['id'], child.json()['id']}
    assert client.get(task_route + '/deletion-preview', headers=auth).json() == {'files': 1, 'scheduleItems': 0}
    assert client.get(goal_route + '/deletion-preview', headers=auth).json() == {'files': 1, 'tasksDetached': 1}
    files = list(storage.glob('*'))
    assert len(files) == (0 if in_db else 2) and all(path.suffix == '' for path in files)
    download = API + '/files/' + parent.json()['id']
    assert client.get(download, headers=other).status_code == 404
    assert client.delete(download, headers=other).status_code == 404
    result = client.get(download, headers=auth)
    assert result.content == b'Goal file' and result.headers['content-disposition'].startswith('attachment')
    export = client.get(API + '/me/export', headers=auth)
    assert export.status_code == 200 and export.headers['content-type'] == 'application/zip'
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        document = json.loads(archive.read('planner.json'))
        assert {archive.read(item['archivePath']) for item in document['files']} == {b'Goal file', b'Task file'}
    assert client.delete(goal_route, headers=auth).status_code == 204
    assert client.get(task_route, headers=auth).json()['goalId'] is None
    assert client.get(download, headers=auth).status_code == 404
    assert len(list(storage.glob('*'))) == (0 if in_db else 1)
    assert client.request('DELETE', API + '/me', headers=auth, json={'password': PASSWORD}).status_code == 204
    assert not list(storage.glob('*'))


@pytest.mark.parametrize(('name', 'data', 'code'), [
    ('script.svg', b'<svg/>', 'UNSUPPORTED_FILE_TYPE'),
    ('script.txt', b'\x00\xff', 'FILE_CONTENT_INVALID'),
    ('fake.pdf', b'%PDF-1.7\nfake', 'FILE_CONTENT_INVALID'),
    ('fake.png', b'\x89PNG\r\n\x1a\n', 'FILE_CONTENT_INVALID'),
    ('fake.jpeg', b'\xff\xd8fake\xff\xd9', 'FILE_CONTENT_INVALID'),
    ('fake.docx', b'PK\x03\x04junk', 'FILE_CONTENT_INVALID'),
])
def test_format_checks_reject_fake_content(name, data, code):
    with pytest.raises(AccountError) as error:
        validated_mime(name, data)
    assert error.value.code == code


def test_size_and_actual_docx_structure(planner):
    client, register, storage = planner
    auth, _ = register()
    goal = create(client, auth, '/goals', title='Files')
    route = f'{API}/goals/{goal["id"]}/files'
    invalid = client.post(route, headers=auth, files={'file': ('oversize.txt', b'a' * (10 * 1024 * 1024 + 1))})
    assert invalid.status_code == 413 and invalid.json()['error']['code'] == 'FILE_TOO_LARGE' and not storage.exists()
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('word/document.xml', '<document><body/></document>')
    assert client.post(route, headers=auth, files={'file': ('test.docx', docx.getvalue())}).status_code == 201


def test_real_png_and_pdf_container_structure():
    def chunk(tag, value):
        return len(value).to_bytes(4, 'big') + tag + value + crc32(tag + value).to_bytes(4, 'big')

    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', b'\x00\x00\x00\x01' * 2 + b'\x08\x02\x00\x00\x00') +
           chunk(b'IDAT', compress(b'\x00\x00\x00\x00')) + chunk(b'IEND', b''))
    assert validated_mime('image.PNG', png) == 'image/png'
    pdf = b'%PDF-1.7\nxref\n0 0\ntrailer\n<< /Size 0 >>\nstartxref\n9\n%%EOF\n'
    assert validated_mime('document.pdf', pdf) == 'application/pdf'


def test_calendar_conflicts_and_offline_snapshot_are_owner_scoped(planner):
    client, register, _ = planner
    auth, user = register()
    other, other_user = register()
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    to = start + timedelta(hours=3)
    task = create(client, auth, '/tasks', title='Private task', durationMinutes=30)
    event = create(client, auth, '/calendar-events', title='Private event', startAt=start.isoformat(), endAt=(start+timedelta(hours=1)).isoformat())
    item = create(client, auth, '/schedule-items', title='Private slot', taskId=task['id'], startAt=(start+timedelta(minutes=5)).isoformat(), endAt=(start+timedelta(minutes=35)).isoformat())
    params = {'from': start.isoformat(), 'to': to.isoformat()}
    data = client.get(API+'/calendar', headers=auth, params=params).json()
    assert {data['overlaps'][0]['firstId'], data['overlaps'][0]['secondId']} == {event['id'], item['id']}
    assert not client.get(API+'/calendar', headers=other, params=params).json()['overlaps']
    snapshot = client.get(API+'/offline-snapshot', headers=auth).json()
    assert snapshot['accountId'] == user['id'] and snapshot['timezone'] == 'Europe/Moscow'
    assert snapshot['calendarFrom'] < snapshot['calendarUntil']
    assert [data['id'] for data in snapshot['tasks']] == [task['id']]
    assert [data['id'] for data in snapshot['calendar']['events']] == [event['id']]
    second = client.get(API+'/offline-snapshot', headers=other).json()
    assert second['accountId'] == other_user['id'] and not second['tasks'] and not second['calendar']['events']
    moved = client.patch(API+'/calendar-events/'+event['id'], headers=auth,
                         json={'startAt':(start+timedelta(hours=1)).isoformat(),'endAt':to.isoformat()})
    assert moved.status_code == 200
    assert not client.get(API+'/calendar', headers=auth, params=params).json()['overlaps']


def test_email_change_requires_password_and_updates_login(planner):
    client, register, _ = planner
    auth, user = register()
    path = API + '/me/email'
    new = f'changed-{uuid4().hex}@example.org'
    assert client.post(path, headers=auth, json={'password':'invalid-password','email':new}).status_code == 401
    updated = client.post(path, headers=auth, json={'password':PASSWORD,'email':new.upper()})
    assert updated.status_code == 200 and updated.json()['email'] == new
    assert client.post(API+'/auth/login', json={'email':user['email'],'password':PASSWORD}).status_code == 401
    assert client.post(API+'/auth/login', json={'email':new,'password':PASSWORD}).status_code == 200
