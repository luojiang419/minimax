"""局部编辑实测入口：两种现有深度模式与底层H3道具编辑，保存实际请求及结果。"""

import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/clone-local-edit"
API = "http://127.0.0.1:7860"

PROP_PROMPT = """subject_definitions
<Video 1> is the original RGB video to edit, a two-second camping scene.
<Subject 1> is the cyan-blue skateboard with one white stripe, silver trucks and four white wheels shown in <Picture 1>. This is an object appearance reference, not a pose or a new scene.
<Subject 2> is the person at the left edge of <Video 1>.
<Subject 3> is the adult in the blue vest and maroon sleeves on the right of <Video 1>.
<Subject 4> is the original garden, white fence, vegetation, tent, bedding, bottles and all props except the wooden guitar.

summary
[video editing] Replace ONLY the wooden acoustic guitar leaning diagonally beside the left person and the tent entrance in <Video 1> with <Subject 1>. Preserve both people and every other object exactly. Do not change the tent into a skateboard and do not add another skateboard.

retention_analysis
<Video 1>: partially_preserved — the guitar is the sole edited region; all other visual content and all camera and motion timing are retained.
<Subject 1>: fully_preserved — copy the blue deck, white stripe, four wheels and trucks from the object reference.
<Subject 2>: fully_preserved — identical face, hair, clothes, body shape, location, hands and movements to the source.
<Subject 3>: fully_preserved — identical face, hair, clothes, body shape, location, hands and movements to the source.
<Subject 4>: fully_preserved — retain the source appearance, lighting, geometry, pixels and temporal changes.

detailed_description
[Shot 1] Show the original camping composition throughout the two-second shot. The two source people remain in their original positions and perform their original movements without any face, clothing, age, posture or body modification. Remove the wooden guitar and put exactly one cyan-blue skateboard in its place beside the tent entrance. Keep the skateboard approximately within the guitar's original footprint and diagonal orientation; its lower end rests where the guitar body rested and its upper end points where the guitar neck pointed. The deck is a rigid flattened board with visible silver trucks and white wheels, not a guitar painted blue. Preserve the original person's fingers and hands in front of the edited object where they overlap it; do not redraw or move the hand. Preserve every visible part of both people, including partial limbs at the frame borders. Keep the camera locked to the source trajectory and framing, with no extra cut, pan, zoom, crop or stabilization. Preserve the white fence, trees, lawn, yellow and gray tent fabric, dark seams, red patterned bedding and bottles exactly as they appear at each corresponding source time. Do not recolor the tent, regenerate the background, alter shadows on unrelated surfaces, or introduce extra people. Only the target object's shape, surface, color and directly associated local contact shadow may change. Across every frame, keep the board temporally consistent and physically rigid, tracking the original object's small movements. End at the same source moment and composition at 2.00 seconds. Do not show reference-image backgrounds, a comparison collage, labels, subtitles or graphics.

overall_soundscape
No new dialogue or sound effects.

non_diegetic_music
N/A"""


def wait(c, url, field="status"):
    while True:
        response = c.get(url)
        response.raise_for_status()
        t = response.json()
        if t[field] in {"done", "error", "canceled"}:
            if t[field] != "done":
                raise RuntimeError(t.get("error") or t.get("message"))
            return t
        time.sleep(2)


def upload(c, name, kind):
    with (OUT / name).open("rb") as f:
        r = c.post(
            API + "/api/clone/assets", data={"kind": kind}, files={"file": (name, f)}
        )
    r.raise_for_status()
    return r.json()["id"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = OUT / "trials.json"

    c = httpx.Client(timeout=180)
    if c.get(API + "/api/config").json().get("nsfw_enabled"):
        raise RuntimeError("验证使用普通模型配置，请检查当前内容模型设置")
    if manifest.exists():
        state = json.loads(manifest.read_text(encoding="utf-8"))
        source = state["source"]
        left = state["left"]
        woman = state["woman"]
    else:
        source = upload(c, "source.mp4", "video")
        left = upload(c, "unchanged-left.png", "image")
        woman = upload(c, "woman.png", "image")
        state = {"source": source, "left": left, "woman": woman, "trials": []}
    prepared = state.setdefault("prepared", [])
    for mode in ["portrait", "professional"]:
        if any(p["mode"] == mode for p in prepared):
            continue
        existing = next(
            (
                t
                for t in c.get(API + "/api/clone/tasks").json()["items"]
                if t["kind"] == "depth"
                and t["status"] == "done"
                and t["request"].get("source_id") == source
                and t["request"].get("depth_mode") == mode
            ),
            None,
        )
        if existing:
            d = existing
        else:
            r = c.post(
                API + "/api/clone/tasks/depth",
                json={"source_id": source, "start": 0, "end": 2, "depth_mode": mode},
            )
            r.raise_for_status()
            d = wait(c, API + "/api/clone/tasks/" + r.json()["id"])
        r = c.post(API + "/api/clone/tasks/analyze", json={"depth_id": d["id"]})
        r.raise_for_status()
        a = wait(c, API + "/api/clone/tasks/" + r.json()["id"])
        people = a["result"]["people"]
        mapped = []
        for person in people:
            mapped.append(
                {
                    "track_id": person["id"],
                    "position": person["position"],
                    "images": [woman if person["position"] == "right" else left],
                }
            )
        prepared.append(
            {"mode": mode, "depth": d["id"], "analysis": a["id"], "people": mapped}
        )
        manifest.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(mode, "深度/人数解析完成", flush=True)
    for p in prepared:
        if any(t["name"] == "person-" + p["mode"] for t in state["trials"]):
            continue
        payload = {
            "depth_id": p["depth"],
            "analysis_id": p["analysis"],
            "people": p["people"],
            "upscale": False,
            "steps": 20,
            "resolution": "0.2MP 16:9 - 608x352",
            "source_name": "局部验证：只替换右侧人物 · " + p["mode"],
        }
        r = c.post(API + "/api/clone/tasks/generate", json=payload)
        r.raise_for_status()
        state["trials"].append(
            {
                "name": "person-" + p["mode"],
                "url": API + "/api/clone/tasks/" + r.json()["id"],
                "request": payload,
            }
        )
        manifest.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if not any(t["name"] == "prop-rgb-reference" for t in state["trials"]):
        (OUT / "prop-prompt.txt").write_text(PROP_PROMPT, encoding="utf-8")
        with (
            (OUT / "skateboard.png").open("rb") as image,
            (OUT / "source.mp4").open("rb") as video,
        ):
            r = c.post(
                API + "/api/generate-upload",
                data={
                    "mode": "references",
                    "prompt": PROP_PROMPT,
                    "resolution": "0.2MP 16:9 - 608x352",
                    "duration": "2",
                    "steps": "20",
                    "seed": "81274",
                },
                files=[
                    ("reference_images", ("skateboard.png", image, "image/png")),
                    ("reference_videos", ("source.mp4", video, "video/mp4")),
                ],
            )
        r.raise_for_status()
        state["trials"].append(
            {
                "name": "prop-rgb-reference",
                "url": API + "/api/jobs/" + r.json()["id"],
                "prompt": PROP_PROMPT,
            }
        )
        manifest.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print("三个真实任务已提交", flush=True)
    for trial in state["trials"]:
        trial["result"] = wait(c, trial["url"])
        video_url = (
            trial["result"].get("result", {}).get("video") or trial["result"]["output"]
        )
        target = OUT / (trial["name"] + ".mp4")
        response = c.get(API + video_url)
        response.raise_for_status()
        target.write_bytes(response.content)
        manifest.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(trial["name"], "完成", flush=True)


if __name__ == "__main__":
    main()
