"""保留原任务协议的本机流程：API生成与依赖本机辅助资产的旧克隆，完成后统一归档。"""
from pathlib import Path
import logging
import time
import uuid

from fastapi import HTTPException
from .lan_tasks import ADAPTERS, FINAL, SUCCESS, IMAGE_FIELDS, RESULT_FIELDS, LanTaskBroker

LOG = logging.getLogger(__name__)


class DirectTaskArchive:
    def __init__(self, runtime):
        self.runtime = runtime
        self.pending = {}

    def capture(self, kind, raw, owner):
        item = {'id': raw['id'], 'kind': kind, 'owner_id': owner['device_id'], 'device_name': owner['device_name'],
                'user_name': owner['user_name'], 'created_at': raw.get('created_at', time.time()),
                'status': raw['status'], 'archived': False, 'lan': True, 'execution_device': self.runtime.config.data['device_name']}
        self.runtime.store.save('direct-tasks', kind + ':' + item['id'], item)
        return self.decorate(raw, item)

    @staticmethod
    def decorate(raw, item):
        return {**raw, **{key: item[key] for key in ('owner_id', 'device_name', 'user_name', 'lan', 'execution_device')}}

    def rows(self):
        return [{key: value for key, value in item.items() if key != 'archived'} for item in self.runtime.store.rows('direct-tasks')]

    def sync(self, key, item):
        rt = self.runtime
        try:
            raw = rt.local_request(ADAPTERS[item['kind']][1] + item['id'], method='GET')
            item.update({name: value for name, value in raw.items() if name in RESULT_FIELDS})
            if raw['status'] in SUCCESS or item['kind'] == 'image' and raw['status'] in FINAL and raw.get('images'):
                worker = {'kind': item['kind'], 'record': raw}
                paths = LanTaskBroker.media_paths(worker)
                for index, path in enumerate(paths):
                    image = raw['images'][index] if item['kind'] == 'image' else {}
                    identifier = image['id'] if image else item['id'] if index == 0 else uuid.uuid5(uuid.NAMESPACE_URL, item['id'] + ':upscale').hex
                    if rt.store.get('works', identifier):
                        continue
                    suffix = '.png' if image else '.mp4'
                    folder = rt.root / 'outputs/lan-transfers'
                    folder.mkdir(parents=True, exist_ok=True)
                    staged = folder / (identifier + suffix)
                    rt.download({'base_url': ''}, path, staged)
                    rt.storage.publish(staged, {
                        **{name: value for name, value in image.items() if name in IMAGE_FIELDS},
                        'id': identifier, 'job_id': item['id'], 'owner_id': item['owner_id'], 'device_name': item['device_name'],
                        'user_name': item['user_name'], 'media_type': 'image' if image else 'video', 'source_node': '',
                        'source_job_id': item['id'], 'source_image_id': image.get('id'), 'task_kind': item['kind'],
                        'source_filename': Path(path).name, 'isUpscaleVariant': bool(index) and not image,
                        'created_at': item['created_at'], 'prompt': raw.get('prompt', raw.get('request', {}).get('prompt', '')),
                        'duration': raw.get('duration', 0), 'resolution': raw.get('resolution', ''),
                    })
                    staged.unlink()
                item['archived'] = (raw.get('upscale') or {}).get('status') not in {'queued', 'running'}
            elif raw['status'] in FINAL:
                item['archived'] = True
            rt.store.save('direct-tasks', key, item)
        except (HTTPException, OSError, ValueError) as error:
            LOG.info('原流程作品 %s 归档未完成：%s', item['id'], error)

    def tick(self):
        for item in self.runtime.store.rows('direct-tasks'):
            key = item['kind'] + ':' + item['id']
            if not item['archived'] and (key not in self.pending or self.pending[key].done()):
                self.pending[key] = self.runtime.broker.pool.submit(self.sync, key, item)
        self.pending = {key: future for key, future in self.pending.items() if not future.done()}
