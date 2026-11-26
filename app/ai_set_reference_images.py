"""片场助手参考图的校验、存储与模型输入。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import tempfile
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.datastructures import UploadFile

MAX_IMAGES = 12
MAX_BYTES = 50 * 1024 * 1024
MAX_PIXELS = 50_000_000
IMAGE_PATH = '/api/ai-set/assistant/images/'
IMAGE_ID = re.compile(r'[0-9a-f]{64}')


def normalize_image(file):
    try:
        with Image.open(file, formats=('PNG', 'JPEG', 'WEBP', 'GIF')) as image:
            if image.width * image.height > MAX_PIXELS:
                raise HTTPException(422, '参考图像素过多，请缩小尺寸后重试')
            frame = ImageOps.exif_transpose(image)
            frame.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
            rgba = frame.convert('RGBA')
            rgb = Image.new('RGB', rgba.size, 'white')
            rgb.paste(rgba, mask=rgba.getchannel('A'))
            buffer = BytesIO()
            rgb.save(buffer, format='JPEG', quality=88)
            return buffer.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(422, '无法读取参考图，请选择有效的 PNG、JPG、WEBP 或 GIF') from error


class AssistantImages:
    def __init__(self, root):
        self.root = Path(root) / 'assistant-images'

    def directory(self, account):
        return self.root / hashlib.sha256(account.encode()).hexdigest()[:32]

    def path(self, account, image_id):
        if not IMAGE_ID.fullmatch(image_id):
            raise HTTPException(404, '参考图不存在')
        path = self.directory(account) / (image_id + '.jpg')
        if not path.is_file():
            raise HTTPException(404, '参考图不存在或已移除')
        return path

    def save(self, account, images):
        directory = self.directory(account)
        directory.mkdir(parents=True, exist_ok=True)
        result = []
        for name, data in images:
            image_id = hashlib.sha256(data).hexdigest()
            path = directory / (image_id + '.jpg')
            if not path.exists():
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as file:
                    temp = Path(file.name)
                try:
                    temp.write_bytes(data)
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)
            url = IMAGE_PATH + image_id
            result.append({'kind':'image', 'name':name, 'url':url, 'preview_url':url})
        return result

    def model_parts(self, account, packet):
        images = packet.get('images', [])
        labels = packet.get('image_labels', [])
        if (not isinstance(images, list) or len(images) > MAX_IMAGES
                or not isinstance(labels, list) or (labels and len(labels) != len(images))):
            raise HTTPException(422, '参考图或编号格式无效，每轮最多引用 12 张')
        parts = []
        for index, url in enumerate(images):
            if not isinstance(url, str) or not url.startswith(IMAGE_PATH):
                raise HTTPException(422, '请先在片场助手中添加参考图')
            label = labels[index] if labels else ''
            if not isinstance(label, str) or len(label) > 220:
                raise HTTPException(422, '参考图编号无效')
            data = self.path(account, url[len(IMAGE_PATH):]).read_bytes()
            parts.append({'type':'text', 'text':label or f'@图{index + 1}'})
            parts.append({'type':'image_url', 'image_url':{
                'url':'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')
            }})
        return parts


def install_assistant_images(router, store, owner):
    images = AssistantImages(store.root)

    @router.post('/assistant/images')
    async def upload(request: Request):
        account = await owner(request)
        async with request.form(max_files=MAX_IMAGES, max_fields=0) as form:
            files = form.getlist('files')
            if not files or not all(isinstance(file, UploadFile) for file in files):
                raise HTTPException(422, '请选择参考图片')
            if any(not file.size or file.size > MAX_BYTES for file in files):
                raise HTTPException(413, '每张参考图须为不超过 50 MB 的非空图片')
            normalized = [
                ((file.filename or '参考图')[:180], await asyncio.to_thread(normalize_image, file.file))
                for file in files
            ]
        return {'files': await asyncio.to_thread(images.save, account, normalized)}

    @router.get('/assistant/images/{image_id}')
    async def download(image_id: str, request: Request):
        path = images.path(await owner(request), image_id)
        return FileResponse(path, media_type='image/jpeg',
                            headers={'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'})

    return images
