"""One-time, offline import into an EMPTY Docker volume; never overwrite data."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile


def import_data(source: Path, target: Path, owner_uid=None, owner_gid=None):
    source = source.resolve(strict=True)
    target = target.resolve()
    if source == target or source in target.parents or target in source.parents:
        raise ValueError('Source and target directories must be separate.')
    database = source / 'accounts.sqlite3'
    if not database.is_file():
        raise ValueError('Source accounts.sqlite3 was not found.')
    if not (source / 'jwt.key').is_file():
        raise ValueError('Source jwt.key is required to preserve account sessions.')
    if len((source / 'jwt.key').read_text().strip()) < 32:
        raise ValueError('Source jwt.key is invalid.')
    keys = ['jwt.key']
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Source database integrity check failed.')
        has_connections = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='orioks_connections'").fetchone()
        needs_orioks_key = has_connections and db.execute('SELECT 1 FROM orioks_connections LIMIT 1').fetchone()
        orioks_key = source / 'orioks.key'
        if needs_orioks_key and not orioks_key.is_file():
            raise ValueError('Source orioks.key is required for existing ORIOKS connections.')
        if orioks_key.is_file():
            if len(orioks_key.read_bytes()) not in (16, 24, 32):
                raise ValueError('Source orioks.key is invalid.')
            keys.append('orioks.key')
        target.mkdir(parents=True, exist_ok=True)
        if any(target.iterdir()):
            raise ValueError('Target is not empty. Import refused; existing data is preserved.')
        lock = target / '.import.lock'
        with lock.open('x'):
            pass
        published = []
        try:
            with tempfile.TemporaryDirectory(prefix='.import-', dir=target) as staging:
                staging = Path(staging)
                with closing(sqlite3.connect(staging / 'accounts.sqlite3')) as backup:
                    db.backup(backup)
                for name in keys:
                    shutil.copyfile(source / name, staging / name)
                for name in ['accounts.sqlite3', *keys]:
                    staged = staging / name
                    staged.chmod(0o600)
                    if owner_uid is not None and hasattr(os, 'chown'):
                        os.chown(staged, owner_uid, owner_gid if owner_gid is not None else owner_uid)
                    destination = target / name
                    if destination.exists():
                        raise ValueError('Target changed during import. Import stopped.')
                    staged.rename(destination)
                    published.append(destination)
            if owner_uid is not None and hasattr(os, 'chown'):
                os.chown(target, owner_uid, owner_gid if owner_gid is not None else owner_uid)
        except BaseException:
            # Remove only files created by this import, never pre-existing files.
            for destination in published:
                destination.unlink()
            raise
        finally:
            lock.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--owner-uid', type=int)
    parser.add_argument('--owner-gid', type=int)
    args = parser.parse_args()
    try:
        import_data(args.source, args.target, args.owner_uid, args.owner_gid)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'Import failed: {error}\n')
    print('Database snapshot and account keys imported. The source was not modified.')
