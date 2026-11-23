from pathlib import Path
import shutil

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
FINAL = ROOT / "final"
FINAL.mkdir(exist_ok=True)

names = [
    "01-告别复杂节点.jpg",
    "02-三步提交任务.jpg",
    "03-三种生成模式.jpg",
    "04-多参考素材.jpg",
    "05-控制面板.jpg",
]

for index, name in enumerate(names, start=1):
    shutil.copy2(ROOT / f"image-{index:05d}.jpg", FINAL / name)

source = Image.open(ROOT / "retry-06-clean" / "image-00001.jpg").convert("RGB")
draw = ImageDraw.Draw(source)
font = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 54)

# Cover the model's stray character while retaining the surrounding circuit motif.
draw.rounded_rectangle((250, 500, 700, 835), radius=30, fill="#102a2d", outline="#43d8cf", width=4)
draw.text((475, 667), "中文图形化", font=font, fill="#f0f7f5", anchor="mm")

source.save(FINAL / "06-核心优势总结.jpg", quality=95)
