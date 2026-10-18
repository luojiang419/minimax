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
PROFILES = {
    "yue2": {
        "repo": "YuE2",
        "configuration": "3B 级整合模型；INT8 权重载入后还原为 BF16；32 步声音合成；分阶段卸载。",
        "memory": "约 8.4 GiB",
        "memory_stage": "谱面规划阶段",
        "feature": "希望保留、编辑旋律与和弦谱面时优先试听。",
        "timing_note": "本轮复用已有谱面；首次作曲另约 44 秒，合计约 4 分 39 秒。",
    },
    "minimax": {
        "repo": "MiniMax-Music-3",
        "configuration": "FP16 音频生成模型 + INT8 文本编码器；30 步采样；CFG 1.7。",
        "memory": "约 12.2 GiB",
        "memory_stage": "音乐结构生成阶段",
        "feature": "本轮生成明显较慢；可重点比较人声与编曲是否值得等待。",
        "timing_note": "本轮同时下载其他模型，耗时不是独占资源条件下的性能跑分。",
    },
    "ace": {
        "repo": "ace_step_1.5",
        "configuration": "XL Turbo BF16 + 0.6B / 1.7B 文本编码器；8 步采样；CFG 1。",
        "memory": "约 13.4 GiB",
        "memory_stage": "采样阶段",
        "feature": "需要反复试风格、调整歌词时，可与 HeartMuLa 优先比较。",
        "timing_note": "本轮同时下载其他模型，耗时不是独占资源条件下的性能跑分。",
    },
    "heartmula": {
        "repo": "HeartMuLa/",
        "configuration": "Happy New Year 3B 版本；生成 BF16、解码 FP32；按需装载；缓存缩至 2688。",
        "memory": "约 12.4 GiB",
        "memory_stage": "缓存调整后的生成阶段",
        "feature": "可与 ACE 比较中文咬字、人声表现和旋律，再决定日常使用哪一个。",
        "timing_note": "采用缓存调整后成功这一轮的耗时；首次默认缓存停滞的尝试另留日志。",
    },
}


def duration_label(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} 分 {seconds:02d} 秒" if minutes else f"{seconds} 秒"


