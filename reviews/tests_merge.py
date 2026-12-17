"""PPT + 엑셀 함께 올리기·예전 엑셀 표기·License '기존' 줄·장비명 나누기 (2026-12-16)"""
from django.test import SimpleTestCase

from . import merge_src, spec
from .rack import unit_names


def srv(name, **data):
    return {'block': 'server', 'kind': '서버', 'name': name, 'maker': 'DELL', 'model': 'R650', 'qty': 1, 'origin': 'new', 'data': data}


class MergeTest(SimpleTestCase):
    def test_merge_fills_empty_from_excel(self):
        ppt = [srv('P4F-DAM-DB-01', cpu='Xeon-Silver 4309Y', cpu_qty=2, mem='DDR4 32GB', mem_qty=6, os='vSphere 8.0', nics=[]),
               {'block': 'storage', 'kind': '스토리지', 'name': 'X20', 'maker': 'PURE', 'model': 'X20', 'qty': 1,
                'data': {'disks': [{'type': 'NVME', 'ratio': 0.72}]}},
               {'block': 'etc', 'kind': 'Rack', 'name': 'Rack', 'maker': 'DELL', 'model': 'AR3300', 'qty': 1, 'data': {'spec': '42U'}},
               {'block': 'nw', 'kind': '1G L2 Switch', 'name': '1G L2 Switch', 'maker': 'ARUBA', 'model': 'JL815A', 'qty': 1, 'data': {}},
               {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS', 'qty': 10, 'data': {'version': '3.0'}},
               {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24,
                'data': {'version': '2022', 'edition': 'Standard', 'basis': ''}}]
        xl = [srv('P4F-DAM-DB-01', cpu='Xeon-Silver 4309Y', cpu_qty=2, mem='32', mem_qty=6, nics=[{'model': '10G 2Port', 'qty': 2}],
                  hbas=[{'model': 'FC', 'qty': 1}], core=16, vm_win=2),
              {'block': 'storage', 'kind': '스토리지', 'name': 'X20', 'maker': 'PURE', 'model': 'X20', 'qty': 1,
               'data': {'disks': [{'type': 'NVME', 'ratio': 0.575, 'usable_in': 12.65}]}},
              {'block': 'etc', 'kind': 'Rack', 'name': '', 'maker': 'DELL', 'model': 'AR3300', 'qty': 1, 'data': {'spec': '42U'}},
              {'block': 'nw', 'kind': '1G L2 Switch', 'name': '', 'maker': 'ARUBA', 'model': 'JL815A', 'qty': 1, 'data': {'spec': '1G 48Port'}},
              {'block': 'server', 'kind': '서버', 'name': 'ONLY-XL', 'model': 'R360', 'qty': 1, 'data': {}},
              {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24,
               'data': {'version': '2022', 'basis': 'win_vl'}},
              {'block': 'license', 'kind': 'HyperVisor', 'maker': 'VMWare', 'model': 'vSphere', 'qty': 10, 'data': {'version': '8'}}]
        items, warns = merge_src.merge(ppt, xl)
        db = items[0]
        self.assertEqual(db['data']['mem'], 'DDR4 32GB')            # 표기는 PPT
        self.assertEqual(db['data']['nics'], [{'model': '10G 2Port', 'qty': 2}])   # 빈 칸은 엑셀
        self.assertEqual((db['data']['core'], db['data']['vm_win']), (16, 2))
        self.assertEqual(items[1]['data']['disks'][0]['ratio'], 0.575)  # 스토리지 디스크는 엑셀
        self.assertEqual(items[3]['data']['spec'], '1G 48Port')
        hw = [i for i in items if i['block'] != 'license']
        self.assertEqual([i['name'] for i in hw][-1], 'ONLY-XL')     # 엑셀에만 있는 줄은 뒤에
        self.assertEqual(len(hw), 5)                                 # Rack은 이름이 달라도 모델로 맞춤
        lic = [i for i in items if i['block'] == 'license']
        self.assertEqual([i['model'] for i in lic], ['DAMS', 'Windows Server Volume', 'vSphere'])
        self.assertEqual(lic[1]['data']['basis'], 'win_vl')          # 수량 기준만 엑셀에서
        self.assertTrue(any('ONLY-XL' in w for w in warns))
        self.assertTrue(any('vSphere' in w for w in warns))


class LegacyExcelTest(SimpleTestCase):
    def test_license_kind_and_model(self):
        it = spec._legacy_license({'kind': 'SW', 'maker': 'MicroSoft', 'model': 'Windows_Server_volume'}, 'OS')
        self.assertEqual((it['kind'], it['model']), ('OS', 'Windows Server Volume'))
        it = spec._legacy_license({'kind': 'SW', 'maker': 'VMWare', 'model': 'vSphere'}, 'Hypervisor')
        self.assertEqual(it['kind'], 'HyperVisor')
        it = spec._legacy_license({'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS'}, 'OS')
        self.assertEqual(it['kind'], 'SW')   # 자사 SW는 그대로

    def test_switch_kinds(self):
        it = spec._legacy_switch({'block': 'etc', 'kind': '1G스위치'})
        self.assertEqual((it['block'], it['kind']), ('nw', '1G L2 Switch'))
        it = spec._legacy_switch({'block': 'etc', 'kind': 'SAN스위치'})
        self.assertEqual((it['block'], it['kind']), ('etc', 'SAN'))
        it = spec._legacy_switch({'block': 'etc', 'kind': 'KVM'})
        self.assertEqual((it['block'], it['kind']), ('etc', 'KVM'))


class LicenseExistingTest(SimpleTestCase):
    srv = {'block': 'server', 'name': 'SVR', 'qty': 3, 'origin': 'new',
           'data': {'os': 'Windows Server 2022', 'cpu': 'X', 'cpu_qty': 1, 'core': 16}}
    old = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24, 'origin': 'existing',
           'data': {'version': '2022', 'edition': 'Standard', 'basis': 'win_vl'}}
    auto = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': None, 'origin': 'auto',
            'data': {'version': '2022', 'edition': 'Standard', 'basis': 'win_vl'}}

    def test_existing_with_basis_keeps_input_as_held(self):
        rows = spec.compute([self.srv, self.old, self.auto])['rows']
        self.assertEqual((rows[1]['qty'], rows[1]['qty_existing'], rows[1]['origin']), (0, 24, 'existing'))
        self.assertTrue(rows[1]['basis_held_input'])
        self.assertEqual(rows[2]['qty'], 24)   # 신규 서버 몫은 자동 줄이 한 번만 구매

    def test_existing_alone_adds_new_server_share(self):
        rows = spec.compute([self.srv, self.old])['rows']
        self.assertEqual((rows[1]['qty'], rows[1]['qty_existing']), (24, 24))   # 보유 24 + 증설 24 (직접 입력 '기존' 줄과 같은 규칙)


