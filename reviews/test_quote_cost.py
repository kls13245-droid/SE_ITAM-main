import io

import openpyxl
from django.test import SimpleTestCase

from . import spec
from .engine import make_ppt

ITEMS = [
    {'id': 1, 'block': 'server', 'name': 'DB-A', 'maker': 'DELL', 'model': 'R470', 'qty': 1, 'origin': 'new',
     'data': {'cpu': 'Xeon 6511P', 'cpu_qty': 1, 'mem': 'DDR5 16', 'mem_qty': 2, 'os': 'Win2022',
              'disks': [{'type': 'M.2', 'size': 480, 'unit': 'GB', 'qty': 2}, {'type': 'SSD', 'size': 960, 'unit': 'GB', 'qty': 2},
                        {'type': 'HDD', 'size': 2.4, 'unit': 'TB', 'qty': 2}]}},
    {'id': 2, 'block': 'storage', 'name': 'DM Storage', 'maker': 'NetApp', 'model': 'AFF A30', 'qty': 1, 'origin': 'new',
     'data': {'disks': [{'type': 'NVMe', 'size': 1.92, 'unit': 'TB', 'count': 20, 'ratio': 0.8}]}},
    {'id': 3, 'block': 'etc', 'kind': 'KVM', 'name': 'KVM', 'maker': 'ATEN', 'model': 'CL5716M', 'qty': 1, 'origin': 'new',
     'data': {'spec': '16Port'}},
    {'id': 4, 'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server DSP', 'qty': 2,
     'origin': 'new', 'data': {'version': '2025', 'basis': ''}},
]
PRICES = {1: {'svr': 1_500_000, 'cpu': 1_000_000, 'ram': 7_160_000, 'disks': [600_000, 800_000, 300_000], 'gpu': 0,
              'war': 1_500_000},
          2: {'sto': 20_000_000, 'sto_disks': [0], 'war': 0},
          3: {'etc': 1_000_000},
          4: {'sw': 900_000}}


def cost_rows(prices):
    wb = spec.build_workbook('견적 테스트', ITEMS, spec.Master(), prices=prices)
    buf = io.BytesIO()
    wb.save(buf)
    wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
    sh = make_ppt.Sheet(wb['구매 사양'])
    return wb, [r['cells'] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 3]


def find(rows, prod, spec_=None):
    return next(r for r in rows if r[3] == prod and (spec_ is None or r[4] == spec_))


class QuoteCostTest(SimpleTestCase):
    def test_workbook_price_columns(self):
        wb, _ = cost_rows(PRICES)
        ws = wb['구매 사양']
        self.assertEqual(ws['AU1'].value, 'Server 견적금액')
        self.assertEqual(ws['AU3'].value, 1_500_000)
        wb, _ = cost_rows(None)
        self.assertIsNone(wb['구매 사양']['AU1'].value)

    def test_cost_table_prices(self):
        _, rows = cost_rows(PRICES)
        mem = find(rows, 'R470 - Memory')
        self.assertEqual((mem[5], mem[6], mem[7]), ('2', '3,580,000', '7,160,000'))
        self.assertEqual(find(rows, 'R470 - Mainboard')[6:8], ['1,500,000', '1,500,000'])
        disks = [r for r in rows if r[3] == 'R470 - Disk']
        self.assertEqual([r[7] for r in disks], ['600,000', '800,000', '300,000'])   # 셋째 디스크는 아래 행
        self.assertEqual(find(rows, 'R470 - Service')[7], '1,500,000')
        self.assertEqual(find(rows, 'Controller')[6:8], ['20,000,000', '20,000,000'])
        self.assertEqual(find(rows, 'Disk')[7], '0')
        self.assertEqual(find(rows, 'CL5716M')[6:8], ['1,000,000', '1,000,000'])
        self.assertEqual(find(rows, 'Windows Server DSP')[6:8], ['450,000', '900,000'])

    def test_no_prices_unchanged(self):
        _, rows = cost_rows(None)
        self.assertTrue(all(r[6] == '' and r[7] == '' for r in rows))


class QuoteDistHiddenTest(SimpleTestCase):
    def test_dist_hides_price_columns(self):
        wb = spec.build_workbook('견적 테스트', ITEMS, spec.Master(), dist=True, prices=PRICES)
        buf = io.BytesIO()
        wb.save(buf)
        ws = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))['구매 사양']
        from openpyxl.utils import column_index_from_string as ci
        hidden = lambda i: any(d.hidden and d.min <= i <= d.max for d in ws.column_dimensions.values())  # noqa: E731
        self.assertFalse(hidden(ci('AE')))
        self.assertTrue(all(hidden(ci(col)) for col, _ in spec.PRICE_COLS.values()))
