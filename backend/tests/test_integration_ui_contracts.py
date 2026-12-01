"""Регрессии объединения: прежний интерфейс и PostgreSQL API."""
from datetime import datetime
from tests.test_final_acceptance import planner,create,API


def test_pg_merge_task_files_list_preserves_owner_and_inherited_files(planner):
    """TC-MERGE-01: список файлов старого экрана содержит свои и унаследованные файлы."""
    client,register,_=planner
    auth,_=register();other,_=register()
    goal=create(client,auth,'/goals',title='Цель с файлами')
    task=create(client,auth,'/tasks',title='Файлы задачи',goalId=goal['id'])
    parent=client.post(API+'/goals/'+goal['id']+'/files',headers=auth,files={'file':('goal.txt',b'Parent','text/plain')})
    child=client.post(API+'/tasks/'+task['id']+'/files',headers=auth,files={'file':('task.txt',b'Child','text/plain')})
    assert parent.status_code==child.status_code==201
    path=API+'/tasks/'+task['id']+'/files'
    files=client.get(path,headers=auth)
    assert files.status_code==200
    assert {item['id'] for item in files.json()}=={parent.json()['id'],child.json()['id']}
    assert all(item['originalName'] and item['sizeBytes']>0 for item in files.json())
    assert client.get(path,headers=other).status_code==404
    assert client.get(path).status_code==401


def test_pg_merge_dashboard_supplies_date_and_completed_count(planner):
    """TC-MERGE-02: главная получает дату и число выполненных задач только своего пользователя."""
    client,register,_=planner
    auth,_=register();other,_=register()
    create(client,auth,'/tasks',title='Выполнено',status='DONE')
    create(client,auth,'/tasks',title='Открыто',status='PLANNED')
    create(client,other,'/tasks',title='Чужая выполненная',status='DONE')
    result=client.get(API+'/dashboard',headers=auth)
    assert result.status_code==200
    body=result.json()
    datetime.strptime(body['date'],'%Y-%m-%d')
    assert body['completedCount']==1
    assert all(isinstance(body[key],list) for key in ['today','overdue','upcoming'])
