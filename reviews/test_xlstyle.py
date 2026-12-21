"""xlstyle (서식 넣기·병합 칸 빠른 판)가 openpyxl 원래 동작과 같은 파일을 만드는지 (2026-12-21 최적화)"""
import io
import random
from copy import copy

import openpyxl
from django.test import SimpleTestCase
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.worksheet.merge import MergedCellRange

from . import xlstyle

SIDES = [None, Side(style='thin'), Side(style='medium', color='FF0000'), Side(style='dashed')]
FILLS = [None, PatternFill('solid', fgColor='DDEBF7'), PatternFill('solid', fgColor='FFF2CC')]
FONTS = [Font(name='맑은 고딕', size=9), Font(name='맑은 고딕', size=9, bold=True), Font(color='FF0000')]
ALIGNS = [Alignment(horizontal='center'), Alignment(horizontal='center', vertical='center', wrap_text=True)]


def snapshot(wb):
    """칸마다 서식 번호 + 통합 문서 서식 목록 (파일에 쓰이는 그대로)"""
    out = {'lists': [list(map(repr, getattr(wb, n))) for n in ('_fonts', '_fills', '_borders', '_alignments', '_protections')]}
    for ws in wb.worksheets:
        out[ws.title] = sorted((k, type(c).__name__, tuple(c._style)) for k, c in ws._cells.items())
        out[ws.title + ':merged'] = sorted(str(r) for r in ws.merged_cells.ranges)
    return out


def build(seed, fast):
    """같은 무작위 칸·서식·병합을 원래 방식(fast=False) 또는 xlstyle(fast=True)로"""
    rnd = random.Random(seed)
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(1, 25):
        for c in range(1, 12):
            if rnd.random() < 0.7:
                cell = ws.cell(r, c, value=rnd.choice([None, 'a', 1, 2.5]))
                border = Border(left=rnd.choice(SIDES), right=rnd.choice(SIDES), top=rnd.choice(SIDES), bottom=rnd.choice(SIDES))
                font, fill, align = rnd.choice(FONTS), rnd.choice(FILLS), rnd.choice(ALIGNS)
                prot = Protection(locked=rnd.random() < 0.5)
                if fast:
                    xlstyle.set_style(cell, border=border, font=font, fill=fill, alignment=align, protection=prot)
                else:
                    cell.border, cell.font, cell.alignment, cell.protection = border, font, align, prot
                    if fill:
                        cell.fill = fill
    used = set()
    for _ in range(25):
        r, c = rnd.randint(1, 22), rnd.randint(1, 9)
        h, w = rnd.randint(1, 3), rnd.randint(1, 3)
        cells = {(y, x) for y in range(r, r + h) for x in range(c, c + w)}
        if (h, w) == (1, 1) or cells & used:
            continue
        used |= cells
        ws.merge_cells(start_row=r, start_column=c, end_row=r + h - 1, end_column=c + w - 1)
    return wb


class XlStyleTest(SimpleTestCase):
    def setUp(self):
        xlstyle.install()
        self.fast = MergedCellRange.format
        self.slow = xlstyle._ORIGINAL_FORMAT
        self.assertIsNotNone(self.slow)

    def tearDown(self):
        MergedCellRange.format = self.fast

    def both(self, fn):
        MergedCellRange.format = self.slow
        a = fn(False)
        MergedCellRange.format = self.fast
        b = fn(True)
        return a, b

    def test_same_styles_when_building(self):
        for seed in range(15):
            a, b = self.both(lambda fast: snapshot(build(seed, fast)))
            self.assertEqual(a, b, seed)

    def test_same_styles_when_loading(self):
        for seed in range(10):
            buf = io.BytesIO()
            MergedCellRange.format = self.slow
            build(seed, False).save(buf)
            data = buf.getvalue()
            a, b = self.both(lambda fast: snapshot(openpyxl.load_workbook(io.BytesIO(data))))
            self.assertEqual(a, b, seed)

    def test_same_bytes_when_saved(self):
        def saved(fast):
            buf = io.BytesIO()
            wb = build(3, fast)
            import datetime
            wb.properties.created = wb.properties.modified = datetime.datetime(2026, 1, 1)
            wb.save(buf)
            import zipfile
            with zipfile.ZipFile(buf) as z:
                return {n: z.read(n) for n in z.namelist() if not n.startswith('docProps/')}
        a, b = self.both(saved)
        self.assertEqual(a, b)

    def test_copy_cell_style_between_workbooks(self):
        MergedCellRange.format = self.slow
        src = build(5, False).active

        def copied(fast):
            wb = openpyxl.Workbook()
            dst = wb.active
            for row in src.iter_rows():
                for c in row:
                    if c.has_style:
                        d = dst.cell(c.row, c.column)
                        if fast:
                            xlstyle.copy_cell_style(c, d)
                        else:
                            d.font, d.fill, d.border = copy(c.font), copy(c.fill), copy(c.border)
                            d.alignment, d.protection = copy(c.alignment), copy(c.protection)
                            d.number_format = c.number_format
            return snapshot(wb)
        a, b = copied(False), copied(True)
        self.assertEqual(a, b)

    def test_only_openpyxl_31(self):
        self.assertTrue(openpyxl.__version__.startswith('3.1.'))
        self.assertIs(xlstyle.install(), True)   # 두 번 불러도 한 번만


class PptFastTest(SimpleTestCase):
    def test_qn_same_and_installed_everywhere(self):
        import pptx.oxml.xmlchemy as xc
        from pptx.oxml import ns
        from . import pptfast
        from .engine import make_ppt
        self.assertTrue(pptfast.install())
        self.assertTrue(getattr(ns.qn, '_mism_cached', False))
        orig = ns.qn._mism_original
        for tag in ('a:p', 'a:r', 'p:sp', 'a:tbl', 'c:chart', 'p:cSld', 'a:solidFill'):
            self.assertEqual(ns.qn(tag), orig(tag))
        self.assertIs(xc.qn, ns.qn)          # python-pptx 안쪽
        self.assertIs(make_ppt.qn, ns.qn)    # 엔진
