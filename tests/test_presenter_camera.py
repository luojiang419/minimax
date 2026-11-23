import json
import re
from pathlib import Path

import pytest
from app import prompt_intent as intent, prompt_optimizer as optimizer

FIXTURE = Path(__file__).parent / "fixtures/camera-presenter"


def request():
    return json.loads((FIXTURE / "request.json").read_text(encoding="utf-8"))


def test_shared_contract_fixture_is_idempotent_and_preserves_all_dialogue():
    req = request()
    draft = (FIXTURE / "draft.txt").read_text(encoding="utf-8")
    result = intent.compile_presenter_camera(draft, req)
    assert result == (FIXTURE / "expected.txt").read_text(encoding="utf-8")
    assert intent.compile_presenter_camera(result, req) == result
    assert re.findall(r"<d>.*?</d>", draft, re.S) == re.findall(
        r"<d>.*?</d>", result, re.S
    )
    assert not intent.presenter_camera_issues(result, req)
    assert not optimizer._prompt_issues(result, req)


@pytest.mark.parametrize(
    "brief",
    [
        "不要定机位，镜头环绕人物。",
        "固定机位，全身演员保持原地，以画外音旁白介绍。",
        "固定机位，全身演员保持原地，嘴部口播，画中画演示功能。",
        "固定机位，全身两人保持原地，互相说话。",
        "固定机位，全身人物从左走到右并讲话。",
        "先固定机位，随后镜头推进，人物保持原地全身口播。",
        "固定机位，两个镜头，全身演员保持原地口播。",
        "镜头缓缓向右平移，全身机器人保持原地讲话。",
        "固定机位，全身演员保持原地，大幅挥舞手臂并口播。",
    ],
)
def test_other_shooting_and_action_intents_are_not_rewritten(brief):
    req = {**request(), "prompt": brief}
    draft = (FIXTURE / "draft.txt").read_text(encoding="utf-8")
    assert not intent.presenter_camera_request(req)
    assert intent.compile_presenter_camera(draft, req) == draft


def test_no_scene_or_gender_is_embedded_in_policy_contract():
    p = intent.policy()
    rules = " ".join(
        str(p[k])
        for k in [
            "rules",
            "presenter_ref_guide",
            "presenter_direction",
            "presenter_contract",
            "walking_ref_guide",
            "stationary_ref_guide",
        ]
    )
    for value in [
        "洗衣机",
        "washing machine",
        "TCL",
        "purple sweater",
        "yellow trousers",
        "window frame and machine",
    ]:
        assert value.casefold() not in rules.casefold()


def test_dialogue_describing_camera_or_walking_is_not_a_directing_instruction():
    req = {
        **request(),
        "prompt": "固定机位，同一位全身人物保持原地口播，只用自然口型、微表情和小手势。台词：【现在镜头推进，然后人物从左走到右。】",
    }
    assert intent.presenter_camera_request(req)
    assert intent.static_requested(req["prompt"])
    assert not intent.compact_walking_request(req)


def test_explicit_handedness_and_cinematic_style_are_preserved():
    req = {
        **request(),
        "prompt": "电影感固定机位，全身演员保持原地，右手举杯，用自然口型讲话。",
    }
    draft = (
        (FIXTURE / "draft.txt")
        .read_text(encoding="utf-8")
        .replace(
            "The camera holds a static shot",
            "A cinematic view. The camera holds a static shot",
        )
    )
    draft = draft.replace("the hand nearest the washing machine", "her right hand")
    assert "her right hand" in intent.compile_presenter_camera(draft, req)
    assert "cinematic" in intent.compile_presenter_camera(draft, req)


def test_original_speech_is_checked_and_invented_shots_require_repair():
    req = request()
    draft = (FIXTURE / "expected.txt").read_text(encoding="utf-8")
    assert intent.presenter_camera_issues(
        draft.replace("家里洗衣机该换了", "被改写的台词"), req
    )
    invalid = draft.replace("[Shot 1] The camera", "[Shot 2] The camera")
    assert intent.compile_presenter_camera(invalid, req) == invalid
    assert optimizer._prompt_issues(invalid, req)


def test_real_pipeline_uses_generic_guide_and_records_contract():
    req = request()
    draft = (FIXTURE / "draft.txt").read_text(encoding="utf-8")
    calls = []
    plan = {
        "asset_roles": [{"tag": "<Picture 1>"}],
        "subjects": [{"label": "<Subject 1>", "sources": ["<Picture 1>"]}],
        "shot_plan": [{"start_seconds": 0, "action": "原地口播"}],
    }

    def complete(stage, body, _):
        calls.append(stage)
        system = body["messages"][0]["content"]
        assert intent.policy()["presenter_direction"] in system
        if stage != "planning":
            assert intent.policy()["presenter_ref_guide"] in system
        return json.dumps(plan) if stage == "planning" else draft

    result = optimizer.optimize_prompt(req, complete)
    assert calls == ["planning", "generate"]
    assert result["plan"]["camera_contract"]["extra_visual_inputs"] is False
    assert result["prompt"] == (FIXTURE / "expected.txt").read_text(encoding="utf-8")


