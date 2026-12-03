# -*- coding: utf-8 -*-
"""把 8 张界面图拼成一张宣传合集（2 列 × 4 行，带中文标签）。"""
import pathlib
from PIL import Image, ImageDraw, ImageFont

DIR = pathlib.Path(r"E:\信考操作练习软件\宣传图\4.0.1")
FONT = r"C:\Windows\Fonts\msyh.ttc"

ITEMS = [
    ("1-启动过场.png", "启动过场", "产品名 + 反馈邮箱，约 5.6 秒"),
    ("2-学生端-选题与题面.png", "学生端 · 选题与题面", "355 题；题面、评分点、练习盘"),
    ("3-学生端-逐题判分报告.png", "学生端 · 逐题判分", "按小题判定，标出「期望 / 实际」"),
    ("4-教师端-课堂概览.png", "教师端 · 课堂概览", "在线人数、平均分、最该讲的题"),
    ("5-教师端-学生机位.png", "教师端 · 学生机位", "按机位排卡片，在线状态实时变"),
    ("6-教师端-按题排名.png", "教师端 · 按题排名", "同分比用时，只用时相同才并列"),
    ("7-教师端-错题明细.png", "教师端 · 错题明细", "按题聚合，谁错、错多少一目了然"),
    ("8-教师端-版本与功能.png", "教师端 · 版本与功能", "教师端 v4.0.1 / 配套学生端 4.0.1"),
]

THUMB_W, THUMB_H = 780, 488          # 1600×1000 等比缩放
LABEL_H, GAP, MARGIN = 34, 22, 44
COLS = 2
HEADER = 132

title_font = ImageFont.truetype(FONT, 40)
sub_font = ImageFont.truetype(FONT, 20)
label_font = ImageFont.truetype(FONT, 21)
note_font = ImageFont.truetype(FONT, 16)

rows = (len(ITEMS) + COLS - 1) // COLS
W = MARGIN * 2 + THUMB_W * COLS + GAP
H = HEADER + MARGIN + rows * (THUMB_H + LABEL_H + GAP) + MARGIN + 18

sheet = Image.new("RGB", (W, H), "#f4f6fa")
d = ImageDraw.Draw(sheet)

d.text((MARGIN, MARGIN - 6), "信考讲练 4.0.1", font=title_font, fill="#16233a")
d.text((MARGIN, MARGIN + 52), "信息技术操作题 · 练习与自动评分　（学生端 / 教师端界面）",
       font=sub_font, fill="#5b6880")

y = HEADER + MARGIN
for i, (fname, label, note) in enumerate(ITEMS):
    col, row = i % COLS, i // COLS
    x = MARGIN + col * (THUMB_W + GAP)
    yy = y + row * (THUMB_H + LABEL_H + GAP)

    d.text((x, yy), label, font=label_font, fill="#1b2740")
    nw = d.textlength(note, font=note_font)
    d.text((x + THUMB_W - nw, yy + 5), note, font=note_font, fill="#7b8598")

    img = Image.open(DIR / fname).convert("RGB").resize((THUMB_W, THUMB_H), Image.LANCZOS)
    top = yy + LABEL_H
    # 细边框 + 轻微投影
    d.rectangle([x + 3, top + 3, x + THUMB_W + 3, top + THUMB_H + 3], fill="#dfe4ec")
    sheet.paste(img, (x, top))
    d.rectangle([x, top, x + THUMB_W - 1, top + THUMB_H - 1], outline="#c9d2e0")

# 页脚说明：截图来源（透明、可删）
foot = "截图取自 4.0.1 正式版（2026-11-04）· 演示数据"
fw = d.textlength(foot, font=note_font)
d.text(((W - fw) / 2, H - 26), foot, font=note_font, fill="#98a2b6")

out = DIR / "0-宣传合集.png"
sheet.save(out, optimize=True)
print("已生成", out, sheet.size)