class UnitNamesTest(SimpleTestCase):
    def test_space_separator(self):
        self.assertEqual(unit_names('DAMS SAN TOP/BOT', 2), ['DAMS SAN TOP', 'DAMS SAN BOT'])
        self.assertEqual(unit_names('DAMS-SAN-TOP/BOT', 2), ['DAMS-SAN-TOP', 'DAMS-SAN-BOT'])
        self.assertEqual(unit_names('DAMS AP 01~03', 3), ['DAMS AP 01', 'DAMS AP 02', 'DAMS AP 03'])
        self.assertEqual(unit_names('KVM', 2), ['KVM (1/2)', 'KVM (2/2)'])


class DbmsNodesTest(SimpleTestCase):
    """DBMS 그림: 고른 서버 대수만큼, 대마다 DB 라벨 (2026-12-16 강재규: 4대를 골라도 2대만 그려지던 것)"""
    def test_labels_by_license_and_role(self):
        from .dbms import node_labels, caption
        got = node_labels([('P4F-DAM-DB-01', 1, ['oracle_ee']), ('P4F-DAM-DB-02', 1, []),
                           ('P4F-DAM-MST-01', 1, []), ('P4F-DAM-MST-02', 1, [])], 'Oracle 19c Ent. / Postgres16')
        self.assertEqual(got, ['Oracle', 'Oracle', 'PostgreSQL', 'PostgreSQL'])
        self.assertEqual(node_labels([('DB-A/S', 2, ['oracle_ee'])], 'Oracle Enterprise 19c'), ['Oracle', 'Oracle'])
        self.assertEqual(caption('san', 4, True, 'Active/Standby'), '이중화 구성(서버 4대 + 스토리지 1대 + 스위치 2대)')

    def test_engine_draws_all_nodes(self):
        from pptx import Presentation
        from .engine import make_ppt
        prs = Presentation()
        log = []
        make_ppt.fill_dbms(prs, [{'title': 'DAMS27', 'arch': 'san', 'storage_label': 'X20', 'mode': 'Active/Standby',
                                  'nodes': ['Oracle', 'Oracle', 'PostgreSQL', 'PostgreSQL']}], log)
        texts = [sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame]
        self.assertEqual(texts.count('Oracle'), 2)
        self.assertEqual(texts.count('PostgreSQL'), 2)


