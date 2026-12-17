"""DAMS 심의 문서 편집 버그 수정 (2026-12-16, 강재규 요청)

  - SW 탭: 원본 PPT SW 구성도의 프로그램·VM을 기본값으로 (읽지 못해 비어 보이던 것)
  - 리소스 산정: 기존 VM 호스트도 VM 이름 (HW 신규 없는 심의에서 VM 박스가 없던 것), 원본 엑셀·PPT VM 이름
  - SW 엔진: 막대 폭에 맞춘 글자 크기, 글자 크기 %, 위·아래 배치
  - HW 엔진: 관리용 선을 아래쪽, SAN 스위치 이중화(그림 여러 개 + 교차 연결)
  - 랙: 스토리지 디스크 선반(DAE) 자동 수·수정, 장비 직접 추가
  - 미리 보기: 첫 글상자가 범례인 쪽도 제목으로 찾기
원본 심의 파일은 회사 자료라 저장소에 넣지 않고 같은 모양의 가상 PPT·엑셀을 만들어 확인한다.
"""
import io
import tempfile
from pathlib import Path

from django.test import TestCase
from pptx import Presentation
from pptx.util import Emu

from . import rack, resource, swarch
from .engine import make_ppt

SERVERS = ['P4F-DAM-DB-01', 'P4F-DAM-DB-02', 'P4F-DAM-MST-01', 'P4F-DAM-MST-02', 'P4F-DAM-Control']


def server(i, name, os_='vSphere 8.0', origin='existing', model='R650'):
    return {'id': i, 'block': 'server', 'name': name, 'maker': 'DELL', 'model': model, 'qty': 1, 'origin': origin,
            'data': {'os': os_, 'cpu': 'Xeon-Silver 4309Y', 'cpu_qty': 2, 'mem': 'DDR4 32GB', 'mem_qty': 6}}


def items():
    out = [server(i + 1, n) for i, n in enumerate(SERVERS[:4])]
    out.append(server(5, SERVERS[4], 'Windows 2022', model='R360'))
    out.append({'id': 6, 'block': 'storage', 'name': 'P4F-DAM-UNITY', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1,
                'origin': 'existing', 'data': {'disks': [{'type': 'SSD', 'size': 12, 'unit': 'TB', 'count': 25}]}})
    out.append({'id': 7, 'block': 'storage', 'name': 'P4F-DAM-X20', 'maker': 'PURESTORAGE', 'model': 'X20', 'qty': 1,
                'origin': 'existing', 'data': {'disks': [{'type': 'NVME', 'size': 2.2, 'unit': 'TB', 'count': 10}]}})
    out.append({'id': 8, 'block': 'etc', 'kind': 'SAN', 'name': 'SAN Storage Switch', 'maker': 'CISCO', 'model': 'MDS-9148T',
                'qty': 2, 'origin': 'existing', 'data': {}})
    return out


def sw_slide_ppt():
    """원본처럼 손으로 그린 SW 구성도 쪽: 호스트 글상자 → 빈 사각형 틀 → VM 글상자·VM 틀·프로그램 막대, 일부 VM 아래 OS 막대"""
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    sl = prs.slides.add_slide(prs.slide_layouts[6])
    S = sl.shapes

    def tb(x, y, w, h, t):
        S.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h)).text_frame.text = t

    def box(x, y, w, h, t=''):
        sh = S.add_shape(1, Emu(x), Emu(y), Emu(w), Emu(h))
        if t:
            sh.text_frame.text = t
        return sh
    tb(67374, 142139, 10349106, 554966, 'Ⅲ. Architecture – 2. Technical Architecture 변화 (SW Configuration)')
    box(267445, 3839306, 997710, 318100, '[ TO-BE ]')
    # DB-01/02 호스트: VM 2개, vDB 아래만 Windows OS 막대, 맨 아래 vSphere
    tb(2500000, 1866442, 1500000, 200000, 'P4F-DAM-DB -01/02')
    box(1800000, 2077452, 4000000, 1920701)
    tb(2100000, 2167365, 600000, 180000, 'vDB-A/S')
    box(1885928, 2342884, 1199425, 1224513)
    box(1949957, 3174088, 1067045, 150000, 'Rose HA 9.0')
    box(1949957, 3366158, 1067045, 150000, 'Oracle Enterprise 19c')
    tb(3400000, 2167365, 600000, 180000, 'vWAS-01/02')
    box(3123701, 2342884, 1199425, 1224513)
    box(3187731, 3366159, 1067045, 150000, 'Docker 24.0.7')
    box(1885928, 3588738, 1199425, 150000, 'OS Windows Server 2022 STD')
    box(1885928, 3772866, 2437199, 150000, 'VMWARE vSphere 8 Standard')
    # Control: VM 없는 베어메탈
    tb(6500000, 1856696, 1441421, 287258, 'P4F-DAM-Control')
    box(6600000, 2118092, 938167, 1224514)
    box(6650000, 2595360, 794353, 192837, 'SQl-Developer')
    box(6650000, 3018385, 794353, 192837, 'OS Windows Server 2022 STD')
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


