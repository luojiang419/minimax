"""对原生视频的静态背景做全帧配准，辅助人工复核固定机位。

示例：python scripts/check_fixed_camera.py video.mp4 --region 0.65,0,0.35,0.36
区域为归一化x,y,width,height，应排除人物、屏幕动画和其他允许移动的部分。
结果仅衡量所选背景，不替代动作、对白和完整提示词的人工验收。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


def check(video: Path, regions: list[list[float]], output: Path, *, quality_level=.015) -> dict:
    if not 0 < quality_level <= 1:
        raise ValueError('特征质量阈值必须在0到1之间')
    output.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(video))
    ok, first = capture.read()
    if not ok:
        raise ValueError('无法解码视频首帧')
    height, width = first.shape[:2]
    fps = capture.get(cv2.CAP_PROP_FPS)
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    gray = cv2.cvtColor(first, cv2.COLOR_BGR2GRAY)
    mask = np.zeros_like(gray)
    for x, y, w, h in regions:
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1-x and 0 < h <= 1-y):
            raise ValueError('背景区域必须落在画面内')
        mask[int(y*height):int((y+h)*height), int(x*width):int((x+w)*width)] = 255
    points = cv2.goodFeaturesToTrack(gray, 600, quality_level, 8, mask=mask)
    if points is None or len(points) < 20:
        raise ValueError('所选背景缺少可用锚点')
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    indices = set(np.linspace(0, count-1, 16).round().astype(int).tolist())
    thumbnails = []
    rows = []
    previous = gray
    frame = first
    index = 0
    while ok:
        current = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        row = {'frame': index, 'seconds': round(index/fps, 4),
               'adjacent_mean_difference': float(cv2.absdiff(previous, current).mean())}
        forward, valid, _ = cv2.calcOpticalFlowPyrLK(
            gray, current, points, None, winSize=(31, 31), maxLevel=4)
        if forward is not None:
            backward, back_valid, _ = cv2.calcOpticalFlowPyrLK(
                current, gray, forward, None, winSize=(31, 31), maxLevel=4)
            good = (valid.ravel() == 1) & (back_valid.ravel() == 1)
            good &= np.linalg.norm(points-backward, axis=2).ravel() < 1.5
            matrix, inliers = (cv2.estimateAffinePartial2D(
                points[good], forward[good], method=cv2.RANSAC, ransacReprojThreshold=1.5)
                if good.sum() >= 20 else (None, None))
            if matrix is not None:
                selected = points[good][inliers.ravel() == 1].reshape(-1, 2)
                span = np.ptp(selected, axis=0) if len(selected) else [0, 0]
                warped = cv2.transform(corners[None], matrix)[0]
                row.update({
                    'inliers': int(inliers.sum()),
                    'coverage_width': float(span[0]/width),
                    'coverage_height': float(span[1]/height),
                    'max_corner_displacement_px': float(np.linalg.norm(warped-corners, axis=1).max()),
                    'scale_change_percent': float((np.hypot(matrix[0, 0], matrix[1, 0])-1)*100),
                    'rotation_degrees': float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))),
                    'translation_px': matrix[:, 2].tolist(),
                })
        row['registration_reliable'] = (row.get('inliers', 0) >= 20
                                        and row.get('coverage_width', 0) >= .25
                                        and row.get('coverage_height', 0) >= .4)
        rows.append(row)
        if index in indices:
            tile = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            tile.thumbnail((240, 420))
            canvas = Image.new('RGB', (240, 445), '#151515')
            canvas.paste(tile, ((240-tile.width)//2, 25))
            ImageDraw.Draw(canvas).text((8, 6), f'{index/fps:.2f}s', fill='white')
            thumbnails.append(canvas)
        previous = current
        index += 1
        ok, frame = capture.read()
    capture.release()
    limits = {'max_corner_displacement_px': float(np.hypot(width, height)*.005),
              'scale_change_percent': 1.0, 'rotation_degrees': .35,
              'adjacent_mean_difference': 12.0}
    flagged = [r['frame'] for r in rows if not r['registration_reliable'] or any(
        abs(r.get(key, 0)) > value for key, value in limits.items())]
    maxima = {key: max(abs(row.get(key, 0)) for row in rows) for key in limits}
    report = {'video': str(video.resolve()), 'width': width, 'height': height, 'fps': fps,
              'decoded_frames': len(rows), 'expected_frames': count, 'regions': regions,
              'feature_quality_level': quality_level, 'initial_feature_count': len(points),
              'thresholds': limits, 'maxima': maxima,
              'unreliable_frames': [r['frame'] for r in rows if not r['registration_reliable']],
              'flagged_frames': flagged, 'automated_background_check_passed': not flagged and len(rows) == count,
              'manual_review_required': True, 'frames': rows}
    (output/'camera-motion.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    sheet = Image.new('RGB', (960, 445*((len(thumbnails)+3)//4)), '#151515')
    for number, tile in enumerate(thumbnails):
        sheet.paste(tile, ((number % 4)*240, (number//4)*445))
    sheet.save(output/'contact-sheet.jpg', quality=92)
    return {key: value for key, value in report.items() if key != 'frames'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--region', action='append', required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--quality-level', type=float, default=.015)
    args = parser.parse_args()
    regions = [list(map(float, value.split(','))) for value in args.region]
    if any(len(region) != 4 for region in regions):
        parser.error('region格式必须为x,y,width,height')
    result = check(args.video, regions, args.output or args.video.parent, quality_level=args.quality_level)
    for key in ['unreliable_frames', 'flagged_frames']:
        result[key+'_count'] = len(result[key])
        result[key] = result[key][:10]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