def comparison(key, result, checks, files):
    profile = {**PROFILES[key]}
    for field in ("configuration", "timing_note", "memory", "memory_stage"):
        if field in result:
            profile[field] = result[field]
    selected = [f for f in files if profile["repo"] in f["repo"]]
    size = sum(f["size"] for f in selected)
    elapsed = result.get("elapsed_seconds") if result["status"] == "success" else None
    seconds = checks[0]["seconds"] if checks else None
    per_minute = elapsed / seconds * 60 if elapsed and seconds else None
    result["comparison"] = {
        "model_files_bytes": size,
        "model_files_gib": round(size / 1024**3, 2),
        "generation_seconds_per_audio_minute": round(per_minute, 2)
        if per_minute
        else None,
        "observed_card_memory": profile["memory"],
        "memory_stage": profile["memory_stage"],
        "configuration": profile["configuration"],
        "timing_note": profile["timing_note"],
    }
    elapsed_text = duration_label(elapsed) if elapsed else "—"
    audio_text = duration_label(seconds) if seconds else "—"
    per_minute_text = duration_label(per_minute) if per_minute else "—"
    size_text = f"{size / 1024**3:.2f} GiB"
    metrics = (
        '<dl class="metrics">'
        f"<div><dt>本轮生成耗时</dt><dd>{elapsed_text}</dd></div>"
        f"<div><dt>歌曲时长</dt><dd>{audio_text}</dd></div>"
        f"<div><dt>每 1 分钟音乐需时</dt><dd>{per_minute_text}</dd></div>"
        f"<div><dt>模型文件占用</dt><dd>{size_text}</dd></div></dl>"
        f'<p class="compare-note">{profile["timing_note"]}</p>'
    )
    groups = {}
    for item in selected:
        path = item["path"]
        if key == "yue2":
            label = "整合权重（含解码器）"
        elif key == "heartmula":
            label = (
                "音频解码器"
                if "HeartCodec" in item["repo"]
                else "生成模型"
                if "happy-new-year" in item["repo"]
                else "词表与配置"
            )
        else:
            label = (
                "文本编码器"
                if "text_encoders/" in path
                else "音频解码器"
                if "vae/" in path
                else "音频生成模型"
            )
        groups[label] = groups.get(label, 0) + item["size"]
    breakdown = "；".join(
        f"{label} {value / 1024**3:.2f} GiB" for label, value in groups.items()
    )
    backend = result.get("backend_seconds")
    backend_text = (
        f"<p>其中后端执行：{duration_label(backend)}；其余包含提交、保存与轮询等待。</p>"
        if backend
        else ""
    )
    details = (
        f'<p class="choice-hint">{profile["feature"]}</p>'
        '<details class="run-details"><summary>本轮模型配置与资源</summary>'
        f"<p>{profile['configuration']}</p><p>{breakdown}。</p>"
        f"<p>整卡显存观察：{profile['memory']}（{profile['memory_stage']}）。</p>"
        f"{backend_text}<p>Seed：{result.get('seed', '—')}。模型文件大小依据已校验下载清单，含本轮所需组件，不含共享 Python / CUDA 依赖。</p></details>"
    )
    row = (
        f'<tr><th scope="row"><a href="#model-{key}">{NAMES[key]}</a></th>'
        f"<td>{elapsed_text}{'¹' if key == 'yue2' else ''}</td><td>{audio_text}</td>"
        f"<td>{per_minute_text}{'¹' if key == 'yue2' else ''}</td><td>{size_text}</td></tr>"
    )
    return metrics, details, row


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
    rows = []
    results = []
    files = json.loads(
        Path(__file__).with_name("models-used.json").read_text(encoding="utf-8")
    )["files"]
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
        variant = result.get("variant_label")
        variant_html = f'<p class="badge">{html.escape(variant)}</p>' if variant else ""
        for raw in result.get("audio_files", []):
            path = Path(raw)
            if not path.is_file():
                continue
            qa = inspect(path)
            checks.append(qa)
            links.append(
                f'{variant_html}<audio controls preload="metadata" src="{html.escape(path.name)}"></audio><p class="spec">{qa["seconds"]:.1f} 秒 · {qa["sample_rate"]} Hz · {qa["channels"]} 声道 · RMS {qa["rms_dbfs"]} dBFS</p><a class="download" href="{html.escape(path.name)}" download>下载原始音频 ↗</a>'
            )
        previous_audio = []
        for raw in result.get("previous_audio_files", []):
            previous = Path(raw)
            if previous.is_file():
                previous_audio.append(
                    f'<p class="spec">上一版 · {sf.info(previous).duration:.1f} 秒</p><audio controls preload="metadata" src="{html.escape(previous.name)}"></audio><a class="download" href="{html.escape(previous.name)}" download>下载上一版 ↗</a>'
                )
        previous_html = (
            '<details class="run-details"><summary>对比上一版</summary>'
            + "".join(previous_audio)
            + "</details>"
            if previous_audio
            else ""
        )
        result["audio_checks"] = checks
        metrics, run_details, row = comparison(key, result, checks, files)
        rows.append(row)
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
            f'<section class="card" id="model-{key}"><div class="cardtop"><span class="badge">{state}</span><span>{timing}</span></div><h2>{label}</h2>{metrics}{"".join(links) or "<p>音频将在生成并校验后显示。</p>"}{previous_html}{run_details}<label>试听笔记<textarea placeholder="人声、咬字、史诗氛围、旋律与结尾……" data-model="'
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
    .comparison{margin:32px 0 24px}.comparison h2{font-size:22px}.table-scroll{overflow-x:auto;border:1px solid #3d4149;border-radius:12px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:14px}th,td{text-align:left;padding:15px 16px;border-bottom:1px solid #333943}thead th{font-size:12px;color:#acb3be;font-weight:500;background:#191e26}tbody tr:last-child th,tbody tr:last-child td{border-bottom:0}tbody th{font-weight:500}a{color:#e1b574}tbody a{text-decoration:none}.metrics{display:grid;grid-template-columns:1fr 1fr;gap:18px 16px;margin:24px 0 14px}.metrics dt{font-size:12px;color:#aeb3bd}.metrics dd{margin:3px 0 0;font-size:21px;font-weight:600;color:#f4e4ca}.compare-note{font-size:12px;line-height:1.7;color:#aeb3bd;min-height:40px}.choice-hint{font-size:14px;color:#d2c0a6;line-height:1.7;margin-top:20px}.run-details{padding:14px 0 0;margin-top:18px;font-size:13px}.run-details p{color:#b8bbc1;line-height:1.8}.card{scroll-margin-top:24px}.comparison .foot{max-width:980px}.selection{color:#d2c0a6;font-size:14px;margin-top:18px}@media(max-width:700px){th,td{padding:12px}.metrics dd{font-size:20px}}
    </style><main><div class="eyebrow">中文原创歌曲 · 本地模型试听</div><h1>五十万年，火未熄</h1><p class="intro">交响金属 × 低沉男声 × 宏大合唱。从荒原火种、铜鼓铁骑，到钢铁与硝烟，最终落在止战与归家。相同歌词与音乐目标，保留每个模型的原始演绎。</p><p class="foot">五十万年为艺术跨度。相同 seed 不代表跨模型使用相同随机过程。原始音频未做后期修音或响度统一。</p><section class="comparison"><h2>本机实测对比</h2><p class="foot">RTX 4070 Ti SUPER 16GB · i7-14700K · 128GB 内存。点击模型名称可跳到对应播放器。</p><div class="table-scroll"><table><thead><tr><th>模型</th><th>本轮生成耗时</th><th>歌曲时长</th><th>每 1 分钟音乐需时</th><th>模型文件占用</th></tr></thead><tbody>"""
        + "".join(rows)
        + """</tbody></table></div><p class="foot">耗时为成功一轮的端到端时间，含模型加载、不含下载。¹ YuE2 复用了谱面，首次作曲另约 44 秒；ACE 和 MiniMax 生成时还有并行模型下载。歌曲长度与配置不同，换算值仅供本次选择参考，不是严格性能排名。</p><p class="foot">模型文件占用含本轮所需生成权重、文本编码器与解码器，1 GiB = 1024³ 字节；它与运行显存不同。卡片详情中的显存是当时的整卡观察值，含桌面与其他应用，未做精确峰值或最低需求测试。</p><p class="selection">先比较听感，再权衡等待时间与磁盘空间。想反复试歌可先听 ACE / HeartMuLa；需要编辑谱面可看 YuE2；MiniMax 本轮耗时较长，建议重点判断它的声音是否更合你的偏好。</p></section><div class="grid">"""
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
