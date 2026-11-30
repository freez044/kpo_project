"""Недостающие проверки ЛР 5; существующие сценарии не копируются."""
from datetime import datetime,timedelta,timezone
from itertools import product
import sqlite3
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_01_authentication import settings,client,register,bearer
from test_02_personal_tasks import authorized
from test_09_orioks_planning import planning,setup,apply


@pytest.mark.parametrize('length',[1,2,199,200],ids=['min-1','near-min-2','near-max-199','max-200'])
def test_tc_des_01_task_title_accepted_boundaries(authorized,length):
    """TC-DES-01 | SD-02 | Допустимые края длины названия задачи."""
    title='А'*length
    response=authorized.post('/api/v1/tasks',json={'title':title})
    assert response.status_code==201,response.text
    saved=authorized.get('/api/v1/tasks/'+response.json()['id'])
    assert saved.json()['title']==title


@pytest.mark.parametrize('length',[1,9999,10000],ids=['one-1','near-max-9999','max-10000'])
def test_tc_des_02_task_description_accepted_boundaries(authorized,length):
    """TC-DES-02 | SD-02 | Допустимые границы описания задачи."""
    description='Б'*length
    response=authorized.post('/api/v1/tasks',json={'title':'Граница описания','description':description})
    assert response.status_code==201,response.text
    assert authorized.get('/api/v1/tasks/'+response.json()['id']).json()['description']==description


@pytest.mark.parametrize('duration,expected',[(1,201),(1440,201),(1441,422)],ids=['min-1','max-1440','above-max-1441'])
def test_tc_des_03_task_duration_boundaries(authorized,duration,expected):
    """TC-DES-03 | SD-02 | Края длительности задачи без повторения уже проверенного нуля."""
    before=authorized.get('/api/v1/tasks').json()
    response=authorized.post('/api/v1/tasks',json={'title':'Граница длительности','durationMinutes':duration})
    assert response.status_code==expected,response.text
    if expected==201:assert response.json()['durationMinutes']==duration
    else:assert authorized.get('/api/v1/tasks').json()==before


