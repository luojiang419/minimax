"""验证图片工作台下载原始字节和复制原图像素。"""

import io
import threading
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

import pytest
from PIL import Image
from playwright.sync_api import expect

from tests.test_image_studio_viewer_browser import Handler, open_page

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


@pytest.fixture
def remote_images():
    class ImageHandler(Handler):
        def end_headers(self):
            self.send_header('Access-Control-Allow-Origin', '*')
            super().end_headers()

    server = ThreadingHTTPServer(('127.0.0.1', 0), ImageHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('cross_origin', [False, True])
def test_original_download_keeps_studio_and_viewer_usable(studio, remote_images, embedded, cross_origin):
    page, base, data, errors = studio
    if cross_origin:
        data['images'][0]['url'] = remote_images + '/test-image/a.png'
    page, frame, _, _ = open_page(studio, embedded)
    page_url, frame_url = page.url, frame.url
    source = frame.locator('#preview').get_attribute('src')
    with page.expect_download(timeout=4000) as downloading:
        frame.locator('#download').click()
    download = downloading.value
    assert download.suggested_filename == 'qwen-a.png'
    assert download.failure() is None
    with urlopen(source) as original:
        assert download.path().read_bytes() == original.read()
    assert page.url == page_url and frame.url == frame_url
    expect(frame.locator('#download')).to_be_enabled()
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    frame.locator('#zoom').click()
    expect(frame.locator('#imageDialog')).to_be_visible()
    frame.locator('#closeDialog').press('Escape')
    frame.wait_for_function('!document.querySelector("#imageDialog").open')
    frame.locator('#gallery [data-image-id="b"]').click()
    expect(frame.locator('#preview')).to_have_attribute('src', base + '/test-image/b.png')
    assert not errors, errors


@pytest.mark.parametrize('failure', [401, 404, 'network'])
def test_download_failure_keeps_page_and_can_retry(studio, failure):
    page, frame, _, errors = open_page(studio)
    page_url = page.url
    downloads = []
    page.on('download', lambda download: downloads.append(download))

    def fail(route):
        if failure == 'network':
            route.abort()
        else:
            route.fulfill(status=failure, json={'detail': '原图暂时不可下载'})

    page.route('**/test-image/a.png', fail)
    frame.locator('#download').click()
    expect(frame.locator('#notice')).to_contain_text('下载失败')
    expect(frame.locator('#download')).to_be_enabled()
    assert page.url == page_url
    assert not downloads
    if failure == 401:
        expect(frame.locator('#imageConnection')).to_be_visible()
    page.unroute('**/test-image/a.png', fail)
    with page.expect_download():
        frame.locator('#download').click()
    assert not errors, errors


def test_no_image_disables_original_download(studio):
    page, base, data, errors = studio
    data['images'] = []
    page.goto(base + '/image-studio/')
    expect(page.locator('#download')).to_be_disabled()


def test_minimax_expansion_defaults_on_for_text_and_multiple_references(studio):
    page, _, data, errors = studio
    native = 'minimax-image-default'
    expanded = 'minimax-image-heretic-pe'
    workflows = [
        {'id': name, 'name': name, 'type': '图片', 'family': 'MiniMaxImage',
         'supported': True, 'ready': True, 'steps': 6, 'max_references': 16}
        for name in (native, expanded)
    ]
    page.route('**/api/image-studio/workflows', lambda route: route.fulfill(
        json={'defaults': {'图片': native}, 'workflows': workflows},
    ))
    page.route('**/api/image-studio/minimax-image/prepare', lambda route: route.fulfill(json={'state': 'ready'}))
    page, frame, _, _ = open_page(studio)
    switch = frame.get_by_role('checkbox', name='Heretic PE 本地扩写', exact=False)
    expect(switch).to_be_checked()
    frame.get_by_role('textbox', name='创作需求').fill('一个红杯')
    frame.locator('#generate').click()
    frame.wait_for_function('document.querySelector("#generate").disabled === false')
    assert data['submitted'][-1]['workflow_id'] == expanded
    assert data['submitted'][-1]['image'] == []

    output = io.BytesIO()
    Image.new('RGB', (64, 64), 'blue').save(output, format='PNG')
    frame.locator('#references').set_input_files([
        {'name': f'reference-{index}.png', 'mimeType': 'image/png', 'buffer': output.getvalue()}
        for index in (1, 2)
    ])
    expect(frame.locator('#referenceCount')).to_have_text('2 / 16')
    frame.get_by_role('textbox', name='创作需求').fill('结合参考图1和参考图2')
    expect(switch).to_be_enabled()
    frame.locator('#generate').click()
    frame.wait_for_function('document.querySelector("#generate").disabled === false')
    assert data['submitted'][-1]['workflow_id'] == expanded
    assert len(data['submitted'][-1]['image']) == 2

    switch.uncheck()
    page.reload()
    expect(switch).not_to_be_checked()
    frame.get_by_role('textbox', name='创作需求').fill('一个红杯')
    frame.locator('#generate').click()
    frame.wait_for_function('document.querySelector("#generate").disabled === false')
    assert data['submitted'][-1]['workflow_id'] == native
    assert not errors, errors
    expect(page.locator('#copyImage')).to_be_disabled()
    assert not errors, errors


@pytest.mark.parametrize('embedded,original_format', [(False, 'PNG'), (True, 'JPEG')])
def test_copies_original_pixels_to_clipboard(studio, remote_images, embedded, original_format):
    page, base, data, errors = studio
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=base)
    original = Image.new('RGBA', (800, 600), (30, 70, 180, 128))
    source = base
    if original_format == 'JPEG':
        original = original.convert('RGB')
        source = remote_images
    url = source + '/test-image/copy.' + original_format.lower()
    data['images'][0]['url'] = url
    encoded = io.BytesIO()
    original.save(encoded, original_format)
    page.route(url, lambda route: route.fulfill(
        content_type=f'image/{original_format.lower()}',
        headers={'Access-Control-Allow-Origin': '*'}, body=encoded.getvalue(),
    ))
    page, frame, _, _ = open_page(studio, embedded)

    if embedded:
        page.set_viewport_size({'width': 860, 'height': 820})
    expect(frame.locator('#copyImage + #download')).to_be_visible()
    actions = frame.locator('.preview-actions').bounding_box()
    panel = frame.locator('.preview-panel').bounding_box()
    assert actions['x'] + actions['width'] <= panel['x'] + panel['width']
    frame.locator('#copyImage').click()
    expect(frame.locator('#notice')).to_have_text('图片已复制到剪贴板')
    payload = frame.evaluate('''async () => {
        const [item] = await navigator.clipboard.read();
        return Array.from(new Uint8Array(await (await item.getType('image/png')).arrayBuffer()));
    }''')

    with Image.open(io.BytesIO(bytes(payload))) as copied:
        assert copied.format == 'PNG'
        assert copied.size == original.size
        with Image.open(encoded) as decoded:
            expected = decoded.convert('RGBA').getpixel((400, 300))
        actual = copied.convert('RGBA').getpixel((400, 300))
        assert actual[3] == expected[3]
        assert all(abs(a - b) <= 1 for a, b in zip(actual[:3], expected[:3]))
    assert not errors, errors


