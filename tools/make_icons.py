# -*- coding: utf-8 -*-
"""重生成双端应用图标（多尺寸 .ico）。

★ 为什么需要这个脚本（2026-12 机房反馈「新图标部署后非常模糊」）：
   ``desktop/src-tauri/icons/icon.ico`` 与 ``icon_teacher.ico`` 之前只有
   **16×16 单尺寸**（各约 1.2 KB）。build.rs 拿它们当 EXE 图标、
   pack-conf.cjs 拿它们当 NSIS 安装/卸载图标，Windows 在任务栏(32px)、
   桌面(48px)、开始菜单、Alt-Tab 等位置把 16×16 强行放大 → 糊成一片。

   本脚本从 ``icons/icon-256.png`` / ``icons/icon_teacher-256.png``
   两个 256×256 源图，抽出一组 16/24/32/48/64/128/256 尺寸，重新写回
   同名 .ico。源图与 pack-conf.cjs 里 bundle.icon 的 PNG（32/128/256）
   是同一套设计，保证两端、安装包、任务栏全部清晰一致。

用法（在仓库根或任意目录，脚本按自身位置定位）：
    python tools/make_icons.py

改完图标后必须**重打 sidecar + 双端安装包**才会进产物（见 README 打包说明）。
"""
from pathlib import Path

from PIL import Image

SIZES = (16, 24, 32, 48, 64, 128, 256)

# 入口 → (源 PNG, 目标 ICO)，路径相对 src-tauri
ICONS = {
    "icon": ("icons/icon-256.png", "icons/icon.ico"),
    "icon_teacher": ("icons/icon_teacher-256.png", "icons/icon_teacher.ico"),
}


def build_ico(src: Path, dst: Path, sizes=SIZES) -> None:
    base = Image.open(src).convert("RGBA")
    # Pillow 的 ICO 保存器会按 sizes 逐个条目写：256×256 源直接做最大条目，
    # 小尺寸由它内部用 LANCZOS 下采样（thumbnail），不用自己拼帧。
    base.save(
        dst,
        format="ICO",
        sizes=[(s, s) for s in sizes],
    )


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "desktop" / "src-tauri"
    for name, (rel_src, rel_dst) in ICONS.items():
        src = root / rel_src
        dst = root / rel_dst
        if not src.exists():
            raise SystemExit("缺源图：%s" % src)
        build_ico(src, dst)
        print("  生成 %-14s -> %s（%d 尺寸）" % (rel_dst, rel_src, len(SIZES)))


if __name__ == "__main__":
    main()
