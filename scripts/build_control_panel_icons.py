from __future__ import annotations

from pathlib import Path

from PIL import Image


ROOT_DIR = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT_DIR / "control-panel" / "src-tauri" / "icons"
SOURCE_PNG = ICON_DIR / "icon-source.png"
ICON_ICO = ICON_DIR / "icon.ico"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def _load_source() -> Image.Image:
    if SOURCE_PNG.exists():
        with Image.open(SOURCE_PNG) as image:
            return image.convert("RGBA")

    with Image.open(ICON_ICO) as image:
        source = image.convert("RGBA")
    source.save(SOURCE_PNG)
    return source


def main() -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    source = _load_source()
    master = source.resize((512, 512), Image.Resampling.LANCZOS)

    master.save(ICON_ICO, format="ICO", sizes=[(size, size) for size in ICO_SIZES])
    for filename, size in (
        ("32x32.png", 32),
        ("128x128.png", 128),
        ("128x128@2x.png", 256),
        ("icon.png", 512),
    ):
        destination = ICON_DIR / filename
        master.resize((size, size), Image.Resampling.LANCZOS).save(destination)
        print(f"[icon] 已写入 {destination}")
    print(f"[icon] 已写入多尺寸 {ICON_ICO}")


if __name__ == "__main__":
    main()
