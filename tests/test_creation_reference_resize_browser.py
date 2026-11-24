"""通过创作页提交高分辨率参考图，检查实际上传字节。"""
import base64
import io
from email import policy
from email.parser import BytesParser

import pytest
from PIL import Image, ImageDraw

from tests.test_image_studio_viewer_browser import expect, open_page
from tests.test_shared_browser_workbench import install

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


def sample(width, height, *, rotated=False):
    image = Image.new('RGB', (width, height), (220, 27, 30))
    ImageDraw.Draw(image).rectangle((width // 2, 0, width, height), fill=(27, 31, 220))
    output = io.BytesIO()
    exif = Image.Exif()
    if rotated:
        exif[274] = 6
    image.save(output, format='JPEG', quality=96, exif=exif)
    return output.getvalue()


def check_large(raw, *, portrait=False):
    with Image.open(io.BytesIO(raw)) as image:
        assert image.width * image.height <= 16_000_000
        assert image.size == ((3265, 4898) if portrait else (4898, 3265))
        if portrait:
            assert image.getpixel((40, 40))[0] > 200
            assert image.getpixel((40, image.height - 40))[2] > 200
        else:
            assert image.getpixel((40, 40))[0] > 200
            assert image.getpixel((image.width - 40, 40))[2] > 200


def test_image_upload_resizes_and_retains_usable_files(studio):
    page, frame, data, errors = open_page(studio)
    oversized = sample(6000, 4000)
    small = sample(200, 120)
    frame.locator('#references').set_input_files([
        {'name': 'bad.png', 'mimeType': 'image/png', 'buffer': b'corrupt'},
        {'name': 'rotated.jpg', 'mimeType': 'image/jpeg', 'buffer': sample(6000, 4000, rotated=True)},
        {'name': 'oversized.jpg', 'mimeType': 'image/jpeg', 'buffer': oversized.ljust(25 * 1024 * 1024, b'\x00')},
        {'name': 'original.jpg', 'mimeType': 'image/jpeg', 'buffer': small},
    ])
    expect(frame.locator('.ref-mention')).to_have_count(3, timeout=15000)
    frame.locator('#prompt-editor').fill('参考图片的颜色')
    frame.locator('#generate').click()
    page.wait_for_function("document.querySelector('#gallery [data-job-id=job-1]') !== null")
    uploads = [base64.b64decode(url.partition(',')[2]) for url in data['submitted'][0]['image']]
    check_large(uploads[0], portrait=True)
    check_large(uploads[1])
    assert len(uploads[1]) <= 24 * 1024 * 1024
    assert uploads[2] == small
    assert not errors


@pytest.mark.parametrize('mode,fields', [
    ('references', ['reference_images', 'reference_images']),
    ('keyframes', ['first_frame', 'last_frame']),
])
def test_video_upload_resizes_each_image_in_order(studio, mode, fields):
    page, _, _, errors, _ = install(studio)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator(f'[data-work-mode="{mode}"]').click()
    oversized = sample(6000, 4000, rotated=True)
    small = sample(200, 120)
    files = [{'name': 'large.jpg', 'mimeType': 'image/jpeg', 'buffer': oversized},
             {'name': 'original.jpg', 'mimeType': 'image/jpeg', 'buffer': small}]
    if mode == 'keyframes':
        for role, item in zip(fields, files):
            page.locator(f'.asset-grid button[data-frame-role="{role}"]').click()
            page.locator('.asset-file-input').set_input_files(item)
    else:
        with page.expect_file_chooser() as chooser:
            page.locator('.asset-grid .add-asset').click()
        chooser.value.set_files(files)
    page.locator('#creation-prompt-editor').fill('浏览器生成测试')
    with page.expect_request('**/api/generate-upload', timeout=20000) as sent:
        page.locator('.generate').click()
    request = sent.value
    content_type = request.headers['content-type'].encode('ascii')
    multipart = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: ' + content_type + b'\r\n\r\n' + request.post_data_buffer)
    images = [(part.get_param('name', header='content-disposition'), part.get_payload(decode=True))
              for part in multipart.iter_parts() if part.get_filename()]
    assert [field for field, _ in images] == fields
    check_large(images[0][1], portrait=True)
    assert len(images[0][1]) <= 20 * 1024 * 1024
    assert images[1][1] == small
    assert not errors
