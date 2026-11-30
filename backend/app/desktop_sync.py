"""Local SQLite storage and synchronization for an embeddable desktop client."""
from collections.abc import Mapping
from contextlib import closing
import json
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

ENTITIES = ('categories', 'goals', 'tasks', 'notes', 'calendarEvents', 'scheduleItems')


class SyncConflict(Exception):
    """Both replicas changed the same record."""
    def __init__(self, records):
        super().__init__('Both replicas changed the same records.')
        self.records = records


class StaleRevision(Exception):
    pass


class LocalChangesPending(Exception):
    """Local edits arrived while a sync request was running."""


class RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpSync:
    def __init__(self, base_url, access_token, timeout=15):
        url = urlsplit(base_url)
        local = url.hostname in {'127.0.0.1', 'localhost', '::1'}
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or not (url.scheme == 'https' or (local and url.scheme == 'http'))):
            raise ValueError('Synchronization requires HTTPS outside local development.')
        self.url = base_url.rstrip('/') + '/api/v1/sync'
        self.access_token = access_token
        self.timeout = timeout
        self.opener = build_opener(RefuseRedirect())

    def _request(self, method, changes=None, revision=None, account_id=None):
        headers = {'Authorization': 'Bearer ' + self.access_token(), 'Accept': 'application/json'}
        payload = None
        if changes is not None:
            headers.update({'If-Match': revision, 'Content-Type': 'application/json'})
            payload = json.dumps({'accountId': account_id, 'changes': changes}).encode()
        try:
            with self.opener.open(Request(self.url, payload, headers, method=method), timeout=self.timeout) as result:
                return json.load(result)
        except HTTPError as exc:
            if exc.code == 412:
                raise StaleRevision() from exc
            raise

    def pull(self):
        return self._request('GET')

    def push(self, changes, revision, account_id):
        return self._request('POST', changes, revision, account_id)


def index(snapshot):
    return {entity: {row['id']: row for row in snapshot[entity]} for entity in ENTITIES}


def merge(base, local, remote):
    result = {}
    conflicts = []
    for entity in ENTITIES:
        records = {}
        identifiers = base[entity].keys() | local[entity].keys() | remote[entity].keys()
        for identifier in sorted(identifiers):
            old = base[entity].get(identifier)
            ours = local[entity].get(identifier)
            theirs = remote[entity].get(identifier)
            if ours == old or ours == theirs:
                value = theirs
            elif theirs == old:
                value = ours
            else:
                conflicts.append(dict(entity=entity, id=identifier, base=old, local=ours, remote=theirs))
                continue
            if value is not None:
                records[identifier] = value
        result[entity] = records
    if conflicts:
        raise SyncConflict(conflicts)
    for entity, links in {
        'goals': {'categoryId': 'categories'},
        'tasks': {'categoryId': 'categories', 'goalId': 'goals'},
        'scheduleItems': {'taskId': 'tasks'},
    }.items():
        for identifier, record in result[entity].items():
            for field, parent in links.items():
                target = record.get(field)
                if target is not None and target not in result[parent]:
                    conflicts.append(dict(entity=entity, id=identifier, field=field,
                                          missingParent=target))
    if conflicts:
        raise SyncConflict(conflicts)
    return result


def operations(remote, desired):
    changes = []
    deletions = []
    for entity in ENTITIES:
        for identifier, record in sorted(desired[entity].items()):
            before = remote[entity].get(identifier)
            if before != record:
                data = {key: value for key, value in record.items()
                        if key != 'id' and (before is None or value != before.get(key))}
                changes.append(dict(entity=entity, id=identifier, operation='update' if before else 'create', data=data))
        deletions.append([
            dict(entity=entity, id=identifier, operation='delete')
            for identifier in sorted(remote[entity].keys() - desired[entity].keys())
        ])
    for group in reversed(deletions):
        changes.extend(group)
    return changes


