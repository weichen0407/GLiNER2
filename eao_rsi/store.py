import fcntl
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from .schemas import ArtifactRef, RunConfig


class RunError(Exception):
    """An invalid operation on a persisted run."""


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


class RunStore:
    def __init__(self, runs_dir: Path, run_id: str):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', run_id):
            raise RunError('run ID must be 1–96 letters, digits, underscores or hyphens')
        self.run_id = run_id
        self.path = runs_dir / run_id
        self.checkpoint_path = self.path / 'checkpoints.sqlite'
        self.manifest_path = self.path / 'manifest.json'
        self.audit_path = self.path / 'audit.sqlite'

    def create(self, config: RunConfig):
        self.path.mkdir(parents=True, exist_ok=False)
        (self.path / 'artifacts').mkdir()
        with closing(sqlite3.connect(self.audit_path)) as connection, connection:
            connection.execute('''CREATE TABLE events (
                seq INTEGER PRIMARY KEY, event_key TEXT UNIQUE NOT NULL,
                event_type TEXT NOT NULL, ts TEXT NOT NULL, payload TEXT NOT NULL
            )''')
        pending_manifest = self.manifest_path.with_suffix('.json.tmp')
        pending_manifest.write_bytes(json_bytes({
            'schema_version': 1,
            'run_id': self.run_id,
            'thread_id': self.run_id,
            'review_mode': 'step',
            'config': config.model_dump(mode='json'),
            'dependencies': {name: version(name) for name in (
                'langgraph', 'langgraph-checkpoint-sqlite', 'langsmith', 'pydantic', 'PyYAML'
            )},
        }))
        pending_manifest.replace(self.manifest_path)

    def require_existing(self):
        if not self.manifest_path.is_file():
            raise RunError(f'run {self.run_id!r} does not exist')

    @contextmanager
    def lock(self):
        with (self.path / '.writer.lock').open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def manifest_digest(self):
        return sha256(self.manifest_path.read_bytes()).hexdigest()

    def fixture(self, manifest_sha256):
        content = self.manifest_path.read_bytes()
        if sha256(content).hexdigest() != manifest_sha256:
            raise RunError('manifest has changed since this run started')
        return RunConfig.model_validate(json.loads(content)['config']).fixture

    def write_artifact(self, name, value):
        content = json_bytes(value)
        ref = ArtifactRef(name=name, uri=f'artifacts/{name}.json',
                          sha256=sha256(content).hexdigest(), bytes=len(content))
        path = self.path / ref.uri
        if path.exists():
            if path.read_bytes() != content:
                raise RunError(f'artifact {name!r} already exists with different content')
        else:
            pending = path.with_suffix('.json.tmp')
            pending.write_bytes(content)
            pending.replace(path)
        return ref.model_dump(mode='json')

    def read_artifact(self, reference):
        ref = ArtifactRef.model_validate(reference)
        if ref.uri != f'artifacts/{ref.name}.json':
            raise RunError('invalid artifact location')
        content = (self.path / ref.uri).read_bytes()
        if sha256(content).hexdigest() != ref.sha256 or len(content) != ref.bytes:
            raise RunError(f'artifact {ref.name!r} failed integrity check')
        return json.loads(content)

    def event(self, key, event_type, payload):
        encoded = json_bytes(payload).decode()
        with closing(sqlite3.connect(self.audit_path)) as connection, connection:
            connection.execute('''INSERT INTO events (event_key, event_type, ts, payload)
                VALUES (?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING''',
                (key, event_type, datetime.now(timezone.utc).isoformat(), encoded))
            saved = connection.execute(
                'SELECT event_type, payload FROM events WHERE event_key = ?', (key,)
            ).fetchone()
            if saved != (event_type, encoded):
                raise RunError(f'audit event {key!r} already exists with different content')

    def events(self):
        with closing(sqlite3.connect(self.audit_path)) as connection:
            rows = connection.execute(
                'SELECT seq, event_key, event_type, ts, payload FROM events ORDER BY seq'
            ).fetchall()
        return [dict(seq=seq, key=key, event_type=event_type, ts=ts,
                     payload=json.loads(payload)) for seq, key, event_type, ts, payload in rows]