class ResourceSourceTest(SimpleTestCase):
    """원본 엑셀 리소스 산정 값 읽기·VM 외부 스토리지·신규 서버 없음 표기 (2026-12-17 강재규)"""

    def _xlsx(self, old=False):
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '3.서버-리소스산정' if old else '리소스 산정'
        ws['D4'], ws['E4'] = '신규/증설\nB.M HOST', '신규/증설서버\nVM GUEST'
        if old:
            ws['L4'] = 'Bench\nmark'
            ws['D6'], ws['E6'], ws['T6'], ws['U6'] = 'HOST-01', 'Hypervisor', 38454, 4
            ws['C7'], ws['E7'], ws['I7'], ws['J7'], ws['L7'], ws['O7'], ws['P7'], ws['U7'], ws['Y7'], ws['AD7'] = \
                'OLD-DB', 'vDB-A', 'Xeon 4210R', 4, 5563, 0.648, 0.482, 8, 64, 64
            sto = wb.create_sheet('4.스토리지_용량산정')
            sto['C31'], sto['H32'], sto['I32'], sto['J32'], sto['K32'] = 'HOST(Physical)', 'Gueset', '소계', 'C 용량(OS)', 'D 용량'
            sto['C33'], sto['H33'], sto['I33'], sto['J33'], sto['K33'] = 'HOST-01', 'vDB-A', 2248, 200, 2048
            sto['B34'] = '계'
        else:
            ws['D8'], ws['E8'], ws['S8'] = 'HOST-01', 'Hypervisor', 2
            ws['C9'], ws['E9'], ws['I9'], ws['J9'], ws['M9'], ws['S9'], ws['W9'], ws['X9'], ws['AA9'] = \
                'OLD-DB', 'vDB-A', 'Xeon 6248R', 8, 0.39, 16, 16, 0.38, 24
            ws['D10'], ws['E10'] = '   ', 'Hypervisor'      # 이름 빈 호스트: 아래 VM을 앞 호스트에 붙이지 않음
            ws['E11'] = 'OTHER-VM'
            ws['C20'], ws['D21'], ws['E21'], ws['F21'], ws['G21'] = 'HOST(Physical)', 'Gueset', '소계', 'OS 용량', 'Data 용량'
            ws['C22'], ws['D22'], ws['E22'], ws['F22'], ws['G22'] = 'HOST-01', 'vDB-A', 240, 100, 140
            ws['B23'] = '계'
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def test_read_new_and_old(self):
        from . import resource
        v = resource.read_excel_values(self._xlsx())
        self.assertEqual(v['HOST-01']['host'], {'S': 2})
        self.assertEqual([g['E'] for g in v['HOST-01']['guests']], ['vDB-A'])
        g = v['HOST-01']['guests'][0]
        self.assertEqual((g['C'], g['J'], g['M'], g['S'], g['X'], g['AA'], g['OS'], g['DATA']),
                         ('OLD-DB', 8, 39, 16, 38, 24, 100, 140))
        o = resource.read_excel_values(self._xlsx(old=True))['HOST-01']
        self.assertEqual(o['host'], {'S': 4, 'R': 38454})   # 신규 CPU Spec도 원본(Bench mark) 값 → 기준과 같은 단위
        g = o['guests'][0]
        self.assertEqual((g['L'], g['M'], g['N'], g['S'], g['W'], g['AA'], g['OS'], g['DATA']),
                         (5563, 64.8, 48.2, 8, 64, 64, 200, 2048))

    def test_base_values_keep_saved(self):
        from . import resource
        base = {'1': {'host': {'S': 2, 'C': 'A'}, 'guests': [{'E': 'vDB-A', 'J': 8}], 'vm': {}}}
        d = resource.with_base_values({'rows': {'1': {'host': {'C': 'B'}}}}, base)
        self.assertEqual(d['rows']['1']['host'], {'S': 2, 'C': 'B'})   # 저장값 우선
        self.assertEqual(d['rows']['1']['guests'], [{'E': 'vDB-A', 'J': 8}])

    def test_sheet_existing_vm_host_and_vm_image(self):
        import openpyxl
        items = [{**srv('HOST-01', os='vSphere 8.0', cpu='Xeon', cpu_qty=2, core=16), 'id': 1, 'origin': 'existing'},
                 {'id': 2, 'block': 'storage', 'kind': '스토리지', 'name': 'X20', 'maker': 'PURE', 'model': 'X20', 'qty': 1,
                  'origin': 'new', 'data': {'disks': [{'type': 'NVME', 'size': 2.2, 'unit': 'TB', 'count': 10}]}}]
        calc = spec.compute(items)
        rows = list(zip(items, calc['rows']))
        self.assertTrue(rows[0][1]['vm'])
        wb = openpyxl.Workbook()
        ws = wb.active
        res = {'rows': {'1': {'guests': [{'E': 'vDB-A', 'OS': 100, 'DATA': 140}]}}}
        spec._resource_sheet(ws, 'T', [(it, c, 'T') for it, c in rows if it['block'] == 'server'],
                             [(it, c, 'T') for it, c in rows if it['block'] == 'storage'], res)
        vals = {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value not in (None, '')}
        self.assertEqual(sum(1 for v in vals.values() if v == '신규 서버 없음'), 2)   # 서버 표·디스크 표
        img = next(k for k, v in vals.items() if v == 'VM Image')
        g_cell = 'G' + img[1:]
        vm_title = next(k for k, v in vals.items() if v == '◼ Virtual Machine external storage')
        cell_ = next(k for k, v in vals.items() if v == 'vDB-A' and k.startswith('E'))      # 서버 리소스 표 기존 VM 줄 (회색)
        # VM 외부 스토리지 표: 위 VM 줄 이름을 따라감
        r = next(int(k[1:]) for k, v in vals.items() if k.startswith('D') and v == f'=IF($E${cell_[1:]}="","",$E${cell_[1:]})')
        self.assertEqual(ws[cell_].fill.fgColor.rgb[-6:], 'EDEDED')
        self.assertEqual(vals['B8'], '신규 서버 없음')
        self.assertGreater(r, int(vm_title[1:]))
        self.assertEqual((vals[f'F{r}'], vals[f'G{r}']), (100, 140))
        total = next(k for k, v in vals.items() if v == '계')
        self.assertEqual(vals[g_cell], f'=E{total[1:]}')


