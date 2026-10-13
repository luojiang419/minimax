"""演员范围、遮罩缺失与镜头时间对齐的行为验收。"""

import unittest

import numpy as np

from app.clone_region import (
    align_region_result,
    neutralize,
    region_prompt,
    validate_regions,
)


class RegionTests(unittest.TestCase):
    def test_regions_round_to_frames_and_reject_overlap_or_unsafe_values(self):
        region = {"start": .01, "end": 1, "box": [.2, .2, .5, .8]}
        self.assertEqual(validate_regions([region], 2)[0]["start"], 0)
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

    def test_prompt_preserves_unselected_people(self):
        prompt = region_prompt({"images": ["front", "back"], "description": "red jacket"}, 2,
                               [{"start": 0, "end": .5, "box": [.2, .2, .5, .5]},
                                {"start": 1, "end": 2, "box": [.2, .2, .5, .5]}])
        self.assertIn("<Picture 1>, <Picture 2>", prompt)
        self.assertIn("[Shot 2] At 00:00.500", prompt)
        self.assertIn("Retain this unmasked source shot and all its people unchanged", prompt)
        self.assertIn("partially_preserved", prompt)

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
