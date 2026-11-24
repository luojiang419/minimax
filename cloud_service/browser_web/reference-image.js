const MIB = 1024 * 1024;
const MAX_PIXELS = 16_000_000;
const MAX_EDGE = 8192;
export const IMAGE_STUDIO_REFERENCE_BYTES = 24 * MIB;
const LOCAL_VIDEO_REFERENCE_BYTES = 20 * MIB;
const localVideoImages = new WeakMap();

function encode(canvas, type, quality) {
  return new Promise(resolve => canvas.toBlob(resolve, type, quality));
}

export async function prepareReferenceImage(file, maxBytes) {
  let bitmap;
  const label = file.name || '参考图片';
  try {
    bitmap = await createImageBitmap(file, {imageOrientation:'from-image'});
  } catch (cause) {
    throw new Error(`无法读取参考图片：${label}`, {cause});
  }
  try {
    const {width, height} = bitmap;
    let scale = Math.min(1, MAX_EDGE / Math.max(width, height), Math.sqrt(MAX_PIXELS / (width * height)));
    if (scale === 1 && file.size <= maxBytes) {
      const suffix = label.split('.').at(-1).toLowerCase();
      const mime = {png:'image/png', jpg:'image/jpeg', jpeg:'image/jpeg', jfif:'image/jpeg', webp:'image/webp'}[suffix];
      return file.type || !mime ? file : new File([file], label, {type:mime, lastModified:file.lastModified});
    }

    const canvas = document.createElement('canvas');
    const jpeg = /image\/jpe?g/i.test(file.type) || /\.(jpe?g|jfif)$/i.test(label);
    const compressedType = jpeg ? 'image/jpeg' : 'image/webp';
    const compressedSuffix = jpeg ? 'jpg' : 'webp';
    let previousSize = '';
    while (true) {
      const targetWidth = Math.max(1, Math.floor(width * scale));
      const targetHeight = Math.max(1, Math.floor(height * scale));
      const size = `${targetWidth}x${targetHeight}`;
      if (size === previousSize) break;
      previousSize = size;
      canvas.width = targetWidth;
      canvas.height = targetHeight;
      const context = canvas.getContext('2d');
      if (!context) break;
      context.imageSmoothingQuality = 'high';
      context.drawImage(bitmap, 0, 0, targetWidth, targetHeight);

      const result = (blob, suffix) => new File([blob], label.replace(/\.[^.]+$/, '') + '.' + suffix,
        {type:blob.type, lastModified:file.lastModified});
      const lossless = await encode(canvas, 'image/png');
      if (lossless?.size && lossless.size <= maxBytes) return result(lossless, 'png');

      let smallest = lossless?.size || Infinity;
      for (const quality of [0.98, 0.95, 0.92]) {
        const blob = await encode(canvas, compressedType, quality);
        if (blob?.type !== compressedType || !blob.size) continue;
        if (blob.size <= maxBytes) return result(blob, compressedSuffix);
        smallest = Math.min(smallest, blob.size);
      }
      // Use the original pixels for each retry to avoid accumulating resampling loss.
      scale *= Math.max(0.65, Math.min(0.90, Math.sqrt(maxBytes / smallest) * 0.97));
    }
    throw new Error(`参考图片无法适配上传容量：${label}`);
  } finally {
    bitmap.close();
  }
}

export function prepareLocalVideoImage(file) {
  if (!localVideoImages.has(file)) {
    const prepared = prepareReferenceImage(file, LOCAL_VIDEO_REFERENCE_BYTES).catch(error => {
      localVideoImages.delete(file);
      throw error;
    });
    localVideoImages.set(file, prepared);
  }
  return localVideoImages.get(file);
}
