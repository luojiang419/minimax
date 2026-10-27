"""跟踪本次紫色上衣人物的屏幕横向位移，辅助人工检查左→右迈步。

颜色跟踪只适用于本次已知衣着，不能替代人物身份、真实步态和背景固定的人工验收。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


def check(video: Path, output: Path) -> dict:
    capture = cv2.VideoCapture(str(video))
    fps = capture.get(cv2.CAP_PROP_FPS)
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if fps <= 0:
        capture.release()
        raise ValueError('无法读取有效的视频帧率')
    rows = []
    feet = []
    sample_indices = set(np.linspace(0, max(0, count-1), 48).round().astype(int).tolist())
    width = height = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        height, width = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        purple = cv2.inRange(hsv, np.uint8([115, 55, 45]), np.uint8([165, 255, 255]))
        purple[:int(height*.07)] = 0
        purple[int(height*.85):] = 0
        purple = cv2.morphologyEx(purple, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        components, labels, stats, centers = cv2.connectedComponentsWithStats(purple)
        candidates = [i for i in range(1, components)
                      if stats[i, cv2.CC_STAT_AREA] > width*height*.006
                      and stats[i, cv2.CC_STAT_HEIGHT] > height*.12]
        row = {'frame': len(rows), 'seconds': round(len(rows)/fps, 4)}
        if candidates:
            index = max(candidates, key=lambda i: stats[i, cv2.CC_STAT_AREA])
            x, y, w, h, area = stats[index].tolist()
            row.update({'center_x': float(centers[index][0]/width),
                        'center_y': float(centers[index][1]/height),
                        'bbox': [x/width, y/height, w/width, h/height],
                        'area_fraction': area/(width*height),
                        'candidate_count': len(candidates)})
        rows.append(row)
        if row['frame'] in sample_indices:
            # 保留整幅画面的底部，避免跟随裁切制造“正在走动”的假象。
            crop = Image.fromarray(cv2.cvtColor(frame[int(height*.65):], cv2.COLOR_BGR2RGB))
            crop.thumbnail((200, 135))
            tile = Image.new('RGB', (200, 155), '#151515')
            tile.paste(crop, ((200-crop.width)//2, 20))
            ImageDraw.Draw(tile).text((5, 4), f"{row['seconds']:.2f}s", fill='white')
            feet.append(tile)
    capture.release()
    if not rows:
        raise ValueError('无法解码视频')
    valid = [row for row in rows if 'center_x' in row]
    window = max(1, round(fps*.5))
    start_values = [row['center_x'] for row in rows[:window] if 'center_x' in row]
    end_values = [row['center_x'] for row in rows[-window:] if 'center_x' in row]
    start = float(np.median(start_values)) if start_values else None
    end = float(np.median(end_values)) if end_values else None
    bins = []
    for i in range(0, len(rows), window):
        values = [row['center_x'] for row in rows[i:i+window] if 'center_x' in row]
        if values:
            bins.append(float(np.median(values)))
    reverse = float(np.max(np.maximum.accumulate(bins)-bins)) if bins else None
    displacement = end-start if start is not None and end is not None else None
    complete = len(valid) >= len(rows)*.98 and len(rows) == count and bool(rows)
    passed = (complete and start <= .4 and end >= .6 and displacement >= .25 and reverse <= .08)
    report = {'video': str(video.resolve()), 'width': width, 'height': height, 'fps': fps,
              'decoded_frames': len(rows), 'tracked_frames': len(valid),
              'start_center_x': start, 'end_center_x': end, 'net_rightward_displacement': displacement,
              'max_reverse_excursion': reverse,
              'thresholds': {'start_max': .4, 'end_min': .6, 'net_displacement_min': .25,
                             'reverse_excursion_max': .08, 'tracked_fraction_min': .98},
              'automated_direction_check_passed': passed, 'manual_gait_review_required': True,
              'background_camera_check_required': True, 'frames': rows}
    output.mkdir(parents=True, exist_ok=True)
    (output/'subject-walk.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    sheet = Image.new('RGB', (1200, 155*((len(feet)+5)//6)), '#151515')
    for number, tile in enumerate(feet):
        sheet.paste(tile, ((number % 6)*200, (number//6)*155))
    sheet.save(output/'feet-contact-sheet.jpg', quality=92)
    return {key: value for key, value in report.items() if key != 'frames'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.video, args.output or args.video.parent), ensure_ascii=False, indent=2))