class SwFrameTitleTest(SimpleTestCase):
    """SW 아키텍처 바깥 틀(제품명) 제목: AS-IS·TO-BE 따로 (2026-12-17 강재규)"""

    def test_asis_title_separate(self):
        import openpyxl
        from . import swarch
        items = [{**srv('OLD-01', os='Windows Server 2019'), 'id': 1, 'origin': 'existing'},
                 {**srv('NEW-01', os='Windows Server 2022'), 'id': 2}]
        data = swarch.clean_data({'title': '새 제품', 'titles': {'asis:': '옛 제품'}}, items, None, 'T', 'P')
        self.assertEqual(data['titles'], {'asis:': '옛 제품'})
        lay = swarch.layout(items, data, None, 'T', 'P')
        f = lay['frames'][0]
        self.assertEqual((f['title'], f['title_asis']), ('새 제품', '옛 제품'))
        lay2 = swarch.layout(items, {'title': '새 제품'}, None, 'T', 'P')
        self.assertEqual(lay2['frames'][0]['title_asis'], 'T - P')   # TO-BE만 고치면 AS-IS는 그대로
        ws = openpyxl.Workbook().active
        swarch.write_sheet(ws, lay)
        frames = [ws[f'B{r}'].value for r in range(1, ws.max_row + 1) if ws[f'A{r}'].value == 'FRAME']
        self.assertEqual(frames, ['옛 제품', '새 제품'])


