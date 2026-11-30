from test_01_authentication import bearer, client, register, settings


def test_tc_profile_01_profile_patch_persists_and_rejects_service_fields(client):
    """TC-PROFILE-01 | UC-01 | Профиль сохраняет разрешённые изменения и отклоняет email в PATCH."""
    token = register(client).json()['accessToken']
    headers = bearer(token)
    response = client.patch('/api/v1/me', headers=headers, json={
        'firstName': 'Пётр', 'lastName': 'Петров', 'studyGroup': None, 'timezone': 'Asia/Yekaterinburg',
    })
    assert response.status_code == 200
    assert response.json()['firstName'] == 'Пётр'
    assert response.json()['studyGroup'] is None
    assert client.get('/api/v1/me', headers=headers).json() == response.json()
    assert client.patch('/api/v1/me', headers=headers, json={'email': 'other@example.com'}).status_code == 422
    assert client.patch('/api/v1/me', headers=headers, json={'timezone': None}).status_code == 422


def test_tc_profile_02_feedback_is_authenticated_validated_and_stored(client):
    """TC-PROFILE-02 | SD-15 | Обращение требует входа проверяет поля и ограничивает частоту."""
    assert client.post('/api/v1/feedback', json={'subject': 'Тема обращения', 'message': 'Достаточно подробное описание проблемы.'}).status_code == 401
    token = register(client).json()['accessToken']
    headers = bearer(token)
    assert client.post('/api/v1/feedback', headers=headers, json={'subject': 'x', 'message': 'short'}).status_code == 422
    response = client.post('/api/v1/feedback', headers=headers, json={'subject': 'Проблема входа', 'message': 'Не удаётся завершить вход после обновления страницы.'})
    assert response.status_code == 201 and response.json()['id']
    assert client.post('/api/v1/feedback', headers=headers, json={'subject': 'Ещё одна тема', 'message': 'Повторное обращение в короткий промежуток времени.'}).status_code == 429
