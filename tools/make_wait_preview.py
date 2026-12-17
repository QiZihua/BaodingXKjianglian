# -*- coding: utf-8 -*-
"""生成 docs/启动等待态-预览.html：学生端先开机、教师端还没上线时那 5.6 秒之后
一直停留的画面。

和 make_boot_preview.py 一样，样式从 desktop/src/styles/boot.css 读，**不手抄**，
保证预览和软件里长得一模一样。区别只在：这里额外渲染
    .xk-boot__stage   一行主文案（在找谁 / 等了多久）
    .xk-boot__detail  一行细节（教师端 IP、端口通不通、第几次尝试）
    .xk-boot__progress 的真实进度（示例取 34%）

用法：python tools/make_wait_preview.py
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = ROOT / "desktop" / "src" / "styles" / "boot.css"
OUT = ROOT / "docs" / "启动等待态-预览.html"

# 与 BootIntro.tsx 的 DOM 顺序保持一致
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
    <div class="xk-boot__stage">{stage}</div>
    <div class="xk-boot__detail">{detail}</div>
    <div class="xk-boot__progress"><i style="transform:scaleX({pct})"></i></div>"""

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>学生端等待教师端 · 预览（信考讲练 5.10）</title>
<style>
  html, body {{ height: 100%; margin: 0; }}
  body {{
    display: grid; place-items: center;
    background: #0b0f17; color: #cbd5e1;
    font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, sans-serif;
  }}
  .stage {{
    position: relative; overflow: hidden;
    width: min(1024px, 96vw); height: min(640px, 74vh);
    border-radius: 10px; border: 1px solid #1f2937;
    box-shadow: 0 30px 80px rgba(0,0,0,.6);
  }}
  .stage .xk-boot {{ position: absolute; }}
{css}
</style>
</head>
<body>
<div class="stage">
  <div class="xk-boot xk-boot--run">
{markup}
  </div>
</div>
</body>
</html>
"""


def main():
    css = CSS.read_text(encoding="utf-8").rstrip()
    css, n = re.subn(r"@media \(prefers-reduced-motion: reduce\) \{[\s\S]*?\n\}", "", css)
    if n:
        css += "\n/* 预览用：已移除 prefers-reduced-motion 降级段 */\n"
    html = PAGE.format(
        css=css,
        markup=MARKUP.format(
            stage="正在等待教师端上线…",
            detail="暂未探到教师端 · 已等 47 秒 · 第 5 次尝试 · 请联系老师确认教师端已开课",
            pct="0.34",
        ),
    )
    OUT.write_text(html, encoding="utf-8")
    print("生成 %s" % OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()