class DesktopStore:
    """One SQLite file per local profile and remote account."""
    def __init__(self, path, account_id):
        self.path = path
        self.account_id = str(UUID(account_id))
        empty = json.dumps({entity: {} for entity in ENTITIES})
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS desktop_sync_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    account TEXT NOT NULL, generation INTEGER NOT NULL,
                    local TEXT NOT NULL, base TEXT NOT NULL
                )
            """)
            db.execute('INSERT OR IGNORE INTO desktop_sync_state VALUES (1, ?, 0, ?, ?)',
                       (self.account_id, empty, empty))
            if db.execute('SELECT account FROM desktop_sync_state WHERE id=1').fetchone()[0] != self.account_id:
                raise ValueError('The local database is bound to another account.')

    def _read(self, db):
        generation, local, base = db.execute('SELECT generation, local, base FROM desktop_sync_state').fetchone()
        return generation, json.loads(local), json.loads(base)

    def records(self):
        with closing(sqlite3.connect(self.path)) as db:
            return self._read(db)[1]

    def edit(self, entity, identifier, record: Mapping | None):
        if entity not in ENTITIES:
            raise ValueError('Unknown entity.')
        identifier = str(UUID(identifier))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            _, local, _ = self._read(db)
            if record is None:
                local[entity].pop(identifier, None)
                # Mirror the server-side cascade so later pulls can distinguish a conflict.
                if entity == 'tasks':
                    local['scheduleItems'] = {
                        key: value for key, value in local['scheduleItems'].items()
                        if value['taskId'] != identifier
                    }
                if entity in ('goals', 'categories'):
                    field = 'goalId' if entity == 'goals' else 'categoryId'
                    for related in ('tasks', 'goals') if entity == 'categories' else ('tasks',):
                        for value in local[related].values():
                            if value.get(field) == identifier:
                                value[field] = None
            else:
                local[entity][identifier] = {**record, 'id': identifier}
            db.execute('UPDATE desktop_sync_state SET local=?, generation=generation+1 WHERE id=1',
                       (json.dumps(local),))

    def _server_snapshot(self, reply):
        if reply['accountId'] != self.account_id:
            raise ValueError('The synchronization credentials belong to another account.')
        return index(reply['records'])

    def resolve(self, conflict, selected):
        """Acknowledge the reviewed remote version and keep the user's choice."""
        entity, identifier = conflict['entity'], conflict['id']
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            _, local, base = self._read(db)
            if (local[entity].get(identifier) != conflict['local']
                    or base[entity].get(identifier) != conflict['base']):
                raise LocalChangesPending()
            for records, value in ((base, conflict['remote']), (local, selected)):
                if value is None:
                    records[entity].pop(identifier, None)
                else:
                    records[entity][identifier] = {**value, 'id': identifier}
            db.execute('UPDATE desktop_sync_state SET local=?, base=?, generation=generation+1 WHERE id=1',
                       (json.dumps(local), json.dumps(base)))

    def synchronize(self, transport):
        with closing(sqlite3.connect(self.path)) as db:
            generation, local, base = self._read(db)
            reply = transport.pull()
            for attempt in range(2):
                remote = self._server_snapshot(reply)
                desired = merge(base, local, remote)
                changes = operations(remote, desired)
                if not changes:
                    break
                if len(changes) > 250:
                    raise ValueError('Pending changes exceed the maximum atomic batch size (250).')
                try:
                    reply = transport.push(changes, reply['revision'], self.account_id)
                    break
                except StaleRevision:
                    if attempt:
                        raise
                    reply = transport.pull()
            snapshot = self._server_snapshot(reply)
            encoded = json.dumps(snapshot)
            with db:
                result = db.execute("""
                    UPDATE desktop_sync_state SET local=?, base=?, generation=generation+1
                    WHERE id=1 AND generation=?
                """, (encoded, encoded, generation))
                if not result.rowcount:
                    raise LocalChangesPending()
            return snapshot


def run_sync(store, transport, stop, *, interval=30):
    """Synchronize on login and periodically in a background thread until stopped."""
    if interval <= 0:
        raise ValueError('The sync interval must be positive.')
    failures = 0
    while not stop.is_set():
        try:
            store.synchronize(transport)
        except HTTPError as exc:
            if exc.code != 429 and not 500 <= exc.code < 600:
                raise
            failures += 1
        except (URLError, TimeoutError, LocalChangesPending, StaleRevision):
            failures += 1
        else:
            failures = 0
        stop.wait(interval if not failures else min(300, interval * 2 ** min(failures, 8)))

