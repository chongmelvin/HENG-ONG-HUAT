"""The monthly calendar as a PNG (heat-map of net spend by day), sent by /calendar and with the monthly report.

Same data and thresholds as the PDF calendar: it reads the MonthlyData, so the two always agree.
"""
from __future__ import annotations

import calendar
import io
import os
from decimal import Decimal

from PIL import Image, ImageDraw, ImageFont

from .dataset import MonthlyData

W, MARGIN = 1200, 36
COL_W, ROW_H, HEAD_H, TOP = 150, 118, 44, 120
WEEK_W = W - 2 * MARGIN - 7 * COL_W
INK, MUTED, LINE, TEAL, RED = (28, 38, 44), (107, 123, 130), (255, 255, 255), (15, 76, 92), (198, 40, 40)
NO_ENTRY = (241, 243, 244)
HEAT = [(50, (232, 243, 236)), (100, (207, 230, 214)), (200, (251, 227, 184)), (400, (246, 185, 122)), (float("inf"), (238, 139, 75))]
_FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf"]
_BOLD = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"]


def _font(size: int, bold: bool = False):
    for path in (_BOLD if bold else _FONTS):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def heat(v: Decimal, has_entry: bool):
    if not has_entry:
        return NO_ENTRY
    for limit, colour in HEAT:
        if float(v) <= limit:
            return colour
    return HEAT[-1][1]


def cell_origin(week: int, weekday: int) -> tuple[int, int]:
    return MARGIN + weekday * COL_W, TOP + HEAD_H + week * ROW_H


def render(d: MonthlyData) -> bytes:
    weeks = calendar.Calendar(0).monthdayscalendar(d.year, d.month)
    h = TOP + HEAD_H + len(weeks) * ROW_H + 120
    img = Image.new("RGB", (W, h), "white")
    dr = ImageDraw.Draw(img)
    f_title, f_sub, f_small, f_day, f_amt = _font(34, True), _font(19), _font(15), _font(17), _font(26, True)
    dr.text((MARGIN, 26), f"{d.title}: net spend by day", font=f_title, fill=TEAL)
    saved = f"saved S${d.saved:,.0f}" if d.income else "no income logged"
    dr.text((MARGIN, 72), f"Net spend S${d.net_spend:,.0f}  |  income S${d.income:,.0f}  |  {saved}", font=f_sub, fill=MUTED)
    for i, name in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "Week"]):
        x = MARGIN + i * COL_W if i < 7 else MARGIN + 7 * COL_W
        w = COL_W if i < 7 else WEEK_W
        dr.rectangle([x, TOP, x + w - 1, TOP + HEAD_H - 4], fill=TEAL)
        dr.text((x + w // 2, TOP + HEAD_H // 2 - 2), name, font=f_sub, fill="white", anchor="mm")
    no_entry = []
    for wi, week in enumerate(weeks):
        wk = Decimal(0)
        for ci, day in enumerate(week):
            x, y = cell_origin(wi, ci)
            if day == 0:
                dr.rectangle([x, y, x + COL_W - 2, y + ROW_H - 2], fill=(250, 250, 250))
                continue
            has = day in d.day_totals
            v = d.day_totals.get(day, Decimal(0))
            wk += v
            dr.rectangle([x, y, x + COL_W - 2, y + ROW_H - 2], fill=heat(v, has))
            dr.text((x + 10, y + 8), str(day), font=f_day, fill=MUTED)
            marks = []
            if day in d.bill_days:
                marks.append("B")
            if day in d.large_days:
                marks.append("L")
            for k, m in enumerate(marks):
                cx = x + COL_W - 22 - k * 26
                dr.ellipse([cx - 11, y + 8, cx + 11, y + 30], fill=RED)
                dr.text((cx, y + 19), m, font=f_small, fill="white", anchor="mm")
            dr.text((x + COL_W // 2, y + ROW_H // 2 + 12), f"{v:,.0f}" if has else "none", font=f_amt if has else f_day, fill=INK if has else MUTED, anchor="mm")
            if not has and (d.generated.year, d.generated.month) != (d.year, d.month) or (not has and day <= d.generated.day):
                no_entry.append(day)
        x = MARGIN + 7 * COL_W
        y = TOP + HEAD_H + wi * ROW_H
        dr.rectangle([x, y, x + WEEK_W - 2, y + ROW_H - 2], fill=(236, 244, 246))
        dr.text((x + WEEK_W // 2, y + ROW_H // 2), f"{wk:,.0f}", font=f_amt, fill=TEAL, anchor="mm")
    y = TOP + HEAD_H + len(weeks) * ROW_H + 14
    for i, (label, colour) in enumerate([("up to 50", HEAT[0][1]), ("to 100", HEAT[1][1]), ("to 200", HEAT[2][1]), ("to 400", HEAT[3][1]), ("over 400", HEAT[4][1]), ("no entry", NO_ENTRY)]):
        x = MARGIN + i * 150
        dr.rectangle([x, y, x + 22, y + 22], fill=colour, outline=(210, 214, 217))
        dr.text((x + 30, y + 11), label, font=f_small, fill=MUTED, anchor="lm")
    dr.ellipse([MARGIN, y + 40, MARGIN + 22, y + 62], fill=RED)
    dr.text((MARGIN + 11, y + 51), "B", font=f_small, fill="white", anchor="mm")
    dr.text((MARGIN + 32, y + 51), "bill due that day", font=f_small, fill=MUTED, anchor="lm")
    dr.ellipse([MARGIN + 220, y + 40, MARGIN + 242, y + 62], fill=RED)
    dr.text((MARGIN + 231, y + 51), "L", font=f_small, fill="white", anchor="mm")
    dr.text((MARGIN + 252, y + 51), "one expense of S$100 or more", font=f_small, fill=MUTED, anchor="lm")
    if no_entry:
        dr.text((MARGIN, y + 80), "No entries on: " + ", ".join(map(str, no_entry[:20])) + (" ..." if len(no_entry) > 20 else ""), font=f_small, fill=MUTED)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()
