"""局域网作品归档、共享路径和按内容复用的上传素材。"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class CollaborationStore:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'outputs/lan-collaboration.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS documents(kind TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(kind,id));
            ''')

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            yield db

    def save(self, kind, key, value):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?)',
                       (kind, key, json.dumps(value, ensure_ascii=False)))
        return value

    def get(self, kind, key):
        with self.db() as db:
            row = db.execute('SELECT data FROM documents WHERE kind=? AND id=?', (kind, key)).fetchone()
        return json.loads(row[0]) if row else None

    def rows(self, kind):
        with self.db() as db:
            rows = db.execute('SELECT data FROM documents WHERE kind=? ORDER BY rowid', (kind,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def delete(self, kind, key):
        with self.db() as db:
            db.execute('DELETE FROM documents WHERE kind=? AND id=?', (kind, key))


class LanStorage:
    def __init__(self, runtime, input_dir, output_dir):
        self.runtime = runtime
        self.input_dir, self.output_dir = Path(input_dir), Path(output_dir)
        self._archive_stamp = None
        self._archives_by_job = {}
        self.cache_dir = runtime.root / 'outputs/upload-cache/lan'
        self.lock = threading.RLock()

    def directory(self):
        return Path(self.runtime.config.data['works_directory'] or self.output_dir)

    def set_paths(self, directory, shared):
        target = Path(directory or self.output_dir)
        if not target.is_absolute():
            raise ValueError('作品保存目录请填写本地、网络驱动器或 UNC 的绝对路径')
        target.mkdir(parents=True, exist_ok=True)
        # 配置时实际写入，确认本机/映射盘/UNC 保存目录可用。
        probe = target / ('.workbench-write-' + self.runtime.config.data['device_id'])
        with probe.open('wb') as file:
            file.write(b'workbench')
            file.flush()
            os.fsync(file.fileno())
        probe.unlink()
        if shared and not shared.startswith('\\\\'):
            raise ValueError('其他设备访问路径请填写 \\\\服务器\\共享目录')
        self.runtime.config.save({'works_directory': str(target), 'shared_directory': shared.rstrip('\\/')})
        return {'works_directory': str(target), 'shared_directory': shared.rstrip('\\/')}

    def material(self, digest):
        item = self.runtime.store.get('materials', digest)
        return item if item and Path(item['path']).is_file() else None

    def upload(self, content: bytes, filename: str, expected: str):
        digest = hashlib.sha256(content).hexdigest()
        if digest != expected:
            raise ValueError('素材 SHA-256 与上传内容不一致')
        with self.lock:
            existing = self.material(digest)
            if existing:
                return {**existing, 'reused': True}
            suffix = Path(filename).suffix.lower()
            if suffix not in {'.png', '.jpg', '.jpeg', '.webp', '.mp4', '.webm', '.mov', '.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg'}:
                raise ValueError('不支持的参考素材格式')
            relative = Path('h3_refs/lan') / (digest + suffix)
            target = self.input_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(suffix + '.upload')
            with temporary.open('wb') as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            temporary.replace(target)
            item = {'id': digest, 'sha256': digest, 'size': len(content), 'filename': Path(filename).name,
                    'path': str(target), 'relative': relative.as_posix(),
                    'url': '/api/reference-input/' + quote(relative.as_posix(), safe='/'),
                    'mime': mimetypes.guess_type(filename)[0] or 'application/octet-stream'}
            self.runtime.store.save('materials', digest, item)
            return {**item, 'reused': False}

    def public_material(self, item):
        return {**{key: value for key, value in item.items() if key != 'path'},
                'thumbnail_url': f"/api/lan/materials/{item['sha256']}/thumbnail"}

    def local_video_source(self, work):
        name = work.get('source_filename')
        if work.get('task_kind') != 'video' or work.get('source_node') or not name or Path(name).name != name:
            return None
        source = self.output_dir / name
        return source if source.is_file() and source.stat().st_size == work['size'] else None

    def archive_sources(self, work):
        for field in ('local_copy_path', 'shared_path'):
            if work.get(field):
                yield Path(work[field])
        source = self.local_video_source(work)
        if source:
            yield source
        if not work.get('source_job_id'):
            return
        index = self.runtime.root / 'config/remote-node-tasks.json'
        try:
            stat = index.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self._archive_stamp:
                records = json.loads(index.read_text(encoding='utf-8-sig'))
                by_job = {}
                for record in records:
                    if record.get('archivedDeleted'):
                        continue
                    key = (record.get('sourceBase'), record.get('id'))
                    by_job[key] = record
                self._archives_by_job = by_job
                self._archive_stamp = stamp
        except (OSError, ValueError):
            return
        record = self._archives_by_job.get((work.get('source_node'), work['source_job_id']), {})
        if work.get('isUpscaleVariant'):
            record = record.get('upscale') or {}
        for field in ('localPath', 'downloadPath'):
            if record.get(field):
                yield Path(record[field])

    @staticmethod
    def save_checked_copy(source, destination, digest):
        temporary = destination.with_suffix(destination.suffix + '.saving')
        with source.open('rb') as incoming, temporary.open('wb') as outgoing:
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if file_digest(temporary) != digest:
            temporary.unlink()
            raise ValueError('作品保存校验失败，源文件保留')
        temporary.replace(destination)

    def work_file(self, work):
        path = Path(work['local_path'])
        if path.is_file():
            return path
        with self.lock:
            current = self.runtime.store.get('works', work['id'])
            if not current:
                return None
            path = Path(current['local_path'])
            if path.is_file():
                return path
            for source in self.archive_sources(current):
                try:
                    if not source.is_file() or source.stat().st_size != current['size']:
                        continue
                    if file_digest(source) != current['sha256']:
                        continue
                except OSError:
                    continue
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self.save_checked_copy(source, path, current['sha256'])
                except OSError:
                    return source
                return path
            return None

    def publish(self, source: Path, work: dict):
        with self.lock:
            directory = self.directory()
            directory.mkdir(parents=True, exist_ok=True)
            from .video_names import upscaled_source_stem, video_date_prefix
            remote_stem = Path(work.get('source_filename', '')).stem
            original_stem = upscaled_source_stem(remote_stem)
            variant = remote_stem[len(original_stem):] if work.get('isUpscaleVariant') and original_stem is not None else ''
            prefix = video_date_prefix(datetime.fromtimestamp(work['created_at'])) if work.get('task_kind') == 'video' else 'lan'
            filename = f"{prefix}-{work['id']}{variant}{source.suffix.lower()}"
            destination = directory / filename
            digest = file_digest(source)
            if source.resolve() != destination.resolve():
                self.save_checked_copy(source, destination, digest)
            share = self.runtime.config.data['shared_directory']
            personal = ''
            if self.runtime.config.data['server_enabled'] and work.get('owner_id') == self.runtime.config.data['device_id']:
                local = self.output_dir / filename
                self.output_dir.mkdir(parents=True, exist_ok=True)
                if local.resolve() != destination.resolve():
                    self.save_checked_copy(source, local, digest)
                personal = str(local)
            record = {**work, 'filename': filename, 'local_path': str(destination), 'sha256': digest,
                      'local_copy_path': personal,
                      'size': destination.stat().st_size, 'shared_path': share + '\\' + filename if share else '',
                      'output': '/api/lan/works/' + work['id'] + '/file', 'url': '/api/lan/works/' + work['id'] + '/file',
                      'lan': True, 'created_at': work.get('created_at', time.time())}
            return self.runtime.store.save('works', work['id'], record)

    def cache_info(self):
        files = [path for path in self.cache_dir.glob('*') if path.is_file()]
        return {'directory': str(self.cache_dir), 'count': len(files),
                'bytes': sum(path.stat().st_size for path in files)}

    def clear_cache(self):
        with self.lock:
            for path in self.cache_dir.glob('*'):
                if path.is_file():
                    path.unlink()
        return self.cache_info()
