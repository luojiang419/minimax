from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.library import paginate_video_files
from app.work_ratings import WorkRatings, install_routes
from app.works_batch import install_routes as install_batch


def test_store_persists_atomic_updates_and_concurrent_independent_ratings(tmp_path):
    path = tmp_path / 'config/ratings.sqlite3'
    store = WorkRatings(path)
    assert store.snapshot() == {} and not path.exists()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: store.set_many([f'clip-{n}.mp4'], n % 5 + 1), range(30)))
    restored = WorkRatings(path)
    assert len(restored.snapshot()) == 30
    restored.set_many(['clip-1.mp4', 'clip-2.mp4'], 5)
    assert restored.snapshot()['clip-2.mp4'] == 5
    restored.set_many(['clip-1.mp4'], 0)
    assert 'clip-1.mp4' not in store.snapshot()
    for invalid in [-1, 6, True, '5']:
        with pytest.raises(ValueError):
            store.set_many(['clip-2.mp4'], invalid)
    assert store.snapshot()['clip-2.mp4'] == 5


def test_rating_api_validates_every_item_before_write_and_image_visibility(tmp_path):
    (tmp_path / 'clip.mp4').write_bytes(b'original')
    principal = SimpleNamespace(role='api', id='key-a')
    images = SimpleNamespace(keys=SimpleNamespace(principal=lambda _: principal),
                             work_items=lambda: [{'filename':'picture.png','key_id':'key-a'}, {'filename':'private.png','key_id':'key-b'}])
    store = WorkRatings(tmp_path / 'ratings.sqlite3')
    app = FastAPI()
    install_routes(app, store, tmp_path, images)
    client = TestClient(app)
    response = client.post('/api/works/ratings', json={'filenames':['clip.mp4','picture.png'],'rating':4})
    assert response.status_code == 200 and len(response.json()['items']) == 2
    assert store.snapshot() == {'clip.mp4':4,'picture.png':4}
    for names, status in [(['clip.mp4','missing.mp4'],404), (['../clip.mp4'],400), (['private.png'],404), ([True],400), ([],400)]:
        assert client.post('/api/works/ratings', json={'filenames':names,'rating':5}).status_code == status
    assert store.snapshot()['clip.mp4'] == 4
    assert client.post('/api/works/ratings', json={'filenames':['clip.mp4'],'rating':True}).status_code == 400
    assert client.post('/api/works/ratings', json={'filenames':['clip.mp4'],'rating':0}).status_code == 200
    assert 'clip.mp4' not in store.snapshot()
    assert (tmp_path / 'clip.mp4').read_bytes() == b'original'


def test_star_filters_apply_before_pagination_across_images_and_videos(tmp_path):
    ratings = {}
    for index in range(260):
        name = f'video-{index}.mp4'
        (tmp_path / name).write_bytes(b'video')
        ratings[name] = 4 if index < 230 else 5
    images = [{'filename':f'image-{i}.png','created_at':i,'media_type':'image','id':str(i)} for i in range(3)]
    ratings.update({'image-0.png':4,'image-1.png':4})
    first = paginate_video_files(tmp_path, [], limit=200, extra_items=images, ratings=ratings, rating=4)
    second = paginate_video_files(tmp_path, [], offset=200, limit=200, extra_items=images, ratings=ratings, rating=4)
    assert first['total'] == second['total'] == 232 and len(second['items']) == 32
    all_items = first['items'] + second['items']
    assert len({item['filename'] for item in all_items}) == 232 and all(item['rating'] == 4 for item in all_items)
    assert paginate_video_files(tmp_path, [], extra_items=images, ratings=ratings, rating=-1)['total'] == 262
    unrated = paginate_video_files(tmp_path, [], extra_items=images, ratings=ratings, rating=0)
    assert unrated['total'] == 1 and unrated['items'][0]['filename'] == 'image-2.png'
    assert paginate_video_files(tmp_path, [], ratings=ratings, rating=5)['total'] == 30
    with pytest.raises(ValueError):
        paginate_video_files(tmp_path, [], ratings=ratings, rating=6)


def test_all_batch_operations_respect_star_filter(tmp_path):
    for name in ['a.mp4','b.mp4','a-2x.mp4','b-2x.mp4']:
        (tmp_path / name).write_bytes(b'video')
    store = WorkRatings(tmp_path / 'ratings.sqlite3')
    store.set_many(['a.mp4','a-2x.mp4'], 5)
    store.set_many(['b.mp4','b-2x.mp4'], 2)

    class Jobs:
        def page_works(self, **kwargs):
            return paginate_video_files(tmp_path, [], **kwargs)
    start = Mock(return_value={'task_id':'starred','status':'running'})
    app = FastAPI()
    install_batch(app, Jobs(), tmp_path, start, lambda _: {'status':'done'}, work_ratings=store)
    client = TestClient(app)
    result = client.post('/api/upscale-batches', json={'rating':5,'mode':'all'}).json()
    assert result['total'] == 1 and start.call_args.args[0]['filename'] == 'a.mp4'
    ticket = client.post('/api/works/download-batches', json={'rating':2,'media_type':'upscaled'}).json()
    assert ticket['total'] == 1
    assert client.post('/api/upscale-batches', json={'rating':7}).status_code == 400
