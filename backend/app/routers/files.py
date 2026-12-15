"""Attachment storage, download and account export for PostgreSQL."""
import hashlib
import os
import zipfile
from pathlib import Path
from tempfile import TemporaryFile
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.accounts import AccountError
from app.attachment_types import validated_mime
from app.db.errors import NotFoundError, guarded_write
from app.request_logging import logger

MAX_FILE_BYTES = 10 * 1024 * 1024


def file_path(storage_root: Path, key: str) -> Path:
    try:
        return storage_root / UUID(key).hex
    except ValueError as exc:
        raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Файл недоступен.') from exc


def attach(db, storage_root, owner, parent_id, parent, file: UploadFile, *, in_db=False):
    name = (file.filename or '').replace('\\', '/').rsplit('/', 1)[-1].strip()
    if not name or len(name) > 255 or any(ord(char) < 32 for char in name):
        raise AccountError(422, 'VALIDATION_ERROR', 'Укажите корректное имя файла.')
    if not db.scalar(text(f'SELECT 1 FROM planner.{parent}s WHERE id=:id AND user_id=:owner'),
                     dict(id=parent_id, owner=owner)):
        raise NotFoundError('Объект для вложения не найден')
    contents = file.file.read(MAX_FILE_BYTES + 1)
    if len(contents) > MAX_FILE_BYTES:
        raise AccountError(413, 'FILE_TOO_LARGE', 'Размер файла превышает 10 МиБ.')
    if not contents:
        raise AccountError(422, 'VALIDATION_ERROR', 'Выберите непустой файл.')
    identifier = uuid4()
    key = identifier.hex
    mime = validated_mime(name, contents)
    with guarded_write(db):
        row = db.execute(text(f"""
            INSERT INTO planner.file_attachments
                (id, user_id, {parent}_id, original_name, mime_type, size_bytes, storage_key, sha256, content)
            VALUES (:id, :owner, :parent, :name, :mime, :size, :key, :digest, :data)
            RETURNING id, task_id, goal_id, original_name, mime_type, size_bytes, created_at
        """), dict(id=identifier, owner=owner, parent=parent_id, name=name, mime=mime,
                   size=len(contents), key=key, digest=hashlib.sha256(contents).hexdigest(),
                   data=contents if in_db else None)).mappings().one()
        if in_db:
            return row
        path = file_path(storage_root, key)
        created = False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
            created = True
            with os.fdopen(descriptor, 'wb') as target:
                target.write(contents)
        except OSError as exc:
            if created:
                path.unlink(missing_ok=True)
            raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Не удалось сохранить файл.') from exc
        db.info.setdefault('uploaded_paths', []).append(path)
    return row


def download(db, storage_root, owner, file_id):
    row = db.execute(text("""
        SELECT storage_key, original_name, content FROM planner.file_attachments
        WHERE id=:id AND user_id=:owner
    """), dict(id=file_id, owner=owner)).one_or_none()
    if row is None:
        raise NotFoundError('Файл не найден')
    if row.content is not None:
        disposition = "attachment; filename*=UTF-8''" + quote(row.original_name, safe='')
        return Response(row.content, media_type='application/octet-stream',
                        headers={'Content-Disposition': disposition})
    path = file_path(storage_root, row.storage_key)
    if path.is_symlink() or not path.is_file():
        raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Файл недоступен.')
    return FileResponse(path, media_type='application/octet-stream', filename=row.original_name)


def export_account(db, storage_root, owner, profile):
    import json

    tables = ('categories', 'goals', 'tasks', 'notes', 'calendar_events', 'schedule_items',
              'academic_lessons', 'academic_assignments', 'ai_proposals', 'feedback')
    data = {'profile': profile}
    for table in tables:
        condition = " AND status <> 'PENDING'" if table == 'ai_proposals' and not profile.aiHistoryEnabled else ''
        rows = db.execute(text(f'SELECT * FROM planner.{table} WHERE user_id=:owner' + condition),
                          dict(owner=owner)).mappings()
        data[table] = [dict(row) for row in rows]
    connection = db.execute(text("""
        SELECT o.group_id, o.semester_start, o.last_sync_at, o.snapshot, p.settings
        FROM planner.orioks_connections o LEFT JOIN planner.orioks_planning p USING (user_id)
        WHERE o.user_id=:owner
    """), {'owner': owner}).mappings().one_or_none()
    data['orioks'] = dict(connection) if connection else None

    attachments = db.execute(text("""
        SELECT id, task_id, goal_id, original_name, mime_type, size_bytes, created_at, storage_key,
               content IS NOT NULL AS in_db
        FROM planner.file_attachments WHERE user_id=:owner
    """), dict(owner=owner)).mappings().all()
    data['files'] = []
    buffer = TemporaryFile('w+b')
    try:
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for record in attachments:
                metadata = dict(record)
                path = file_path(storage_root, metadata.pop('storage_key'))
                metadata['archivePath'] = f"files/{metadata['id']}"
                if metadata.pop('in_db'):
                    # Read only one attachment into memory at a time.
                    content = db.scalar(text('''SELECT content FROM planner.file_attachments
                                                WHERE id=:id AND user_id=:owner'''),
                                        dict(id=metadata['id'], owner=owner))
                    if content is None:
                        raise OSError('Attachment is unavailable')
                    archive.writestr(metadata['archivePath'], content)
                else:
                    if path.is_symlink() or not path.is_file():
                        raise OSError('Attachment is unavailable')
                    archive.write(path, metadata['archivePath'])
                data['files'].append(metadata)
            archive.writestr('planner.json', json.dumps(jsonable_encoder(data), ensure_ascii=False))
        buffer.seek(0)
    except BaseException as exc:
        buffer.close()
        if isinstance(exc, OSError):
            raise AccountError(503, 'STORAGE_UNAVAILABLE', 'Файлы недоступны для выгрузки.') from exc
        raise

    def chunks():
        with buffer:
            while chunk := buffer.read(1024 * 1024):
                yield chunk

    return StreamingResponse(chunks(), media_type='application/zip',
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


def cleanup_files(engine, storage_root: Path):
    try:
        drain_file_queue(engine, storage_root)
    except SQLAlchemyError:
        logger.warning('Attachment cleanup will retry')


if __name__ == '__main__':
    from app.accounts import AuthSettings
    from app.db.session import get_engine

    print(drain_file_queue(get_engine(), AuthSettings().attachment_path))