def test_copy_failure_recovers_after_original_is_available(studio):
    page, base, _, _ = studio
    page.context.grant_permissions(['clipboard-write'], origin=base)
    page, frame, _, errors = open_page(studio)

    def unavailable(route):
        route.fulfill(status=404)

    page.route('**/test-image/a.png', unavailable)
    frame.locator('#copyImage').click()
    expect(frame.locator('#notice')).to_contain_text('图片复制失败：无法读取原图（HTTP 404）')
    expect(frame.locator('#copyImage')).to_be_enabled()
    page.unroute('**/test-image/a.png', unavailable)
    frame.locator('#copyImage').click()
    expect(frame.locator('#notice')).to_have_text('图片已复制到剪贴板')
    assert not errors, errors


def test_new_page_defaults_to_qwen_and_other_models_require_selection(studio):
    page, base, _, errors = studio
    page.add_init_script("localStorage.setItem('minimax-image-studio-draft-v1', JSON.stringify({imageModel:'krea2'}))")
    page.route('**/api/image-studio/workflows', lambda route: route.fulfill(json={
        'defaults': {'图片': '', '视频': ''}, 'workflows': []}))
    page.goto(base + '/image-studio/')
    expect(page.locator('#imageModel')).to_have_value('qwen-image-2.1')
    expect(page.locator('#imageWorkflow option').first).to_have_text('默认：Qwen2.1')
    expect(page.locator('#imageModel')).to_be_disabled()
    page.locator('#imageWorkflow').select_option('__legacy__')
    expect(page.locator('#imageModel')).to_be_enabled()
    page.locator('#imageModel').select_option('krea2')
    expect(page.locator('#imageModel')).to_have_value('krea2')
    assert not errors, errors


def test_pending_download_uses_clicked_image_and_prevents_duplicate_requests(studio):
    page, frame, _, errors = open_page(studio)
    source = frame.locator('#preview').get_attribute('src')
    with urlopen(source) as original:
        content = original.read()
    pending = []

    def hold_download(route):
        if route.request.resource_type == 'fetch':
            pending.append(route)
        else:
            route.continue_()

    page.route('**/test-image/a.png', hold_download)
    frame.locator('#download').click()
    expect(frame.locator('#download')).to_have_text('下载中…')
    expect(frame.locator('#download')).to_be_disabled()
    frame.locator('#gallery [data-image-id="b"]').click()
    expect(frame.locator('#download')).to_be_disabled()
    # 即使切图或重复触发，也只能完成最初点击的那一张下载。
    frame.locator('#download').evaluate('el=>el.click()')
    assert len(pending) == 1
    with page.expect_download() as downloading:
        pending[0].fulfill(content_type='image/png', body=content)
    assert downloading.value.suggested_filename == 'qwen-a.png'
    assert downloading.value.path().read_bytes() == content
    expect(frame.locator('#download')).to_be_enabled()
    expect(frame.locator('#preview')).to_have_attribute('src', source.replace('/a.png', '/b.png'))
    assert not errors, errors