@pytest.mark.parametrize('status',['DONE','CANCELLED'])
def test_tc_des_04_future_terminal_tasks_are_not_overdue(authorized,status):
    """TC-DES-04 | SD-09 | Две недостающие строки таблицы решений о просрочке."""
    response=authorized.post('/api/v1/tasks',json={'title':'Будущий срок','status':status,'deadline':(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()})
    assert response.status_code==201
    assert response.json()['isOverdue'] is False
    assert authorized.get('/api/v1/tasks',params={'overdue':True}).json()==[]


# Шесть сочетаний с HIGH уже перебирает TC-TASK-10; здесь оставшиеся 18.
COMBINATIONS=list(product(['BACKLOG','PLANNED','IN_PROGRESS','IN_HOLD','DONE','CANCELLED'],['LOW','MEDIUM','URGENT']))
@pytest.mark.parametrize('status,priority',COMBINATIONS,ids=[s+'-'+p for s,p in COMBINATIONS])
def test_tc_des_05_remaining_status_priority_combinations(authorized,status,priority):
    """TC-DES-05 | SD-04 | Остальные сочетания статуса и приоритета дополняют полный набор 6×4."""
    task=authorized.post('/api/v1/tasks',json={'title':'Матрица статуса и приоритета','description':'Сохранить поля'}).json()
    response=authorized.patch('/api/v1/tasks/'+task['id'],json={'status':status,'priority':priority})
    assert response.status_code==200,response.text
    saved=authorized.get('/api/v1/tasks/'+task['id']).json()
    assert (saved['status'],saved['priority'])==(status,priority)
    assert bool(saved['completedAt'])==(status=='DONE')
    assert saved['title']==task['title'] and saved['description']==task['description']


def test_tc_des_06_expired_orioks_preview_cannot_create_tasks(planning,settings):
    """TC-DES-06 | SD-10 | Истёкший preview отклоняется без частичного импорта."""
    local,_,_=planning
    preview=setup(local).json()
    # Управляемое предусловие на отдельной тестовой БД, без ожидания 15 минут.
    with sqlite3.connect(settings.database_path) as db:db.execute('UPDATE orioks_previews SET expires_at=0 WHERE id=?',(preview['previewId'],))
    response=apply(local,preview)
    assert response.status_code==409
    assert response.json()['error']['code']=='PREVIEW_EXPIRED'
    assert local.get('/api/v1/tasks').json()==[]


def test_tc_des_07_ambiguous_orioks_group_preserves_cached_schedule(planning):
    """TC-DES-07 | SD-06 | Неоднозначная группа не заменяет ранее загруженное расписание."""
    local,upstream,_=planning
    assert local.post('/api/v1/orioks/planning/schedule',json={}).status_code==200
    previous=local.get('/api/v1/orioks/planning').json()['schedule']
    original=upstream.get
    def ambiguous(path,**options):
        if path=='/schedule/groups':return [{'id':1,'name':'ПИН-31'},{'id':2,'name':'ПИН-31'}]
        return original(path,**options)
    upstream.get=ambiguous
    response=local.post('/api/v1/orioks/planning/schedule',json={})
    assert response.status_code==409
    assert response.json()['error']['code']=='ORIOKS_GROUP_AMBIGUOUS'
    assert local.get('/api/v1/orioks/planning').json()['schedule']==previous


@pytest.mark.parametrize('endpoint',['schedule','preview'])
def test_tc_des_08_orioks_planning_requires_connected_snapshot(authorized,endpoint):
    """TC-DES-08 | SD-06, SD-10 | Авторизация без снимка ОРИОКС недостаточна для планирования."""
    response=authorized.post('/api/v1/orioks/planning/'+endpoint,json={})
    assert response.status_code==409
    assert response.json()['error']['code']=='ORIOKS_NOT_READY'
    assert authorized.get('/api/v1/tasks').json()==[]


@pytest.mark.parametrize('extra,expected',[(0,201),(1,413)],ids=['exact-10-MiB','over-10-MiB'])
def test_tc_des_09_real_attachment_size_boundary(authorized,extra,expected):
    """TC-DES-09 | SD-12 | Реальный лимит 10 MiB проверяется без уменьшения константы."""
    task=authorized.post('/api/v1/tasks',json={'title':'Размер вложения'}).json()
    response=authorized.post('/api/v1/tasks/'+task['id']+'/files',files={'file':('boundary.txt',b'x'*(10*1024*1024+extra),'text/plain')})
    assert response.status_code==expected,response.text
    files=authorized.get('/api/v1/tasks/'+task['id']+'/files').json()
    assert len(files)==(1 if expected==201 else 0)
    if expected==201:assert files[0]['size']==10*1024*1024


@pytest.mark.parametrize('length,expected',[(255,201),(256,422)],ids=['max-name-255','long-name-256'])
def test_tc_des_10_attachment_filename_boundaries(authorized,length,expected):
    """TC-DES-10 | SD-12 | Длина имени вложения 255 и 256 символов."""
    task=authorized.post('/api/v1/tasks',json={'title':'Имя вложения'}).json()
    response=authorized.post('/api/v1/tasks/'+task['id']+'/files',files={'file':('a'*(length-4)+'.txt',b'test','text/plain')})
    assert response.status_code==expected,response.text
    assert len(authorized.get('/api/v1/tasks/'+task['id']+'/files').json())==(expected==201)


@pytest.mark.parametrize('length,expected',[(99,201),(100,201),(101,422)],ids=['near-max-99','max-100','long-101'])
def test_tc_des_11_registration_name_boundaries(client,length,expected):
    """TC-DES-11 | SD-01 | Верхняя граница имени при регистрации."""
    response=register(client,firstName='И'*length)
    assert response.status_code==expected,response.text
    if expected==201:assert len(response.json()['user']['firstName'])==length


def test_tc_des_12_null_timezone_returns_validation_error(settings):
    """TC-DES-12 | UC-01 | Неверный обязательный timezone должен отклоняться управляемой ошибкой."""
    with TestClient(create_app(settings),raise_server_exceptions=False) as local:
        auth=register(local).json()
        response=local.patch('/api/v1/me',headers=bearer(auth['accessToken']),json={'timezone':None})
        assert response.status_code==422,response.text
