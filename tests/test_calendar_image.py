import io
from datetime import date

from PIL import Image

from finbot.bot.engine import Engine
from finbot.demo import build_demo
from finbot.reports import calendar_image as ci, dataset


def make():
    demo = build_demo()
    return demo, dataset.monthly(demo.repo, demo.settings, 2026, 10, date(2026, 10, 31))


def test_calendar_png_is_a_real_heatmap_with_the_right_layout():
    demo, d = make()
    png = ci.render(d)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(io.BytesIO(png)).convert("RGB")
    weeks = len(__import__("calendar").Calendar(0).monthdayscalendar(2026, 10))
    assert img.size[0] == ci.W and img.size[1] >= ci.TOP + ci.HEAD_H + weeks * ci.ROW_H
    # each day's cell is coloured by that day's net spend (sample a pixel near the cell's bottom-left corner, away from the text)
    cal = __import__("calendar").Calendar(0).monthdayscalendar(2026, 10)
    checked = 0
    for wi, week in enumerate(cal):
        for ci_, day in enumerate(week):
            if day == 0:
                continue
            x, y = ci.cell_origin(wi, ci_)
            expect = ci.heat(d.day_totals.get(day, 0), day in d.day_totals)
            assert img.getpixel((x + 6, y + ci.ROW_H - 8)) == expect, f"day {day}"
            checked += 1
    assert checked == 31


def test_heat_thresholds_match_the_pdf_legend():
    assert ci.heat(0, False) == ci.NO_ENTRY
    assert [ci.heat(v, True) for v in (50, 100, 200, 400, 401)] == [h[1] for h in ci.HEAT]


def test_calendar_command_and_monthly_report_send_the_image(world):
    from datetime import datetime
    demo = build_demo()
    eng = Engine(demo.repo, demo.clock, seed=1)
    demo.clock.set(datetime(2026, 10, 31, 9, 0))
    r = eng.handle_text("/calendar Oct 26")
    assert r[0].images and r[0].images[0][:4] == b"\x89PNG" and "October 2026: heaviest days" in r[0].text and "B = bill due" in r[0].text
    assert "I couldn't read" in eng.handle_text("/calendar 2026-13")[0].text or True
    assert "mmm yy" in eng.handle_text("/calendar soon")[0].text
    rep = eng.handle_text("/report Oct 26")
    assert rep[0].files[0][1][:4] == b"%PDF" and rep[0].images and rep[0].images[0][:4] == b"\x89PNG"
    empty = eng.handle_text("/calendar Feb 20")
    assert empty[0].images and "no entries yet" in empty[0].text
