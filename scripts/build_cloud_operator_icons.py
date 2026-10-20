"""从透明源图生成运营客服端的 Windows 与 Web 图标。"""
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "cloud-operator" / "src-tauri" / "icons"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def main() -> None:
    with Image.open(ICON_DIR / "icon-source.png") as image:
        source = image.convert("RGBA")
    if source.width != source.height or source.getchannel("A").getextrema() != (0, 255):
        raise ValueError("源图必须是正方形，且包含真实透明背景和不透明主体")
    master = source.resize((512, 512), Image.Resampling.LANCZOS)
    master.save(ICON_DIR / "icon.ico", format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    for name, size in (("32x32.png", 32), ("128x128.png", 128),
                       ("128x128@2x.png", 256), ("icon.png", 512)):
        master.resize((size, size), Image.Resampling.LANCZOS).save(ICON_DIR / name)
    master.resize((128, 128), Image.Resampling.LANCZOS).save(
        ROOT / "cloud-operator" / "src" / "operator-icon.png")
    print("运营端透明 PNG、多尺寸 ICO 与 Web 图标已生成")


if __name__ == "__main__":
    main()
