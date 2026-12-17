# -*- coding: utf-8 -*-
"""从 desktop/src/styles/boot.css 生成 docs/启动动画-预览.html。

为什么要生成而不是手写两份：
    过场动画的样式只该有一个来源（boot.css，软件里 BootIntro.tsx 直接 import 它）。
    预览是给老师/评审看的，必须和软件里**一模一样** —— 手抄一份迟早会漂。

两处**只对预览**做的处理（软件里不变）：
    1. 去掉 `@media (prefers-reduced-motion: reduce)` 段：评审机若开了"减少动态效果"，
       整套描边/扫线会被压成 0.01s，看起来"动画没了"。预览的目的就是看动效，
       所以这里强制播放；软件里保留这段（无障碍优先）。
    2. 加一个「↻ 重播」按钮：不用等 8.4 秒的自动循环。

用法：
    python tools/make_boot_preview.py
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = ROOT / "desktop" / "src" / "styles" / "boot.css"
OUT = ROOT / "docs" / "启动动画-预览.html"

# 与 desktop/src/App.tsx 里的两个 setTimeout 必须一致
EXIT_MS = 5150        # 开始淡出
TOTAL_MS = 5650       # 卸载（动画播完）
REPLAY_MS = 8400      # 预览循环间隔 = 总时长 + 2.75s 空白

MARKUP = """    <div class="xk-boot__glow xk-boot__glow--a"></div>
    <div class="xk-boot__glow xk-boot__glow--b"></div>
    <div class="xk-boot__inner">
      <svg class="xk-boot__mark" viewBox="0 0 100 100" aria-hidden="true">
        <circle class="xk-boot__ring" cx="50" cy="50" r="46"></circle>
        <path class="xk-boot__tick" d="M30 51.5 L44 65 L71 37"></path>
      </svg>
      <div class="xk-boot__title">信考讲练</div>
      <div class="xk-boot__sub">信息技术操作题 · 练习与自动评分</div>
      <div class="xk-boot__mail">
        <span class="xk-boot__mail-label">问题反馈 · 教学建议</span>
        <span class="xk-boot__mail-addr">liyang_lssz@outlook.com</span>
      </div>
    </div>
    <div class="xk-boot__progress"><i style="transform:scaleX(1)"></i></div>"""

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>启动过场动画 · 预览（信考讲练 4.0.1）</title>
<style>
  /* 页面外壳：只用于预览，不进软件 */
  html, body {{ height: 100%; margin: 0; }}
  body {{
    display: grid; place-items: center;
    background: #0b0f17; color: #cbd5e1;
    font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, sans-serif;
  }}
  .stage-wrap {{ display: flex; flex-direction: column; align-items: center; gap: 12px; }}
  .stage-cap {{
    display: flex; align-items: center; gap: 14px;
    font-size: 12px; color: #64748b; letter-spacing: .05em;
  }}
  #replay {{
    appearance: none; cursor: pointer;
    padding: 5px 12px; border-radius: 8px;
    border: 1px solid #2b3648; background: #141b26; color: #c7d2e0;
    font-size: 12px; font-family: inherit; letter-spacing: .04em;
  }}
  #replay:hover {{ border-color: #3b82f6; color: #e8f1ff; }}
  .stage {{
    position: relative; overflow: hidden;
    width: min(1024px, 96vw); height: min(640px, 74vh);
    border-radius: 10px; border: 1px solid #1f2937;
    box-shadow: 0 30px 80px rgba(0,0,0,.6);
  }}
  .stage .xk-boot {{ position: absolute; }}

  /* ===== 以下整段由 tools/make_boot_preview.py 从 boot.css 注入 ===== */
{css}
</style>
</head>
<body>
<div class="stage-wrap">
  <div class="stage-cap">
    <span>启动过场动画 · 1024×768 实际观感（约 {total:.1f} 秒，每 {replay:.1f} 秒自动重播）</span>
    <button id="replay">↻ 立即重播</button>
  </div>
  <div class="stage" id="stage"></div>
</div>

<template id="tpl">
  <div class="xk-boot">
{markup}
  </div>
</template>

<script>
  const stage = document.getElementById("stage");
  const tpl = document.getElementById("tpl");
  function play() {{
    stage.innerHTML = tpl.innerHTML;
    const root = stage.querySelector(".xk-boot");
    setTimeout(() => root && root.classList.add("xk-boot--exiting"), {exit_ms});
  }}
  document.getElementById("replay").addEventListener("click", play);
  play();
  setInterval(play, {replay_ms});
</script>
</body>
</html>
"""


def main():
    css = CSS.read_text(encoding="utf-8").rstrip()
    # 预览里强制播放：去掉"减少动态效果"的降级段（软件里保留）
    css, n = re.subn(r"@media \(prefers-reduced-motion: reduce\) \{[\s\S]*?\n\}", "", css)
    if n:
        css += "\n/* 预览用：已移除 prefers-reduced-motion 降级段，确保描边/扫线一定能看见 */\n"
    html = PAGE.format(
        css=css,
        markup=MARKUP,
        total=TOTAL_MS / 1000,
        replay=REPLAY_MS / 1000,
        exit_ms=EXIT_MS,
        replay_ms=REPLAY_MS,
    )
    OUT.write_text(html, encoding="utf-8")
    print("生成 %s（移除 %d 段 reduced-motion，含重播按钮）" % (OUT.relative_to(ROOT), n))


if __name__ == "__main__":
    main()
