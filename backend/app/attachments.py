"""Вложения задач: содержимое и метаданные хранятся в той же SQLite-базе."""
from datetime import datetime, timezone
import re
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPBearer
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from app.accounts import AccountError, unauthorized

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TASK_FILES = 20


def initialize_attachments(db):
    db.execute('''CREATE TABLE IF NOT EXISTS task_files (
        id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL, content_type TEXT NOT NULL, size INTEGER NOT NULL,
        created_at TEXT NOT NULL, content BLOB NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS task_files_task_owner ON task_files(task_id,user_id)')


def owned_task(db, task_id, user_id):
    if not db.execute('SELECT id FROM tasks WHERE id=? AND user_id=?', (str(task_id), user_id)).fetchone():
        raise AccountError(404, 'NOT_FOUND', 'Задача не найдена.')


def serialize_file(row):
    return {'id': row['id'], 'taskId': row['task_id'], 'name': row['name'], 'contentType': row['content_type'], 'size': row['size'], 'createdAt': row['created_at']}


def create_attachment_router(accounts):
    router = APIRouter(prefix='/api/v1', tags=['Вложения задач'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials=Depends(bearer)):
        if not credentials:
            raise unauthorized()
        return accounts.current_user(credentials.credentials)

    @router.get('/tasks/{task_id}/files')
    def listing(task_id: UUID, user=Depends(authenticated)):
        with accounts.transaction() as db:
            owned_task(db, task_id, user.id)
            rows = db.execute('SELECT id,task_id,name,content_type,size,created_at FROM task_files WHERE task_id=? AND user_id=? ORDER BY created_at,id', (str(task_id), user.id)).fetchall()
            return [serialize_file(row) for row in rows]

    @router.post('/tasks/{task_id}/files', status_code=201)
    async def upload(task_id: UUID, request: Request, user=Depends(authenticated)):
        with accounts.transaction() as db:
            owned_task(db, task_id, user.id)
        # Ограничиваем всё тело до multipart-разбора, в том числе при chunked upload.
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_FILE_BYTES + 65536:
                raise AccountError(413, 'FILE_TOO_LARGE', 'Максимальный размер файла — 10 МБ.')
            payload.extend(chunk)

        async def receive():
            return {'type': 'http.request', 'body': bytes(payload), 'more_body': False}

        bounded = Request(request.scope, receive)
        try:
            async with bounded.form(max_files=1, max_fields=0) as form:
                file = form.get('file')
                if not isinstance(file, UploadFile) or len(form.multi_items()) != 1:
                    raise AccountError(422, 'VALIDATION_ERROR', 'Выберите один файл для загрузки.')
                name = re.split(r'[/\\]', file.filename or '')[-1].strip()
                if not name or len(name) > 255 or any(ord(char) < 32 or ord(char) == 127 for char in name):
                    raise AccountError(422, 'VALIDATION_ERROR', 'Недопустимое имя файла (до 255 символов).')
                content = await file.read(MAX_FILE_BYTES + 1)
                if len(content) > MAX_FILE_BYTES:
                    raise AccountError(413, 'FILE_TOO_LARGE', 'Максимальный размер файла — 10 МБ.')
                content_type = (file.content_type or 'application/octet-stream')[:255]
        except HTTPException as exc:
            raise AccountError(422, 'VALIDATION_ERROR', 'Не удалось прочитать файл. Повторите загрузку.') from exc
        file_id = str(uuid4())
        with accounts.transaction() as db:
            owned_task(db, task_id, user.id)
            count = db.execute('SELECT count(*) FROM task_files WHERE task_id=? AND user_id=?', (str(task_id), user.id)).fetchone()[0]
            if count >= MAX_TASK_FILES:
                raise AccountError(409, 'FILE_LIMIT', 'К задаче можно прикрепить не более 20 файлов.')
            db.execute('INSERT INTO task_files VALUES(?,?,?,?,?,?,?,?)', (file_id, str(task_id), user.id, name, content_type, len(content), datetime.now(timezone.utc).isoformat(), content))
            return serialize_file(db.execute('SELECT id,task_id,name,content_type,size,created_at FROM task_files WHERE id=?', (file_id,)).fetchone())

    @router.get('/files/{file_id}')
    def download(file_id: UUID, user=Depends(authenticated)):
        with accounts.transaction() as db:
            row = db.execute('SELECT * FROM task_files WHERE id=? AND user_id=?', (str(file_id), user.id)).fetchone()
        if row is None:
            raise AccountError(404, 'NOT_FOUND', 'Файл не найден.')
        return Response(bytes(row['content']), media_type='application/octet-stream', headers={
            'Content-Disposition': "attachment; filename*=UTF-8''" + quote(row['name'], safe=''),
            'Content-Length': str(row['size']),
        })

    @router.delete('/files/{file_id}', status_code=204)
    def delete(file_id: UUID, user=Depends(authenticated)):
        with accounts.transaction() as db:
            removed = db.execute('DELETE FROM task_files WHERE id=? AND user_id=?', (str(file_id), user.id))
            if not removed.rowcount:
                raise AccountError(404, 'NOT_FOUND', 'Файл не найден.')

    return router