def test_other_topic_cannot_inherit_any_historical_scene():
    req = request()
    req["prompt"] = (
        "固定拍摄，一个机器人全身站在原地，只用自然口型和小手势口播。台词：【欢迎看星空！】"
    )
    req["assets"] = "<Picture 1>：银色机器人，天文台，星空。"
    draft = (
        "subject_definitions:\n<Subject 1> is the silver robot from <Picture 1>.\n"
        "summary:\n[reference generation] A static full-body observatory talk.\n"
        "retention_analysis:\n<Subject 1>: fully_preserved - robot identity.\n"
        "detailed_description:\n[Shot 1] The robot speaks in the observatory: <d>[Chinese] 欢迎看星空！</d>\n"
        "overall_soundscape:\nQuiet.\nnon_diegetic_music:\nN/A"
    )
    result = intent.compile_presenter_camera(draft, req)
    assert "silver robot" in result and "observatory" in result
    for word in ["washing machine", "TCL", "purple", "yellow", "woman", "window"]:
        assert word not in result
    assert not optimizer._prompt_issues(result, req)


def test_negative_camera_noun_lists_do_not_become_positive_insert_instructions():
    brief = "固定镜头"
    assert (
        intent.issues(
            "[Shot 1] Static camera. No cuts, dissolves, insert shots, close-ups, reframing, zooming, panning, or transitions.",
            brief,
        )
        == []
    )
    assert intent.issues(
        "[Shot 1] Static camera. No cuts, but the camera pans right.", brief
    )
    assert intent.issues(
        "[Shot 1] Static camera. No cuts, insert shots are shown.", brief
    )
    req = request()
    text = (FIXTURE / "expected.txt").read_text(encoding="utf-8")
    text = text.replace("Quiet indoor", "Quiet indoor") + "\nNot as voiceover."
    assert not intent.presenter_camera_issues(text, req)


@pytest.mark.parametrize("duration", [4, 6.5, 10, 15])
def test_presenter_duration_is_parametric_not_an_experiment_constant(duration):
    req = request()
    req["duration"] = duration
    req["prompt"] = req["prompt"].replace("15秒", str(duration) + "秒")
    assert intent.presenter_camera_request(req)
    result = intent.compile_presenter_camera(
        (FIXTURE / "draft.txt").read_text(encoding="utf-8"), req
    )
    assert f"entire {duration:g}-second duration" in result


def test_explicit_camera_translation_is_not_a_pan_or_subject_motion():
    req = {"prompt": "镜头缓慢向右平移，城市夜景。"}
    assert intent.camera_motion_issues("[Shot 1] The camera pans right.", req)
    assert not intent.camera_motion_issues(
        "[Shot 1] The camera trucks right, no panning.", req
    )
    assert not intent.camera_motion_issues(
        "A static camera watches the subject.", {"prompt": "固定镜头，小球向右平移。"}
    )


def test_pan_and_truck_objects_are_not_camera_motion_verbs():
    req = {"prompt": "镜头缓慢向右平移，拍摄厨房。"}
    assert not intent.camera_motion_issues(
        "The camera trucks right past a frying pan.", req
    )
    assert intent.camera_motion_issues(
        "A truck drives right. The camera holds still.", req
    )


def test_requested_translation_and_pan_sequence_is_preserved():
    output = "The camera trucks right, then the camera pans left."
    assert not intent.camera_motion_issues(
        output, {"prompt": "镜头向右平移，随后向左摇镜头。"}
    )
    assert intent.camera_motion_issues(output, {"prompt": "镜头向右平移，不要摇镜头。"})


@pytest.mark.parametrize(
    "brief",
    [
        "固定机位，全身演员保持原地，口型微动但无对白。",
        "固定机位，全身演员保持原地，用自然口型演唱歌曲。",
        "Fixed camera, full-body singer stays in place, singing to camera.",
    ],
)
def test_silent_and_singing_performance_is_not_forced_into_spoken_presentation(brief):
    assert not intent.presenter_camera_request({**request(), "prompt": brief})


@pytest.mark.parametrize(
    "brief",
    [
        "固定机位，全身演员保持原地，举起杯子讲话。",
        "固定机位，全身夫妇保持原地，互相对话。",
        "固定机位，全身演员保持原地口播并变身巨人。",
    ],
)
def test_unrestricted_or_complex_subject_actions_are_not_reduced_to_micro_gestures(
    brief,
):
    req = {**request(), "prompt": brief}
    draft = (FIXTURE / "draft.txt").read_text(encoding="utf-8")
    assert not intent.presenter_camera_request(req)
    assert intent.compile_presenter_camera(draft, req) == draft