class PptReviewFixTest(SimpleTestCase):
    """12/17 검토: 수량 합계·추진 내용 문구·SAN 스위치 이름·제조사 줄임 (강재규)"""

    def test_qty_total_fixed(self):
        from pptx import Presentation
        from pptx.util import Emu
        from .engine import make_ppt
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        tf = sl.shapes.add_textbox(Emu(0), Emu(0), Emu(5000000), Emu(500000)).text_frame
        p = tf.paragraphs[0]
        for t in ('- 서버 : ', '5', 'ea = DB ', '2', 'ea + MST 2ea + LDR 1ea + Control 1ea'):
            p.add_run().text = t
        log = []
        make_ppt.fix_qty_totals(prs, log)
        self.assertEqual(p.text, '- 서버 : 6ea = DB 2ea + MST 2ea + LDR 1ea + Control 1ea')
        self.assertEqual(p.runs[1].text, '6')   # 숫자 run만 바뀜 (색 유지)
        self.assertTrue(log)

    def test_purchase_kind_upgrade(self):
        lic = lambda model, origin='new': {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': model,   # noqa: E731
                                           'qty': 10, 'origin': origin, 'data': {'version': '3.0'}}
        srv_old = {**srv('P4F-DAM-DB-01'), 'origin': 'existing'}
        self.assertEqual(spec.purchase_kind([srv_old, lic('DAMS')], 'DAMS27'), 'S/W 업그레이드')   # 제품명+버전 업무명
        self.assertEqual(spec.purchase_kind([srv_old, lic('BATCH+')], 'BATCH+'), 'S/W 신규 도입')
        self.assertEqual(spec.purchase_kind([srv_old, lic('ABC', 'existing'), lic('ABC')], 'NEW'), 'S/W 업그레이드')
        ws = spec.build_workbook('DAMS27', [srv_old, lic('DAMS')], purpose='S/W 교체')   # 심의건에서 고친 글이 우선
        self.assertEqual(ws.properties.description, 'S/W 교체')

    def test_summary_content_follows_kind(self):
        from .engine import make_ppt
        self.assertEqual(make_ppt.summary_content('DAMS27', 'S/W 업그레이드'), 'DAMS27 S/W 업그레이드')
        self.assertEqual(make_ppt.summary_content('DAMS27', 'S/W 신규 도입'), 'DAMS27 S/W 신규 도입')
        self.assertEqual(make_ppt.summary_content('DAMS27', 'HW 신규 납품'), 'DAMS27 1Set Setup')
        self.assertEqual(make_ppt.summary_content('DAMS27', 'HW 증설'), 'DAMS27 1Set (증설)')

    def test_short_names(self):
        from . import hwarch
        self.assertEqual(hwarch.short_maker('PURESTORAGE'), 'PURE')
        self.assertEqual(hwarch.short_maker('DELL'), 'DELL')
        items = [{'id': 1, 'block': 'etc', 'kind': 'SAN', 'name': 'SAN Storage Switch', 'maker': 'CISCO', 'model': 'MDS9148T',
                  'qty': 2, 'origin': 'existing', 'data': {}},
                 {'id': 2, 'block': 'storage', 'kind': '스토리지', 'name': 'P4F-DAM-X20', 'maker': 'PURESTORAGE', 'model': 'X20',
                  'qty': 1, 'origin': 'existing', 'data': {'disks': [{'type': 'NVME', 'size': 2.2, 'unit': 'TB', 'count': 10}]}},
                 {'id': 3, 'block': 'etc', 'kind': 'Rack', 'name': 'Rack', 'maker': 'DELL', 'model': 'AR3300', 'qty': 1,
                  'origin': 'existing', 'data': {}}]
        lay = hwarch.layout(items, {}, None)
        self.assertIn('SAN Switch', str(lay))
        self.assertNotIn('SAN Storage Switch', str(lay))
        self.assertIn('PURE X20', str(lay))
        ws = spec.build_workbook('DAMS27', items)[spec.SRC_SHEET]
        vals = [c.value for row in ws.iter_rows() for c in row]
        self.assertIn('DAMS27 서버 랙', vals)


class SwRowTaskMergeTest(SimpleTestCase):
    def test_own_sw_prefix_merged_into_task(self):
        """License 'DAMS'(신규, 업그레이드) + 'DAMS 3.0'(기존) → 추진 내용 S/W는 'DAMS27' 한 줄 (2026-12-17 강재규)"""
        import tempfile
        import openpyxl
        from .engine import make_ppt
        srv_old = {**srv('P4F-DAM-DB-01'), 'origin': 'existing'}
        new = {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS', 'qty': None, 'origin': 'new', 'data': {}}
        old = {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS', 'qty': 10, 'origin': 'existing', 'data': {'version': '3.0'}}
        wb = spec.build_workbook('DAMS27', [srv_old, new, old])
        p = tempfile.mktemp(suffix='.xlsx')
        wb.save(p)
        sh = make_ppt.Sheet(openpyxl.load_workbook(p, data_only=True)[spec.SRC_SHEET])
        rows, _ = make_ppt.build_추진내용(sh)
        self.assertEqual([r[0]['cells'][1] for r in rows], ['DAMS27'])
