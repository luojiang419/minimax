"""诊断单张身份参考与明确源镜头描述，未作为通用生产策略。"""

import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:7860/api/clone"
source = (
    ROOT / "outputs/clone/39d5a217f62b4480a486cf8587b7a4ae/references/person-1-1-1.png"
)
with httpx.Client(timeout=60) as client:
    with source.open("rb") as stream:
        response = client.post(
            API + "/assets",
            data={"kind": "image"},
            files={"file": ("identity-front.png", stream, "image/png")},
        )
    response.raise_for_status()
    asset = response.json()["id"]
    request = json.loads(
        (ROOT / "outputs/clone/5db52c5c861f48fe81c63c28a40566f2/task.json").read_text(
            encoding="utf-8"
        )
    )["request"]
    request["people"][0]["images"] = [asset]
    request.update(auto_prompt=False, steps=12, seed="20260923", upscale=True)
    request["prompt"] = """subject_definitions
<Subject 1> is the single woman whose face, long brown hair, white denim jacket and light blue jeans come from <Picture 1>. The picture defines identity and clothing only.
<Video 1> is the depth-map source video. It defines every shot, body pose, camera position, scene geometry and cut time of the target video.

summary
[video editing] The target video is an edited version of <Video 1>. Convert its depth visualization to a natural-color video featuring exactly one <Subject 1>, preserving the source framing and movements frame for frame.

retention_analysis
<Subject 1>: fully_preserved - preserve identity and clothing in both shots, including when only her back is visible.
<Video 1>: partially_preserved - retain the complete composition, subject pose, spatial geometry, camera motion and original cut; replace depth-map shading with natural colors.

detailed_description
[Shot 1] A rear-view medium shot follows <Subject 1> walking away along a sunny beach promenade. Her back faces the camera throughout this shot; her face is not visible. Her lower legs are outside the frame, matching <Video 1>. A wooden directional sign occupies the left foreground, palm trees rise to the right, and the sea and railing lie ahead. Match the depth video's body silhouette, screen position, walking rhythm and slow following camera. Render her white denim jacket and light-blue jeans from the identity picture while retaining this rear orientation. The reference picture's white studio and front-facing stance are not part of the scene.
[Shot 2] At 00:03.000, follow the source cut to a close seated view at a restaurant table. The SAME single <Subject 1> rests her cheek on her hand, her elbow on the table, and looks sideways before lowering her gaze. A plate of food and water glass occupy the lower foreground. Preserve the new source framing, arm placement and small facial movements. Keep her white jacket, brown hair and identity consistent. At every time use the depth-video composition and its near/far ordering. No extra person, no turntable, no walking toward the camera, no white studio, no full-body character showcase.

overall_soundscape
Quiet beach ambience followed by quiet restaurant ambience at the cut. No dialogue.

non_diegetic_music
N/A"""
    response = client.post(API + "/tasks/generate", json=request)
    response.raise_for_status()
    print(response.json()["id"])
