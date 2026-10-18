"""检查原始音频并生成本地试听页，不修改或响度归一化原始结果。"""

from __future__ import annotations

import html
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runtime/music-python"))
import soundfile as sf

OUT = ROOT / "outputs/music-benchmark"
SONG = json.loads(Path(__file__).with_name("song.json").read_text(encoding="utf-8"))
NAMES = {
    "yue2": "YuE2-3B",
    "minimax": "MiniMax Music 3",
    "ace": "ACE-Step 1.5 XL Turbo",
    "heartmula": "HeartMuLa 3B",
}


def inspect(path):
    info = sf.info(path)
    total = energy = clipped = 0
    peak = 0.0
    for block in sf.blocks(path, blocksize=480000, always_2d=True, dtype="float32"):
        total += block.size
        energy += float(np.square(block, dtype=np.float64).sum())
        peak = max(peak, float(np.max(np.abs(block))))
        clipped += int((np.abs(block) >= 0.9999).sum())
    rms = math.sqrt(energy / total) if total else 0
    return {
        "file": path.name,
        "seconds": round(info.duration, 3),
        "sample_rate": info.samplerate,
        "channels": info.channels,
        "peak": round(peak, 6),
        "rms_dbfs": round(20 * math.log10(max(rms, 1e-12)), 2),
        "near_full_scale_percent": round(100 * clipped / max(total, 1), 4),
        "non_silent": rms > 1e-5,
        "decodable": True,
    }


def main():
    cards = []
    results = []
    for key, label in NAMES.items():
        matching = list(OUT.glob(key + "*-result.json"))
        matching.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        result = (
            json.loads(matching[0].read_text(encoding="utf-8"))
            if matching
            else {"model": key, "status": "pending"}
        )
        links = []
        checks = []
        for raw in result.get("audio_files", []):
            path = Path(raw)
            if not path.is_file():
                continue
            qa = inspect(path)
            checks.append(qa)
            links.append(
                f'<audio controls preload="metadata" src="{html.escape(path.name)}"></audio><p class="spec">{qa["seconds"]:.1f} 秒 · {qa["sample_rate"]} Hz · {qa["channels"]} 声道 · RMS {qa["rms_dbfs"]} dBFS</p><a class="download" href="{html.escape(path.name)}" download>下载原始音频 ↗</a>'
            )
        result["audio_checks"] = checks
        results.append(result)
        state = {
            "success": "生成完成",
            "running": "生成中",
            "error": "本次未成功",
            "pending": "准备中",
        }.get(result["status"], result["status"])
        elapsed = result.get("elapsed_seconds")
        timing = (
            f"生成耗时 {elapsed / 60:.1f} 分钟"
            if elapsed and result["status"] != "running"
            else ""
        )
        cards.append(
            f'<section class="card"><div class="cardtop"><span class="badge">{state}</span><span>{timing}</span></div><h2>{label}</h2>{"".join(links) or "<p>音频将在生成并校验后显示。</p>"}<label>试听笔记<textarea placeholder="人声、咬字、史诗氛围、旋律与结尾……" data-model="'
            + key
            + '"></textarea></label></section>'
        )
    (OUT / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lyric = html.escape(SONG["lyrics"])
    page = (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>五十万年，火未熄 · 模型试听</title><style>
    :root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#111419;color:#eeece6;font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1140px;margin:70px auto;padding:0 28px}.eyebrow{letter-spacing:.24em;color:#d9ae6f;font-size:13px}h1{font:clamp(36px,5vw,64px)/1.3 Georgia,"SimSun",serif;margin:20px 0}.intro{max-width:800px;color:#b8bbc1}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin:36px 0}.card{border:1px solid #3d4149;border-radius:16px;padding:26px;background:#1a1e25}.cardtop{display:flex;justify-content:space-between;font-size:12px;color:#aeb3bd}.badge{color:#e1b574}h2{font-size:24px;margin:18px 0}audio{width:100%;margin:12px 0}.spec{font-size:13px;color:#b8bbc1}.download{color:#e1b574}label{display:block;font-size:13px;color:#bbb;margin-top:22px}textarea{display:block;width:100%;min-height:82px;padding:12px;margin-top:8px;border:1px solid #484d58;border-radius:8px;background:#111419;color:#eee;font:inherit}details{border-top:1px solid #3d4149;padding:22px 0}summary{cursor:pointer;color:#e1b574}pre{white-space:pre-wrap;font:16px/2 "Microsoft YaHei",sans-serif;color:#cfccc4}.foot{color:#8e949f;font-size:13px}@media(max-width:700px){main{margin:36px auto}.grid{grid-template-columns:1fr}.card{padding:20px}}
    </style><main><div class="eyebrow">中文原创歌曲 · 本地模型试听</div><h1>五十万年，火未熄</h1><p class="intro">交响金属 × 低沉男声 × 宏大合唱。从荒原火种、铜鼓铁骑，到钢铁与硝烟，最终落在止战与归家。相同歌词与音乐目标，保留每个模型的原始演绎。</p><p class="foot">五十万年为艺术跨度。耗时含模型加载，不含下载；相同 seed 不代表跨模型使用相同随机过程。播放音量由浏览器控制，原始音频未做后期修音或响度统一。</p><div class="grid">"""
        + "".join(cards)
        + """</div><details><summary>查看统一歌词</summary><pre>"""
        + lyric
        + """</pre></details><details><summary>查看音乐描述</summary><pre>"""
        + html.escape(SONG["caption"])
        + """</pre></details><p class="foot">笔记仅保存在本机浏览器。音质优劣请以实际试听为准，音频技术检查不代替听感。</p></main><script>document.querySelectorAll('textarea').forEach(e=>{const k='epic-music-benchmark-'+e.dataset.model;e.value=localStorage.getItem(k)||'';e.addEventListener('input',()=>localStorage.setItem(k,e.value))})</script></html>"""
    )
    (OUT / "index.html").write_text(page, encoding="utf-8")
    (OUT / "歌词与氛围.txt").write_text(
        SONG["title"] + "\n\n" + SONG["lyrics"] + "\n\n" + SONG["caption"],
        encoding="utf-8",
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