class SwBaseReadTest(TestCase):
    def read(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 's.pptx'
            p.write_bytes(sw_slide_ppt())
            return swarch.read_ppt_values(p, swarch.base_hosts(items()))

    def test_reads_boxes_vms_and_os(self):
        got = {v['title']: v for v in self.read()}
        db = got['P4F-DAM-DB -01/02']
        self.assertEqual(db['row'], 'tobe')
        self.assertEqual(db['os'], 'VMWARE vSphere 8 Standard')
        self.assertEqual([v['name'] for v in db['vms']], ['vDB-A/S', 'vWAS-01/02'])
        # 일부 VM 아래 'OS …' 막대 = 그 VM의 맨 아래 프로그램
        self.assertEqual(db['vms'][0]['programs'], ['Rose HA 9.0', 'Oracle Enterprise 19c', 'Windows Server 2022 STD'])
        self.assertEqual(db['vms'][1]['programs'], ['Docker 24.0.7'])
        ctl = got['P4F-DAM-Control']
        self.assertEqual((ctl['os'], ctl['programs'], ctl['vms']), ('Windows Server 2022 STD', ['SQl-Developer'], []))

    def test_base_fills_auto_boxes(self):
        base = self.read()
        boxes = {b['title']: b for b in swarch.auto_boxes(items(), None, base)}
        db = boxes['P4F-DAM-DB-01/02']
        self.assertEqual(db['src'], 'ppt')
        self.assertEqual([v['name'] for v in db['vms']], ['vDB-A/S', 'vWAS-01/02'])
        self.assertEqual(boxes['P4F-DAM-Control']['programs'], ['SQl-Developer'])
        # 원본 값과 같으면 저장하지 않음 (고친 값만)
        data = swarch.clean_data({'boxes': {db['key']: {'vms': db['vms'], 'programs': db['programs']}}}, items(), None, base=base)
        self.assertNotIn('boxes', data)

    def test_vm_names_split_per_server(self):
        names = swarch.base_vm_names(items(), self.read())
        self.assertEqual(names['1'], ['vDB-A', 'vWAS-01'])
        self.assertEqual(names['2'], ['vDB-S', 'vWAS-02'])


class ResourceExistingTest(TestCase):
    def test_existing_vm_host_rows_and_base_names(self):
        rows = resource.rows(items(), resource.with_base_guests({}, {'1': ['vDB-A', 'vFile-A']}))
        by = {r['host']: r for r in rows}
        self.assertTrue(by['P4F-DAM-DB-01']['existing'])
        self.assertEqual([g['E'] for g in by['P4F-DAM-DB-01']['guests']], ['vDB-A', 'vFile-A'])
        self.assertNotIn('P4F-DAM-Control', by)            # 베어메탈 기존 서버는 VM 이름이 필요 없음
        self.assertEqual(resource.servers(items()), [])     # 엑셀 리소스 시트는 여전히 신규만
        # 저장한 VM 줄이 있으면 원본 이름을 덮어쓰지 않음
        d = resource.with_base_guests({'rows': {'1': {'guests': [{'E': 'X'}]}}}, {'1': ['vDB-A']})
        self.assertEqual(d['rows']['1']['guests'], [{'E': 'X'}])
        # 기존 VM 호스트 VM 이름은 저장됨
        self.assertIn('1', resource.clean_data({'rows': {'1': {'guests': [{'E': 'vDB-A'}]}}}, items())['rows'])

    def test_excel_vm_names_old_macro_layout(self):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '3.서버-리소스산정'
        ws['D2'], ws['E2'] = '신규/증설\nB.M HOST', '신규/증설서버\nVM GUEST'
        ws['D6'], ws['E6'] = 'P4F-DAM-DB-01', 'Hypervisor'
        ws['E7'], ws['E8'] = 'P4F-DAM-vDB-A', 'P4F-DAM-vFILE-A'
        ws['D9'], ws['E9'] = 'P4F-DAM-DB-02', 'Hypervisor'
        ws['E10'] = 'P4F-DAM-vDB-S'
        buf = io.BytesIO()
        wb.save(buf)
        self.assertEqual(resource.read_excel_vm_names(buf.getvalue()),
                         {'P4F-DAM-DB-01': ['P4F-DAM-vDB-A', 'P4F-DAM-vFILE-A'], 'P4F-DAM-DB-02': ['P4F-DAM-vDB-S']})


class RackShelfTest(TestCase):
    def test_unity_shelves_auto_and_power(self):
        lay = rack.layout(items(), {}, 'DAMS')
        by = {d['host']: d for d in lay['devices']}
        ctl = by['P4F-DAM-UNITY Controller']
        self.assertEqual((ctl['auto_shelf'], ctl['val']['w']), (2, 330))        # 3.5인치 25개 ÷ 15 = 2, 본체 = 컨트롤러
        shelves = [d for d in lay['devices'] if d['kind'] == 'shelf']
        self.assertEqual([(d['host'], d['size'], d['val']['w']) for d in shelves],
                         [('Unity380H Disk Shelf #1', 3, 550), ('Unity380H Disk Shelf #2', 3, 550)])
        self.assertTrue(all(d['u'] > ctl['u'] for d in shelves))               # 본체 위에 쌓임
        self.assertEqual(by['P4F-DAM-X20']['auto_shelf'], 0)                   # 본체에 디스크가 들어가는 모델
        power = next(t for t in lay['summary'] if t['key'] == 'power')
        self.assertIn('Unity380H Disk Shelf', [r['label'] for r in power['rows']])

    def test_edit_shelf_count_and_extra_device(self):
        data = rack.clean_data({'units': {'6#0': {'shelf': 3}}, 'extra': [{'key': 'm1', 'host': 'NAS', 'kind': 'etc', 'size': 2}]}, items())
        self.assertEqual(data['units']['6#0'], {'shelf': 3})
        lay = rack.layout(items(), data, 'DAMS')
        self.assertEqual(sum(1 for d in lay['devices'] if d['kind'] == 'shelf'), 3)
        nas = next(d for d in lay['devices'] if d['key'] == 'm1')
        self.assertEqual((nas['size'], nas['manual'], nas['u'] is not None), (2, True, True))
        self.assertEqual(rack.clean_data({'units': {'6#0': {'shelf': 2}}}, items()), {})   # 자동값과 같으면 저장 안 함
        lay0 = rack.layout(items(), {'units': {'6#0': {'shelf': 0}}}, 'DAMS')
        self.assertEqual(next(d for d in lay0['devices'] if d['key'] == '6#0')['val']['w'], 880)   # 선반 0 → 일체형 값


class PreviewMatchTest(TestCase):
    def test_title_found_when_first_text_is_legend(self):
        from . import services
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        sl.shapes.add_textbox(Emu(8000000), Emu(300000), Emu(500000), Emu(200000)).text_frame.text = '신규'
        sl.shapes.add_textbox(Emu(100000), Emu(100000), Emu(9000000), Emu(500000)).text_frame.text = \
            'Ⅲ. Architecture – 3. Technical Architecture 변화 (HW Configuration)'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'a.pptx'
            prs.save(p)
            kept = services.keep_slides(p, 'HW Configuration|HW 구성|H/W')
        self.assertEqual(kept[0]['title'], 'Ⅲ. Architecture – 3. Technical Architecture 변화 (HW Configuration)')


def _fill(sh):
    try:
        return str(sh.fill.fore_color.rgb)
    except (TypeError, AttributeError):
        return ''


def _all_shapes(shapes):
    for sh in shapes:
        yield sh
        if sh.shape_type == 6:
            yield from _all_shapes(sh.shapes)


class EngineDrawTest(TestCase):
    def slide(self):
        prs = Presentation()
        prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
        return prs, prs.slides.add_slide(prs.slide_layouts[6])

    def frames(self, n):
        vms = [{'name': f'vAPP-{i}', 'programs': ['Windows Server 2022 Standard Edition', 'RabbitMQ 3.12.8']} for i in range(4)]
        return [{'title': 'DAMS', 'boxes': [{'title': f'SRV-{i}', 'os': 'VMware vSphere 8.0', 'programs': [], 'vms': vms,
                                             'public': True, 'private': True} for i in range(n)]}]

    def test_sw_text_fits_bar(self):
        self.assertLess(make_ppt._sw_fit('Windows Server 2022 Standard Edition', 600000, 9), 9)
        self.assertEqual(make_ppt._sw_fit('C#', 1800000, 9), 9)
        prs, sl = self.slide()
        make_ppt._draw_sw(sl, (500000, 1000000, 11000000, 5500000), self.frames(4), 'DAMS')
        for sh in _all_shapes(sl.shapes):
            if sh.has_text_frame and sh.text_frame.text.startswith('Windows Server'):
                size = sh.text_frame.paragraphs[0].runs[0].font.size.pt
                fits = make_ppt._text_em_fine(sh.text_frame.text) * size * 12700 <= sh.width
                self.assertTrue(fits or size == 4.5)   # 한 줄에 들어가거나, 하한(4.5pt)까지 줄임
                self.assertLess(size, 9 * 0.9)
                self.assertFalse(sh.text_frame.word_wrap)
        prs, sl = self.slide()   # 박스가 적으면 줄이기만 하고 한 줄에 들어감
        make_ppt._draw_sw(sl, (500000, 1000000, 11000000, 5500000), [dict(f, boxes=f['boxes'][:1]) for f in self.frames(1)], 'DAMS')
        for sh in _all_shapes(sl.shapes):
            if sh.has_text_frame and sh.text_frame.text.startswith('Windows Server'):
                size = sh.text_frame.paragraphs[0].runs[0].font.size.pt
                self.assertLessEqual(make_ppt._text_em_fine(sh.text_frame.text) * size * 12700, sh.width)

    def test_sw_updown_and_font(self):
        prs, sl = self.slide()
        area = (500000, 1000000, 11000000, 5500000)
        make_ppt._draw_sw(sl, area, self.frames(4), 'DAMS', opts={'layout': 'updown', 'font': '120'})
        boxes = [sh for sh in _all_shapes(sl.shapes) if sh.has_text_frame and sh.text_frame.text.startswith('SRV-')]
        mid = area[1] + area[3] * 0.5
        self.assertEqual(sorted(sh.top < mid for sh in boxes), [False, False, True, True])   # 위 2개, 아래 2개
        self.assertEqual(make_ppt._sw_opts({'font': '130'}), (1.3, False))
        self.assertEqual(make_ppt._sw_opts({'font': 'x', 'layout': 'updown'}), (1.0, True))

    def test_sw_sheet_options_roundtrip(self):
        import openpyxl
        lay = swarch.layout(items(), {'layout': 'updown', 'font': 80})
        self.assertEqual((lay['layout'], lay['font']), ('updown', 80))
        wb = openpyxl.Workbook()
        swarch.write_sheet(wb.create_sheet(swarch.SHEET), lay)
        self.assertEqual(make_ppt.read_sw_config(wb)['opts'], {'tobe': 'full', 'layout': 'updown', 'font': '80'})
        self.assertEqual(swarch.clean_data({'layout': 'x', 'font': 100}, items()), {})

    def test_hw_mgmt_below_and_san_pair(self):
        prs, sl = self.slide()
        nets = {'act': True, 'stb': True, 'mgmt': True, 'san': True, 'mir': True}
        servers = [{'title': 'DB-01/02', 'lines': ['(DELL/R650)'], 'qty': 2, 'status': '투자없음', 'nets': nets, 'vmhosts': []}]
        devs = [{'title': 'X20 Storage', 'lines': ['PURE X20'], 'qty': 1, 'status': '투자없음', 'kind': 'storage', 'nets': {'san': True}},
                {'title': 'Unity Storage', 'lines': ['DELL'], 'qty': 1, 'status': '투자없음', 'kind': 'storage', 'nets': {'san': True}},
                {'title': 'SAN Switch', 'lines': ['CISCO'], 'qty': 2, 'status': '투자없음', 'kind': 'san', 'nets': {'san': True}}]
        make_ppt._draw_hw(sl, (500000, 1000000, 11000000, 5500000), servers, devs, None, make_ppt._id_gen(sl))
        flat = list(_all_shapes(sl.shapes))
        wide = {}
        for sh in flat:   # 칸 전체 가로 망 선의 y (색으로 구분)
            if sh.shape_type == 9 and sh.width > 10000000:
                wide[str(sh.line.color.rgb)] = sh.top
        # (2026-12-17) 위에서 미래로(검정) · 관리용(회색 점선) · SAN(주황)
        self.assertGreater(wide['595959'], wide['000000'])
        self.assertLess(wide['595959'], wide['ED7D31'])
        group = next(sh for sh in sl.shapes if sh.shape_type == 6 and sh.name == 'HW SAN Switch')
        icons = [sh for sh in group.shapes if sh.shape_type == 1 and str(sh.fill.fore_color.rgb) == '1F3864']   # SAN 스위치 그림: 남색 (PR #184)
        self.assertEqual(len(icons), 2)                      # 스위치 그림 2대
        cross = [sh for sh in group.shapes if sh.shape_type == 9 and sh.width > 0 and sh.height > 0]
        self.assertGreaterEqual(len(cross), 4)               # 스위치 2 × 스토리지 2 교차선


class SourcePptApiTest(TestCase):
    """올린 원본 PPT가 있는 심의건: SW 탭·리소스 탭 API가 원본 값을 기본으로 보여 줌"""

    def setUp(self):
        import shutil
        from django.test import override_settings
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        ov = override_settings(MEDIA_ROOT=self.media)
        ov.enable()
        self.addCleanup(ov.disable)

    def test_sw_and_res_payload_use_source(self):
        from django.core.files.base import ContentFile
        from .models import ReviewCase
        from . import services
        case = ReviewCase.objects.create(title='DAMS')
        services.save_items(case, [{k: v for k, v in it.items() if k != 'id'} for it in items()])
        case.source_ppt.save('dams.pptx', ContentFile(sw_slide_ppt()))
        case.save()
        sw = services.sw_payload(case)
        db = next(b for b in sw['layout']['boxes'] if b['title'] == 'P4F-DAM-DB-01/02')
        self.assertEqual((db['src'], [v['name'] for v in db['vms']]), ('ppt', ['vDB-A/S', 'vWAS-01/02']))
        res = {r['host']: r for r in services.res_payload(case)['rows']}
        self.assertEqual([g['E'] for g in res['P4F-DAM-DB-02']['guests']], ['vDB-S', 'vWAS-02'])
        # 고치지 않고 저장하면 편집값 없음 (원본 값은 자동값)
        saved = services.save_sw(case, {'boxes': {b['key']: {f: b[f] for f in ('programs', 'vms', 'os')} for b in sw['layout']['boxes']}})
        self.assertNotIn('boxes', saved['data'])


class HwLargeLayoutTest(TestCase):
    """서버 묶음이 많은 쪽 (Taylor DM·MiDEWS 규모, 2026-12-16): 실제 심의 문서와 비교해 고친 것"""

    def test_devices_avoid_vm_columns(self):
        prs = Presentation()
        prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        nets = {'act': True, 'stb': True, 'mgmt': True, 'san': True, 'mir': True}
        vm = lambda p, k: [(f'{p}-0{i}', [f'{p}0{i}-MST-A', f'{p}0{i}-HUGE01', f'{p}0{i}-SP01']) for i in range(1, k + 1)]  # noqa: E731
        servers = [{'title': t, 'lines': ['(DELL/R660', '2.0GHz, 2P/16C, 128GB MEM)'], 'qty': q, 'status': '신규', 'nets': nets,
                    'vmhosts': v} for t, q, v in (('DM-DB-A/S', 2, []), ('DM-SVR-01/02/03', 3, vm('DM', 3)), ('DM-CTR', 3, []),
                                                   ('IPS-01/02/03', 3, vm('IPS', 3)), ('RSS-A/S', 2, vm('RSS', 2)),
                                                   ('IPS-G1', 1, []), ('RSS-G1', 1, []), ('MDW-CTR', 1, []))]
        devs = [{'title': 'Storage A', 'lines': ['DELL PowerScale H700'], 'qty': 1, 'status': '신규', 'kind': 'storage', 'nets': {'san': True, 'mgmt': True}},
                {'title': 'Storage B', 'lines': ['PURESTORAGE X50'], 'qty': 1, 'status': '신규', 'kind': 'storage', 'nets': {'san': True, 'mgmt': True}},
                {'title': 'SAN Switch', 'lines': ['Cisco MDS9148T'], 'qty': 2, 'status': '신규', 'kind': 'san', 'nets': {'san': True}},
                {'title': '10G L2 Switch', 'lines': ['Arista'], 'qty': 1, 'status': '신규', 'kind': 'switch', 'nets': {'mir': True}}]
        make_ppt._draw_hw(sl, (1350000, 1250000, 10500000, 5300000), servers, devs, None, make_ppt._id_gen(sl))
        flat = list(_all_shapes(sl.shapes))
        vm_boxes = [sh for sh in flat if sh.shape_type == 1 and _fill(sh) == 'FDE3D3']
        self.assertTrue(vm_boxes)
        for sh in flat:   # VM 이름은 한 줄
            if sh.shape_type == 1 and _fill(sh) == 'F7C4A6':
                self.assertFalse(sh.text_frame.word_wrap)
        # 장비에서 올라가는 세로선은 VM 칸을 지나가지 않음
        for g in (sh for sh in sl.shapes if sh.shape_type == 6 and sh.name in ('HW Storage A', 'HW Storage B', 'HW SAN Switch', 'HW 10G L2 Switch')):
            for ln in (x for x in g.shapes if x.shape_type == 9 and x.width < 20000 and x.height > 0):
                for vb in vm_boxes:
                    crosses = vb.left < ln.left < vb.left + vb.width and ln.top < vb.top + vb.height and ln.top + ln.height > vb.top
                    self.assertFalse(crosses, f'{g.name} 선이 VM 칸을 지나감')
        # 스토리지는 SAN 스위치를 거쳐 연결 (주황 직접 선 없음), 관리 회선은 직접
        sto = next(sh for sh in sl.shapes if sh.shape_type == 6 and sh.name == 'HW Storage A')
        colors = {str(x.line.color.rgb) for x in sto.shapes if x.shape_type == 9}
        self.assertNotIn('ED7D31', colors)
        self.assertIn('595959', colors)

    def test_storage_default_nets(self):
        from . import hwarch
        dev = next(d for d in hwarch.auto_items(items())[1] if d['kind'] == 'storage')
        self.assertEqual({k for k, v in dev['nets'].items() if v}, {'san', 'mgmt'})
