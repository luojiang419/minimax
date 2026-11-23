"""演员范围、遮罩缺失与镜头时间对齐的行为验收。"""

import unittest

import numpy as np

from app.clone_region import (
    _replace_region_edge_background,
    align_region_result,
    match_region_appearance,
    neutralize,
    region_prompt,
    validate_regions,
)
from app.clone_region_worker import (
    fuse_tracking_masks,
    resize_masks,
    tracking_quality_warnings,
    validate_tracking_stats,
)


class RegionTests(unittest.TestCase):
    def test_edge_background_replacement_preserves_soft_matte_without_bright_spill(self):
        frame = np.full((32, 32, 3), 245, np.uint8)
        mask = np.zeros((32, 32), np.uint8)
        mask[6:26, 6:26] = 255
        frame[8:24, 8:24] = [45, 25, 20]
        frame[7, 7:25] = 180
        import cv2

        distance = cv2.distanceTransform((mask > 0).astype(np.uint8), cv2.DIST_L2, 5)
        alpha = np.clip(distance / 4, 0, 1)
        alpha = alpha * alpha * (3 - 2 * alpha)
        target = np.full_like(frame, 20)

        cleaned, count = _replace_region_edge_background(frame, mask, alpha, target)

        self.assertGreater(count, 0)
        self.assertLess(int(cleaned[7, 12].mean()), int(frame[7, 12].mean()))
        self.assertGreaterEqual(int(cleaned[8, 12].mean()), int(target[8, 12].mean()))
        self.assertLess(int(cleaned[8, 12].mean()), int(frame[8, 12].mean()))

    def test_regions_round_to_frames_and_reject_overlap_or_unsafe_values(self):
        region = {"start": .01, "end": 1, "box": [.2, .2, .5, .8]}
        self.assertEqual(validate_regions([region], 2)[0]["start"], 0)
        self.assertEqual(validate_regions([{**region, "fill": "track"}], 2)[0]["fill"], "track")
        for bad in ([region, region], [{**region, "end": 3}], [{**region, "start": True}],
                    [{**region, "box": [0, 0, float("nan"), 1]}], [{**region, "fill": "guess"}],
                    [{**region, "box": [0, 0, 1, 1]}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_regions(bad, 2)

    def test_mask_limits_actor_region_and_reports_missing_frames(self):
        source = np.full((48, 32, 32, 3), 220, np.uint8)
        masks = np.zeros((48, 32, 32), np.uint8)
        masks[:10, 10:15, 10:15] = 255
        masks[:24, 25:30, 25:30] = 255
        regions = validate_regions([{"start": 0, "end": 1, "box": [.2, .2, .6, .6]}], 2)
        edited, selected, stats = neutralize(source, masks, regions)
        self.assertEqual(stats[0]["missing_frames"], 14)
        np.testing.assert_array_equal(edited[:, 25:30, 25:30], source[:, 25:30, 25:30])
        np.testing.assert_array_equal(edited[24:], source[24:])
        self.assertFalse(np.any(selected[:, 25:30, 25:30]))
        regions[0]["fill"] = "box"
        _, _, stats = neutralize(source, masks, regions)
        self.assertEqual(stats[0]["missing_frames"], 0)

    def test_alignment_corrects_early_cut_and_preserves_unselected_scene(self):
        source = np.concatenate([np.full((12, 48, 64, 3), 30, np.uint8), np.full((12, 48, 64, 3), 160, np.uint8),
                                 np.full((24, 48, 64, 3), 220, np.uint8)])
        generated = np.concatenate([source[:10], source[12:24], source[24:], source[-2:]])
        generated[:, 20:28, 20:28] = [220, 0, 0]
        regions = validate_regions([{"start": 0, "end": 1, "box": [.2, .2, .6, .7]}], 2)
        aligned, plan = align_region_result(source, generated, regions)
        self.assertEqual(plan["preserved_frames"], 24)
        self.assertEqual(len(aligned), 48)
        np.testing.assert_array_equal(aligned[24:], source[24:])
        self.assertEqual(int(aligned[11, 0, 0, 0]), 30)
        self.assertEqual(int(aligned[12, 0, 0, 0]), 160)

    def test_alignment_refuses_unrelated_generated_scene(self):
        source = np.zeros((48, 48, 64, 3), np.uint8)
        generated = np.full_like(source, 255)
        with self.assertRaisesRegex(ValueError, "不匹配"):
            align_region_result(source, generated, [{"start": 0, "end": 2, "box": [.2, .2, .5, .5]}])
        with self.assertRaisesRegex(ValueError, "不匹配"):
            align_region_result(
                source, generated,
                [{"start": 0, "end": 2, "box": [.1, 0, .9, .98], "fill": "track"}],
                allow_tracked_closeup=True,
            )

    def test_tracked_closeup_recovers_source_background_despite_generation_shift(self):
        source = np.full((24, 48, 64, 3), 40, np.uint8)
        generated = np.full_like(source, 120)
        generated[:, 4:46, 10:54] = [210, 35, 25]
        source_masks = np.zeros(source.shape[:3], np.uint8)
        generated_masks = np.zeros(generated.shape[:3], np.uint8)
        source_masks[:, 5:46, 11:53] = 255
        generated_masks[:, 4:46, 10:54] = 255
        regions = validate_regions([
            {"start": 0, "end": 1, "box": [.1, 0, .9, .98], "fill": "track"},
        ], 1)

        aligned, plan = align_region_result(
            source, generated, regions, source_masks, generated_masks,
        )

        self.assertTrue(plan["alignment_warnings"])
        self.assertEqual(plan["composite"]["outside_mask_source_max_error"], 0)
        np.testing.assert_array_equal(aligned[:, :, :5], source[:, :, :5])

    def test_tracked_alignment_only_composites_person_mask(self):
        source = np.full((48, 48, 64, 3), 40, np.uint8)
        generated = source.copy()
        generated[:, :, :] = [45, 45, 45]
        generated[:, 14:34, 24:40] = [230, 20, 10]
        source_masks = np.zeros(source.shape[:3], np.uint8)
        generated_masks = np.zeros(generated.shape[:3], np.uint8)
        source_masks[:24, 16:34, 22:38] = 255
        generated_masks[:24, 14:34, 24:40] = 255
        regions = validate_regions([{"start": 0, "end": 1, "box": [.3, .2, .7, .8], "fill": "track"}], 2)
        aligned, plan = align_region_result(source, generated, regions, source_masks, generated_masks)
        self.assertEqual(plan["schema"], "clone.region-alignment/v2")
        self.assertTrue(plan["background_source_preserved"])
        self.assertEqual(plan["composite"]["outside_mask_source_max_error"], 0)
        np.testing.assert_array_equal(aligned[:, 0:8], source[:, 0:8])
        np.testing.assert_array_equal(aligned[24:], source[24:])
        self.assertGreater(int(aligned[10, 24, 30, 0]), 40)

    def test_tracked_composite_removes_source_outline_and_generated_background_halo(self):
        source = np.full((24, 48, 64, 3), 20, np.uint8)
        source[:, 8:40, 16:48] = 245  # 旧演员及其高亮轮廓。
        generated = np.full_like(source, 70)  # 生成背景更亮，足以暴露外扩蒙版带来的光边。
        generated[:, 12:36, 20:44] = [210, 35, 25]
        source_masks = np.zeros(source.shape[:3], np.uint8)
        generated_masks = np.zeros(generated.shape[:3], np.uint8)
        source_masks[:, 8:40, 16:48] = 255
        generated_masks[:, 12:36, 20:44] = 255
        regions = validate_regions([
            {"start": 0, "end": 1, "box": [.2, .1, .8, .9], "fill": "track"},
        ], 1)

        aligned, plan = align_region_result(
            source, generated, regions, source_masks, generated_masks,
        )

        self.assertEqual(plan["composite"]["edge_method"], "background_replacement_distance_matte")
        self.assertGreater(plan["composite"]["source_outline_cleanup_pixels"], 0)
        self.assertLess(int(aligned[10, 24, 16, 0]), 80)
        self.assertGreater(int(aligned[10, 24, 32, 0]), 150)
        np.testing.assert_array_equal(aligned[:, :4, :4], source[:, :4, :4])

    def test_local_appearance_match_reduces_color_and_detail_gap(self):
        import cv2

        rng = np.random.default_rng(20261013)
        source = np.clip(
            np.full((96, 128, 3), [85, 105, 125], np.int16)
            + rng.integers(-18, 19, (96, 128, 1)),
            0, 255,
        ).astype(np.uint8)
        generated = cv2.GaussianBlur(source, (0, 0), 1.4).astype(np.int16)
        generated = np.clip(generated + np.array([18, -9, -14]), 0, 255).astype(np.uint8)
        generated[30:70, 48:80] = [210, 35, 25]
        mask = np.zeros((96, 128), np.uint8)
        mask[30:70, 48:80] = 255

        matched, state, stats = match_region_appearance(source, generated, mask)

        self.assertIsNotNone(state)
        self.assertTrue(stats["applied"])
        self.assertLess(stats["lab_delta_after"], stats["lab_delta_before"])
        self.assertLess(abs(stats["detail_ratio_after"] - 1), abs(stats["detail_ratio_before"] - 1))
        self.assertGreater(int(matched[50, 60, 0]), int(matched[50, 60, 1]) * 2)

    def test_tracking_quality_rejects_empty_jump_or_background_capture(self):
        good = {"fill": "track", "missing_frames": 0, "max_area_jump": 1.2, "max_frame_coverage": .2}
        validate_tracking_stats([good])
        self.assertEqual(tracking_quality_warnings([{**good, "max_area_jump": 9}]),
                         ["第 1 段人物轮廓面积突变 9.0 倍，请重点复核"])
        validate_tracking_stats([{**good, "max_area_jump": 9}], strict_area=False)
        for bad in ({**good, "missing_frames": 1}, {**good, "max_area_jump": 9},
                    {**good, "max_frame_coverage": .9}):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                validate_tracking_stats([bad])

    def test_tracking_identity_accepts_only_overlapping_quality_components(self):
        tracking = np.zeros((1, 32, 32), np.uint8)
        tracking[0, 8:16, 8:16] = 255
        quality = np.zeros_like(tracking)
        quality[0, 6:24, 7:17] = 255  # 同一人物的完整身体，与轨迹相交。
        quality[0, 3:9, 25:31] = 255  # 另一个不相交的人物/物体。
        fused = fuse_tracking_masks(tracking, quality)
        self.assertTrue(np.all(fused[0, 16:24, 8:16] == 255))
        self.assertFalse(np.any(fused[0, 3:9, 25:31]))

    def test_saved_tracking_masks_resize_to_final_generation_resolution(self):
        masks = np.zeros((2, 8, 12), np.uint8)
        masks[:, 2:6, 3:9] = 255
        resized = resize_masks(masks, (4, 6))
        self.assertEqual(resized.shape, (2, 4, 6))
        self.assertEqual(set(np.unique(resized)), {0, 255})

    def test_prompt_preserves_unselected_people(self):
        prompt = region_prompt({"images": ["front", "back"], "description": "red jacket"}, 2,
                               [{"start": 0, "end": .5, "box": [.2, .2, .5, .5]},
                                {"start": 1, "end": 2, "box": [.2, .2, .5, .5]}])
        self.assertIn("<Picture 1>, <Picture 2>", prompt)
        self.assertIn("[Shot 2] At 00:00.500", prompt)
        self.assertIn("Retain this unmasked source shot and all its people unchanged", prompt)
        self.assertIn("partially_preserved", prompt)
        self.assertIn("white balance", prompt)

    def test_prompt_locks_closeup_cut_and_face_detail(self):
        prompt = region_prompt(
            {"prepared_images": ["front", "side", "detail"], "detail_reference_index": 3},
            6,
            [
                {"start": 0, "end": 4, "box": [.3, 0, .7, 1]},
                {"start": 4, "end": 6, "box": [.1, 0, .9, .98]},
            ],
            source_shots=[
                {"start": 4.04, "end": 6, "events": [{"description": "hands lift dark sunglasses onto the face"}]},
            ],
        )
        self.assertIn("<Picture 3> is the verified face", prompt)
        self.assertIn("Preserve the hard source cut", prompt)
        self.assertIn("Never convert this close-up into a full-body", prompt)
        self.assertIn("hands lift dark sunglasses", prompt)
        self.assertIn("a prop absent from the identity pictures must not be removed", prompt)

    def test_prompt_does_not_invent_cuts_for_tracking_reinitialization(self):
        regions = validate_regions([
            {"start": 0, "end": 1, "box": [.3, 0, .7, 1], "fill": "track"},
            {"start": 1, "end": 1.5, "box": [.3, 0, .7, 1], "fill": "track", "prompt_cut": False},
            {"start": 1.5, "end": 2, "box": [.3, 0, .7, 1], "fill": "track", "prompt_cut": False},
        ], 2)
        prompt = region_prompt({"images": ["front"]}, 2, regions)
        self.assertNotIn("At 00:01.000", prompt)
        self.assertNotIn("At 00:01.500", prompt)
        self.assertFalse(regions[1]["prompt_cut"])

    def test_progress_does_not_restart_for_each_crop(self):
        import io
        import json
        import tempfile
        from contextlib import redirect_stdout
        from pathlib import Path
        from unittest.mock import patch

        from app.clone_region_worker import main

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = root / 'request.json'
            request.write_text(json.dumps({'source':'clip.mp4','directory':str(root),'size':[32,32],
                'regions':[{'start':0,'end':1,'box':[.1,.1,.4,.4],'fill':'crop'},
                           {'start':1,'end':2,'box':[.1,.1,.4,.4],'fill':'crop'}]}),encoding='utf-8')

            def extract(frames, progress):
                for percent in (82,85,88):
                    progress(percent,'crop')
                return np.full(frames.shape[:3],255,np.uint8)

            output = io.StringIO()
            with patch('sys.argv',['worker',str(request)]), patch('app.clone_region_worker.read_video',return_value=np.zeros((48,32,32,3),np.uint8)), \
                 patch('app.clone_region_worker.encode_video'), patch('app.clone_region_worker.find_tool',return_value='ffmpeg'), \
                 patch('tools.clone_depth.worker.quality_person_mask.extract_quality_masks',side_effect=extract), redirect_stdout(output):
                main()
            events = [json.loads(line) for line in output.getvalue().splitlines()]
            progress = [event['percent'] for event in events if event['type']=='progress']
            self.assertEqual(progress,sorted(progress))
            self.assertEqual(progress[-1],90)


if __name__ == "__main__":
    unittest.main()
