from django.test import SimpleTestCase

from .quote_read import QuoteFormatError, quote_sheets, read_quote, sheet_names
from .quote_testdata import (TBD_TOTAL, TNI_SAMSUNG_TOTAL, TNI_TOTAL, make_tni_wb, make_tobedone_wb,
                             make_unknown_wb)


def _group(q, label):
    return next(g for g in q['groups'] if g['label'] == label)


def _children(q, label):
    key = _group(q, label)['key']
    return [ln for ln in q['lines'] if ln['group'] == key and not ln['head'] and ln['amount_supply']]


class QuoteReadTest(SimpleTestCase):
    def test_tobedone_totals_match(self):
        q = read_quote(make_tobedone_wb())
        self.assertEqual(q['fmt'], 'tobedone')
        self.assertEqual(q['read_total'], TBD_TOTAL)
        self.assertEqual(q['meta']['stated_total'], TBD_TOTAL)

    def test_tni_totals_match(self):
        q = read_quote(make_tni_wb())
        self.assertEqual(q['fmt'], 'tni')
        self.assertEqual(q['read_total'], TNI_TOTAL)
        self.assertEqual(q['meta']['stated_total'], TNI_TOTAL)
        q2 = read_quote(make_tni_wb(samsung=True), 'ATOMS+Samsung Parts')
        self.assertEqual(q2['read_total'], TNI_SAMSUNG_TOTAL)

    def test_unit_basis(self):
        tbd = read_quote(make_tobedone_wb())
        kids = _children(tbd, 'DB 서버')
        self.assertTrue(all(ln['per_unit'] for ln in kids))
        self.assertEqual(sum(ln['amount_supply'] for ln in kids), 5_000_000)
        tni = read_quote(make_tni_wb())
        kids = _children(tni, 'T-ATOMS-DB')
        self.assertFalse(any(ln['per_unit'] for ln in kids))
        self.assertEqual(sum(ln['amount_supply'] for ln in kids), 14_800_000)

    def test_group_kinds(self):
        tbd = read_quote(make_tobedone_wb())
        self.assertEqual(_group(tbd, 'DB 서버')['kind'], 'server')
        self.assertEqual(_group(tbd, 'DB 서버')['qty'], 2)
        self.assertEqual(_group(tbd, 'Storage')['kind'], 'item')
        sw = next(g for g in tbd['groups'] if g['desc'] == '스위치')
        self.assertEqual(sw['kind'], 'section')
        self.assertEqual(len([ln for ln in tbd['lines'] if ln['group'] == sw['key'] and not ln['head']
                              and ln['amount_supply']]), 3)
        tni = read_quote(make_tni_wb())
        rack = next(g for g in tni['groups'] if g['label'] == 'Rack')
        self.assertEqual(rack['kind'], 'item')
        self.assertEqual([ln['label'] for ln in tni['lines'] if ln['group'] == rack['key'] and not ln['head']
                          and ln['amount_supply']], ['Rack', 'PDU', 'KVM'])
        self.assertEqual(_group(tni, 'SW')['kind'], 'item')
        self.assertEqual(len(_children(tni, 'SW')), 1)

    def test_echo_row_is_note(self):
        tni = read_quote(make_tni_wb())
        os_rows = [ln for ln in tni['lines'] if 'Windows 2025' in ln['desc']]
        self.assertEqual([ln['note'] for ln in os_rows], [False, True])

    def test_meta(self):
        tbd = read_quote(make_tobedone_wb())['meta']
        self.assertEqual(tbd['vendor'], '투비던아이티')
        self.assertEqual(tbd['quote_date'], '2026-06-22')
        self.assertEqual(tbd['conditions']['납기'], '발주후 3주')
        self.assertEqual(tbd['conditions']['결제'], '납품후 현금')
        self.assertEqual(tbd['conditions']['유효기간'], '견적일로부터 3일')
        tni = read_quote(make_tni_wb())['meta']
        self.assertEqual(tni['vendor'], '티앤아이')
        self.assertEqual(tni['quote_no'], 'TNI26_000001')
        self.assertEqual(tni['quote_date'], '2026-06-16')
        self.assertEqual(tni['conditions']['유효기간'], '2026.06.30 까지')
        self.assertEqual(tni['conditions']['보증'], '검수 후 60개월 (Server, Storage)')
        self.assertEqual(tni['conditions']['결제'], '납품 후 계산서 발행 / 익월말 현금 지급')

    def test_sheet_choice(self):
        f = make_tni_wb(samsung=True)
        self.assertEqual(sheet_names(f), ['ATOMS', 'ATOMS+Samsung Parts'])
        self.assertEqual(read_quote(f, 'ATOMS+Samsung Parts')['sheet'], 'ATOMS+Samsung Parts')
        self.assertEqual(read_quote(f)['sheet'], 'ATOMS')

    def _renamed(self, *names):
        import io
        from openpyxl import load_workbook
        wb = load_workbook(make_tni_wb(samsung=True))
        for ws, name in zip(wb.worksheets, names):
            ws.title = name
        f = io.BytesIO()
        wb.save(f)
        return f

    def test_sheet_name_with_spaces(self):
        """시트 이름 끝에 공백이 있는 업체 파일: 공백이 잘린 이름으로도 찾는다 (2026-12-29)"""
        f = self._renamed('케이스 1      ', '케이스 2      ')
        self.assertEqual(quote_sheets(f), ['케이스 1      ', '케이스 2      '])
        for name in ('케이스 2', '케이스 2      '):
            q = read_quote(f, name)
            self.assertEqual(q['sheet'], '케이스 2      ')
            self.assertEqual(q['read_total'], TNI_SAMSUNG_TOTAL)
        with self.assertRaisesMessage(QuoteFormatError, "'케이스 3' 시트가 없습니다."):
            read_quote(f, '케이스 3')

    def test_sheet_name_same_but_spaces(self):
        """공백만 다른 시트가 둘이면 아무거나 고르지 않는다. 똑같은 이름은 그대로 찾는다"""
        f = self._renamed('안 ', '안  ')
        self.assertEqual(read_quote(f, '안  ')['read_total'], TNI_SAMSUNG_TOTAL)
        with self.assertRaises(QuoteFormatError):
            read_quote(f, '안')

    def test_default_sheet_skips_non_quote(self):
        import io
        from openpyxl import load_workbook
        wb = load_workbook(make_tni_wb(samsung=True))
        first = wb.create_sheet('HW+SW 구매 사양', 0)
        first['A1'] = '업무'
        f = io.BytesIO()
        wb.save(f)
        self.assertEqual(read_quote(f)['sheet'], 'ATOMS')
        self.assertEqual(quote_sheets(f), ['ATOMS', 'ATOMS+Samsung Parts'])

    def test_unknown_format(self):
        with self.assertRaises(QuoteFormatError):
            read_quote(make_unknown_wb())
