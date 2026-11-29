"""Attachment storage, download and account export for PostgreSQL."""
import hashlib
import io
import zipfile
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from sqlalchemy import text

from app.accounts import AccountError, DATA_DIR
from app.db.errors import NotFoundError, guarded_write

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_EXPORT_BYTES = 100 * 1024 * 1024


def file_path(storage_root: Path, key: str) -> Path:
    try:
        return storage_root / UUID(key).hex
    except ValueError as exc:
        raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Файл недоступен.') from exc


def attach(db, storage_root, owner, parent_id, parent, file: UploadFile):
    name = (file.filename or '').replace('\\', '/').rsplit('/', 1)[-1].strip()
    if not name or len(name) > 255 or any(ord(char) < 32 for char in name):
        raise AccountError(422, 'VALIDATION_ERROR', 'Укажите корректное имя файла.')
    contents = file.file.read(MAX_FILE_BYTES + 1)
    if not contents or len(contents) > MAX_FILE_BYTES:
        raise AccountError(422, 'VALIDATION_ERROR', 'Размер файла должен быть от 1 байта до 10 МБ.')
    identifier = uuid4()
    key = identifier.hex
    mime = (file.content_type or 'application/octet-stream')[:255]
    with guarded_write(db):
        row = db.execute(text(f"""
            INSERT INTO planner.file_attachments
                (id, user_id, {parent}_id, original_name, mime_type, size_bytes, storage_key, sha256)
            VALUES (:id, :owner, :parent, :name, :mime, :size, :key, :digest)
            RETURNING id, task_id, goal_id, original_name, mime_type, size_bytes, created_at
        """), dict(id=identifier, owner=owner, parent=parent_id, name=name, mime=mime,
                   size=len(contents), key=key, digest=hashlib.sha256(contents).hexdigest())).mappings().one()
        path = file_path(storage_root, key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as target:
                target.write(contents)
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Не удалось сохранить файл.') from exc
        db.info.setdefault('uploaded_paths', []).append(path)
    return row


def download(db, storage_root, owner, file_id):
    row = db.execute(text("""
        SELECT storage_key, original_name FROM planner.file_attachments
        WHERE id=:id AND user_id=:owner
    """), dict(id=file_id, owner=owner)).one_or_none()
    if row is None:
        raise NotFoundError('Файл не найден')
    path = file_path(storage_root, row.storage_key)
    if not path.is_file():
        raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Файл недоступен.')
    return FileResponse(path, media_type='application/octet-stream', filename=row.original_name)


def export_account(db, storage_root, owner, profile):
    import json

    tables = ('categories', 'goals', 'tasks', 'notes', 'calendar_events', 'schedule_items',
              'academic_lessons', 'academic_assignments', 'ai_proposals', 'feedback')
    data = {'profile': profile}
    for table in tables:
        rows = db.execute(text(f'SELECT * FROM planner.{table} WHERE user_id=:owner'),
                          dict(owner=owner)).mappings()
        data[table] = [dict(row) for row in rows]

    attachments = db.execute(text("""
        SELECT id, task_id, goal_id, original_name, mime_type, size_bytes, created_at, storage_key
        FROM planner.file_attachments WHERE user_id=:owner
    """), dict(owner=owner)).mappings().all()
    if sum(row['size_bytes'] for row in attachments) > MAX_EXPORT_BYTES:
        raise AccountError(422, 'EXPORT_TOO_LARGE', 'Объём вложений превышает 100 МБ.')
    data['files'] = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for record in attachments:
            metadata = dict(record)
            path = file_path(storage_root, metadata.pop('storage_key'))
            metadata['archivePath'] = f"files/{metadata['id']}"
            try:
                archive.write(path, metadata['archivePath'])
            except OSError as exc:
                raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Вложение недоступно для выгрузки.') from exc
            data['files'].append(metadata)
        archive.writestr('planner.json', json.dumps(jsonable_encoder(data), ensure_ascii=False))
    return Response(buffer.getvalue(), media_type='application/zip',
                    headers={'Content-Disposition': 'attachment; filename="planner.zip"'})


def drain_file_queue(engine, storage_root: Path):
    """Run from a scheduled worker. Keep failed deletions queued for a retry."""
    with engine.begin() as db:
        keys = db.execute(text("""
            SELECT storage_key FROM planner.file_deletion_queue
            ORDER BY storage_key LIMIT 100 FOR UPDATE SKIP LOCKED
        """)).scalars()
        count = 0
        for key in keys:
            try:
                file_path(storage_root, key).unlink(missing_ok=True)
            except (OSError, AccountError):
                continue
            db.execute(text('DELETE FROM planner.file_deletion_queue WHERE storage_key=:key'), dict(key=key))
            count += 1
        return count


if __name__ == '__main__':
    from app.accounts import AuthSettings
    from app.db.session import get_engine

    print(drain_file_queue(get_engine(), AuthSettings().attachment_path))

