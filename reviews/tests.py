import io
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from pptx import Presentation
from pptx.oxml.ns import qn

from . import spec
from .engine import make_ppt
from .models import ReviewCase, ReviewDiagram, ReviewOutput, SpecItem
from catalog.models import CpuSpec, MasterList, PartCode, ValueAlias

XLSM = 'application/vnd.ms-excel.sheet.macroEnabled.12'



def arch_items(slide):
    """쪽 도형 + 'architecture' 그룹 안 도형 (2026-12-17: HW·SW 구성도를 'architecture' 그룹 하나로 묶음)"""
    out = []
    for sh in slide.shapes:
        if sh.shape_type == 6 and sh.name == 'architecture':
            out += list(sh.shapes)
        else:
            out.append(sh)
    return out

def make_workbook(cis_r660='Q430-128953', with_spec=True):
    """심의 매크로 엑셀을 흉내 낸 작은 워크북 (DB 시트 + 이름 관리자 + CPU 호환 모델 + 구매 사양)"""
    wb = openpyxl.Workbook()
    db = wb.active
    db.title = 'DB'
    db['A1'], db['B1'], db['G1'], db['H1'] = 'HW구분', 'HW항목', '품목', 'CIS-CODE'
    db['B2'], db['B3'] = 'DELL', 'HPE'
    db['G2'], db['H2'] = 'R660', cis_r660
    db['G3'], db['H3'] = 'R760', 'Q430-124313'
    wb.defined_names['제조사_서버'] = DefinedName('제조사_서버', attr_text='DB!$B$2:$B$3')
    wb.defined_names['code_R660'] = DefinedName('code_R660', attr_text='DB!$H$2')
    wb.defined_names['code_R760'] = DefinedName('code_R760', attr_text='DB!$H$3')
    cpu = wb.create_sheet('CPU 호환 모델')
    cpu.append(['CPU', 'GHz', 'Core'])
    cpu.append(['Xeon Gold 5515', 3.2, 8])
    if with_spec:
        spec = wb.create_sheet('구매 사양')
        spec.append(['업무', '유형', '장비명'])
        spec.append(['', '', ''])
        spec.append(['DMS 증설', '서버', 'R660'])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blank_template():
    buf = io.BytesIO()
    Presentation().save(buf)
    return buf.getvalue()


def spec_excel_bytes(t):
    """PPT를 만들 때 쓰는 것과 같은 구매 사양 엑셀 (화면 입력값 → 엑셀)"""
    from .services import build_spec_excel
    case = ReviewCase.objects.get(id=t.case_id)
    with tempfile.TemporaryDirectory() as d:
        path = build_spec_excel(case, Path(d) / 'spec.xlsx')
        return Path(path).read_bytes()


class ReviewBase(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()
        User.objects.create_user('admin', password='pw')
        User.objects.create_user('boss', password='bosspw', is_staff=True)
        self.c = Client(enforce_csrf_checks=True)
        self.token = self.c.get('/api/csrf/').json()['csrf_token']
        r = self.c.post('/api/login/', json.dumps({'username': 'admin', 'password': 'pw'}),
                        content_type='application/json', HTTP_X_CSRFTOKEN=self.token)
        self.token = r.json()['csrf_token']

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def upload(self, url, data, name='심의.xlsm', **extra):
        f = SimpleUploadedFile(name, data, content_type=XLSM)
        return self.c.post(url, {'file': f, **extra}, HTTP_X_CSRFTOKEN=self.token)

    def json(self, method, url, data):
        return getattr(self.c, method)(url, json.dumps(data), content_type='application/json',
                                       HTTP_X_CSRFTOKEN=self.token)


class MasterImportTest(ReviewBase):
    def test_preview_does_not_change_db(self):
        r = self.upload('/api/reviews/master/import/', make_workbook(cis_r660='Q430-'), mode='preview')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['codes']['added'], 2)
        self.assertEqual(r.json()['missing_cis'], ['R660'])
        self.assertFalse(PartCode.objects.exists())

    def test_import_and_reimport(self):
        r = self.upload('/api/reviews/master/import/', make_workbook())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PartCode.objects.get(name='R660').cis_code, 'Q430-128953')
        self.assertEqual(MasterList.objects.get(name='제조사_서버').values, ['DELL', 'HPE'])
        self.assertEqual(MasterList.objects.get(name='제조사_서버').group, '제조사')
        self.assertEqual(CpuSpec.objects.get(name='Xeon Gold 5515').cores, '8')
        # ITAMS DB가 기준: 다시 가져와도 이미 있는 값은 바꾸지 않는다
        r = self.upload('/api/reviews/master/import/', make_workbook(cis_r660='Q430-999999'))
        self.assertEqual(r.json()['codes'], {'added': 0, 'filled': 0, 'skipped': 0, 'total': 2})
        self.assertEqual(PartCode.objects.get(name='R660').cis_code, 'Q430-128953')
        self.assertEqual(PartCode.objects.get(name='R660').history.count(), 1)
        # 선택 목록·CPU 사양도 변경 이력이 남는다
        self.assertEqual(MasterList.objects.get(name='제조사_서버').history.count(), 1)
        self.assertEqual(CpuSpec.objects.get(name='Xeon Gold 5515').history.count(), 1)
        cpu = CpuSpec.objects.get(name='Xeon Gold 5515')
        cpu.cores = '16'
        cpu.save()
        self.assertEqual(cpu.history.first().cores, '16')
        self.assertEqual(cpu.history.last().cores, '8')

    def test_reimport_adds_only_missing_and_keeps_removed_out(self):
        self.upload('/api/reviews/master/import/', make_workbook(cis_r660=''))
        # 화면에서 고치고 지운 값
        lst = MasterList.objects.get(name='제조사_서버')
        lst.values = ['DELL', 'SUPERMICRO']   # HPE 삭제, SUPERMICRO 추가
        lst.save()
        PartCode.objects.filter(name='R760').update(cis_code='Q430-000001')
        r = self.upload('/api/reviews/master/import/', make_workbook(cis_r660='Q430-128953'), mode='preview').json()
        self.assertEqual((r['codes']['filled'], r['lists']['skipped'], r['lists']['added']), (1, 1, 0))
        self.assertEqual(PartCode.objects.get(name='R660').cis_code, '')       # 미리 보기는 저장 안 함
        self.upload('/api/reviews/master/import/', make_workbook(cis_r660='Q430-128953'))
        self.assertEqual(PartCode.objects.get(name='R660').cis_code, 'Q430-128953')   # 빈칸은 채움
        self.assertEqual(PartCode.objects.get(name='R760').cis_code, 'Q430-000001')   # 있는 값은 그대로
        self.assertEqual(MasterList.objects.get(name='제조사_서버').values, ['DELL', 'SUPERMICRO'])  # 지운 HPE는 안 돌아옴

    def test_master_list_api(self):
        self.upload('/api/reviews/master/import/', make_workbook())
        data = self.c.get('/api/reviews/master/').json()
        self.assertEqual(len(data['codes']), 2)
        code = PartCode.objects.get(name='R760')
        r = self.json('put', f'/api/reviews/master/codes/{code.id}/', {'cis_code': 'Q430-000001'})
        self.assertEqual(r.json()['cis_code'], 'Q430-000001')

    def test_rejects_non_excel(self):
        r = self.upload('/api/reviews/master/import/', b'abc', name='a.txt')
        self.assertEqual(r.status_code, 400)
        r = self.upload('/api/reviews/master/import/', b'not a zip', name='a.xlsx')
        self.assertEqual(r.status_code, 400)
        self.assertIn('열 수 없습니다', r.json()['error'])


class ReviewCaseTest(ReviewBase):
    def test_login_required(self):
        self.assertEqual(Client().get('/api/reviews/').status_code, 401)

    def test_create_from_excel_uses_task_name(self):
        r = self.upload('/api/reviews/', make_workbook(), year='2026', line='P3')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['title'], 'DMS 증설')
        self.assertTrue(r.json()['has_source'])

    def test_create_requires_title_or_file(self):
        r = self.json('post', '/api/reviews/', {'line': 'P3'})
        self.assertEqual(r.status_code, 400)

    def test_excel_without_spec_sheet_is_rejected(self):
        r = self.upload('/api/reviews/', make_workbook(with_spec=False))
        self.assertEqual(r.status_code, 400)
        self.assertIn('구매 사양', r.json()['error'])
        self.assertFalse(ReviewCase.objects.exists())

    def test_generate_needs_template_then_makes_files(self):
        case_id = self.upload('/api/reviews/', make_workbook()).json()['id']
        r = self.c.post(f'/api/reviews/{case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)
        self.assertIn('템플릿', r.json()['error'])

        tpl = SimpleUploadedFile('template.pptx', blank_template())
        r = self.c.post('/api/reviews/template/', {'file': tpl}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.json()['name'], 'template.pptx')

        r = self.c.post(f'/api/reviews/{case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()['output']
        self.assertTrue(out['pptx_name'].endswith('.pptx'))
        self.assertTrue(out['xlsx_name'].endswith('.xlsx'))
        self.assertNotIn('/tmp', out['log'])
        dl = self.c.get(f"/api/reviews/outputs/{out['id']}/pptx/")
        self.assertEqual(dl.status_code, 200)
        self.assertTrue(b''.join(dl.streaming_content).startswith(b'PK'))

    def test_update_and_delete_needs_admin(self):
        case_id = self.json('post', '/api/reviews/', {'title': 'A'}).json()['id']
        r = self.json('put', f'/api/reviews/{case_id}/', {'status': 'APPROVED'})
        self.assertEqual(r.json()['status'], 'APPROVED')
        self.assertEqual(r.json()['status_label'], '승인')
        # 한글 이름으로 보내도 코드로 저장된다
        r = self.json('put', f'/api/reviews/{case_id}/', {'status': '구매중'})
        self.assertEqual(r.json()['status'], 'PURCHASE')
        r = self.json('put', f'/api/reviews/{case_id}/', {'status': '없는상태'})
        self.assertEqual(r.status_code, 400)
        r = self.json('delete', f'/api/reviews/{case_id}/', {})
        self.assertEqual(r.status_code, 403)
        r = self.json('delete', f'/api/reviews/{case_id}/', {'admin_username': 'boss', 'admin_password': 'bosspw'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ReviewCase.objects.exists())
        self.assertFalse(ReviewOutput.objects.exists())


# ---------------------------------------------------------------------------
# 화면에서 입력하는 구매 사양
# ---------------------------------------------------------------------------


def server(name, os_name='Windows 2025', cpu='Xeon Gold 5515', **data):
    d = {'os': os_name, 'cpu': cpu, 'cpu_qty': 2, 'mem': 'DDR5 32', 'mem_qty': 4,
         'disk1_type': 'NVMe', 'disk1': 3.2, 'disk1_unit': 'TB', 'disk1_qty': 2, 'nic': '10G 2Port', 'nic_qty': 2}
    d.update(data)
    return {'block': 'server', 'name': name, 'maker': 'DELL', 'model': 'R660', 'qty': 1, 'data': d}


SAMPLE_ITEMS = [
    server('DB-A', vm_win=1, core=16),
    server('VM-HOST', os_name='vSphere 8.0', vm_win=3, vm_linux=2, core=8, sw={'mssql': 1}),
    {'block': 'storage', 'name': 'ADMS-Unity', 'usage': 'DATA', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1,
     'data': {'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 7, 'ratio': 0.5},
                        {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 12, 'ratio': 0.8}]}},
    {'block': 'etc', 'kind': 'SAN', 'maker': 'CISCO', 'model': 'MDS9148T', 'qty': 2, 'data': {'spec': 'FC*48'}},
    {'block': 'nw', 'kind': '10G L2 Switch', 'maker': 'DELL', 'model': 'S4128F ON', 'qty': 1, 'data': {'spec': 'SFP*24'}},
    {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': None,
     'data': {'version': '2025', 'edition': 'Standard', 'basis': 'win_vl'}},
    {'block': 'license', 'kind': 'HyperVisor', 'maker': 'VMWare', 'model': 'vSphere 구독', 'qty': None,
     'data': {'version': '8', 'basis': 'vsphere'}},
    {'block': 'license', 'kind': 'DBMS', 'maker': 'MicroSoft', 'model': 'MSSQL', 'qty': 3, 'data': {'basis': ''}},
]


class ListLabelTest(TestCase):
    def test_excel_names_become_readable(self):
        from .services import list_label
        cases = {'List_DL380_Gen10Plus': 'DL380 Gen10+', 'List_R760': 'R760', 'GPU_DL380_Gen11': 'DL380 Gen11',
                 '서버모델_DELL': 'DELL', '제조사_1G스위치': '1G스위치', '모델_스위치_DELL': '스위치 모델 · DELL',
                 'Spec_Rack_HPE': 'Rack 사양 · HPE', 'vSphere_구독_ver': 'vSphere 구독 버전',
                 'Windows_Server_DSP_Edition': 'Windows Server DSP 에디션', 'SW_MicroSoft': 'MicroSoft',
                 'MEMORY': '메모리', 'HBA': 'HBA'}
        for name, label in cases.items():
            self.assertEqual(list_label(name), label, name)


class SpecCalcTest(TestCase):
    def setUp(self):
        self.master = spec.Master({'Xeon Gold 5515': ('3.2', '8')},
                                  {'code_R660': 'Q430-128953', 'code_UNITY380H': 'Q430-106659', 'code_DL320_Gen12': ''})

    def test_server_and_sw_quantities(self):
        calc = spec.compute(SAMPLE_ITEMS, self.master)
        db, vm = calc['rows'][0], calc['rows'][1]
        self.assertEqual(db['usage'], 'BareMetal')
        self.assertEqual(vm['usage'], 'Hypervisor')
        self.assertEqual((db['clock'], db['cores']), ('3.2', '8'))
        self.assertEqual(db['mem_total'], 128)
        self.assertEqual(db['disks'][0]['total'], 6.4)
        self.assertIsNone(db['guest'])
        self.assertEqual(vm['guest'], 5)
        # 베어메탈 Windows 1대, 코어 16 → 2Core당 1 = 8, 16Core당 1 = 1
        self.assertEqual(db['sw']['win_vl'], 8)
        self.assertEqual(db['sw']['win_dsp'], 0)   # License에서 Volume을 골랐으므로 DSP는 세지 않음
        self.assertEqual(spec.server_calc(SAMPLE_ITEMS[0], self.master)['sw']['win_dsp'], 1)   # 계산식 자체는 16Core당 1
        # VM 호스트: Windows VM 3 → 2개 단위로 올림(2) × 16/2 = 16, 16Core당 = 2, Linux VM 2 → 1, 소켓 2
        self.assertEqual(vm['sw']['win_vl'], 16)
        self.assertEqual(vm['sw']['win_dsp'], 0)
        self.assertEqual(spec.server_calc(SAMPLE_ITEMS[1], self.master)['sw']['win_dsp'], 2)
        self.assertEqual(vm['sw']['rhel'], 1)
        self.assertEqual(vm['sw']['vsphere'], 2)
        self.assertEqual(calc['sw_total']['win_vl'], 24)
        self.assertEqual(calc['sw_total']['mssql'], 1)
        lic = calc['rows'][5:]
        self.assertEqual([r['qty'] for r in lic], [24, 2, 3])
        self.assertEqual(lic[0]['unit'], '2Core당 1 Copy')
        self.assertEqual(lic[1]['license'], 'subscription')
        self.assertEqual(calc['rows'][3]['name'], 'SAN스위치')
        self.assertEqual(calc['rows'][4]['usage'], '10G Private용 스위치')

    def test_cis_codes_follow_excel_rules(self):
        calc = spec.compute(SAMPLE_ITEMS, self.master)
        self.assertEqual(calc['rows'][0]['codes']['svr'], 'Q430-128953')
        self.assertEqual(calc['rows'][0]['codes']['ram'], '확인필요')        # 이름 없음
        self.assertEqual(calc['rows'][2]['codes']['sto'], 'Q430-106659')     # 대소문자 무시
        empty = spec.compute([dict(server('X'), model='DL320 Gen12')], self.master)
        self.assertEqual(empty['rows'][0]['codes']['svr'], '')               # 이름은 있고 코드가 빈칸

    def test_workbook_is_readable_by_ppt_engine(self):
        wb = spec.build_workbook('DMS25', SAMPLE_ITEMS, self.master)
        buf = io.BytesIO()
        wb.save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        self.assertEqual(make_ppt.task_name(sh), 'DMS25')
        hw = [r['cells'] for b in make_ppt.build_HW(sh, cpu)[0] for r in b]
        self.assertEqual(hw[0][3], 'DB-A')
        self.assertEqual(hw[0][4], '3.2GHz 8core * 2, DDR5 32GB * 4, NVMe 3.2TB * 2')   # HW 표엔 NIC 안 씀
        self.assertEqual(hw[2][4], '800GB * 7, Usable 2000GB\n6TB * 12, Usable 48TB')
        self.assertEqual([r[2] for r in hw], ['R660', 'R660', 'Unity380H', 'MDS9148T', 'S4128F ON'])
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual([(r[2], r[-1]) for r in sw], [('Windows Server Volume', '24'), ('vSphere 구독', '2'),
                                                        ('MSSQL', '3')])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        self.assertIn(['HW', 'DB-A', 'DELL', 'R660 - Mainboard', 'R660', '1', '', '', 'Q430-128953', '', '', ''], cost)
        self.assertEqual(wb['SW-수량산정']['I7'].value, 24)   # 소계 행 (서버 2줄 아래, 2026-12-08부터 A열 시작)

    def test_read_items_round_trip(self):
        wb = spec.build_workbook('DMS25', SAMPLE_ITEMS, self.master)
        buf = io.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
        items, warnings = spec.read_items(openpyxl.load_workbook(io.BytesIO(data), data_only=True),
                                          openpyxl.load_workbook(io.BytesIO(data)))
        self.assertEqual(warnings, [])
        self.assertEqual([it['block'] for it in items], [it['block'] for it in SAMPLE_ITEMS])
        self.assertEqual(items[1]['data']['vm_win'], 3)
        self.assertEqual(items[1]['data']['sw'], {'mssql': 1})
        self.assertEqual(items[0]['data']['disks'], [{'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 2}])
        self.assertEqual(items[0]['data']['nics'], [{'model': '10G 2Port', 'qty': 2}])
        self.assertEqual(items[0]['data']['gpus'], [])
        self.assertEqual(items[2]['data']['disks'][0], {'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 7, 'ratio': 0.5})
        self.assertEqual(items[3]['name'], '')         # 자동 장비명은 비워 둠
        # 만든 엑셀은 계산값만 있으므로 라이선스 수량 기준은 직접 입력으로 읽힌다
        self.assertEqual((items[5]['data']['basis'], items[5]['qty']), ('', 24))

    def test_server_with_many_parts(self):
        """디스크 3개·NIC 2개·GPU 2개 → 칸이 모자란 부품은 아래 행으로, PPT·비용 표·다시 불러오기 모두 반영"""
        big = server('GPU-1', disks=[{'type': 'M.2', 'size': 480, 'unit': 'GB', 'qty': 2},
                                     {'type': 'NVMe', 'size': 3.84, 'unit': 'TB', 'qty': 4},
                                     {'type': 'SATA', 'size': 8, 'unit': 'TB', 'qty': 6}],
                     hbas=[{'model': '32G 2Port', 'qty': 1}],
                     nics=[{'model': '10G 2Port', 'qty': 1}, {'model': '25G 2Port', 'qty': 2}],
                     gpus=[{'model': 'L40S', 'qty': 2}, {'model': 'A16', 'qty': 1}])
        items = [big, SAMPLE_ITEMS[0]]
        master = spec.Master({'Xeon Gold 5515': ('3.2', '8')}, {'code_SATA_8': 'Q-SATA8', 'code_L40S': 'Q-L40S',
                                                                 'code_A16': 'Q-A16'})
        calc = spec.compute(items, master)
        self.assertEqual([d['total'] for d in calc['rows'][0]['disks']], [960, 15.36, 48])
        self.assertEqual([g['code'] for g in calc['rows'][0]['gpus']], ['Q-L40S', 'Q-A16'])
        wb = spec.build_workbook('AI', items, master)
        buf = io.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
        vwb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        ws = vwb['구매 사양']
        self.assertEqual((ws['B4'].value, ws['R4'].value, ws['AA4'].value, ws['AC4'].value), (None, 'SATA', '25G 2Port', 'A16'))
        self.assertEqual(ws['B5'].value, '서버')            # 다음 서버는 아래 행 다음부터
        self.assertEqual(ws['G6'].value, 2)                 # 서버 소계
        sh, cpu = make_ppt.Sheet(ws), make_ppt.CpuDB(vwb)
        hw = [r['cells'] for b in make_ppt.build_HW(sh, cpu)[0] for r in b]
        self.assertEqual(hw[0][4], '3.2GHz 8core * 2, DDR5 32GB * 4, M.2 480GB * 2, NVMe 3.84TB * 4, '
                                   'L40S * 2, SATA 8TB * 6, A16 * 1')   # NIC(10G·25G)는 HW 표에서 뺌
        arch = make_ppt.hw_items(sh, cpu)   # 구성도용은 NIC 그대로
        self.assertIn('25G 2Port * 2', arch[0]['spec'])
        self.assertEqual([r[3] for r in hw], ['GPU-1', 'DB-A'])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        gpu1 = [(r[3], r[4], r[5], r[8]) for r in cost if len(r) > 8 and r[3].endswith(('Disk', 'GPU'))][:5]
        self.assertEqual(gpu1, [('R660 - Disk', 'M.2 480GB', '2', '확인필요'), ('R660 - Disk', 'NVMe 3.84TB', '4', '확인필요'),
                                ('R660 - GPU', 'NVIDIA L40S', '2', 'Q-L40S'), ('R660 - Disk', 'SATA 8TB', '6', 'Q-SATA8'),
                                ('R660 - GPU', 'NVIDIA A16', '1', 'Q-A16')])
        back, warnings = spec.read_items(vwb, openpyxl.load_workbook(io.BytesIO(data)))
        self.assertEqual(warnings, [])
        self.assertEqual(len(back), 2)
        for key in ('disks', 'hbas', 'nics', 'gpus'):
            self.assertEqual(back[0]['data'][key], big['data'][key], key)

    def test_old_fixed_columns_are_converted(self):
        old = {'os': 'Windows 2025', 'disk1_type': 'NVMe', 'disk1': 3.2, 'disk1_unit': 'TB', 'disk1_qty': 2,
               'disk2_type': '', 'disk2': '', 'disk2_unit': 'GB', 'disk2_qty': '', 'hba': '', 'hba_qty': '',
               'nic': '10G 2Port', 'nic_qty': 2, 'gpu': '', 'gpu_qty': ''}
        d = spec.normalize_server(old)
        self.assertEqual(d['disks'], [{'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 2}])
        self.assertEqual((d['hbas'], d['nics'], d['gpus']), ([], [{'model': '10G 2Port', 'qty': 2}], []))
        self.assertNotIn('disk1', d)

    def test_read_items_links_license_to_sw_subtotal(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '구매 사양'
        ws.append(['업무', '유형', '장비명'])
        ws.append([])
        ws.append(['DMS', '서버', 'A'])
        ws.append(['', '서버 소계'])
        ws.append(['업무', '유형', '장비명'])
        ws.append(['License', 'OS', '-', 'OS', 'MicroSoft', 'Windows', "='SW-수량산정'!J6"])
        ws.append(['', 'HA', '-', 'HA', 'MicroSoft', 'MSSQL', "='SW-수량산정'!K19"])
        sw = wb.create_sheet('SW-수량산정')
        for _ in range(4):
            sw.append([])
        sw.append(['', 'DMS', '서버', 'A', 1, None, 1, None, 16])
        sw.append(['', '소계'])
        items, _ = spec.read_items(wb, wb)
        self.assertEqual(items[1]['data']['basis'], 'win_vl')
        self.assertEqual(items[2]['data']['basis'], '')   # 소계가 아닌 칸을 가리키면 직접 입력
        self.assertEqual(items[0]['data']['vm_win'], 1)


class SpecApiTest(ReviewBase):
    def setUp(self):
        super().setUp()
        self.upload('/api/reviews/master/import/', make_workbook())
        self.case_id = self.json('post', '/api/reviews/', {'title': 'DMS25'}).json()['id']
        self.url = f'/api/reviews/{self.case_id}/items/'

    def test_new_case_uses_form_and_excel_upload_switches(self):
        self.assertEqual(ReviewCase.objects.get().input_mode, 'FORM')
        r = self.upload(f'/api/reviews/{self.case_id}/upload/', make_workbook())
        self.assertEqual(r.json()['input_mode'], 'EXCEL')
        r = self.json('put', f'/api/reviews/{self.case_id}/', {'input_mode': 'FORM'})
        self.assertEqual(r.json()['input_mode'], 'FORM')
        r = self.json('put', f'/api/reviews/{self.case_id}/', {'input_mode': 'XX'})
        self.assertEqual(r.status_code, 400)

    def test_save_calc_and_update_keeps_ids(self):
        r = self.json('put', self.url, {'items': SAMPLE_ITEMS})
        self.assertEqual(r.status_code, 200, r.content)
        items = r.json()['items']
        self.assertEqual(len(items), len(SAMPLE_ITEMS))
        self.assertEqual(r.json()['calc']['rows'][0]['clock'], '3.2')
        self.assertEqual(r.json()['case']['item_count'], len(SAMPLE_ITEMS))
        # 첫 줄 수량만 바꾸고 마지막 줄을 지우면, 나머지 줄은 같은 id로 남는다
        items[0]['qty'] = 2
        r = self.json('put', self.url, {'items': items[:-1]})
        after = r.json()['items']
        self.assertEqual([i['id'] for i in after], [i['id'] for i in items[:-1]])
        self.assertEqual(after[0]['qty'], 2)
        self.assertEqual(SpecItem.objects.count(), len(SAMPLE_ITEMS) - 1)
        g = self.c.get(self.url).json()
        self.assertEqual(len(g['sw_products']), 11)
        self.assertIn('SAN', g['kinds']['etc'])

    def test_rejects_bad_rows(self):
        r = self.json('put', self.url, {'items': [{'block': 'xx'}]})
        self.assertEqual(r.status_code, 400)
        r = self.json('put', self.url, {'items': [dict(server('A'), qty='한 대')]})
        self.assertEqual(r.status_code, 400)
        self.assertIn('숫자', r.json()['error'])

    def test_calc_without_saving(self):
        r = self.json('post', f'{self.url}calc/', {'items': SAMPLE_ITEMS})
        self.assertEqual(r.json()['calc']['sw_total']['vsphere'], 2)
        self.assertFalse(SpecItem.objects.exists())

    def test_import_from_uploaded_excel(self):
        src = spec.build_workbook('DMS25', SAMPLE_ITEMS, spec.Master())
        buf = io.BytesIO()
        src.save(buf)
        r = self.upload(f'{self.url}import/', buf.getvalue(), name='spec.xlsx')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['items']), len(SAMPLE_ITEMS))
        self.assertEqual(r.json()['case']['input_mode'], 'FORM')
        # 올려 둔 엑셀이 없으면 파일 없이 불러오기는 안 된다
        r = self.c.post(f'{self.url}import/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)

    def test_generate_from_form_and_download_excel(self):
        tpl = SimpleUploadedFile('template.pptx', blank_template())
        self.c.post('/api/reviews/template/', {'file': tpl}, HTTP_X_CSRFTOKEN=self.token)
        r = self.c.post(f'/api/reviews/{self.case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)
        self.assertIn('구매 사양', r.json()['error'])
        self.json('put', self.url, {'items': SAMPLE_ITEMS})
        r = self.c.post(f'/api/reviews/{self.case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()['output']
        self.assertIn('[입력] 화면에서 입력한 구매 사양', out['log'])
        self.assertTrue(out['xlsx_name'].endswith('.xlsx'))
        dl = self.c.get(f'{self.url}excel/')
        self.assertEqual(dl.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(dl.content))
        self.assertEqual(wb.sheetnames, ['구매 사양', 'SW-수량산정', '리소스 산정'])   # CPU 호환 목록·엔진 전용 시트는 내보내지 않음
        self.assertEqual(wb['구매 사양']['C3'].value, 'DB-A')

    def test_in_house_sw_goes_to_ppt_sw_table(self):
        """자사 프로그램(미래로 SW) 라이선스 줄은 수량 기준을 골라 두었어도 PPT SW 자원 현황 표에 남는다"""
        items = json.loads(json.dumps(SAMPLE_ITEMS)) + [
            {'block': 'license', 'kind': 'SW', 'maker': '미래로', 'model': 'APMI ADC-R', 'qty': 1, 'origin': 'existing',
             'data': {'version': '1.0', 'edition': '', 'basis': 'vcenter'}},   # 예전에 잘못 골라 둔 기준 (합계 0)
            {'block': 'license', 'kind': 'SW', 'maker': '미래로', 'model': 'AEGIS-DM SERVER', 'qty': 2, 'origin': 'new',
             'data': {'version': '1.0', 'edition': '', 'basis': ''}}]
        self.assertEqual(self.json('put', self.url, {'items': items}).status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(spec_excel_bytes(self)), data_only=True)
        sw = {r['cells'][2]: r['cells'] for b in make_ppt.build_SW(make_ppt.Sheet(wb['구매 사양']))[0] for r in b}
        self.assertEqual(sw['APMI ADC-R'][0], '기존')
        self.assertEqual(sw['APMI ADC-R'][8:], ['1', 'N/A', '-', '1'])
        self.assertEqual(sw['AEGIS-DM SERVER'][0], '신규')
        self.assertEqual(sw['AEGIS-DM SERVER'][8:], ['-', 'N/A', '2', '2'])

    def test_preview_tables_and_pdf_do_not_save_output(self):
        """미리 보기: 지금 입력값으로 PPT를 만들어 표를 보여 주되 '만든 자료'에는 남기지 않는다"""
        from unittest import mock
        from . import services
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(services, "_pdf_cache", return_value=cache))   # 지난 실행의 PDF를 쓰지 않게
        tpl = SimpleUploadedFile('template.pptx', blank_template())
        self.c.post('/api/reviews/template/', {'file': tpl}, HTTP_X_CSRFTOKEN=self.token)
        url = f'/api/reviews/{self.case_id}/preview/'
        r = self.c.post(url, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)                       # 구매 사양 없음
        self.json('put', self.url, {'items': SAMPLE_ITEMS})
        with mock.patch.object(services, 'soffice_path', return_value=None):
            r = self.c.post(url, HTTP_X_CSRFTOKEN=self.token)
            self.assertEqual(r.status_code, 200, r.content)
            # 빈 템플릿이라 템플릿 표는 없고, 새로 만드는 랙 실장도 쪽만 (2026-12-08)
            # 미리 보기는 저장 전에도 DBMS 구성 쪽이 나옴 (2026-12-15)
            self.assertEqual([s['title'] for s in r.json()['slides']], ['Ⅰ. 과제 개요 –  3. DBMS 구성', '[별첨] DMS25 Rack 실장도', '[별첨] DMS25 LAN/IP 필요 사항'])
            self.assertFalse(r.json()['pdf'])
            self.assertIn('[입력] 화면에서 입력한 구매 사양', r.json()['log'])
            with inline_jobs():
                job = self.c.post(f'{url}pdf/', HTTP_X_CSRFTOKEN=self.token).json()['job']
            r = self.c.get(f'{url}pdf/{job}/')
            self.assertEqual(r.status_code, 400)
            self.assertIn('LibreOffice', r.json()['error'])
        # LibreOffice가 있으면 PPT 옆에 생긴 PDF를 돌려준다 (변환은 흉내). 만들기는 요청 밖 작업 → 작업 번호로 받음 (2026-12-16)
        def fake_run(cmd, tmp, timeout=None):
            Path(cmd[-1]).with_suffix('.pdf').write_bytes(b'%PDF-1.4 fake')
            return 0
        with mock.patch.object(services, 'soffice_path', return_value='/usr/bin/soffice'), \
                mock.patch.object(services, 'run_soffice', side_effect=fake_run) as run, inline_jobs():
            r = self.c.post(f'{url}pdf/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 202)
        job = r.json()['job']
        r = self.c.get(f'{url}pdf/{job}/')   # (2026-12-17) 끝나면 쪽 목록은 JSON, PDF는 ?pdf=1 (큰 머리글 → nginx 502)
        self.assertEqual(r.json()['state'], 'done')
        self.assertIn('titles', r.json()['meta'])
        self.assertNotIn('X-Preview-Meta', r)
        r = self.c.get(f'{url}pdf/{job}/?pdf=1')
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/pdf'))
        self.assertEqual(r.content, b'%PDF-1.4 fake')
        self.assertNotIn('X-Preview-Meta', r)
        self.assertIn('--headless', run.call_args.args[0])
        self.assertEqual(run.call_args.args[2], 240)                    # 요청 밖이라 240초까지
        self.assertFalse(ReviewOutput.objects.exists())
        self.assertEqual(self.c.get(f'{url}pdf/nojob/').status_code, 400)
        # 같은 내용이면 다시 바꾸지 않는다 (2026-12-16)
        with mock.patch.object(services, 'soffice_path', return_value='/usr/bin/soffice'), \
                mock.patch.object(services, 'run_soffice', side_effect=fake_run) as run, inline_jobs():
            job = self.c.post(f'{url}pdf/', HTTP_X_CSRFTOKEN=self.token).json()['job']
        self.assertTrue(self.c.get(f'{url}pdf/{job}/').json()['meta']['cached'])
        r = self.c.get(f'{url}pdf/{job}/?pdf=1')
        self.assertEqual(r.content, b'%PDF-1.4 fake')
        run.assert_not_called()
        # 편집 창 '이 쪽 미리 보기': 그 쪽만 PDF로
        seen = []
        def fake_one(cmd, tmp, timeout=None):
            seen.append(len(Presentation(cmd[-1]).slides))
            return fake_run(cmd, tmp)
        with mock.patch.object(services, 'soffice_path', return_value='/usr/bin/soffice'), \
                mock.patch.object(services, 'run_soffice', side_effect=fake_one), inline_jobs():
            job = self.json('post', f'{url}pdf/', {'only': '실장도'}).json()['job']
            meta = self.c.get(f'{url}pdf/{job}/').json()['meta']
            self.assertEqual([t['title'] for t in meta['only']], ['[별첨] DMS25 Rack 실장도'])
            self.assertGreater(len(meta['titles']), 1)
            self.assertEqual(seen, [1])
            job = self.json('post', f'{url}pdf/', {'only': '없는 쪽'}).json()['job']
            r = self.c.get(f'{url}pdf/{job}/')
            self.assertEqual(r.status_code, 400)
            self.assertIn('쪽이 지금 문서에 없습니다', r.json()['error'])
        # 취소한 작업은 변환하지 않는다
        from . import preview_jobs
        with mock.patch.object(services, 'soffice_path', return_value='/usr/bin/soffice'), \
                mock.patch.object(services, 'run_soffice', side_effect=fake_run) as run, \
                mock.patch.object(preview_jobs.threading, 'Thread', mock.Mock()) as th:
            job = self.json('post', f'{url}pdf/', {'only': 'LAN/IP'}).json()['job']
            self.assertEqual(self.json('delete', f'{url}pdf/{job}/', {}).status_code, 200)
            th.call_args.kwargs['target']()          # 스레드에서 돌 일을 그 자리에서
        run.assert_not_called()
        r = self.c.get(f'{url}pdf/{job}/')
        self.assertIn('취소', r.json()['error'])

    def test_ppt_tables_reads_merged_cells(self):
        from pptx.util import Inches
        from .services import ppt_tables
        prs = Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = '비용 내역'
        t = s.shapes.add_table(3, 3, Inches(0.5), Inches(1.5), Inches(8), Inches(1.5)).table
        t.cell(0, 0).merge(t.cell(0, 1))
        t.cell(0, 0).text, t.cell(0, 2).text = '구분', '금액'
        t.cell(1, 0).text, t.cell(1, 1).text, t.cell(1, 2).text = 'HW', 'R760', '1,000'
        prs.slides.add_slide(prs.slide_layouts[6])        # 표 없는 슬라이드는 빠짐
        buf = io.BytesIO()
        prs.save(buf)
        with tempfile.NamedTemporaryFile(suffix='.pptx') as f:
            f.write(buf.getvalue())
            f.flush()
            out = ppt_tables(f.name)
        self.assertEqual([(x['no'], x['title']) for x in out], [(1, '비용 내역')])
        rows = out[0]['tables'][0]
        self.assertEqual(rows[0], [{'t': '구분', 'cs': 2, 'rs': 1}, {'t': '금액'}])
        self.assertEqual([c['t'] for c in rows[1]], ['HW', 'R760', '1,000'])

    def test_korean_done_label_means_done(self):
        r = self.json('put', f'/api/reviews/{self.case_id}/', {'status': '완료'})
        self.assertEqual(r.json()['status'], 'DONE')

    def test_add_list_value_from_form(self):
        url = '/api/reviews/master/lists/add/'
        r = self.json('post', url, {'name': '제조사_서버', 'value': 'LENOVO'})
        self.assertEqual(r.json()['values'], ['DELL', 'HPE', 'LENOVO'])
        # 같은 값은 두 번 들어가지 않는다
        r = self.json('post', url, {'name': '제조사_서버', 'value': 'LENOVO'})
        self.assertEqual(r.json()['values'], ['DELL', 'HPE', 'LENOVO'])
        self.assertEqual(MasterList.objects.get(name='제조사_서버').history.count(), 2)
        # 없는 목록은 새로 만든다
        r = self.json('post', url, {'name': '서버모델_LENOVO', 'value': 'SR650 V3'})
        self.assertEqual(r.json()['group'], '서버모델')
        # 새 CPU는 클럭·코어가 있어야 한다
        r = self.json('post', url, {'name': 'List_SR650_V3', 'value': 'Xeon Gold 6526Y'})
        self.assertEqual(r.status_code, 400)
        r = self.json('post', url, {'name': 'List_SR650_V3', 'value': 'Xeon Gold 6526Y', 'clock': '2.8', 'cores': '16'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(CpuSpec.objects.get(name='Xeon Gold 6526Y').cores, '16')
        # 이미 있는 CPU는 클럭·코어 없이 다른 모델 목록에 넣을 수 있다
        r = self.json('post', url, {'name': 'List_R660', 'value': 'Xeon Gold 5515'})
        self.assertEqual(r.status_code, 200)
        r = self.json('post', url, {'name': '', 'value': 'x'})
        self.assertEqual(r.status_code, 400)

    def test_value_alias(self):
        url = '/api/reviews/master/aliases/'
        r = self.json('post', url, {'items': [{'list_name': 'MEMORY', 'alias': 'DDR5_32GB', 'value': 'DDR5_32'}]})
        self.assertEqual(r.status_code, 200)
        r = self.json('post', url, {'items': [{'list_name': 'MEMORY', 'alias': 'DDR5_32GB', 'value': 'DDR5_64'}]})
        a = ValueAlias.objects.get(list_name='MEMORY', alias='DDR5_32GB')
        self.assertEqual(a.value, 'DDR5_64')
        self.assertEqual(a.history.count(), 2)   # 변경 이력
        self.assertEqual(self.c.get(url).json()['items'][0]['value'], 'DDR5_64')
        r = self.json('post', url, {'items': [{'list_name': 'MEMORY', 'alias': 'x', 'value': 'x'}]})
        self.assertEqual(r.status_code, 400)   # 같은 글자는 별칭이 아님
        from .ppt_read import master_lists
        self.assertEqual(master_lists().match('DDR5 32GB', 'MEMORY')[0], 'DDR5_64')

    def test_add_many_list_values(self):
        url = '/api/reviews/master/lists/add-many/'
        # PPT에서 읽은 NW 줄: 제조사·모델·Spec을 한 번에 (목록이 없으면 새로 만든다)
        r = self.json('post', url, {'items': [
            {'name': '제조사_10G스위치', 'value': 'CISCO'},
            {'name': '모델_스위치_CISCO', 'value': 'SFP-10G-SR'},
            {'name': 'Spec_스위치_CISCO', 'value': 'SFP+ 10Gbps MM/LC'},
        ]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual({l['name'] for l in r.json()['lists']}, {'제조사_10G스위치', '모델_스위치_CISCO', 'Spec_스위치_CISCO'})
        self.assertEqual(MasterList.objects.get(name='Spec_스위치_CISCO').values, ['SFP+ 10Gbps MM/LC'])
        self.assertTrue(MasterList.objects.get(name='모델_스위치_CISCO').history.exists())  # 변경 이력
        # 하나라도 안 되면(새 CPU에 클럭·코어 없음) 아무것도 넣지 않는다
        r = self.json('post', url, {'items': [
            {'name': 'NIC', 'value': '100G 2Port'},
            {'name': 'List_R660', 'value': 'Xeon Gold 9999'},
        ]})
        self.assertEqual(r.status_code, 400)
        self.assertIn('Xeon Gold 9999', r.json()['error'])
        nic = MasterList.objects.filter(name='NIC').first()   # 디스크 종류는 2026-12-22부터 4가지 고정이라 NIC로 확인
        self.assertNotIn('100G 2Port', nic.values if nic else [])
        r = self.json('post', url, {'items': []})
        self.assertEqual(r.status_code, 400)


class MasterCheckTest(ReviewBase):
    def setUp(self):
        super().setUp()
        from catalog.models import CpuSpec, MasterList, PartCode
        for name, values in {'제조사_서버': ['DELL', 'LENOVO'], '서버모델_DELL': ['R660', 'R470'],
                             'List_R660': ['Xeon Gold 5515', ' E-2436', 'Xeon Gold 5515', ''],
                             'List_R770': ['Xeon 6505P'], '제조사_스토리지': ['NETAPP'],
                             '스토리지모델_NETAPP': ['AFF A250']}.items():
            MasterList.objects.create(name=name, values=values)
        CpuSpec.objects.create(name='Xeon Gold 5515', clock='3.2', cores='8')
        CpuSpec.objects.create(name='Xeon E-2436', clock='2.9', cores='6')
        CpuSpec.objects.create(name='Xeon 6505P', clock='2.2', cores='12')
        for name, code in {'R660': 'Q430-128953', 'R470': '', 'Xeon Gold 5515': 'Q430-', 'AFF A250': 'Q430-118903',
                           'AFF A250 WAR': ' Q430-102865', 'FAS2720': 'Q430-097964'}.items():
            PartCode.objects.create(name=name, key=spec._code_key(name, ' .-('), cis_code=code)

    def issues(self):
        return {(i['level'], i['target'], i['problem'][:20]) for i in self.c.get('/api/reviews/master/check/').json()['issues']}

    def test_finds_problems_and_fixes_only_safe_ones(self):
        found = self.issues()
        targets = {(lv, t) for lv, t, _ in found}
        self.assertIn(('fix', 'List_R660'), targets)                  # 공백·중복·빈 값
        self.assertIn(('ask', 'R470'), targets)                       # CPU 호환 목록 없음 + CIS 빈칸
        self.assertIn(('ask', 'R770'), targets)                       # 서버 모델 목록에 없음
        self.assertIn(('ask', 'LENOVO'), targets)                     # 모델 목록 없는 제조사
        self.assertIn(('ask', 'E-2436'), targets)                     # CPU 표기 다름
        self.assertIn(('ask', 'Xeon Gold 5515'), targets)             # CIS 불완전
        self.assertIn(('ask', 'FAS2720'), targets)                    # 목록에 없는 품목
        self.assertIn(('fix', 'AFF A250 WAR'), targets)               # CIS 코드 공백
        self.assertNotIn(('ask', 'AFF A250 WAR'), targets)            # 워런티 코드는 '_'로 찾음
        r = self.json('post', '/api/reviews/master/check/fix/', {}).json()
        self.assertEqual(len(r['changes']), 2)
        from catalog.models import MasterList, PartCode
        self.assertEqual(MasterList.objects.get(name='List_R660').values, ['Xeon Gold 5515', 'E-2436'])
        self.assertEqual(MasterList.objects.get(name='List_R660').history.count(), 2)
        self.assertEqual(PartCode.objects.get(name='AFF A250 WAR').cis_code, 'Q430-102865')
        self.assertFalse([i for i in r['issues'] if i['level'] == 'fix'])
        self.assertTrue([i for i in r['issues'] if i['target'] == 'R770'])   # 판단이 필요한 것은 그대로


class MasterFixesTest(ReviewBase):
    def test_fixes_lists_codes_and_saved_items_once(self):
        from . import master_fixes
        MasterList.objects.create(name='제조사_서버', values=['DELL', 'HPE', 'LENOVO'])
        MasterList.objects.create(name='서버모델_DELL', values=['R7725', 'R7715', 'R470'])
        MasterList.objects.create(name='List_R360', values=['Xeon 6315P', 'E-2436'])
        MasterList.objects.create(name='스토리지모델_NETAPP', values=['FAS2820', 'FAS7200'])
        PartCode.objects.create(name='DSC 7050SX3', key='code_DSC_7050SX3', cis_code='Q430-107233')
        case = ReviewCase.objects.create(title='DMS')
        srv = SpecItem.objects.create(case=case, block='server', name='A', model='R360', data={'cpu': 'E-2436', 'os': 'Ubuntu16.04'})
        sto = SpecItem.objects.create(case=case, block='storage', name='S', model='FAS7200', data={})
        self.assertTrue(master_fixes.apply(dry_run=True))
        self.assertEqual(MasterList.objects.get(name='제조사_서버').values, ['DELL', 'HPE', 'LENOVO'])  # dry-run은 저장 안 함
        master_fixes.apply()
        self.assertEqual(MasterList.objects.get(name='제조사_서버').values, ['DELL', 'HPE'])
        self.assertEqual(MasterList.objects.get(name='서버모델_DELL').values, ['R7725', 'R7715', 'R770', 'R670', 'R6725', 'R6715', 'R470'])
        self.assertEqual(MasterList.objects.get(name='List_R360').values, ['Xeon 6315P', 'Xeon E-2436'])
        self.assertEqual(MasterList.objects.get(name='스토리지모델_NETAPP').values, ['FAS2820', 'FAS2720'])
        self.assertEqual(MasterList.objects.get(name='SW_캐노니컬').values, ['Ubuntu'])
        self.assertEqual(PartCode.objects.get(cis_code='Q430-107233').key, 'code_DCS_7050SX3')
        srv.refresh_from_db(); sto.refresh_from_db()
        self.assertEqual((srv.data['cpu'], srv.data['os'], sto.model), ('Xeon E-2436', 'Ubuntu 16.04', 'FAS2720'))
        self.assertEqual(master_fixes.apply(), [])   # 두 번째 실행은 바뀌는 것 없음


class LicenseNeedsTest(TestCase):
    def test_server_os_suggests_missing_license_rows(self):
        items = [server('W1'), server('V1', os_name='vSphere 8.0', vm_linux=2, core=8),
                 server('R1', os_name='RHEL 9.5'), server('U1', os_name='Ubuntu 22.04', sw={'vcenter': 1})]
        needs = {n['key']: n for n in spec.compute(items, spec.Master())['license_needs']}
        self.assertEqual(set(needs), {'windows', 'rhel', 'vsphere', 'ubuntu', 'vcenter'})
        self.assertEqual([c['row']['data']['basis'] for c in needs['windows']['choice']], ['win_vl', 'win_dsp'])
        self.assertEqual(needs['rhel']['row']['data']['version'], '9.5')
        self.assertEqual(needs['vsphere']['row']['data']['version'], '8')
        self.assertEqual(needs['ubuntu']['row']['qty'], 1)
        # 이미 있는 줄은 다시 제안하지 않는다 (Windows는 DSP든 Volume이든 하나만 있으면 됨)
        items += [needs['windows']['choice'][1]['row'], needs['vsphere']['row']]
        left = {n['key'] for n in spec.compute(items, spec.Master())['license_needs']}
        self.assertEqual(left, {'rhel', 'ubuntu', 'vcenter'})

    def test_basis_follows_product_and_edition(self):
        self.assertEqual(spec.basis_for('RoseHA SAN', 'Linux'), 'roseha_linux')
        self.assertEqual(spec.basis_for('Oracle', 'Standard'), 'oracle_se')
        self.assertEqual(spec.basis_for('Windows Server DSP'), 'win_dsp')
        self.assertEqual(spec.basis_for('Ubuntu'), '')


# ---------------------------------------------------------------------------
# 현황판, CIS 코드 관리, Part 등록
# ---------------------------------------------------------------------------
class BoardTest(ReviewBase):
    def test_board_counts_by_stage_and_year(self):
        """작성중(새 심의건)은 진행, 사용자가 완료를 누르면 완료. 대기는 견적서 연동 전까지 쓰지 않아 현황판에 없음"""
        for title, status, year in (('A', 'DRAFT', '2026'), ('B', 'REJECTED', '2026'), ('C', 'REVIEW', '2026'),
                                    ('D', 'APPROVED', '2027'), ('E', 'PURCHASE', '2027'), ('F', 'RECEIVED', '2027'),
                                    ('G', 'DRAFT', ''), ('H', 'DONE', '2026')):
            ReviewCase.objects.create(title=title, status=status, year=year)
        d = self.c.get('/api/reviews/').json()
        stage = {c['title']: c['stage'] for c in d['items']}
        self.assertEqual(stage, {'A': 'PROGRESS', 'B': 'PROGRESS', 'C': 'PROGRESS', 'D': 'PROGRESS', 'E': 'PROGRESS',
                                 'F': 'DONE', 'G': 'PROGRESS', 'H': 'DONE'})
        b = d['board']
        self.assertEqual([s['key'] for s in b['stages']], ['PROGRESS', 'DONE'])
        self.assertEqual(b['stages'][1]['statuses'], ['RECEIVED', 'DONE'])
        self.assertEqual((b['all']['total'], b['all']['WAIT'], b['all']['PROGRESS'], b['all']['DONE']), (8, 0, 6, 2))
        self.assertEqual([r['year'] for r in b['years']], ['2027', '2026', ''])
        y26 = b['years'][1]
        self.assertEqual((y26['total'], y26['PROGRESS'], y26['DONE']), (4, 3, 1))
        self.assertEqual(y26['by_status']['REJECTED'], 1)

    def test_new_case_is_draft_and_done_by_user(self):
        case_id = self.json('post', '/api/reviews/', {'title': '새 심의'}).json()['id']
        c = self.c.get(f'/api/reviews/{case_id}/').json()
        self.assertEqual((c['status'], c['status_label'], c['stage']), ('DRAFT', '작성중', 'PROGRESS'))
        c = self.json('put', f'/api/reviews/{case_id}/', {'status': 'DONE'}).json()
        self.assertEqual((c['status'], c['status_label'], c['stage']), ('DONE', '완료', 'DONE'))
        self.assertEqual(self.c.get('/api/reviews/').json()['board']['all']['DONE'], 1)
        c = self.json('put', f'/api/reviews/{case_id}/', {'status': '작성중'}).json()   # 다시 작성
        self.assertEqual(c['stage'], 'PROGRESS')


class CisCodeAdminTest(ReviewBase):
    def test_crud_and_history(self):
        r = self.json('post', '/api/reviews/master/codes/', {'name': 'R670', 'cis_code': ' Q430-111111 '})
        self.assertEqual(r.status_code, 201)
        code = r.json()
        self.assertEqual((code['key'], code['cis_code']), ('code_R670', 'Q430-111111'))  # 이름 관리자 이름 자동
        self.assertEqual(self.json('post', '/api/reviews/master/codes/', {'name': 'r670'}).status_code, 400)  # 중복
        self.assertEqual(self.json('post', '/api/reviews/master/codes/', {'name': 'X', 'key': 'R670'}).status_code, 400)
        r = self.json('put', f"/api/reviews/master/codes/{code['id']}/", {'cis_code': 'Q430-222222'})
        self.assertEqual(r.json()['cis_code'], 'Q430-222222')
        self.assertEqual(r.json()['name'], 'R670')   # 안 보낸 칸은 그대로
        self.json('put', f"/api/reviews/master/codes/{code['id']}/", {'cis_code': 'Q430-222222'})  # 바뀐 것 없음
        hist = self.c.get(f"/api/reviews/master/history/?kind=codes&id={code['id']}").json()['items']
        self.assertEqual([h['type'] for h in hist], ['Updated', 'Created'])
        self.assertEqual(hist[0]['user'], 'admin')
        self.assertEqual(hist[0]['changes'], [{'field': 'CIS 코드', 'old': 'Q430-111111', 'new': 'Q430-222222'}])
        # 삭제는 관리자 확인
        url = f"/api/reviews/master/codes/{code['id']}/"
        self.assertEqual(self.json('delete', url, {}).status_code, 403)
        self.assertEqual(self.json('delete', url, {'admin_username': 'boss', 'admin_password': 'bosspw'}).status_code, 200)
        hist = self.c.get('/api/reviews/master/history/?kind=codes').json()['items']
        self.assertEqual(hist[0]['type'], 'Deleted')
        self.assertEqual(hist[0]['name'], 'R670')
        # 화면에서 지운 품목은 엑셀을 다시 가져와도 돌아오지 않는다
        PartCode.objects.create(name='R660', key='code_R660')
        PartCode.objects.get(name='R660').delete()
        r = self.upload('/api/reviews/master/import/', make_workbook(), mode='preview').json()
        self.assertEqual(r['codes']['skipped'], 1)

    def test_bad_history_kind(self):
        self.assertEqual(self.c.get('/api/reviews/master/history/?kind=x').status_code, 400)

    def test_history_queries_constant(self):
        """2026-12-09 최적화: 이력 줄마다 앞 이력을 따로 조회하지 않는다 (줄이 늘어도 쿼리 수 같음)"""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def edit(n, start):
            for i in range(start, start + n):
                p = PartCode.objects.create(name=f'Q{i}', key=f'code_Q{i}', cis_code='Q430-000001')
                p.cis_code = 'Q430-000002'
                p.save()
            with CaptureQueriesContext(connection) as q:
                items = self.c.get('/api/reviews/master/history/?kind=codes').json()['items']
            return len(q), items

        few, _ = edit(2, 0)
        many, items = edit(20, 100)
        self.assertEqual(few, many)
        upd = [h for h in items if h['type'] == 'Updated']
        self.assertEqual(len(upd), 22)
        self.assertEqual(upd[0]['changes'], [{'field': 'CIS 코드', 'old': 'Q430-000001', 'new': 'Q430-000002'}])

    def test_missing_codes_from_cases(self):
        """심의건에서 'CIS 확인'이 뜨는 SW·OS 품목은 CIS 코드 관리에 '품목 없음'으로 나오고, 추가하면 사라진다"""
        PartCode.objects.create(name='R660', key='code_R660', cis_code='Q430-100000')
        case = ReviewCase.objects.create(title='AEGIS')
        other = ReviewCase.objects.create(title='DAMS')
        SpecItem.objects.create(case=case, block='license', kind='SW', maker='미래로', model='APMI ADC-R', qty=1, data={})
        SpecItem.objects.create(case=case, block='license', kind='OS', maker='RedHat', model='RedHatLinux 구독', qty=1, data={})
        SpecItem.objects.create(case=other, block='license', kind='SW', maker='미래로', model='APMI ADC-R', qty=1, data={})
        SpecItem.objects.create(case=other, block='server', name='A', model='R660', data={})
        self.assertNotIn('missing_codes', self.c.get('/api/reviews/master/').json())   # 다른 화면은 계산 안 함
        miss = self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']
        by = {m['name']: m for m in miss}
        self.assertEqual(by['APMI ADC-R']['key'], 'code_APMI_ADC_R')
        self.assertEqual([c['title'] for c in by['APMI ADC-R']['cases']], ['AEGIS', 'DAMS'])
        self.assertIn('RedHatLinux 구독', by)
        self.assertNotIn('R660', by)
        # 화면의 '품목 추가'는 받은 이름·이름 관리자 이름 그대로 만든다 → 심의건 CIS 확인도 사라짐
        r = self.json('post', '/api/reviews/master/codes/', {'name': 'APMI ADC-R', 'key': 'code_APMI_ADC_R', 'cis_code': ''})
        self.assertEqual(r.status_code, 201)
        miss = self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']
        self.assertNotIn('APMI ADC-R', {m['name'] for m in miss})
        calc = self.c.get(f'/api/reviews/{case.id}/items/').json()['calc']
        self.assertEqual(calc['rows'][0]['codes']['sw'], '')

    def test_missing_codes_category_from_line_kind(self):
        """'품목 없음' 줄의 분류는 심의 줄 종류로 채운다: License 유형 자사SW → 미래로, 서버 메모리 → 메모리 등 (2026-12-15)"""
        case = ReviewCase.objects.create(title='DAMS')
        SpecItem.objects.create(case=case, block='server', name='A', model='R650', maker='HPE',
                                data={'cpu': 'Xeon Silver 4309Y', 'mem': 'DDR4 32', 'mem_qty': 4,
                                      'disks': [{'type': 'NVMe', 'size': '3.2'}]})
        SpecItem.objects.create(case=case, block='license', kind='자사SW', maker='미래로', model='DAMS',
                                qty=1, data={'version': '3.0'})
        SpecItem.objects.create(case=case, block='license', kind='OS', maker='RedHat', model='RedHatLinux 구독', qty=1, data={})
        SpecItem.objects.create(case=case, block='nw', kind='1G', model='JL815A InstantOn 1830', qty=1, data={})
        by = {m['name']: m for m in self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']}
        got = {n: by[n]['category'] for n in by}
        self.assertEqual(got['DAMS 3.0'], 'mirero')
        self.assertEqual(got['RedHatLinux 구독'], 'software')
        self.assertEqual(got['R650'], 'server')
        self.assertEqual(got['Xeon Silver 4309Y'], 'cpu')
        self.assertEqual(got['DDR4 32'], 'memory')
        self.assertEqual(got['NVMe 3.2'], 'disk')
        self.assertEqual(got['JL815A InstantOn 1830'], 'etc')
        self.assertEqual(got['HPE서버 WAR'], 'warranty')
        self.assertEqual(by['DDR4 32']['vendor'], 'HPE')        # 메모리·디스크는 벤더도 그대로
        self.assertEqual(by['R650']['vendor'], '')


class PartRegisterTest(ReviewBase):
    def test_lists_by_category_and_edit_values(self):
        from .master_edit import part_category
        self.assertEqual([part_category(n) for n in ('제조사_서버', '서버모델_DELL', '스토리지모델_NetApp', 'List_R760',
                                                     'MEMORY', 'DiskType', 'HBA', 'GPU_R760', '모델_스위치_DELL',
                                                     '제조사_10G스위치', 'OS', 'SW_MS', 'vSphere_구독_ver', '아무거나')],
                         ['server', 'server', 'storage', 'cpu', 'memdisk', 'memdisk', 'card', 'card', 'nw', 'nw',
                          'sw', 'sw', 'sw', 'etc'])
        r = self.json('post', '/api/reviews/master/lists/', {'name': '서버모델_SUPERMICRO', 'values': ['SYS-1', ' SYS-1 ', '']})
        self.assertEqual(r.status_code, 201)
        lst = r.json()
        self.assertEqual((lst['values'], lst['category'], lst['group']), (['SYS-1'], 'server', '서버모델'))
        self.assertEqual(self.json('post', '/api/reviews/master/lists/', {'name': '서버모델_supermicro'}).status_code, 400)
        r = self.json('put', f"/api/reviews/master/lists/{lst['id']}/", {'values': ['SYS-2', 'SYS-1']})
        self.assertEqual(r.json()['values'], ['SYS-2', 'SYS-1'])
        self.json('put', f"/api/reviews/master/lists/{lst['id']}/", {'values': ['SYS-1']})
        hist = self.c.get(f"/api/reviews/master/history/?kind=lists&id={lst['id']}").json()['items']
        self.assertEqual(hist[0]['changes'], [{'field': '값 삭제', 'old': 'SYS-2', 'new': ''}])
        self.assertEqual(hist[1]['changes'], [{'field': '값 추가', 'old': '', 'new': 'SYS-2'}])
        url = f"/api/reviews/master/lists/{lst['id']}/"
        self.assertEqual(self.json('delete', url, {}).status_code, 403)
        self.assertEqual(self.json('delete', url, {'admin_username': 'boss', 'admin_password': 'bosspw'}).status_code, 200)

    def test_cpu_crud_keeps_compat_lists(self):
        MasterList.objects.create(name='List_R760', group='CPU 호환 목록', values=['Xeon Gold 5515'])
        MasterList.objects.create(name='List_R660', group='CPU 호환 목록', values=[])
        r = self.json('post', '/api/reviews/master/cpus/', {'name': 'Xeon Gold 6526Y', 'clock': '2.8', 'cores': '16',
                                                             'lists': ['List_R760', 'List_R660']})
        self.assertEqual(r.status_code, 201)
        cpu = r.json()
        self.assertEqual(sorted(cpu['lists']), ['List_R660', 'List_R760'])
        self.assertEqual(self.json('post', '/api/reviews/master/cpus/', {'name': 'Y', 'clock': 'abc', 'cores': '8'}).status_code, 400)
        self.assertEqual(self.json('post', '/api/reviews/master/cpus/', {'name': 'xeon gold 6526y', 'clock': '1', 'cores': '8'}).status_code, 400)
        # 이름을 바꾸면 호환 목록의 이름도 바뀌고, 빠진 목록에서는 지워진다
        r = self.json('put', f"/api/reviews/master/cpus/{cpu['id']}/", {'name': 'Xeon Gold 6526Y+', 'clock': '2.8',
                                                                        'cores': '16', 'lists': ['List_R760']})
        self.assertEqual(r.json()['lists'], ['List_R760'])
        self.assertEqual(MasterList.objects.get(name='List_R760').values, ['Xeon Gold 5515', 'Xeon Gold 6526Y+'])
        self.assertEqual(MasterList.objects.get(name='List_R660').values, [])
        hist = self.c.get(f"/api/reviews/master/history/?kind=cpus&id={cpu['id']}").json()['items']
        self.assertEqual(hist[0]['changes'], [{'field': 'CPU', 'old': 'Xeon Gold 6526Y', 'new': 'Xeon Gold 6526Y+'}])
        url = f"/api/reviews/master/cpus/{cpu['id']}/"
        self.assertEqual(self.json('delete', url, {'admin_username': 'boss', 'admin_password': 'bosspw'}).status_code, 200)
        self.assertEqual(MasterList.objects.get(name='List_R760').values, ['Xeon Gold 5515'])
        data = self.c.get('/api/reviews/master/').json()
        self.assertEqual([c['key'] for c in data['part_categories']][:3], ['server', 'storage', 'cpu'])


class SlotCheckTest(ReviewBase):
    """서버 모델별 PCIe 슬롯 검사"""

    def setUp(self):
        super().setUp()
        from . import slots
        self.slots = slots
        slots.load_defaults()
        self.upload('/api/reviews/master/import/', make_workbook())
        self.case_id = self.json('post', '/api/reviews/', {'title': 'DMS25'}).json()['id']
        self.url = f'/api/reviews/{self.case_id}/items/'

    def server(self, model, cpu_qty, nics=0, hbas=0, gpus=0, maker='HPE'):
        data = {'cpu_qty': cpu_qty, 'nics': [{'model': '25G 2Port', 'qty': nics}] if nics else [],
                'hbas': [{'model': '32G 2Port', 'qty': hbas}] if hbas else [],
                'gpus': [{'model': 'L4', 'qty': gpus}] if gpus else []}
        return {'block': 'server', 'name': 'APP01', 'maker': maker, 'model': model, 'qty': 1, 'data': data}

    def test_seed_covers_server_model_lists_and_is_idempotent(self):
        from catalog.models import ServerSlotSpec
        from .slot_data import SPECS
        self.assertEqual(ServerSlotSpec.objects.count(), len(SPECS))
        self.assertEqual(self.slots.load_defaults()['added'], [])
        # 사용자가 지운 모델은 다시 넣지 않는다
        ServerSlotSpec.objects.get(model='R240').delete()
        self.assertEqual(self.slots.load_defaults()['added'], [])
        # 화면에서 고치지 않은 모델은 새 초안으로 바뀌고, 고친 모델은 그대로
        from . import slot_data
        r760 = ServerSlotSpec.objects.get(model='R760')
        r660 = ServerSlotSpec.objects.get(model='R660')
        self.slots.save_spec(dict(self.slots.spec_dict(r660), note='직접 확인함'), r660)
        new = [dict(row, note=row['note'] + ' (갱신)') for row in SPECS]
        orig = slot_data.SPECS
        slot_data.SPECS = new
        try:
            r = self.slots.load_defaults()
        finally:
            slot_data.SPECS = orig
        self.assertIn('R760', r['updated'])
        self.assertIn('R660', r['kept'])
        self.assertTrue(ServerSlotSpec.objects.get(pk=r760.pk).note.endswith('(갱신)'))
        self.assertEqual(ServerSlotSpec.objects.get(pk=r660.pk).note, '직접 확인함')
        # 'Gen10+'와 'Gen10 Plus'는 같은 모델
        self.assertIsNotNone(self.slots.Index.from_db().get('DL380 Gen10 Plus'))

    def test_nic_goes_to_ocp_first_and_cpu2_slots_drop_with_one_cpu(self):
        idx = self.slots.Index.from_db()
        ok = self.slots.check_item(self.server('DL380 Gen12', 2, nics=4, hbas=2), idx)
        self.assertEqual((ok['level'], ok['nic_slot_used'], ok['pcie_need']), ('ok', 2, 5))   # OCP 2개 = RAID(추정) 1 + NIC 1
        self.assertIn('+2차 라이저', ok['text'])        # 1차 라이저 3슬롯으로는 모자라 2차 라이저가 필요
        over = self.slots.check_item(self.server('DL380 Gen12', 1, nics=3, hbas=4), idx)
        self.assertEqual(over['level'], 'error')
        self.assertIn('CPU2', over['text'])
        # GPU는 x16 FH 슬롯에만: R660 LP 3개 구성에는 GPU가 안 들어가고 FH 2개 구성으로 간다
        r = self.slots.check_item(self.server('R660', 2, gpus=1, hbas=1, maker='DELL'), idx)
        self.assertEqual((r['level'], r['config']), ('ok', 'FH 2개 (R1P+R4P)'))
        r = self.slots.check_item(self.server('R660', 2, gpus=1, hbas=2, maker='DELL'), idx)
        self.assertEqual(r['level'], 'error')
        # 슬롯 정보가 '확인 필요'인 모델은 넘쳐도 경고만
        r = self.slots.check_item(self.server('DL385 Gen12', 2, hbas=12), idx)
        self.assertEqual(r['level'], 'warn')
        # 라이저 구성마다 전용 NIC 슬롯이 다를 수 있다 (R770: x16 6개 구성은 OCP 2개, 8슬롯 구성은 OCP 1개)
        r = self.slots.check_item(self.server('R770', 2, nics=2, hbas=6, maker='DELL'), idx)
        self.assertEqual((r['level'], r['nic_slot_used'], r['pcie_need']), ('ok', 2, 6))
        r = self.slots.check_item(self.server('R770', 2, nics=2, hbas=7, maker='DELL'), idx)
        self.assertEqual((r['level'], r['nic_slot_used'], r['pcie_need']), ('ok', 1, 8))
        r = self.slots.check_item(self.server('SR650 V3', 2, hbas=1, maker='LENOVO'), idx)
        self.assertEqual(r['level'], 'unknown')

    def test_place_tells_card_form_without_input(self):
        """종류·수량만 넣으면 OCP형·PCIe형을 알려 준다. 실제 견적·납품 구성과 같은지"""
        idx = self.slots.Index.from_db()

        def run(model, nics, hbas=0, maker='HPE', cpu=1):
            r = self.slots.check_item(self.server(model, cpu, nics=nics, hbas=hbas, maker=maker), idx)
            return r, {(p['part'].split()[0], p['slot']): p['qty'] for p in r.get('place', [])}
        # 납품 DB 서버: OCP NIC 1 · PCIe NIC 1 · HBA 1 · MR216i-o, 2차 라이저
        r, p = run('DL320 Gen12', 2, 1)
        self.assertEqual(p, {('NIC', 'OCP'): 1, ('NIC', 'PCIe'): 1, ('HBA', 'PCIe'): 1, ('RAID', 'OCP'): 1})
        self.assertEqual((r['riser'], r['use']), ('2차 라이저 추가', 'PCIe 2/2 · OCP 3.0 2/2'))
        # ADMS DB 견적: OCP NIC 1 · HBA 2 · MR216i-o
        self.assertEqual(run('DL320 Gen12', 1, 2)[1], {('NIC', 'OCP'): 1, ('HBA', 'PCIe'): 2, ('RAID', 'OCP'): 1})
        # 납품 Control 서버: RAID는 내부 전용 슬롯
        self.assertEqual(run('DL20 Gen11', 2)[1], {('NIC', 'OCP'): 1, ('NIC', 'PCIe'): 1, ('RAID', '전용 슬롯'): 1})
        self.assertEqual(run('R470', 2, 1, 'DELL')[1],
                         {('NIC', 'OCP'): 1, ('NIC', 'PCIe'): 1, ('HBA', 'PCIe'): 1, ('RAID', '전용 (PERC)'): 1})
        # RAID 추정 때문에만 모자라면 경고, RAID와 상관없이 모자라면 막음
        r, _ = run('DL360 Gen12', 1, 2)
        self.assertEqual(r['level'], 'warn')
        self.assertIn('RAID', r['text'])
        self.assertEqual(run('DL320 Gen12', 2, 3)[0]['level'], 'error')

    def test_place_dell_quote(self):
        """Dell 견적(2025-12, 티앤아이) 구성: M.2만 있으면 RAID 없음, R660xs는 LOM 때문에 PCIe부터, R470 4슬롯은 RAID 불가"""
        idx = self.slots.Index.from_db()

        def run(model, cpu, disk, nics, hbas=0, gpus=0, maker='DELL'):
            it = self.server(model, cpu, nics=nics, hbas=hbas, gpus=gpus, maker=maker)
            it['data']['disks'] = [{'type': disk, 'size': 480, 'unit': 'GB', 'qty': 2}]
            r = self.slots.check_item(it, idx)
            return r, {(p['part'].split()[0], p['slot']): p['qty'] for p in r.get('place', [])}
        r, p = run('R660', 2, 'M.2', 2, 2)
        self.assertEqual((r['level'], p), ('ok', {('NIC', 'OCP'): 1, ('NIC', 'PCIe'): 1, ('HBA', 'PCIe'): 2}))
        self.assertEqual(run('R360', 1, 'SSD', 2)[1], {('NIC', 'PCIe'): 2, ('RAID', '전용 (PERC)'): 1})
        self.assertEqual(run('R760', 2, 'M.2', 1, gpus=2)[1], {('NIC', 'OCP'): 1, ('GPU', 'PCIe'): 2})
        r, p = run('R660xs', 1, 'M.2', 2)
        self.assertEqual((r['level'], r['riser'], p), ('ok', 'LP 2개 (R1a+R2d)', {('NIC', 'PCIe'): 2}))
        self.assertIn('LOM 빼고', run('R660xs', 1, 'M.2', 3)[0]['riser'])
        self.assertEqual(run('R660xs', 1, 'M.2', 4)[0]['level'], 'error')
        r, p = run('R470', 1, 'SSD', 2, 2)
        self.assertEqual((r['level'], p[('NIC', 'OCP')]), ('warn', 1))
        self.assertIn('RAID', r['note'])
        self.assertEqual(run('R470', 1, 'M.2', 2, 2)[0]['level'], 'ok')
        # HPE도 M.2만 있으면 RAID가 OCP를 쓰지 않는다
        self.assertEqual(run('DL320 Gen12', 1, 'M.2', 2, 2, maker='HPE')[1], {('NIC', 'OCP'): 2, ('HBA', 'PCIe'): 2})

    def test_calc_shows_result_and_generate_is_blocked(self):
        r = self.json('post', f'{self.url}calc/', {'items': [self.server('DL360 Gen10', 2, nics=1, hbas=5)]})
        self.assertEqual(r.json()['calc']['rows'][0]['slots']['level'], 'error')
        self.json('put', self.url, {'items': [self.server('DL20 Gen10+', 1, hbas=3)]})
        r = self.c.post(f'/api/reviews/{self.case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)
        self.assertIn('PCIe 슬롯', r.json()['error'])

    def test_slot_api_edit_and_master_check(self):
        r = self.c.get('/api/reviews/slots/')
        items = {s['model']: s for s in r.json()['items']}
        self.assertEqual(items['R6715']['status'], 'CHECK')
        s = items['R6715']
        s.update(status='OK', configs=[{'name': '기본', 'slots': [{'lanes': 'x8', 'height': 'LP'}, {'lanes': 'x16', 'height': 'FH'}]}])
        r = self.json('put', f"/api/reviews/slots/{s['id']}/", s)
        self.assertEqual((r.status_code, r.json()['status'], r.json()['pcie_max']), (200, 'OK', 2))
        bad = dict(s, configs=[{'name': 'x', 'slots': [{'lanes': 'x32', 'height': 'FH'}]}])
        self.assertEqual(self.json('put', f"/api/reviews/slots/{s['id']}/", bad).status_code, 400)
        self.assertEqual(self.json('post', '/api/reviews/slots/', dict(s, id=None)).status_code, 400)  # 같은 모델
        hist = self.c.get(f"/api/reviews/master/history/?kind=slots&id={s['id']}").json()['items']
        self.assertTrue(any(c['field'] == '확인 상태' for h in hist for c in h['changes']))
        # 검증 탭: 기준정보 서버 모델 중 슬롯 정보가 없거나 확인 필요인 것
        MasterList.objects.create(name='서버모델_DELL', values=['R660', 'R6715', 'R9999'])   # R6715는 위에서 '확인 완료'
        MasterList.objects.create(name='서버모델_HPE', values=['DL380 Gen12', 'DL385 Gen12'])
        issues = [i for i in self.c.get('/api/reviews/master/check/').json()['issues'] if i['area'] == 'PCIe 슬롯']
        self.assertEqual(sorted(i['target'] for i in issues), ['DL385 Gen12', 'R9999'])

# ---------------------------------------------------------------------------
# 완성된 심의 PPT → 심의건·구매 사양
# ---------------------------------------------------------------------------
COST_HEAD = ['', '항목', '제조사명', '제품명', '사양', '수량', '단가(원)', '금액(원)', 'CIS CODE', '장비 표준 여부', '예가확인 방식', '내역']


def make_irb_ppt(server_count_text='1ea', existing=False):
    """투자심의 PPT를 흉내 낸 작은 PPT: 추진 내용·HW 자원 현황·비용 내역(2장으로 나뉨)·SW 구성도"""
    from pptx.util import Inches
    prs = Presentation()
    blank = prs.slide_layouts[6]

    def table(slide, rows, top=1.0):
        shp = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.3), Inches(top), Inches(9), Inches(0.2 * len(rows)))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                shp.table.cell(i, j).text = v

    def text(slide, s, x, y, w=2.0):
        slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(0.3)).text_frame.text = s

    s1 = prs.slides.add_slide(blank)
    text(s1, '▣ DMS (Data Mgmt System) – 수집 기능', 0.3, 0.2, 6)
    table(s1, [['항목', '내용', '비고'], ['라인명', 'P3L (메모리)', '']], 0.6)
    table(s1, [['항목', '', '내용'], ['H/W', 'Server', server_count_text], ['', 'Storage', '1ea'],
               ['S/W', 'DMS-Collector', '1ea'], ['', 'RHEL', '1ea']], 2.0)
    s2 = prs.slides.add_slide(blank)
    hw_head = ['구분', '제조사', '제품명', 'Host명', '사양', '용도 및 사용 범위', '도입년월', 'AMS', 'AS-IS', '', 'TO-BE', '']
    table(s2, [hw_head,
               ['', '', '', '', '', '사용 범위', '', '', '보유 수량', '사용률', '구매 수량', '최종 수량'],
               ['신규', 'DELL', 'R660', 'DMS-DB-A', '2.0Ghz 2P/16C, 64GB', 'DMS DB 서버', '', '', '-', '-', '1', '1'],
               ['신규', 'DELL', 'Unity380H', 'DMS-UNITY', '7.68TB * 8ea (Usable 32.3TB)', 'DMS 스토리지', '', '', '-', '-', '1', '1']]
          + ([['기존', 'HPE', 'DL360 Gen10', 'DMS-AP-OLD', '2.4Ghz 2P/12C, 64GB', 'DMS AP 서버 (재사용)', '', '', '1', '-', '-', '1']]
             if existing else []))
    s3 = prs.slides.add_slide(blank)
    table(s3, [COST_HEAD,
               ['HW', 'DMS-DB-A', 'DELL', 'R660 - Mainboard', 'R660', '1', '', '', 'Q430-1', '표준', '', ''],
               ['', '', '', 'R660 - CPU', 'Xeon_Gold_5515  (8Core 3.2Ghz)', '2', '', '', 'Q430-2', '', '', ''],
               ['', '', '', 'R660 - Memory', 'DDR5_32GB', '4', '', '', '', '', '', ''],
               ['', '', '', 'R660 - Disk', 'SSD 960GB', '2', '', '', '', '', '', ''],
               ['', '', '', 'R660 - Disk', 'NVME 3.2TB', '4', '', '', '', '', '', ''],
               ['', '', '', 'R660 - GPU', 'NVIDIA L40', '1', '', '', '', '', '', ''],
               ['', '', '', 'R660 - Service', 'WARRANTY 5yr', '1', '', '', '', '', '', '']])
    s4 = prs.slides.add_slide(blank)   # 다음 장으로 이어지는 비용 표
    table(s4, [COST_HEAD,
               ['HW', 'DMS-UNITY', 'DELL', 'Controller', 'Unity380H', '1', '', '', '', '', '', ''],
               ['', '', '', 'DISK', 'SSD 7.68TB', '8', '', '', '', '', '', ''],
               ['', '', '', 'Service', 'WARRANTY 5yr', '1', '', '', '', '', '', ''],
               ['', 'SAN Storage Switch', 'CISCO', 'MDS9148T', '32G 48Port', '2', '', '', '', '', '', ''],
               ['', '', '', 'Warranty', 'WARRANTY 1yr', '2', '', '', '', '', '', ''],
               ['HW 소계', '', '', '', '', '', '', '', '', '', '', ''],
               ['NW', '10G L2 Switch', 'DELL', 'S4128F ON', 'SFP*24', '1', '', '', '', '', '', ''],
               ['NW 소계', '', '', '', '', '', '', '', '', '', '', ''],
               ['SW', 'License', '미래로', 'DMS-Collector', '1.0', '1', '', '', '', '', '', ''],
               ['', 'OS', 'RedHat', 'RedHatLinux_구독 (5년)', '9.5 Standard', '1', '', '', '', '', '', ''],
               ['', 'ROSE HA', 'RoseDataSystems', 'RoseHA_SAN', '10 Linux', '1', '', '', '', '', '', ''],
               ['SW 소계', '', '', '', '', '', '', '', '', '', '', ''],
               ['합 계', '', '', '', '', '', '', '', '', '', '', '']])
    s5 = prs.slides.add_slide(blank)
    text(s5, 'Ⅲ. Architecture – 2. Technical Architecture 변화 (SW Configuration)', 0.2, 0.1, 9)
    text(s5, 'DMS-DB-A', 2.0, 2.0, 1.5)
    text(s5, 'RedHatEnterprise 9.X', 1.8, 5.0, 2.0)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation'


class PptReadTest(TestCase):
    def lists(self):
        from .ppt_read import Lists
        return Lists({'제조사_서버': ['DELL'], '서버모델_DELL': ['R660'], 'List_R660': ['Xeon Gold 5515'],
                      'MEMORY': ['DDR5 32GB'], 'DiskType': ['SSD', 'NVMe'], 'OS': ['RHEL 9.4', 'RHEL 9.5'],
                      '제조사_스토리지': ['DELL'], '스토리지모델_DELL': ['Unity380H'], 'SW_RedHat': ['RedHatLinux 구독'],
                      '제조사_OS': ['RedHat']}, ['Xeon Gold 5515'])

    def test_reads_cost_tables_into_spec_items(self):
        from .ppt_read import read_ppt
        out = read_ppt(make_irb_ppt(), self.lists())
        self.assertEqual(out['info'], {'title': 'DMS-Collector', 'line': 'P3L', 'product': 'DMS'})
        by = {it['name'] or it['model']: it for it in out['items']}
        sv = by['DMS-DB-A']
        self.assertEqual((sv['maker'], sv['model'], sv['qty'], sv['note']), ('DELL', 'R660', 1, 'DMS DB 서버'))
        d = sv['data']
        # 기준정보 값으로 맞춤 (Xeon_Gold_5515 → Xeon Gold 5515, NVME → NVMe)
        self.assertEqual((d['cpu'], d['cpu_qty'], d['mem'], d['mem_qty']), ('Xeon Gold 5515', 2, 'DDR5 32GB', 4))
        self.assertEqual(d['disks'], [{'type': 'SSD', 'size': 960, 'unit': 'GB', 'qty': 2},
                                      {'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 4}])
        self.assertEqual(d['gpus'], [{'model': 'L40', 'qty': 1}])
        self.assertEqual(d['os'], 'RHEL 9.5')   # 구성도의 9.X + 라이선스 버전 9.5
        st = by['DMS-UNITY']
        self.assertEqual((st['block'], st['model'], st['usage']), ('storage', 'Unity380H', 'DMS 스토리지'))
        self.assertEqual(st['data']['disks'][0]['count'], 8)
        self.assertAlmostEqual(st['data']['disks'][0]['ratio'], round(32.3 / (7.68 * 6), 4))
        self.assertEqual((by['SAN Storage Switch']['block'], by['SAN Storage Switch']['kind']), ('etc', 'SAN'))
        self.assertEqual((by['10G L2 Switch']['block'], by['10G L2 Switch']['kind']), ('nw', '10G L2 Switch'))
        lic = [it for it in out['items'] if it['block'] == 'license']
        self.assertEqual([(x['kind'], x['model'], x['data']['version'], x['data']['edition'], x['qty']) for x in lic],
                         [('SW', 'DMS-Collector', '1.0', '', 1), ('OS', 'RedHatLinux 구독', '9.5', 'Standard', 1),
                          ('HA', 'RoseHA SAN', '10', 'Linux', 1)])
        self.assertTrue(all(x['data']['basis'] == '' for x in lic))   # PPT 수량 그대로 (직접 입력)
        # 기준정보에 없는 값은 그대로 두고 경고만 (목록에 추가하지 않음)
        text = '\n'.join(out['warnings'])
        self.assertIn('제조사 "CISCO"', text)
        self.assertIn('GPU "L40"', text)
        self.assertNotIn('Xeon', text)

    def test_same_item_with_different_text(self):
        """글자만 다른 같은 품목: 단위 무시 → 별칭 → PPT CIS 코드 순으로 기준정보 값에 맞춘다"""
        from .ppt_read import Lists, _license, read_ppt
        lists = Lists({'MEMORY': ['DDR5_32', 'DDR5_64'], 'Spec_스위치_CISCO': ['FC(8/16/32)*48 (24Active)'],
                       'SW_RedHat': ['RedHatLinux 구독'], '제조사_OS': ['RedHat'], 'RedHatLinux_구독_ver': ['9.5'],
                       'RedHatLinux_구독_Edition': ['Premium'], 'HBA': ['QLE2772']},
                      aliases={'Spec_스위치_CISCO': {'32G 48Port (24Active)': 'FC(8/16/32)*48 (24Active)'}},
                      codes={'Q430-138665': ['RedHatLinux 구독 9.5 Premium'], 'Q430-9': ['QLE2772']})
        self.assertEqual(lists.match('DDR5_32GB', 'MEMORY'), ('DDR5_32', True))          # 단위 무시
        self.assertEqual(lists.match('32G 48Port (24Active)', 'Spec_스위치_CISCO'), ('FC(8/16/32)*48 (24Active)', True))  # 별칭
        self.assertEqual(lists.match('QLogic 2P 32Gb FC HBA', 'HBA', cis='Q430-9'), ('QLE2772', True))   # CIS 코드
        self.assertEqual(lists.match('DDR4_16GB', 'MEMORY'), ('DDR4_16GB', False))
        lic = _license('OS', 'RedHat', 'RedHatLinux_구독 (5년)', '9.5 Standard', 5, lists, lambda *a: None, 'Q430-138665')
        self.assertEqual((lic['model'], lic['data']['version'], lic['data']['edition']), ('RedHatLinux 구독', '9.5', 'Premium'))
        self.assertEqual(lists.remapped[('RedHatLinux_구독 (5년) 9.5 Standard', 'RedHatLinux 구독 9.5 Premium')], 'CIS Q430-138665')
        # PPT 전체: 메모리 DDR5_32GB가 기준정보 'DDR5 32GB'가 아닌 'DDR5_32'만 있어도 맞추고, 맞춘 내용을 알려 줌
        base = self.lists()
        base.lists['MEMORY'] = ['DDR5_32']
        out = read_ppt(make_irb_ppt(), base)
        sv = next(it for it in out['items'] if it['name'] == 'DMS-DB-A')
        self.assertEqual(sv['data']['mem'], 'DDR5_32')
        self.assertTrue(any('"DDR5_32GB" → "DDR5_32"' in w for w in out['warnings']), out['warnings'])

    def test_warns_when_summary_disagrees(self):
        from .ppt_read import read_ppt
        out = read_ppt(make_irb_ppt('없음'), self.lists())
        self.assertTrue(any('Server 없음' in w and '1대' in w for w in out['warnings']), out['warnings'])
        out = read_ppt(make_irb_ppt('1ea'), self.lists())
        self.assertFalse(any('추진 내용' in w for w in out['warnings']), out['warnings'])

    def test_not_a_review_ppt(self):
        from .ppt_read import read_ppt
        prs = Presentation()
        prs.slides.add_slide(prs.slide_layouts[6])
        buf = io.BytesIO()
        prs.save(buf)
        with self.assertRaises(ValueError):
            read_ppt(buf.getvalue())
        with self.assertRaises(ValueError):
            read_ppt(b'not a pptx')

    def test_spec_excel_round_trip(self):
        """PPT에서 읽은 줄로 만든 구매 사양 엑셀을 PPT 엔진이 다시 읽으면 같은 장비가 나온다"""
        from .ppt_read import read_ppt
        out = read_ppt(make_irb_ppt(), self.lists())
        wb = spec.build_workbook(out['info']['title'], out['items'])
        sh = make_ppt.Sheet(wb[spec.SRC_SHEET])
        items = make_ppt.hw_items(sh, make_ppt.CpuDB(wb))
        self.assertEqual([(o['host'], o['model'], o['qty']) for o in items],
                         [('DMS-DB-A', 'R660', 1), ('DMS-UNITY', 'Unity380H', 1), ('SAN Storage Switch', 'MDS9148T', 2),
                          ('10G L2 Switch', 'S4128F ON', 1)])
        self.assertIn('SSD 960GB * 2', items[0]['spec'])


class PptApiTest(ReviewBase):
    def test_create_case_from_ppt(self):
        f = SimpleUploadedFile('마스크_DMS_IRB.pptx', make_irb_ppt('없음'), content_type=PPTX)
        r = self.c.post('/api/reviews/', {'file': f, 'title': '', 'line': '', 'product': '', 'year': '2027'},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual((d['title'], d['line'], d['product'], d['year'], d['input_mode']),
                         ('DMS-Collector', 'P3L', 'DMS', '2027', 'FORM'))
        self.assertEqual(d['item_count'], 7)
        self.assertTrue(any('추진 내용' in w for w in d['import_warnings']))
        case = ReviewCase.objects.get()
        self.assertFalse(case.source_excel)
        self.assertTrue(case.source_ppt)   # 올린 PPT는 내려받기 바탕으로 보관
        self.assertEqual(d['source_ppt_name'], '마스크_DMS_IRB.pptx')
        # 기준정보는 자동으로 추가하지 않음 (마이그레이션이 넣는 자사SW 목록 2개만 있음)
        self.assertEqual(MasterList.objects.exclude(name__in=['제조사_SW', 'SW_미래로시스템']).count(), 0)
        # 기존 '구매 사양 엑셀' 내려받기가 그대로 동작
        r = self.c.get(f'/api/reviews/{case.id}/items/excel/')
        self.assertEqual(r.status_code, 200)
        ws = openpyxl.load_workbook(io.BytesIO(r.content))[spec.SRC_SHEET]
        self.assertEqual((ws['C3'].value, ws['F3'].value, ws['J3'].value), ('DMS-DB-A', 'R660', 'Xeon_Gold_5515'))

    def test_import_ppt_replaces_items(self):
        case_id = self.json('post', '/api/reviews/', {'title': 'DMS'}).json()['id']
        self.json('put', f'/api/reviews/{case_id}/items/', {'items': SAMPLE_ITEMS})
        r = self.upload(f'/api/reviews/{case_id}/items/import/', make_irb_ppt(), name='심의.pptx')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['items']), 7)
        self.assertEqual(SpecItem.objects.filter(case_id=case_id).count(), 7)
        self.assertEqual(ReviewCase.objects.get(id=case_id).title, 'DMS')   # 업무명은 그대로
        # 원본에서 가져온 줄은 '원본', 화면에서 추가한 줄은 '추가'. 다시 저장해도 유지
        items = r.json()['items']
        self.assertTrue(all(i['from_source'] for i in items))
        items.append(dict(server('NEW-1')))
        items.append(dict(server('FAKE'), from_source='yes'))           # True 말고는 원본으로 보지 않음
        r = self.json('put', f'/api/reviews/{case_id}/items/', {'items': items})
        flags = {i['name']: i['from_source'] for i in r.json()['items']}
        self.assertTrue(flags['DMS-DB-A'])
        self.assertFalse(flags['NEW-1'])
        self.assertFalse(flags['FAKE'])

    def test_bad_ppt_is_400(self):
        r = self.upload('/api/reviews/', b'garbage', name='x.pptx')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(ReviewCase.objects.count(), 0)


# ---------------------------------------------------------------------------
# 올린 원본 PPT에 ITAMS 부분만 바꿔 끼우기
# ---------------------------------------------------------------------------
def _ppt_bytes(prs):
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), (255, 0, 0)).save(buf, 'PNG')
    buf.seek(0)
    return buf


def _texts(prs):
    """슬라이드별 글자 전체 (표 칸 포함)"""
    out = []
    for slide in prs.slides:
        parts = []
        for shp in slide.shapes:
            if shp.has_text_frame:
                parts.append(shp.text_frame.text)
            if shp.has_table:
                parts += [c.text for r in shp.table.rows for c in r.cells]
        out.append('\n'.join(parts))
    return out


def make_generated_ppt(cost_pages=1, with_arch=True):
    """템플릿으로 새로 만든 PPT를 흉내 냄: 추진 내용 표, 비용 표 cost_pages쪽, HW 구성도(그림 포함)"""
    from pptx.util import Inches
    prs = Presentation()
    blank = prs.slide_layouts[6]

    def table(slide, rows):
        shp = slide.shapes.add_table(len(rows), len(rows[0]), Inches(0.5), Inches(1.5), Inches(8), Inches(0.2 * len(rows)))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                shp.table.cell(i, j).text = v

    s = prs.slides.add_slide(blank)
    s.shapes.add_textbox(Inches(0.3), Inches(0.2), Inches(5), Inches(0.3)).text_frame.text = '템플릿 제목 (원본에는 안 들어가야 함)'
    table(s, [['항목', '', '내용'], ['H/W', 'Server', 'NEW-SUMMARY']])
    for i in range(cost_pages):
        s = prs.slides.add_slide(blank)
        table(s, [COST_HEAD, ['HW', f'NEW-COST-{i + 1}', 'DELL', 'R660 - Mainboard', 'R660', '1', '', '', '', '', '', '']])
    if with_arch:
        s = prs.slides.add_slide(blank)
        table(s, [['구분', '구성'], ['TO-BE', '']])
        s.shapes.add_picture(_png(), Inches(2), Inches(3), Inches(0.5), Inches(0.5))
        s.shapes.add_textbox(Inches(2), Inches(4), Inches(2), Inches(0.3)).text_frame.text = 'NEW-ARCH'
    return prs


def make_original_ppt():
    """올린 원본: make_irb_ppt (추진 내용, HW 자원 현황, 비용 2쪽, SW 구성도) + 다른 파트 쪽 + HW 구성도"""
    from pptx.util import Inches
    prs = Presentation(io.BytesIO(make_irb_ppt()))
    blank = prs.slide_layouts[6]
    s = prs.slides.add_slide(blank)
    s.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(0.3)).text_frame.text = 'OTHER-TEAM 추진 일정 수정본'
    s = prs.slides.add_slide(blank)
    shp = s.shapes.add_table(2, 2, Inches(0.5), Inches(1.5), Inches(8), Inches(0.4))
    for (r, c), v in {(0, 0): '구분', (0, 1): '구성', (1, 0): 'TO-BE'}.items():
        shp.table.cell(r, c).text = v
    s.shapes.add_textbox(Inches(2), Inches(4), Inches(2), Inches(0.3)).text_frame.text = 'OLD-ARCH'
    # 다른 파트가 추진 내용 쪽에 써 둔 글
    prs.slides[0].shapes.add_textbox(Inches(5), Inches(0.2), Inches(3), Inches(0.3)).text_frame.text = 'OTHER-TEAM 메모'
    return prs


class PptMergeTest(TestCase):
    def merge(self, orig, gen, engine_log=()):
        from . import ppt_merge
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        o, g, out = f'{tmp}/o.pptx', f'{tmp}/g.pptx', f'{tmp}/out.pptx'
        orig.save(o)
        gen.save(g)
        log = ppt_merge.merge(o, g, out, list(engine_log))
        return Presentation(out), log

    def test_only_itams_parts_are_replaced(self):
        gen = make_generated_ppt(cost_pages=1)
        arch_no = len(gen.slides)
        res, log = self.merge(make_original_ppt(), gen, [f'[완료] HW 구성도: TO-BE 서버 1그룹 → 슬라이드 {arch_no}'])
        texts = _texts(res)
        joined = '\n'.join(texts)
        # 다른 파트 쪽·글은 그대로
        self.assertIn('OTHER-TEAM 추진 일정 수정본', joined)
        self.assertIn('OTHER-TEAM 메모', texts[0])
        self.assertIn('▣ DMS (Data Mgmt System) – 수집 기능', texts[0])
        self.assertIn('P3L (메모리)', texts[0])          # 같은 쪽의 다른 표도 그대로
        self.assertNotIn('템플릿 제목', joined)          # 템플릿 쪽 글은 들어오지 않음
        # 추진 내용 표는 새것
        self.assertIn('NEW-SUMMARY', texts[0])
        self.assertNotIn('DMS-Collector', texts[0])
        # 비용 표: 원본 2쪽 → 1쪽
        self.assertEqual(sum('NEW-COST' in t for t in texts), 1)
        # 손으로 채우는 칸(CIS CODE 등)은 같은 제품의 원본 줄에서 가져옴
        self.assertTrue(any('NEW-COST-1' in t and 'Q430-1' in t for t in texts))
        self.assertIn('비용 내역', '\n'.join(log))
        self.assertTrue(any('원본 2쪽 → 1쪽' in line for line in log), log)
        # HW 구성도는 쪽 전체를 새것으로 (그림 포함)
        self.assertNotIn('OLD-ARCH', joined)
        arch = next(s for s, t in zip(res.slides, texts) if 'NEW-ARCH' in t)
        self.assertTrue(any(sh.shape_type == 13 for sh in arch.shapes))
        # HW 자원 현황은 새 PPT에 없으므로 원본 그대로, 슬라이드 수: 원본 7쪽 - 비용 1쪽
        self.assertIn('DMS-DB-A', texts[1])
        self.assertEqual(len(res.slides), 6)

    def test_more_pages_and_missing_parts(self):
        orig = make_original_ppt()
        res, log = self.merge(orig, make_generated_ppt(cost_pages=3, with_arch=False))
        texts = _texts(res)
        self.assertEqual([i for i, t in enumerate(texts) if 'NEW-COST' in t], [2, 3, 4])   # 2쪽 → 3쪽 (이어서)
        self.assertIn('OLD-ARCH', '\n'.join(texts))   # 구성도를 다시 그리지 않았으면 원본 그대로

        # 원본에 비용 표가 없으면 넣지 않고 경고
        prs = Presentation()
        prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, 100, 100).text_frame.text = 'ONLY'
        res, log = self.merge(prs, make_generated_ppt(cost_pages=1))
        self.assertEqual(_texts(res), ['ONLY'])
        self.assertTrue(any(line.startswith('[원본 유지] 비용 내역') for line in log), log)

    def test_drawn_arch_slides_from_engine_log(self):
        from .ppt_merge import drawn_arch_slides
        log = ['[완료] SW 구성도: TO-BE 서버 박스 3개 → 슬라이드 12', '[건너뜀] HW 구성도: 서버 아이콘/라벨 견본을 찾지 못함 (슬라이드 14)',
               '[완료] HW 구성도: VM 4개 (호스트 2대)']
        self.assertEqual(drawn_arch_slides(log), {'SW구성도': {12}, 'HW구성도': set()})


class SourcePptApiTest(ReviewBase):
    def test_generate_uses_uploaded_ppt_until_removed(self):
        orig = make_original_ppt()
        r = self.upload('/api/reviews/', _ppt_bytes(orig), name='원본.pptx', title='DMS')
        self.assertEqual(r.status_code, 201, r.content)
        case_id = r.json()['id']
        self.assertEqual(r.json()['source_ppt_name'], '원본.pptx')
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', blank_template())},
                    HTTP_X_CSRFTOKEN=self.token)

        r = self.c.post(f'/api/reviews/{case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()['output']
        self.assertIn('[바탕] 올린 원본 PPT: 원본.pptx', out['log'])
        self.assertNotIn('generated.pptx', out['log'])
        dl = self.c.get(f"/api/reviews/outputs/{out['id']}/pptx/")
        prs = Presentation(io.BytesIO(b''.join(dl.streaming_content)))
        self.assertIn('OTHER-TEAM 추진 일정 수정본', '\n'.join(_texts(prs)))   # 빈 템플릿이어도 원본 쪽은 남음

        # 원본 내려받기
        r = self.c.get(f'/api/reviews/{case_id}/source-ppt/')
        self.assertEqual(r.status_code, 200)
        # 구매 사양 화면에서 PPT를 다시 불러오면 보관한 원본도 바뀜
        r = self.upload(f'/api/reviews/{case_id}/items/import/', make_irb_ppt(), name='새원본.pptx')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['case']['source_ppt_name'], '새원본.pptx')

        # 빼면 템플릿으로 만든다
        r = self.c.delete(f'/api/reviews/{case_id}/source-ppt/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.json()['source_ppt_name'], '')
        self.assertFalse(ReviewCase.objects.get(id=case_id).source_ppt)
        r = self.c.post(f'/api/reviews/{case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertNotIn('[바탕]', r.json()['output']['log'])
        self.assertEqual(self.c.get(f'/api/reviews/{case_id}/source-ppt/').status_code, 404)

    def test_excel_case_has_no_source_ppt(self):
        d = self.upload('/api/reviews/', make_workbook()).json()
        self.assertEqual(d['source_ppt_name'], '')


def _cost_deck(rows):
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    rows = [COST_HEAD] + [r + [''] * (12 - len(r)) for r in rows]
    shp = s.shapes.add_table(len(rows), 12, Inches(0.3), Inches(1), Inches(9), Inches(0.2 * len(rows)))
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            shp.table.cell(i, j).text = v
    return prs


class CostValueKeepTest(TestCase):
    merge = PptMergeTest.merge

    def test_keeps_prices_and_recalculates(self):
        orig = _cost_deck([
            ['NW', '10G L2 Switch', 'DELL', 'DellEMC_S4148F_ON', '10G 48Port', '1', '₩19,535,250', '₩19,535,250', 'Q430-103149', '비표준', '메일회신'],
            ['', 'GBIC', 'CISCO', 'SFP-10G-SR', 'SFP+ 10Gbps', '21', '₩314,600', '₩6,606,600', 'Q430-101288', 'N/A', '예가테이블'],
            ['NW 소계', '', '', '', '', '', '', '₩26,141,850'],
            ['SW', 'License', 'RedHat', 'RedHatLinux_구독 (5년)', '9.5 Standard', '5', '₩6,667,500', '₩33,337,500', 'Q430-138665', 'N/A', '메일회신', '메모'],
            ['SW 소계', '', '', '', '', '', '', '₩99'],   # 손으로 맞춘 값 (SW는 바뀐 게 없으니 그대로)
            ['합 계', '', '', '', '', '', '', '₩1'],
        ])
        gen = _cost_deck([
            ['NW', '10G L2 Switch', 'DELL', 'DellEMC_S4148F_ON', 'SFP(10/25G)*48', '1', '', '', '확인필요'],
            ['', 'GBIC', 'CISCO', 'SFP-10G-SR', 'SFP+ 10Gbps', '10'],
            ['NW 소계'],
            ['SW', 'OS', 'RedHat', 'RedHatLinux 구독', 'OS', '5'],   # 장비명 칸이 달라도 제품명으로 찾음
            ['SW 소계'],
            ['IT기타 (H/W,SW Install)'], ['비IT기타 (Recipe Setup)'], ['인건비'], ['합계'],
        ])
        res, log = self.merge(orig, gen)
        tbl = next(sh for sh in res.slides[0].shapes if sh.has_table).table
        rows = [[c.text for c in r.cells] for r in tbl.rows][1:]
        # ITAMS 값(사양)은 새것, 단가·금액·CIS·표준 여부·예가확인은 원본
        self.assertEqual(rows[0][4:11], ['SFP(10/25G)*48', '1', '₩19,535,250', '₩19,535,250', 'Q430-103149', '비표준', '메일회신'])
        self.assertEqual(rows[1][5:8], ['10', '₩314,600', '₩3,146,000'])   # 수량이 바뀌어 금액 다시 계산
        self.assertEqual(rows[2][7], '₩22,681,250')                         # NW 소계도 다시 더함
        self.assertEqual(rows[3][6:12], ['₩6,667,500', '₩33,337,500', 'Q430-138665', 'N/A', '메일회신', '메모'])
        self.assertEqual(rows[4][7], '₩99')                                  # 바뀐 게 없는 구분의 소계는 원본 그대로
        self.assertEqual(rows[8][7], '₩22,681,349')                          # 합계 = 소계들 합
        text = '\n'.join(log)
        self.assertIn('[원본 값 유지] 비용 내역: 3줄', text)

    def test_new_row_has_no_price_and_total_kept(self):
        orig = _cost_deck([
            ['NW', 'GBIC', 'CISCO', 'SFP-10G-SR', 'SFP+', '2', '₩100', '₩200'],
            ['NW 소계', '', '', '', '', '', '', '₩200'],
        ])
        gen = _cost_deck([
            ['NW', 'GBIC', 'CISCO', 'SFP-10G-SR', 'SFP+', '2'],
            ['', '25G Switch', 'DELL', 'S5248F', '25G', '1'],
            ['NW 소계'],
        ])
        res, log = self.merge(orig, gen)
        rows = [[c.text for c in r.cells] for r in next(sh for sh in res.slides[0].shapes if sh.has_table).table.rows][1:]
        self.assertEqual(rows[0][6:8], ['₩100', '₩200'])
        self.assertEqual(rows[1][6:8], ['', ''])
        self.assertEqual(rows[2][7], '₩200')    # 금액이 빈 새 줄이 있어 소계는 다시 더하지 않음
        self.assertTrue(any('못 찾은 줄 1개' in line for line in log), log)


class SpecOriginTest(ReviewBase):
    """기존 장비 / 신규 장비 구분: 화면 저장, SW 수량 나누기, 엑셀·PPT 표, PPT 가져오기"""

    def items(self):
        out = json.loads(json.dumps(SAMPLE_ITEMS))
        out[1]['origin'] = 'existing'      # VM-HOST: 기존 서버
        out[2]['origin'] = 'existing'      # 스토리지: 기존
        return out

    def test_sw_quantity_split_by_server_origin(self):
        calc = spec.compute(self.items(), spec.Master({'Xeon Gold 5515': ('3.2', '8')}))
        self.assertEqual([r['origin'] for r in calc['rows'][:5]], ['new', 'existing', 'existing', 'new', 'new'])
        self.assertEqual(calc['sw_existing']['win_vl'], 16)
        win, vsp, mssql = calc['rows'][5:]
        self.assertEqual((win['qty'], win['qty_existing'], win['origin']), (8, 16, 'mixed'))
        self.assertEqual((vsp['qty'], vsp['qty_existing'], vsp['origin']), (0, 2, 'existing'))
        self.assertEqual((mssql['qty'], mssql['qty_existing'], mssql['origin']), (3, 0, 'new'))   # 직접 입력은 모두 구매
        # 기본값(구분 없음)은 모두 신규 → 예전과 같은 수량
        old = spec.compute(SAMPLE_ITEMS, spec.Master())
        self.assertEqual([r['qty'] for r in old['rows'][5:]], [24, 2, 3])
        self.assertTrue(all(r['origin'] == 'new' for r in old['rows']))

    def test_ppt_tables_use_origin(self):
        wb = spec.build_workbook('DMS25', self.items(), spec.Master({'Xeon Gold 5515': ('3.2', '8')}))
        buf = io.BytesIO()
        wb.save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        hw = {r['cells'][3]: r['cells'] for b in make_ppt.build_HW(sh, cpu)[0] for r in b}
        self.assertEqual(hw['DB-A'][0], '신규')
        self.assertEqual(hw['DB-A'][6:], ['-', '-', '1', '1'])
        self.assertEqual(hw['VM-HOST'][0], '기존')
        self.assertEqual(hw['VM-HOST'][6:], ['1', '-', '-', '1'])      # AS-IS 보유 수량, 구매 없음
        self.assertEqual(hw['ADMS-Unity'][0], '기존')
        sw = {r['cells'][2]: r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b}
        self.assertEqual(sw['Windows Server Volume'][0], '변경(증설)')
        self.assertEqual(sw['Windows Server Volume'][8:], ['16', 'N/A', '8', '24'])
        self.assertEqual(sw['vSphere 구독'][0], '기존')
        self.assertEqual(sw['vSphere 구독'][8:], ['2', 'N/A', '-', '2'])
        self.assertEqual(sw['MSSQL'][0], '신규')
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        eqs = {c[1] for c in cost if len(c) > 1}
        self.assertIn('DB-A', eqs)
        self.assertNotIn('VM-HOST', eqs)                                # 기존 장비는 비용에서 빠짐
        self.assertNotIn('ADMS-Unity', eqs)
        self.assertFalse(any(len(c) > 3 and c[3] == 'vSphere 구독' for c in cost))      # 구매 수량 0
        summary = [r['cells'] for b in make_ppt.build_추진내용(sh)[0] for r in b]
        self.assertIn(['H/W', 'Server', '1ea'], summary)
        self.assertFalse(any(r[1] == 'Storage' for r in summary))
        self.assertEqual(wb['SW-수량산정']['T6'].value, '기존 장비')
        # 엑셀 다시 불러오기: 구분 유지
        items, _ = spec.read_items(wb)
        self.assertEqual([it['origin'] for it in items[:3]], ['new', 'existing', 'existing'])

    def test_api_saves_origin(self):
        self.upload('/api/reviews/master/import/', make_workbook())
        case_id = self.json('post', '/api/reviews/', {'title': 'DMS25'}).json()['id']
        url = f'/api/reviews/{case_id}/items/'
        rows = self.items()
        rows[6]['origin'] = 'existing'                                  # License 줄: 기존 = 모두 보유
        r = self.json('put', url, {'items': rows})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([i['origin'] for i in r.json()['items']],
                         ['new', 'existing', 'existing', 'new', 'new', 'auto', 'existing', 'auto'])
        self.assertEqual(r.json()['calc']['rows'][5]['qty_existing'], 16)
        self.assertEqual(SpecItem.objects.filter(origin='existing').count(), 3)

    def test_ppt_import_reads_existing_rows(self):
        from .ppt_read import read_ppt
        out = read_ppt(make_irb_ppt(existing=True), PptReadTest.lists(self))
        by = {it['name']: it for it in out['items'] if it['block'] != 'license'}
        self.assertEqual(by['DMS-DB-A']['origin'], 'new')
        old = by['DMS-AP-OLD']
        self.assertEqual((old['block'], old['origin'], old['model'], old['qty']), ('server', 'existing', 'DL360 Gen10', 1))
        self.assertTrue(any('기존 장비 1줄' in w for w in out['warnings']), out['warnings'])
        self.assertFalse(any('추진 내용' in w for w in out['warnings']), out['warnings'])   # 기존 장비는 세지 않음


class LicenseOriginTest(TestCase):
    """License 줄의 기존/신규 선택: 자동(서버 따라) / 신규(모두 구매) / 기존(모두 보유)"""

    def items(self, win=None, mssql=None):
        out = json.loads(json.dumps(SAMPLE_ITEMS))
        out[1]['origin'] = 'existing'      # VM-HOST: 기존 서버
        if win:
            out[5]['origin'] = win
        if mssql:
            out[7]['origin'] = mssql
        return out

    def test_pick_overrides_server_split(self):
        m = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        rows = spec.compute(self.items(), m)['rows']
        self.assertEqual((rows[5]['qty'], rows[5]['qty_existing'], rows[5]['pick']), (8, 16, 'auto'))
        rows = spec.compute(self.items(win='new', mssql='existing'), m)['rows']
        self.assertEqual((rows[5]['qty'], rows[5]['qty_existing'], rows[5]['origin']), (24, 0, 'new'))     # 모두 구매
        self.assertEqual((rows[7]['qty'], rows[7]['qty_existing'], rows[7]['origin']), (0, 3, 'existing'))  # 직접 입력 3 → 보유
        rows = spec.compute(self.items(win='existing'), m)['rows']   # 기존 + 수량 기준 = 자동과 같음 (신규 서버분 증설)
        self.assertEqual((rows[5]['qty'], rows[5]['qty_existing'], rows[5]['origin']), (8, 16, 'mixed'))
        self.assertEqual(spec.origin_of({'block': 'license'}), 'auto')
        self.assertEqual(spec.origin_of({'block': 'server'}), 'new')

    def test_ppt_and_excel_round_trip(self):
        wb = spec.build_workbook('DMS25', self.items(mssql='existing'), spec.Master({'Xeon Gold 5515': ('3.2', '8')}))
        buf = io.BytesIO()
        wb.save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        sw = {r['cells'][2]: r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b}
        self.assertEqual(sw['MSSQL'][0], '기존')
        self.assertEqual(sw['MSSQL'][8:], ['3', 'N/A', '-', '3'])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        self.assertFalse(any(len(c) > 3 and c[3] == 'MSSQL' for c in cost))
        items, _ = spec.read_items(wb)
        lic = [it for it in items if it['block'] == 'license']
        self.assertEqual([(it['model'], it['origin'], it['qty']) for it in lic][2], ('MSSQL', 'existing', 3))
        self.assertEqual((lic[0]['origin'], lic[0]['qty']), ('existing', 16))   # 변경(증설) → 기존 줄, 수량 = 보유

    def test_basis_with_empty_sw_sheet_keeps_typed_qty(self):
        """수량 기준을 골랐는데 SW 수량 산정 합계가 0이면 입력 수량을 쓴다 (0이 되어 PPT·엑셀에서 빠지던 문제)"""
        srv = {'block': 'server', 'name': 'S1', 'origin': 'existing', 'model': 'R760', 'qty': 1,
               'data': {'os': 'Windows 2022', 'cpu_qty': 2}}      # Windows·Linux 칸 비어 있음 (Windows는 OS로 자동)
        def lic(model, basis, origin):
            return {'block': 'license', 'kind': 'SW', 'maker': '미래로', 'model': model, 'qty': 1, 'origin': origin,
                    'data': {'version': '1.0', 'edition': '', 'basis': basis}}
        items = [srv, lic('APMI ADC-R', 'win_vl', 'existing'), lic('vCenter', 'vcenter', 'auto')]
        rows = spec.compute(items)['rows']
        # APMI ADC-R(자사 프로그램)에 잘못 골라 둔 Win VL은 무시하고 입력 수량을 쓴다 (Windows 서버가 있어도)
        self.assertEqual((rows[1]['qty'], rows[1]['qty_existing'], rows[1]['origin'], rows[1]['basis_ignored']), (0, 1, 'existing', True))
        self.assertEqual(spec.compute(items)['sw_total']['win_vl'], 8)   # 빈 Windows 칸은 서버 OS로 채움 (1대 × 16Core / 2)
        self.assertEqual((rows[2]['qty'], rows[2]['qty_existing'], rows[2]['basis_empty']), (1, 0, True))
        # SW 수량 산정에 값이 생기면 다시 자동 계산
        items[0]['data']['sw'] = {'vcenter': 2}
        rows = spec.compute(items)['rows']
        self.assertEqual((rows[2]['qty'], rows[2]['qty_existing'], rows[2]['basis_empty']), (0, 2, False))
        # 엑셀에도 줄이 남는다
        wb = spec.build_workbook('T', [srv, lic('APMI ADC-R', 'win_vl', 'existing')], spec.Master())
        ws = wb['구매 사양']
        self.assertIn('APMI ADC-R', [ws.cell(r, 6).value for r in range(1, ws.max_row + 1)])

    def test_ppt_import_reads_existing_sw(self):
        from pptx.util import Inches
        from .ppt_read import read_ppt
        prs = Presentation(io.BytesIO(make_irb_ppt()))
        s = prs.slides.add_slide(prs.slide_layouts[6])
        head = ['구분', '제조사', '제품명', '버전', 'Edition', '라이선스 방식', '라이선스 단위', '용도', 'AS-IS', '', 'TO-BE', '']
        rows = [head, ['', '', '', '', '', '', '', '', '보유 수량', '사용자수', '구매 수량', '최종 수량'],
                ['신규', 'RedHat', 'RedHatLinux_구독 (5년)', '9.5', 'Standard', 'subscription', '', '', '-', '-', '1', '1'],
                ['기존', 'Oracle', 'Oracle', '19C', 'Enterprise', 'Perpetual', '', 'DBMS', '1', '-', '-', '1']]
        shp = s.shapes.add_table(len(rows), 12, Inches(0.3), Inches(1), Inches(9), Inches(1))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                shp.table.cell(i, j).text = v
        buf = io.BytesIO()
        prs.save(buf)
        out = read_ppt(buf.getvalue(), PptReadTest.lists(self))
        lic = [it for it in out['items'] if it['block'] == 'license']
        self.assertEqual(len(lic), 4)        # 비용 표 3줄 + SW 표의 기존 1줄
        self.assertEqual((lic[-1]['model'], lic[-1]['origin'], lic[-1]['qty']), ('Oracle', 'existing', 1))


class SwAutoFillTest(TestCase):
    """SW 수량 산정: 비어 있는 Windows·Linux·Core 칸은 서버 OS·CPU로 채운다"""

    def srv(self, os_name, qty=1, **data):
        return {'block': 'server', 'name': os_name, 'qty': qty, 'origin': 'new', 'model': 'R760',
                'data': {'os': os_name, 'cpu': 'Xeon Gold 5515', 'cpu_qty': 2, **data}}

    def test_fill_from_os_and_cpu(self):
        m = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        items = [self.srv('Windows 2022', qty=2), self.srv('RHEL 9.5'), self.srv('vSphere 8.0'),
                 self.srv('Ubuntu 22.04'), self.srv('Windows 2022', vm_win='0', core='32')]
        calc = spec.compute(items, m)
        used = [r['sw_used'] for r in calc['rows']]
        self.assertEqual(used[0], {'vm_win': 2, 'vm_linux': None, 'vm_free': None, 'core': 16})   # 베어메탈 Windows 2대, 8코어 × 2
        self.assertEqual(used[1], {'vm_win': None, 'vm_linux': 1, 'vm_free': None, 'core': 16})   # 베어메탈 RHEL
        self.assertEqual(used[2], {'vm_win': None, 'vm_linux': None, 'vm_free': None, 'core': 16})  # VM 호스트는 VM 수를 모름
        self.assertEqual(used[3], {'vm_win': None, 'vm_linux': None, 'vm_free': 1, 'core': 16})  # Ubuntu = 무상 Linux (RHEL 아님)
        self.assertEqual(used[4], {'vm_win': 0, 'vm_linux': None, 'vm_free': None, 'core': 32})    # 입력값(0 포함)이 우선
        self.assertEqual(calc['rows'][0]['sw']['win_vl'], 16)   # 2대 × 16Core / 2
        self.assertEqual(calc['rows'][1]['sw']['rhel'], 1)
        self.assertEqual(calc['rows'][4]['sw']['win_vl'], 0)
        # 엑셀 SW-수량산정 시트에도 쓴 값이 들어간다
        ws = spec.build_workbook('T', items, m)[spec.SW_SHEET]
        self.assertEqual([ws[f'F{r}'].value for r in range(5, 10)], [2, None, None, None, 0])
        self.assertEqual(ws['G6'].value, 1)


class SwMergeTest(TestCase):
    def test_same_product_existing_and_new_become_one_row(self):
        lic = lambda o, q, use='': {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': q,  # noqa: E731
                                    'origin': o, 'usage': use, 'data': {'version': '9.5', 'edition': 'Enterprise', 'basis': ''}}
        items = [lic('existing', 5, '기존 서버'), lic('auto', 2, '신규 서버'),
                 dict(lic('auto', 1), model='Oracle', maker='Oracle', kind='DBMS')]
        wb = spec.build_workbook('T', items)
        buf = io.BytesIO()
        wb.save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual(len(sw), 2)
        self.assertEqual(sw[0][0], '변경(증설)')
        self.assertEqual(sw[0][7:], ['기존 서버, 신규 서버', '5', 'N/A', '2', '7'])
        self.assertEqual((sw[1][0], sw[1][2], sw[1][8:]), ('신규', 'Oracle', ['-', 'N/A', '1', '1']))
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        self.assertEqual([c[5] for c in cost if len(c) > 3 and c[3] == 'RedHatLinux 구독'], ['2'])


class ExistingSwGrowTest(TestCase):
    """기존 SW 줄(직접 입력)에 같은 제품의 신규 서버분을 TO-BE 구매로 더한다"""

    def items(self, extra=()):
        old = dict(server('OLD-1', os_name='RHEL 9.5', vm_linux=1), origin='existing')
        new = [server(f'NEW-{i}', os_name='RHEL 9.5', vm_linux=1) for i in (1, 2)]
        rhel = {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': 5,
                'origin': 'existing', 'data': {'version': '9.5', 'edition': 'Enterprise', 'basis': ''}}
        return [old, *new, rhel, *extra]

    def test_new_servers_add_to_existing_row(self):
        calc = spec.compute(self.items())
        self.assertEqual(calc['sw_total']['rhel'], 3)
        lic = calc['rows'][3]
        self.assertEqual((lic['qty'], lic['qty_existing'], lic['origin'], lic['add_from']), (2, 5, 'mixed', 'rhel'))
        wb = spec.build_workbook('T', self.items())
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual((sw[0][0], sw[0][8:]), ('변경(증설)', ['5', 'N/A', '2', '7']))
        cost = [r['cells'] for b in make_ppt.build_비용(sh, cpu)[0] for r in b]
        self.assertEqual([c[5] for c in cost if len(c) > 3 and c[3] == 'RedHatLinux 구독'], ['2'])
        items, _ = spec.read_items(wb)       # 엑셀 다시 불러와도 보유 5 + 증설 2
        again = spec.compute(items)['rows'][3]
        self.assertEqual((again['qty'], again['qty_existing']), (2, 5))

    def test_separate_new_row_is_not_counted_twice(self):
        new_row = {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': 2,
                   'data': {'version': '9.5', 'edition': 'Enterprise', 'basis': ''}}
        rows = spec.compute(self.items([new_row]))['rows']
        self.assertEqual((rows[3]['qty'], rows[3]['qty_existing']), (0, 5))
        self.assertEqual(rows[4]['qty'], 2)


class HwPptLookTest(TestCase):
    def test_hw_table_centers_model_host_and_existing_label_is_white(self):
        wb = spec.build_workbook('T', [server('A'), dict(server('B'), origin='existing')])
        sh = make_ppt.Sheet(wb['구매 사양'])
        _, opts = make_ppt.build_HW(sh, make_ppt.CpuDB(wb))
        self.assertEqual(opts['center'], [2, 3])
        groups = make_ppt.group_servers_by_role([{'host': 'SVR-01', 'qty': 1, 'origin': '신규'},
                                                 {'host': 'SVR-02', 'qty': 1, 'origin': '기존'}])
        self.assertEqual([g['origin'] for g in groups], ['신규', '기존'])   # 기존·신규는 따로 그림
        from pptx.util import Inches
        prs = Presentation()
        sp = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(Inches(1), Inches(1), Inches(1), Inches(1))
        make_ppt._set_fill(sp._element, 'FFFFFF')
        self.assertIn('FFFFFF', sp._element.xml)


class DistExcelTest(TestCase):
    def test_gray_existing_purchase_only_license_and_hidden_sw_columns(self):
        items = ExistingSwGrowTest.items(self, [{'block': 'license', 'kind': 'DBMS', 'maker': 'Oracle', 'model': 'Oracle',
                                                 'qty': 1, 'origin': 'existing',
                                                 'data': {'version': '19C', 'edition': 'Enterprise', 'basis': ''}}])
        full = spec.build_workbook('T', items)
        dist = spec.build_workbook('T', items, dist=True)
        ws = dist['구매 사양']
        lic = {ws[f'F{r}'].value: r for r in range(1, ws.max_row + 1) if ws[f'F{r}'].value in ('RedHatLinux 구독', 'Oracle')}
        self.assertEqual(sorted(lic), ['Oracle', 'RedHatLinux 구독'])   # 보유만 있는 줄도 적되 회색
        ora = lic['Oracle']
        self.assertEqual(ws[f'G{ora}'].value, 1)
        self.assertEqual(ws[f'G{ora}'].fill.fgColor.rgb[-6:], 'EDEDED')
        rh = lic['RedHatLinux 구독']
        self.assertIsNone(ws[f'{spec.HELD_COL}{rh}'].value)
        self.assertEqual((ws[f'G{rh}'].value, ws[f'AE{rh}'].value), (7, '기존 5개 + 신규 2개'))   # 합계 + 비고
        self.assertEqual(ws[f'G{rh}'].font.color.rgb[-6:], 'FF0000')
        self.assertEqual(ws[f'G{rh}'].fill.fgColor.rgb[-6:], 'FFFFFF')
        self.assertNotEqual((ws[f'C{rh}'].fill.fgColor.rgb or '')[-6:], 'EDEDED')
        fw = full["구매 사양"]
        self.assertEqual(fw[f"G{next(r for r in range(1, fw.max_row + 1) if fw[f'F{r}'].value == 'RedHatLinux 구독')}"].value, 2)   # 엔진 입력은 구매 수량
        fws = full['구매 사양']
        self.assertEqual(sum(1 for r in range(1, fws.max_row + 1) if fws[f'F{r}'].value == 'Oracle'), 1)  # 엔진 입력엔 그대로
        old = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'OLD-1')
        new = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'NEW-1')
        self.assertEqual(ws[f'C{old}'].fill.fgColor.rgb[-6:], 'EDEDED')
        self.assertNotEqual((ws[f'C{new}'].fill.fgColor.rgb or '')[-6:], 'EDEDED')
        sw = dist['SW-수량산정']
        self.assertEqual(sw['C5'].fill.fgColor.rgb[-6:], 'EDEDED')
        cols = {p['key']: get_column_letter(spec.SW_FIRST_COL - 1 + i) for i, p in enumerate(spec.SW_PRODUCTS)}
        self.assertFalse(sw.column_dimensions[cols['rhel']].hidden)
        self.assertTrue(sw.column_dimensions[cols['mssql']].hidden)
        for book in (full, dist):   # 눈금선 끔
            self.assertTrue(all(sh.sheet_view.showGridLines is False for sh in book.worksheets))


def make_cost_ppt(rows):
    """비용 내역 표만 있는 PPT"""
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    allrows = [COST_HEAD] + rows
    shp = s.shapes.add_table(len(allrows), len(COST_HEAD), Inches(0.3), Inches(1), Inches(9), Inches(0.2 * len(allrows)))
    for i, r in enumerate(allrows):
        for j, v in enumerate(r):
            shp.table.cell(i, j).text = v
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def make_monday_export():
    """monday 보드 '엑셀로 내보내기' 모양: 보드 이름 → (그룹 이름, 머리글, 품목…) 반복, 하위 아이템 줄은 A열 빈칸"""
    wb = openpyxl.Workbook()
    ws = wb.active
    head = ['Name', 'Subitems', '벤더', 'CODE', '업데이트 날짜', '상태', '최종등록', '비고']
    ws.append(['SE파트 - CIS코드 관리'])
    ws.append([])
    ws.append(['서버'])
    ws.append(head)
    ws.append(['R660', '', 'DELL', 'Q430-128953', '2025-05-14', '사용', '', ''])        # 같음
    ws.append(['R760', '', 'DELL', 'Q430-124313', '2025-05-14', '사용', '', ''])        # ITAMS 비어 있음 → 채움
    ws.append(['', 'Subitems', 'Name', 'Owner', '상태'])
    ws.append(['', '', '하위 아이템', '', '완료'])
    ws.append([])
    ws.append(['DISK'])
    ws.append(head)
    ws.append(['SSD 480GB', '', 'HPE', 'Q430-105861', '2025-06-16', '사용', '', ''])
    ws.append(['SSD 480GB', '', 'DELL', 'Q730-105157', '2025-06-16', '불확실', '', ''])   # 같은 품목 두 줄 → 충돌
    ws.append([])
    ws.append(['Software'])
    ws.append(head)
    ws.append(['vSphere Standard 8 구독', '', 'Broadcom', 'Q430-125621　', '2025-05-14', '단종', '', ''])  # 전각 공백
    ws.append(['Oracle 19C Enterprise', '', 'Oracle', 'Q430-097089', '2025-05-14', '사용', '', ''])         # 코드 다름
    ws.append(['RoseHA Mirror 6 for Linux', '', 'RoseDataSystems', '', '2025-05-19', '불확실', '', ''])   # 코드 없음
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class CisSyncTest(ReviewBase):
    def setUp(self):
        super().setUp()
        MasterList.objects.create(name='서버모델_DELL', values=['R660', 'R760'])
        self.r660 = PartCode.objects.create(name='R660', key='code_R660', cis_code='Q430-128953')
        self.r760 = PartCode.objects.create(name='R760', key='code_R760', cis_code='')
        self.ssd = PartCode.objects.create(name='SSD 480', key='code_SSD_480', cis_code='')
        self.ora = PartCode.objects.create(name='Oracle 19C Enterprise', key='code_Oracle_19C_Enterprise', cis_code='Q430-000001')
        self.etc = PartCode.objects.create(name='Only ITAM', key='code_Only_ITAM', cis_code='Q430-999999')

    def test_monday_excel_compare_and_apply(self):
        r = self.upload('/api/reviews/master/codes/monday/', make_monday_export(), name='CIS코드.xlsx')
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        by = {}
        for e in d['rows']:
            by.setdefault(e['name'], []).append(e)
        self.assertEqual(len(d['rows']), 7)   # 하위 아이템·그룹 이름 줄은 빠짐
        self.assertEqual(by['R660'][0]['action'], 'same')
        self.assertEqual(by['R660'][0]['category'], 'server')     # monday 그룹 '서버'
        self.assertTrue(by['R660'][0]['checked'])                  # 코드 같아도 분류·상태 맞추기는 골라 둠
        self.assertEqual((by['R760'][0]['action'], by['R760'][0]['checked']), ('fill', True))
        # DISK는 벤더마다 코드가 달라 공통 'SSD 480' 대신 벤더별 줄을 추가 (단위 무시로 'SSD 480'에 맞음)
        ssd = by['SSD 480']
        self.assertEqual([(e['board_name'], e['target_vendor'], e['action'], e['checked']) for e in ssd],
                         [('SSD 480GB', 'HPE', 'add', True), ('SSD 480GB', 'DELL', 'badcode', False)])   # Q730-… 제외
        self.assertEqual(ssd[0]['base']['id'], self.ssd.id)
        self.assertEqual((by['vSphere Standard 8 구독'][0]['action'], by['vSphere Standard 8 구독'][0]['cis']), ('add', 'Q430-125621'))
        self.assertEqual((by['Oracle 19C Enterprise'][0]['action'], by['Oracle 19C Enterprise'][0]['checked']), ('update', False))
        self.assertEqual(by['RoseHA Mirror 6 for Linux'][0]['action'], 'nocode')
        self.assertEqual([p['name'] for p in d['only_itam']], ['Only ITAM'])
        self.assertEqual(by['Oracle 19C Enterprise'][0]['category'], 'software')

        pick = lambda e: {'match_id': e['match']['id'] if e['match'] else None, 'name': e['name'], 'cis': e['cis'],  # noqa: E731
                          'key': e.get('key', ''), 'vendor': e.get('target_vendor', ''),
                          'category': e['category'], 'date': e['date'], 'status': e['status'], 'item_id': ''}
        rows = [pick(by['R660'][0]), pick(by['R760'][0]), pick(by['Oracle 19C Enterprise'][0]),
                pick(by['vSphere Standard 8 구독'][0])]
        # 같은 품목 줄을 두 번 고르면 막음
        bad = self.json('post', '/api/reviews/master/codes/apply/',
                        {'source': 'monday', 'rows': [pick(by['R760'][0]), pick(by['R760'][0])]})
        self.assertEqual(bad.status_code, 400)
        # monday 'Q730-…'은 CIS 형식이 아니라 막힘 (보드 오타 확인용)
        self.assertEqual(self.json('post', '/api/reviews/master/codes/apply/', {'source': 'monday', 'rows': [pick(ssd[1])]}).status_code, 400)
        r = self.json('post', '/api/reviews/master/codes/apply/', {'source': 'monday', 'rows': [pick(ssd[0])]})
        self.assertEqual(r.json().get('added'), 1, r.content)
        self.assertEqual(sorted(PartCode.objects.filter(name='SSD 480').values_list('vendor', 'cis_code')),
                         [('', ''), ('HPE', 'Q430-105861')])
        r = self.json('post', '/api/reviews/master/codes/apply/', {'source': 'monday', 'rows': rows})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['added'], r.json()['updated'], r.json()['meta']), (1, 2, 1))
        self.r760.refresh_from_db()
        self.assertEqual((self.r760.cis_code, self.r760.source, str(self.r760.source_date), self.r760.category, self.r760.monday_status),
                         ('Q430-124313', 'monday', '2025-05-14', 'server', '사용'))
        self.r660.refresh_from_db()
        self.assertEqual((self.r660.source, self.r660.category), ('', 'server'))   # 코드가 같으면 출처는 그대로
        self.ora.refresh_from_db()
        self.assertEqual((self.ora.cis_code, self.ora.source), ('Q430-097089', 'monday'))
        v = PartCode.objects.get(name='vSphere Standard 8 구독')
        self.assertEqual((v.cis_code, v.source, v.category, v.monday_status), ('Q430-125621', 'monday', 'software', '단종'))
        hist = self.c.get(f'/api/reviews/master/history/?kind=codes&id={self.ora.id}').json()['items']
        self.assertEqual(hist[0]['reason'], 'monday 보드 반영')
        self.assertIn({'field': 'CIS 코드', 'old': 'Q430-000001', 'new': 'Q430-097089'}, hist[0]['changes'])

    def test_monday_compare_excel(self):
        f = SimpleUploadedFile('m.xlsx', make_monday_export())
        r = self.c.post('/api/reviews/master/codes/monday/', {'file': f, 'format': 'xlsx'}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200)
        ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
        res = {row[2]: row[9] for row in ws.iter_rows(min_row=2, values_only=True) if row[2]}
        self.assertEqual(res['R760'], 'ITAMS 비어 있음 → 채움')
        self.assertEqual(res['Oracle 19C Enterprise'], '코드 다름')
        self.assertTrue(any(row[9] == 'monday에 없음' and row[6] == 'Only ITAM' for row in ws.iter_rows(min_row=2, values_only=True)))

    def test_monday_api_needs_token(self):
        info = self.c.get('/api/reviews/master/codes/monday/?info=1').json()
        self.assertFalse(info['api'])
        self.assertEqual(self.c.get('/api/reviews/master/codes/monday/').status_code, 400)

    def test_ppt_cis_fills_missing_license(self):
        """심의건 License에 'CIS 확인'으로 뜨는 APMI ADC-R → 원본 PPT 비용 표 CIS로 품목 추가"""
        from django.core.files.base import ContentFile
        case = ReviewCase.objects.create(title='AEGIS', source_ppt_name='AEGIS.pptx')
        case.source_ppt.save('a.pptx', ContentFile(make_cost_ppt([
            ['SW', 'License', '미래로', 'APMI ADC-R', '1.0', '1', '', '', 'Q430-135327', 'N/A', '', ''],
            ['', 'License', '미래로', 'AEGIS-DM SERVER', '1.0', '1', '', '', 'Q430-136614', 'N/A', '', ''],
            ['', 'DBMS', 'Oracle', 'Oracle', '19C Enterprise', '1', '', '', 'Q430-097089', 'N/A', '', ''],
            ['', 'vSphere', 'VMWare', 'vCenter', '8 Standard', '1', '', '', 'Q430-125443', 'N/A', '', '']])))
        for m in ('APMI ADC-R', 'AEGIS-DM SERVER'):
            SpecItem.objects.create(case=case, block='license', kind='SW', maker='미래로', model=m, qty=1,
                                    data={'version': '1.0'})
        SpecItem.objects.create(case=case, block='license', kind='DBMS', maker='Oracle', model='Oracle', qty=1,
                                data={'version': '19C', 'edition': 'Enterprise'})
        miss = {m['name'] for m in self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']}
        self.assertEqual(miss, {'APMI ADC-R 1.0', 'AEGIS-DM SERVER 1.0'})
        r = self.c.post('/api/reviews/master/codes/ppt/', {'case': case.id}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        by = {e['name']: e for e in d['rows']}
        self.assertEqual((by['APMI ADC-R 1.0']['action'], by['APMI ADC-R 1.0']['cis'], by['APMI ADC-R 1.0']['checked']),
                         ('add', 'Q430-135327', True))
        self.assertEqual(by['APMI ADC-R 1.0']['key'], 'code_APMI_ADC_R_1_0')
        self.assertEqual((by['Oracle 19C Enterprise']['action'], by['Oracle 19C Enterprise']['checked']), ('update', False))
        self.assertEqual([x['text'] for x in d['ppt_only']], ['vCenter 8 Standard'])
        self.assertEqual(d['file_name'], 'AEGIS.pptx')
        rows = [{'match_id': None, 'name': e['name'], 'key': e['key'], 'cis': e['cis'], 'category': e['category']}
                for e in d['rows'] if e['checked']]
        r = self.json('post', '/api/reviews/master/codes/apply/', {'source': 'ppt', 'source_note': d['file_name'], 'rows': rows})
        self.assertEqual(r.json()['added'], 2)
        p = PartCode.objects.get(key='code_APMI_ADC_R_1_0')
        self.assertEqual((p.cis_code, p.source, p.source_note), ('Q430-135327', 'ppt', 'AEGIS.pptx'))
        self.assertEqual(self.c.get('/api/reviews/master/?missing=1').json()['missing_codes'], [])
        calc = self.c.get(f'/api/reviews/{case.id}/items/').json()['calc']
        self.assertEqual(calc['rows'][0]['codes']['sw'], 'Q430-135327')

    def test_ppt_upload_without_case(self):
        f = SimpleUploadedFile('x.pptx', make_cost_ppt([
            ['HW', 'SVR', 'DELL', 'R760 - Mainboard', 'R760', '1', '', '', 'Q430-124313', '', '', '']]), content_type=PPTX)
        d = self.c.post('/api/reviews/master/codes/ppt/', {'file': f}, HTTP_X_CSRFTOKEN=self.token).json()
        self.assertEqual([(e['name'], e['action']) for e in d['rows']], [('R760', 'fill')])

    def test_excel_download_and_manual_source(self):
        r = self.json('put', f'/api/reviews/master/codes/{self.r760.id}/', {'cis_code': 'Q430-124313', 'category': 'server'})
        self.assertEqual((r.json()['source'], r.json()['source_label'], r.json()['category_label']), ('manual', '화면 입력', '서버'))
        self.assertEqual(self.json('put', f'/api/reviews/master/codes/{self.r760.id}/', {'category': 'xx'}).status_code, 400)
        r = self.c.get('/api/reviews/master/codes/excel/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('.xlsx', r['Content-Disposition'])
        ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
        self.assertEqual([c.value for c in ws[1]][:7], ['분류', '품목', '벤더', 'CIS 코드', '단위 붙인 이름', '이름 관리자 이름', 'CIS 출처'])
        rows = {row[1]: row for row in ws.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(rows['R760'][:7], ('서버', 'R760', None, 'Q430-124313', None, 'code_R760', '화면 입력'))
        # 내려받은 파일을 다시 올려 비교할 수도 있다 (머리글 '품목'·'CIS 코드'·'분류')
        d = self.upload('/api/reviews/master/codes/monday/', r.content, name='CIS코드.xlsx').json()
        self.assertTrue(all(e['action'] == 'same' for e in d['rows']))

    def test_fill_category(self):
        r = self.json('post', '/api/reviews/master/codes/fill-category/', {})
        by = {p['name']: p['category'] for p in r.json()['codes']}
        self.assertEqual((by['R660'], by['SSD 480'], by['Oracle 19C Enterprise'], by['Only ITAM']), ('server', 'disk', 'software', ''))


class ClockFixTest(TestCase):
    def test_preview_then_apply(self):
        from datetime import datetime
        from io import StringIO
        from django.core.management import call_command
        from django.utils import timezone
        from .models import ClockFix
        case = ReviewCase.objects.create(title='A')
        kst = lambda s: timezone.make_aware(datetime.strptime(s, '%Y-%m-%d %H:%M'))  # noqa: E731
        wrong = ReviewOutput.objects.create(case=case, log='완료')
        ok = ReviewOutput.objects.create(case=case, log='완료')
        ReviewOutput.objects.filter(id=wrong.id).update(created_at=kst('2026-12-03 20:50'))
        ReviewOutput.objects.filter(id=ok.id).update(created_at=kst('2026-12-03 14:54'))
        args = ['--start', '2026-12-03 18:00', '--end', '2026-12-03 23:59', '--shift=-8:50', '--only', 'ReviewOutput']
        out = StringIO()
        call_command('fix_clock_skew', *args, stdout=out)
        self.assertIn('2026-12-03 20:50:00 → 2026-12-03 12:00:00', out.getvalue())
        self.assertIn('미리 보기', out.getvalue())
        self.assertEqual(ClockFix.objects.count(), 0)
        call_command('fix_clock_skew', *args, '--apply', '--operator', 'mirero', stdout=StringIO())
        wrong.refresh_from_db()
        ok.refresh_from_db()
        self.assertEqual(timezone.localtime(wrong.created_at).strftime('%H:%M'), '12:00')
        self.assertEqual(timezone.localtime(ok.created_at).strftime('%H:%M'), '14:54')   # 구간 밖은 그대로
        self.assertIn('[시각 정정 #', wrong.log)
        fix = ClockFix.objects.get()
        self.assertEqual((fix.count, fix.shift_seconds, fix.operator), (1, -31800, 'mirero'))
        self.assertEqual(fix.detail[0]['table'], 'ReviewOutput')
        # --ids 로 골라서
        out = StringIO()
        call_command('fix_clock_skew', '--start', '2026-12-03 00:00', '--end', '2026-12-03 23:59', '--shift=-1:00',
                     '--only', 'ReviewOutput', '--ids', str(ok.id), stdout=out)
        self.assertIn(f'id={ok.id}', out.getvalue())
        self.assertNotIn(f'id={wrong.id} ', out.getvalue())


class CisMissingFillTest(ReviewBase):
    """CIS 코드 관리 '품목 없음' 줄을 PPT·monday CIS로 한 번에 채우기 (이름이 조금 달라도)"""
    def setUp(self):
        super().setUp()
        self.case = ReviewCase.objects.create(title='AEGIS-ARGUS')
        SpecItem.objects.create(case=self.case, block='server', name='A', maker='DELL', model='R660',
                                data={'cpu': 'Xeon 6515P', 'cpu_qty': 2, 'gpus': [{'model': 'L4', 'qty': 1}]})

    def test_ppt_loose_name(self):
        from django.core.files.base import ContentFile
        self.case.source_ppt.save('a.pptx', ContentFile(make_cost_ppt([
            ['HW', 'A', 'DELL', 'R660 - CPU', 'Xeon 6515P (16C 2.3GHz)', '2', '', '', 'Q43A-0001132', '', '', ''],
            ['', '', '', 'R660 - GPU', 'NVIDIA L4', '1', '', '', 'Q430-127310', '', '', '']])))
        d = self.c.post('/api/reviews/master/codes/ppt/', {'case': self.case.id}, HTTP_X_CSRFTOKEN=self.token).json()
        by = {e['name']: e for e in d['rows']}
        self.assertEqual((by['Xeon 6515P']['cis'], by['Xeon 6515P']['action'], by['Xeon 6515P']['loose'], by['Xeon 6515P']['checked']),
                         ('Q43A-0001132', 'add', True, False))
        self.assertEqual((by['L4']['cis'], by['L4']['key']), ('Q430-127310', 'code_L4'))
        self.assertEqual(d['ppt_only'], [])

    def test_monday_fills_missing(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['GPU'])
        ws.append(['Name', '벤더', 'CODE', '업데이트 날짜', '상태'])
        ws.append(['NVIDIA L4', '엔비디아', 'Q430-127310', '2025-06-17', '사용'])
        ws.append([])
        ws.append(['CPU'])
        ws.append(['Name', '벤더', 'CODE', '업데이트 날짜', '상태'])
        ws.append(['Xeon 6515P', 'Intel', 'Q43A-0001132', '2026-04-09', '사용'])
        buf = io.BytesIO()
        wb.save(buf)
        d = self.upload('/api/reviews/master/codes/monday/', buf.getvalue(), name='m.xlsx').json()
        by = {e['name']: e for e in d['rows']}
        self.assertEqual((by['L4']['key'], by['L4']['board_name'], by['L4']['missing'], by['L4']['checked'], by['L4']['category']),
                         ('code_L4', 'NVIDIA L4', True, False, 'gpu'))
        self.assertEqual((by['Xeon 6515P']['key'], by['Xeon 6515P']['checked']), ('code_Xeon_6515P', True))
        rows = [{'match_id': None, 'name': e['name'], 'key': e['key'], 'cis': e['cis'], 'category': e['category'],
                 'date': e['date'], 'status': e['status'], 'board_name': e.get('board_name', '')} for e in d['rows']]
        r = self.json('post', '/api/reviews/master/codes/apply/', {'source': 'monday', 'rows': rows})
        self.assertEqual(r.json()['added'], 2)
        left = {m['name'] for m in self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']}
        self.assertEqual(left & {'L4', 'Xeon 6515P'}, set())
        p = PartCode.objects.get(key='code_L4')
        self.assertEqual((p.name, p.cis_code, p.source_note, p.category), ('L4', 'Q430-127310', 'NVIDIA L4', 'gpu'))


class PptCisAutoTest(ReviewBase):
    def test_create_case_from_ppt_fills_cis(self):
        """PPT로 심의건을 만들면 비용 표 CIS로 없는 품목을 CIS 코드 관리에 추가 (있는 코드는 바꾸지 않음)"""
        PartCode.objects.create(name='Oracle 19C Enterprise', key='code_Oracle_19C_Enterprise', cis_code='Q430-000001')
        ppt = make_cost_ppt([
            ['SW', 'License', '미래로', 'APMI ADC-R', '1.0', '1', '', '', 'Q430-135327', 'N/A', '', ''],
            ['', 'License', '미래로', 'AEGIS-DM SERVER', '1.0', '1', '', '', 'Q430-136614', 'N/A', '', ''],
            ['', 'DBMS', 'Oracle', 'Oracle', '19C Enterprise', '1', '', '', 'Q430-097089', 'N/A', '', '']])
        MasterList.objects.create(name='SW_미래로', values=['APMI ADC-R', 'AEGIS-DM SERVER'])
        MasterList.objects.create(name='APMI_ADC-R_ver', values=['1.0'])
        MasterList.objects.create(name='AEGIS-DM_SERVER_ver', values=['1.0'])
        f = SimpleUploadedFile('AEGIS.pptx', ppt, content_type=PPTX)
        r = self.c.post('/api/reviews/', {'file': f, 'title': 'AEGIS-ARGUS'}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(any('CIS 코드 관리에 2개' in w for w in r.json()['import_warnings']), r.json()['import_warnings'])
        p = PartCode.objects.get(key='code_APMI_ADC_R_1_0')
        self.assertEqual((p.cis_code, p.source, p.source_note, p.category), ('Q430-135327', 'ppt', 'AEGIS.pptx', 'mirero'))
        self.assertEqual(PartCode.objects.get(key='code_Oracle_19C_Enterprise').cis_code, 'Q430-000001')
        calc = self.c.get(f"/api/reviews/{r.json()['id']}/items/").json()['calc']
        self.assertEqual([row['codes']['sw'] for row in calc['rows'] if row.get('codes', {}).get('sw')][:2],
                         ['Q430-135327', 'Q430-136614'])


class CisVendorTest(ReviewBase):
    """같은 품목이라도 벤더(서버·스토리지 제조사)마다 CIS가 다를 때"""
    def test_vendor_lookup_and_unit_name(self):
        MasterList.objects.create(name='제조사_서버', values=['DELL', 'HPE'])   # 등록된 벤더만 바로 저장됨 (2026-12-22)
        PartCode.objects.create(name='SSD 960', key='code_SSD_960', cis_code='', category='disk')
        r = self.json('post', '/api/reviews/master/codes/', {'name': 'SSD 960', 'vendor': 'DELL', 'cis_code': 'Q430-118475', 'category': 'disk'})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['key'], 'code_SSD_960')
        self.assertEqual(r.json()['unit_name'], 'SSD 960GB')
        self.json('post', '/api/reviews/master/codes/', {'name': 'SSD 960', 'vendor': 'HPE', 'cis_code': 'Q430-101242'})
        self.assertEqual(self.json('post', '/api/reviews/master/codes/', {'name': 'SSD 960', 'vendor': 'hpe'}).status_code, 400)
        case = ReviewCase.objects.create(title='A')
        for mk in ('DELL', 'HPE', 'LENOVO'):
            SpecItem.objects.create(case=case, block='server', name=mk, maker=mk, model='X',
                                    data={'disks': [{'type': 'SSD', 'size': 960, 'unit': 'GB', 'qty': 2}]})
        rows = self.c.get(f'/api/reviews/{case.id}/items/').json()['calc']['rows']
        self.assertEqual([r['disks'][0]['code'] for r in rows], ['Q430-118475', 'Q430-101242', ''])   # 없는 벤더는 공통 줄
        from .master_edit import unit_name
        self.assertEqual([unit_name(n, c) for n, c in (('NVMe 1.92', 'disk'), ('NVMe 1920', 'disk'), ('SATA 1.2', 'disk'),
                                                        ('DDR5 64', 'memory'), ('R660', 'server'))],
                         ['NVMe 1.92TB', 'NVMe 1920GB', 'SATA 1.2TB', 'DDR5 64GB', ''])


class WindowsLicenseCisTest(TestCase):
    def test_same_cis_dsp_and_volume_uses_product_name(self):
        """Windows Server DSP·Volume이 같은 CIS를 써도 PPT 제품명(Volume)대로 가져온다 (DSP·VL은 수량 기준이 다름)"""
        from .ppt_read import Lists, read_ppt
        lists = Lists({'제조사_OS': ['MicroSoft'], 'SW_MicroSoft': ['Windows Server DSP', 'Windows Server Volume'],
                       'Windows_Server_Volume_ver': ['2022'], 'Windows_Server_DSP_ver': ['2022']}, [],
                      codes={'Q430-113796': ['Windows Server DSP 2022 Standard', 'Windows Server Volume 2022 Standard']})
        for prod, want in (('Windows_Server_Volume', 'Windows Server Volume'), ('Windows_Server_DSP', 'Windows Server DSP')):
            out = read_ppt(make_cost_ppt([['SW', 'OS', 'MicroSoft', prod, '2022 Standard', '56', '', '', 'Q430-113796', '', '', '']]), lists)
            lic = [it for it in out['items'] if it['block'] == 'license']
            self.assertEqual((lic[0]['model'], lic[0]['qty']), (want, 56))


class ChangeTableOriginTest(TestCase):
    def test_existing_server_goes_to_base_host_column(self):
        wb = spec.build_workbook('T', [dict(server('OLD-1'), origin='existing'), server('NEW-1')])
        rows = [r['cells'] for b in make_ppt.build_변경내용(make_ppt.Sheet(wb['구매 사양']))[0] for r in b]
        self.assertEqual(rows, [['T', 'OLD-1', '', ''], ['T', '', 'NEW-1', '']])


class PptRowIdTest(TestCase):
    def test_copied_rows_get_unique_row_ids(self):
        """견본 줄 복사로 a16:rowId가 겹치면 PowerPoint에서 아래 줄 편집이 첫 줄로 간다 → 저장 전에 다시 매김"""
        from copy import deepcopy
        from lxml import etree
        from pptx.util import Inches
        from reviews.engine import make_ppt
        prs = Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[6])
        tbl = s.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(4), Inches(1)).table._tbl
        A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
        for i, tr in enumerate(tbl.findall(A + 'tr')):
            ext = etree.SubElement(etree.SubElement(tr, A + 'extLst'), A + 'ext', uri='{0D108BD9-81ED-4DB2-BD59-A6C34878D82A}')
            etree.SubElement(ext, make_ppt.A16_ROWID, val=str(4000000000 + i))
        body = tbl.findall(A + 'tr')[1]
        for _ in range(3):
            tbl.append(deepcopy(body))
        make_ppt.fix_row_ids(prs)
        ids = [e.get('val') for e in tbl.iter(make_ppt.A16_ROWID)]
        self.assertEqual(len(ids), 5)
        self.assertEqual(len(set(ids)), 5)
        self.assertEqual(ids[:2], ['4000000000', '4000000001'])   # 처음 것은 그대로


class DistExcelGridTest(TestCase):
    def test_engine_dist_excel_hides_gridlines(self):
        import tempfile
        from pathlib import Path
        from reviews.engine import make_ppt
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / 'a.xlsx', Path(d) / 'b.xlsx'
            wb = openpyxl.Workbook()
            wb.active['A1'] = 1
            wb.create_sheet('두번째')
            wb.save(src)
            make_ppt.make_dist_excel(src, dst)
            out = openpyxl.load_workbook(dst)
            self.assertTrue(all(sh.sheet_view.showGridLines is False for sh in out.worksheets))


class HwSpecOneLineTest(TestCase):
    """HW 자원 현황 사양 칸은 한 줄로: 열을 넓히고, 그래도 넘치면 그 열 글자만 같은 크기로 줄임"""

    def _place(self, specs, width_in=10):
        from pptx.util import Inches, Pt
        from reviews.engine import make_ppt
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        shp = slide.shapes.add_table(3, 10, Inches(0.3), Inches(1), Inches(width_in), Inches(1.2))
        tbl = shp.table
        heads = ['구분', '제조사', '제품명', 'Host명', '사양', '용도 및', 'AS-IS', '', 'TO-BE', '']
        for c, h in enumerate(heads):
            tbl.cell(0, c).text = h
            tbl.cell(1, c).text = ['', '', '', '', '', '사용 범위', '보유 수량', '사용률', '(신규/추가)', '최종 수량'][c]
            tbl.cell(2, c).text = 'x'
            for r in range(3):
                for run in tbl.cell(r, c).text_frame.paragraphs[0].runs:
                    run.font.size = Pt(10)
        tbl.cell(0, 6).merge(tbl.cell(0, 7))
        tbl.cell(0, 8).merge(tbl.cell(0, 9))
        rows = [[make_ppt.R(['신규', 'HPE', 'DL380 Gen12', f'H{i}', sp, '', '-', '-', '1', '1'])] for i, sp in enumerate(specs)]
        log = []
        make_ppt.place(prs, 'HW', rows, {'center': [2, 3]}, log)
        self._prs = prs
        tbl = next(x for x in prs.slides[0].shapes if x.has_table).table
        hr = make_ppt.header_row_count(tbl)
        sizes = [{run.font.size.pt for p in tbl.cell(hr + i, 4).text_frame.paragraphs for run in p.runs}
                 for i in range(len(specs))]
        heights = [tbl.rows[hr + i].height for i in range(len(specs))]
        return sizes, heights, log

    def test_long_spec_stays_one_line_with_same_font_in_column(self):
        specs = ['2.6GHz 8core * 2, DDR5 32GB * 4, SSD 480GB * 2',
                 '2.3GHz 16core * 2, DDR5 64GB * 8, SSD 3.84TB * 2, RTX PRO6000 * 2']
        sizes, heights, _ = self._place(specs, width_in=6)
        self.assertEqual(len(set(heights)), 1)                 # 줄 높이가 모두 같음 (줄바꿈 없음)
        self.assertEqual(sizes[0], sizes[1])                   # 사양 열 글자 크기는 줄마다 같음
        self.assertLess(max(sizes[0]), 10)                     # 좁은 표라 사양 열만 줄어듦

    def test_short_spec_keeps_font(self):
        sizes, heights, _ = self._place(['2.6GHz 8core * 2, DDR5 32GB * 4'], width_in=10)
        self.assertEqual(sizes[0], {8.0})        # 템플릿 10pt 대신 내용 기본 8pt (TABLE_FONT)

    def test_table_font_and_center(self):
        """헤더 8pt, 내용 7~8pt(열마다 한 줄에 맞게), 표는 슬라이드 가로 가운데"""
        from reviews.engine import make_ppt
        specs = ['2.6GHz 8core * 2, DDR5 32GB * 4, SSD 480GB * 2', '42U/600mm x 1075mm/32A PDU * 4ea',
                 '2.3GHz 16core * 2, DDR5 64GB * 8, SSD 3.84TB * 2, RTX PRO6000 * 2, 25G NIC * 4, FC HBA * 2']
        self._place(specs, width_in=7)
        prs = self._prs
        shp = next(x for x in prs.slides[0].shapes if x.has_table)
        tbl = shp.table
        hr = make_ppt.header_row_count(tbl)
        head = {run.font.size.pt for r in range(hr) for c in range(len(tbl.columns))
                for p in tbl.cell(r, c).text_frame.paragraphs for run in p.runs}
        self.assertEqual(head, {8.0})
        body = {run.font.size.pt for r in range(hr, len(tbl.rows)) for c in range(len(tbl.columns))
                for p in tbl.cell(r, c).text_frame.paragraphs for run in p.runs}
        self.assertTrue(body and min(body) >= 7.0 and max(body) <= 8.0, body)
        self.assertIn(7.0, body)                 # 아주 긴 사양 열은 7pt까지 줄임
        left = shp.left
        right = prs.slide_width - (shp.left + shp.width)
        self.assertLessEqual(abs(left - right), 2)
        self.assertEqual(shp.width, sum(c.width for c in tbl.columns))


class DistExcelHideColumnsTest(TestCase):
    def test_dist_hides_columns_after_note(self):
        dist = spec.build_workbook('T', [server('A')], dist=True)['구매 사양']
        dim = dist.column_dimensions['AF']
        self.assertTrue(dim.hidden)
        self.assertEqual((dim.min, dim.max), (32, 16384))      # AF부터 끝(XFD)까지
        self.assertFalse(dist.column_dimensions['AE'].hidden)
        full = spec.build_workbook('T', [server('A')])['구매 사양']
        self.assertFalse(full.column_dimensions['AF'].hidden)  # 엔진 입력용은 그대로

    def test_engine_dist_excel_hides_columns_after_note(self):
        import tempfile
        from pathlib import Path
        from reviews.engine import make_ppt
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / 'a.xlsx', Path(d) / 'b.xlsx'
            wb = spec.build_workbook('T', [server('A')])   # AF~AQ에 CIS·기존/신규 칸이 있는 엑셀
            wb.save(src)
            make_ppt.make_dist_excel(src, dst)
            ws = openpyxl.load_workbook(dst)['구매 사양']
            self.assertTrue(ws.column_dimensions['AF'].hidden)
            self.assertEqual(ws.column_dimensions['AF'].max, 16384)
            self.assertFalse(ws.column_dimensions['AE'].hidden)
            self.assertFalse(openpyxl.load_workbook(dst)['SW-수량산정'].column_dimensions['AF'].hidden)


class WindowsChoiceSwSheetTest(TestCase):
    """License 줄에서 Volume을 골랐으면 SW-수량산정에 DSP는 세지 않고, 머리글은 License 버전으로"""

    def lic(self, model, basis, version='2022'):
        return {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': model, 'qty': '', 'origin': 'existing',
                'data': {'version': version, 'edition': 'Standard', 'basis': basis}}

    def test_only_chosen_windows_counted(self):
        items = [server('W1', vm_win=1, core=16), self.lic('Windows Server Volume', 'win_vl')]
        calc = spec.compute(items)
        self.assertEqual((calc['sw_total']['win_vl'], calc['sw_total']['win_dsp']), (8, 0))
        ws = spec.build_workbook('T', items)['SW-수량산정']
        heads = {ws.cell(3, c).value: ws.column_dimensions[get_column_letter(c)].hidden for c in range(1, 22)}
        self.assertIn('Microsoft Windows Server 2022 VL', heads)
        self.assertFalse(heads['Microsoft Windows Server 2022 VL'])
        self.assertTrue(heads['Microsoft Windows Server 2022 DSP'])     # 안 고른 DSP는 0 → 숨김

    def test_dsp_line_by_model_without_basis(self):
        items = [server('W1', vm_win=1, core=16), self.lic('Windows Server DSP', '', '2025')]
        calc = spec.compute(items)
        self.assertEqual((calc['sw_total']['win_vl'], calc['sw_total']['win_dsp']), (0, 1))
        self.assertEqual(spec.sw_names(items)['win_dsp'], 'Microsoft Windows Server 2025 DSP')

    def test_rhel_name_follows_license_edition(self):
        """SW-수량산정 RHEL 머리글 = License 줄 에디션 (없으면 에디션 없이, 2026-12-16)"""
        rhel = lambda ed: {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': '',  # noqa: E731
                           'data': {'version': '9.5', 'edition': ed, 'basis': 'rhel'}}
        self.assertEqual(spec.sw_names([rhel('Premium')])['rhel'], 'Red Hat Enterprise Linux Premium 5Yr')
        self.assertEqual(spec.sw_names([rhel('')])['rhel'], 'Red Hat Enterprise Linux 5Yr')
        self.assertEqual(spec.sw_names([])['rhel'], 'Red Hat Enterprise Linux 5Yr')

    def test_no_windows_license_keeps_both(self):
        calc = spec.compute([server('W1', vm_win=1, core=16)])
        self.assertEqual((calc['sw_total']['win_vl'], calc['sw_total']['win_dsp']), (8, 1))


class HideEmptyPartColsTest(TestCase):
    def test_empty_disk2_hba_gpu_hidden_used_nic_shown(self):
        ws = spec.build_workbook('T', [server('A')])['구매 사양']   # Disk1·NIC만 있음
        hidden = {c for c in ('Q', 'U', 'X', 'Y', 'Z', 'AA', 'AB', 'AC', 'AD') if ws.column_dimensions[c].hidden}
        self.assertEqual(hidden, {'U', 'X', 'Y', 'Z', 'AC', 'AD'})
        two = server('B', disks=[{'type': 'SSD', 'size': 480, 'unit': 'GB', 'qty': 2},
                                 {'type': 'SATA', 'size': 8, 'unit': 'TB', 'qty': 4}])
        ws = spec.build_workbook('T', [server('A'), two], dist=True)['구매 사양']
        self.assertFalse(ws.column_dimensions['U'].hidden)                  # Disk2가 있으면 보임


class HwPptUseTest(TestCase):
    """PPT 용도(data.ppt_use) → HW 자원 현황 '용도 및 사용 범위' 칸. 비고는 PPT에 넣지 않음"""

    def items(self):
        return [dict(server('DB-A'), note='엑셀 메모', data=dict(server('DB-A')['data'], ppt_use='AEGIS_DB 서버 Active')),
                dict(server('DB-S'), note='비고만 있음'),
                {'block': 'storage', 'name': 'ST', 'maker': 'PURE', 'model': 'X20', 'qty': 1, 'note': '메모',
                 'data': {'ppt_use': '공용 스토리지', 'disks': [{'type': 'SSD', 'size': 4.5, 'unit': 'TB', 'count': 10}]}}]

    def test_ppt_use_goes_to_use_column_and_note_does_not(self):
        buf = io.BytesIO()
        spec.build_workbook('T', self.items()).save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        sh, cpu = make_ppt.Sheet(wb['구매 사양']), make_ppt.CpuDB(wb)
        hw = {r['cells'][3]: r['cells'] for b in make_ppt.build_HW(sh, cpu)[0] for r in b}
        self.assertEqual(hw['DB-A'][5], 'AEGIS_DB 서버 Active')
        self.assertEqual(hw['DB-S'][5], '')                       # 비고는 PPT에 안 들어감
        self.assertEqual(hw['ST'][5], '공용 스토리지')
        ws = wb['구매 사양']
        self.assertEqual(ws['AR1'].value, 'PPT 용도')
        self.assertEqual(ws['AE3'].value, '엑셀 메모')             # 비고는 비고대로

    def test_excel_round_trip_and_clean(self):
        buf = io.BytesIO()
        spec.build_workbook('T', self.items()).save(buf)
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
        got = spec.read_items(wb)
        got = got[0] if isinstance(got, tuple) else got
        by = {it['name']: it for it in got}
        self.assertEqual(by['DB-A']['data'].get('ppt_use'), 'AEGIS_DB 서버 Active')
        self.assertEqual(by['DB-A']['note'], '엑셀 메모')
        self.assertEqual(by['ST']['data'].get('ppt_use'), '공용 스토리지')
        self.assertNotIn('ppt_use', by['DB-S']['data'])
        from reviews import services
        self.assertEqual(services._clean_data('server', {'ppt_use': ' 용도 '})['ppt_use'], '용도')
        self.assertNotIn('ppt_use', services._clean_data('license', {'ppt_use': 'x'}))

    def test_ppt_import_hw_use_goes_to_ppt_use(self):
        from reviews import ppt_read
        it = ppt_read._hw_item({'host': 'P4M-AGS-DB-A', 'maker': 'HPE', 'model': 'DL360 Gen11', 'qty': 1,
                                'spec': '2.6GHz 8core * 2', 'use': 'AEGIS_DB 서버', 'origin': 'existing'})
        self.assertEqual(it['data']['ppt_use'], 'AEGIS_DB 서버')


# ---------------------------------------------------------------------------
# 과제(PJT) 여러 개를 심의 문서 하나로 묶기 (2026-12-07)
#   과제가 2개 이상이면 모든 줄은 과제 하나에 속한다 ('공용' 없음)
# ---------------------------------------------------------------------------
def lic_win(project=None, **kw):
    it = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': None,
          'data': {'version': '2025', 'edition': 'Standard', 'basis': 'win_vl'}, **kw}
    if project is not None:
        it['project'] = project
    return it


def two_project_items(a, b):
    """과제 a: 서버 DB-A(16core) + Windows 라이선스 / 과제 b: 서버 LLM-A(8core, 기존) + Windows 라이선스 + 스위치"""
    return [
        dict(server('DB-A', core=16), project=a),
        dict(server('LLM-A', core=8), project=b, origin='existing'),
        {'block': 'nw', 'kind': '10G L2 Switch', 'maker': 'DELL', 'model': 'S4128F ON', 'qty': 1,
         'data': {'spec': 'SFP*24'}, 'project': b},
        lic_win(a), lic_win(b),
    ]


class ProjectApiTest(ReviewBase):
    def setUp(self):
        super().setUp()
        self.case_id = self.json('post', '/api/reviews/', {'title': 'AMADEUS 가상화·LLM', 'product': 'AMADEUS'}).json()['id']
        self.url = f'/api/reviews/{self.case_id}/'

    def put_projects(self, rows):
        return self.json('put', self.url, {'projects': rows})

    def test_single_project_case_has_no_rows(self):
        r = self.c.get(self.url).json()
        self.assertEqual(r['projects'], [])
        self.json('put', f'{self.url}items/', {'items': SAMPLE_ITEMS})
        self.assertTrue(all(it['project'] is None for it in self.c.get(f'{self.url}items/').json()['items']))

    def test_adding_projects_puts_every_item_in_first_project(self):
        self.json('put', f'{self.url}items/', {'items': SAMPLE_ITEMS})
        r = self.put_projects([{'name': 'AMADEUS 가상화', 'product': 'AMADEUS'},
                               {'name': 'AMADEUS LLM Query', 'product': 'AMADEUS'}])
        self.assertEqual(r.status_code, 200, r.content)
        projects = r.json()['projects']
        self.assertEqual([p['name'] for p in projects], ['AMADEUS 가상화', 'AMADEUS LLM Query'])
        self.assertEqual(r.json()['product'], 'AMADEUS')        # 같은 제품은 한 번만
        items = self.c.get(f'{self.url}items/').json()['items']
        self.assertEqual({it['project'] for it in items}, {projects[0]['id']})

    def test_item_project_is_kept_and_unknown_goes_to_first(self):
        a, b = (p['id'] for p in self.put_projects([{'name': 'A', 'product': 'P1'}, {'name': 'B', 'product': 'P2'}]).json()['projects'])
        other = ReviewCase.objects.create(title='다른 건')
        from .models import ReviewProject
        stranger = ReviewProject.objects.create(case=other, name='X').id
        rows = [dict(server('S1'), project=b), dict(server('S2'), project=None), dict(server('S3'), project=stranger),
                dict(server('S4'), project=True)]
        items = self.json('put', f'{self.url}items/', {'items': rows}).json()['items']
        self.assertEqual([it['project'] for it in items], [b, a, a, a])
        self.assertEqual(self.c.get(self.url).json()['product'], 'P1·P2')

    def test_removing_project_moves_its_items_to_first(self):
        ps = self.put_projects([{'name': 'A'}, {'name': 'B'}, {'name': 'C'}]).json()['projects']
        a, b, c = (p['id'] for p in ps)
        self.json('put', f'{self.url}items/', {'items': [dict(server('S1'), project=b), dict(server('S2'), project=c)]})
        r = self.put_projects([{'id': a, 'name': 'A'}, {'id': c, 'name': 'C2'}])   # B를 빼고 C 이름을 바꿈
        self.assertEqual([(p['id'], p['name']) for p in r.json()['projects']], [(a, 'A'), (c, 'C2')])
        items = self.c.get(f'{self.url}items/').json()['items']
        self.assertEqual([it['project'] for it in items], [a, c])

    def test_back_to_one_project(self):
        ps = self.put_projects([{'name': 'A', 'product': 'P1'}, {'name': 'B', 'product': 'P2'}]).json()['projects']
        self.json('put', f'{self.url}items/', {'items': [dict(server('S1'), project=ps[1]['id'])]})
        r = self.put_projects([{'id': ps[1]['id'], 'name': 'B', 'product': 'P2'}])
        self.assertEqual(r.json()['projects'], [])
        self.assertEqual(r.json()['product'], 'P2')
        self.assertIsNone(SpecItem.objects.get().project_id)

    def test_project_validation(self):
        r = self.put_projects([{'name': 'A'}, {'name': ''}])
        self.assertEqual(r.status_code, 400)
        self.assertIn('과제명', r.json()['error'])
        r = self.put_projects([{'name': 'A'}, {'name': 'A'}])
        self.assertEqual(r.status_code, 400)
        r = self.json('put', self.url, {'projects': 'x'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.get(self.url).json()['projects'], [])   # 실패하면 아무것도 바뀌지 않음

    def test_create_with_projects(self):
        r = self.json('post', '/api/reviews/', {'title': '묶음', 'projects': [{'name': 'A', 'product': 'P'}, {'name': 'B', 'product': 'Q'}]})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual([p['name'] for p in r.json()['projects']], ['A', 'B'])
        self.assertEqual(r.json()['product'], 'P·Q')
        # 목록에도 과제가 보인다
        listed = next(c for c in self.c.get('/api/reviews/').json()['items'] if c['id'] == r.json()['id'])
        self.assertEqual(len(listed['projects']), 2)

    def test_create_form_with_projects(self):
        """새 심의건 창 (multipart, 파일 없음): 과제 목록은 JSON 글자로 온다"""
        projects = json.dumps([{'name': 'AMADEUS 가상화', 'product': 'AMADEUS'}, {'name': 'AMADEUS LLM', 'product': 'AMADEUS'}])
        r = self.c.post('/api/reviews/', {'title': '묶음', 'line': '', 'product': 'AMADEUS', 'year': '2027', 'projects': projects},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual([p['name'] for p in r.json()['projects']], ['AMADEUS 가상화', 'AMADEUS LLM'])
        self.assertEqual(r.json()['product'], 'AMADEUS')
        # 과제명이 비면 만들지 않음
        r = self.c.post('/api/reviews/', {'title': '묶음2', 'projects': json.dumps([{'name': 'A'}, {'name': ''}])},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ReviewCase.objects.filter(title='묶음2').exists())

    def test_create_from_ppt_with_projects(self):
        """완성된 PPT로 만들 때도 과제를 넣을 수 있고, PPT에서 읽은 줄은 모두 첫 과제에 들어간다"""
        f = SimpleUploadedFile('마스크_DMS_IRB.pptx', make_irb_ppt('없음'), content_type=PPTX)
        projects = json.dumps([{'name': 'DMS 수집', 'product': 'DMS'}, {'name': 'DMS 분석', 'product': 'DMS'}])
        r = self.c.post('/api/reviews/', {'file': f, 'title': '', 'projects': projects}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual([p['name'] for p in d['projects']], ['DMS 수집', 'DMS 분석'])
        self.assertEqual(d['item_count'], 7)
        first = d['projects'][0]['id']
        self.assertEqual(set(SpecItem.objects.values_list('project_id', flat=True)), {first})

    def test_generate_two_projects(self):
        """과제 2개: PPT 만들기 실행 기록에 과제가 보이고, 엑셀에 '과제' 시트가 생긴다"""
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', make_project_template())},
                    HTTP_X_CSRFTOKEN=self.token)
        ps = self.put_projects([{'name': 'AMADEUS 가상화', 'product': 'AMADEUS'},
                                {'name': 'AMADEUS LLM', 'product': 'AMADEUS'}]).json()['projects']
        self.json('put', f'{self.url}items/', {'items': two_project_items(ps[0]['id'], ps[1]['id'])})
        r = self.c.post(f'{self.url}generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        log = r.json()['output']['log']
        self.assertIn('[과제] 2개: AMADEUS 가상화, AMADEUS LLM', log)
        self.assertIn('[완료] 추진내용 (AMADEUS LLM)', log)
        wb = openpyxl.load_workbook(io.BytesIO(self.c.get(f'{self.url}items/excel/').content))
        self.assertEqual(wb.sheetnames, ['구매 사양', 'SW-수량산정', '리소스 산정', '과제'])   # 엔진 전용 '랙 실장'은 내려받는 엑셀에 없음
        # 배포용 엑셀: 과제 시트는 숨김
        o = ReviewOutput.objects.get()
        with o.xlsx.open('rb') as f:
            dist = openpyxl.load_workbook(io.BytesIO(f.read()))
        self.assertEqual(dist['과제'].sheet_state, 'hidden')


class ProjectCalcTest(TestCase):
    def test_license_quantity_counts_only_servers_of_same_project(self):
        items = two_project_items(1, 2)
        calc = spec.compute(items, spec.Master())
        lic_a, lic_b = calc['rows'][3], calc['rows'][4]
        # 과제 1: 신규 서버 → Volume 8개 구매 / 과제 2: 기존 서버 → 8개 보유(서버당 최소 16core), 구매 없음
        self.assertEqual((lic_a['qty'], lic_a['qty_existing']), (8, 0))
        self.assertEqual((lic_b['qty'], lic_b['qty_existing']), (0, 8))
        self.assertEqual(calc['sw_total']['win_vl'], 16)            # 화면 소계는 두 과제 합
        # 과제 구분 없이 보면 두 라이선스 줄이 모두 서버 전체를 세어 두 번 잡힌다
        whole = spec.compute([{k: v for k, v in it.items() if k != 'project'} for it in items], spec.Master())
        self.assertEqual([(r['qty'], r['qty_existing']) for r in whole['rows'][3:5]], [(8, 8), (8, 8)])

    def test_missing_license_is_suggested_per_project(self):
        items = [dict(server('DB-A'), project=1), dict(server('RH', os_name='RHEL 9'), project=2), lic_win(1)]
        needs = spec.compute(items, spec.Master())['license_needs']
        by_project = {(n['project'], n['key'].split(':', 1)[1]) for n in needs}
        self.assertIn((2, 'rhel'), by_project)
        self.assertNotIn((1, 'windows'), by_project)                # 과제 1은 Windows 라이선스가 있음
        rhel = next(n for n in needs if n['project'] == 2)
        self.assertEqual(rhel['row']['project'], 2)                 # 추가하면 그 과제 줄로


PROJECTS = [{'id': 1, 'name': 'AMADEUS 가상화', 'product': 'AMADEUS'}, {'id': 2, 'name': 'AMADEUS LLM', 'product': 'AMADEUS'}]


def project_sheet(items=None, projects=PROJECTS, title='AMADEUS 가상화·LLM'):
    wb = spec.build_workbook(title, items or two_project_items(1, 2), spec.Master(), projects=projects)
    buf = io.BytesIO()
    wb.save(buf)
    wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)
    return wb, make_ppt.Sheet(wb['구매 사양'])


class ProjectExcelTest(TestCase):
    def test_excel_groups_rows_by_project(self):
        # 화면에서 과제 2 줄을 먼저 적어도 엑셀은 과제 순서로
        items = two_project_items(1, 2)
        items = [items[1], items[0]] + items[2:]
        wb, sh = project_sheet(items)
        ws = wb['구매 사양']
        self.assertEqual(ws['AS1'].value, '과제')
        self.assertEqual((ws['A3'].value, ws['C3'].value, ws['AS3'].value), ('AMADEUS 가상화', 'DB-A', 'AMADEUS 가상화'))
        self.assertEqual((ws['A4'].value, ws['C4'].value, ws['AS4'].value), ('AMADEUS LLM', 'LLM-A', 'AMADEUS LLM'))
        # PPT 용도를 비워 두면 과제명
        self.assertEqual(ws['AR3'].value, 'AMADEUS 가상화')
        self.assertEqual(make_ppt.read_projects(wb), ('AMADEUS 가상화·LLM', ['AMADEUS 가상화', 'AMADEUS LLM']))
        # 변경 내용 표: 업무 칸이 과제별
        rows = [r['cells'] for b in make_ppt.build_변경내용(sh)[0] for r in b]
        self.assertEqual([(r[0], r[1], r[2]) for r in rows], [('AMADEUS 가상화', '', 'DB-A'), ('AMADEUS LLM', 'LLM-A', '')])

    def test_summary_table_per_project(self):
        _, sh = project_sheet()
        a = [r['cells'] for b in make_ppt.build_추진내용(sh, project='AMADEUS 가상화')[0] for r in b]
        b = [r['cells'] for b in make_ppt.build_추진내용(sh, project='AMADEUS LLM')[0] for r in b]
        self.assertIn(['H/W', 'Server', '1ea'], a)
        self.assertNotIn('Switch', [r[1] for r in a])
        self.assertEqual(a[1][:2], ['S/W', 'AMADEUS 가상화'])        # S/W 첫 줄 제목 = 과제명
        self.assertIn(['H/W', 'Switch', '1ea'], b)
        self.assertNotIn('Server', [r[1] for r in b])                 # 과제 2 서버는 기존 → 구매 아님
        self.assertEqual(b[1][:2], ['S/W', 'AMADEUS LLM'])

    def test_same_product_in_two_projects_stays_two_rows(self):
        items = [dict(server('A1'), project=1), dict(server('B1'), project=2), lic_win(1), lic_win(2)]
        _, sh = project_sheet(items)
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual(len([r for r in sw if r[2] == 'Windows Server Volume']), 2)
        # 사양이 같은 서버도 과제가 다르면 합치지 않음
        hw = make_ppt.hw_items(sh, make_ppt.CpuDB(openpyxl.Workbook()), group=True)
        self.assertEqual([o['host'] for o in hw], ['A1', 'B1'])

    def test_single_project_excel_unchanged(self):
        wb = spec.build_workbook('DMS25', SAMPLE_ITEMS, spec.Master(), projects=PROJECTS[:1])
        self.assertEqual(wb.sheetnames, ['구매 사양', 'SW-수량산정', '리소스 산정'])
        self.assertIsNone(wb['구매 사양']['AS1'].value)
        self.assertEqual(wb['구매 사양']['A3'].value, 'DMS25')


def make_project_template():
    """추진 내용 표가 있는 템플릿 한 쪽 (제목 '▣ DMS')"""
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_textbox(Inches(0.3), Inches(0.2), Inches(5), Inches(0.3)).text_frame.text = '▣ DMS'
    shp = s.shapes.add_table(2, 3, Inches(0.5), Inches(1.5), Inches(8), Inches(0.4))
    for j, v in enumerate(['항목', '', '내용']):
        shp.table.cell(0, j).text = v
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    s2.shapes.add_textbox(Inches(0.3), Inches(0.2), Inches(5), Inches(0.3)).text_frame.text = '■ DMS'
    return _ppt_bytes(prs)


class ProjectPptTest(TestCase):
    def run_engine(self, template_bytes):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        wb = spec.build_workbook('AMADEUS', two_project_items(1, 2), spec.Master(), projects=PROJECTS)
        wb.save(f'{tmp}/s.xlsx')
        Path(f'{tmp}/t.pptx').write_bytes(template_bytes)
        _, log = make_ppt.run(f'{tmp}/s.xlsx', f'{tmp}/t.pptx', f'{tmp}/o.pptx')
        return Presentation(f'{tmp}/o.pptx'), log

    def test_one_summary_slide_per_project(self):
        prs, log = self.run_engine(make_project_template())
        texts = _texts(prs)
        self.assertEqual(len(texts), 3)                              # 추진 내용 1쪽 → 과제 2쪽 + 다른 쪽
        self.assertIn('▣ AMADEUS 가상화', texts[0])
        self.assertIn('▣ AMADEUS LLM', texts[1])
        self.assertIn('Server', texts[0])
        self.assertNotIn('Switch', texts[0])
        self.assertIn('Switch', texts[1])
        self.assertIn('■ AMADEUS', texts[2])                         # 다른 쪽 제목은 업무명
        self.assertTrue(any(line.startswith('[완료] 추진내용 (AMADEUS 가상화)') for line in log), log)

    def test_existing_summary_pages_are_used_in_order(self):
        """템플릿(또는 바탕 PPT)에 추진 내용 쪽이 과제 수보다 많으면 앞에서부터 쓰고 남는 쪽은 지운다"""
        prs = Presentation(io.BytesIO(make_project_template()))
        from pptx.util import Inches
        for _ in range(2):
            s = prs.slides.add_slide(prs.slide_layouts[6])
            shp = s.shapes.add_table(2, 3, Inches(0.5), Inches(1.5), Inches(8), Inches(0.4))
            for j, v in enumerate(['항목', '', '내용']):
                shp.table.cell(0, j).text = v
        out, _ = self.run_engine(_ppt_bytes(prs))
        texts = _texts(out)
        self.assertEqual(len(texts), 3)                              # 추진 내용 3쪽 중 2쪽만 남음
        self.assertIn('Switch', texts[2])                            # 두 번째 추진 내용 쪽(원래 3번째)이 과제 2

    def test_merge_into_original_with_more_projects(self):
        from . import ppt_merge
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        gen = make_generated_ppt(cost_pages=1, with_arch=False)
        dup = make_ppt.duplicate_slide(gen, gen.slides[0], 0)        # 과제 2의 추진 내용 쪽
        next(x for x in dup.shapes if x.has_table).table.cell(1, 2).text = 'NEW-SUMMARY-B'
        make_original_ppt().save(f'{tmp}/o.pptx')
        gen.save(f'{tmp}/g.pptx')
        log = ppt_merge.merge(f'{tmp}/o.pptx', f'{tmp}/g.pptx', f'{tmp}/out.pptx', [])
        texts = _texts(Presentation(f'{tmp}/out.pptx'))
        self.assertIn('NEW-SUMMARY', texts[0])
        self.assertIn('OTHER-TEAM 메모', texts[0])
        self.assertIn('NEW-SUMMARY-B', texts[1])
        self.assertIn('OTHER-TEAM 메모', texts[1])                   # 복사한 쪽도 원본 쪽 모양 그대로
        self.assertTrue(any('과제별 슬라이드 [1, 2]' in line for line in log), log)


# ---------------------------------------------------------------------------
# NW·ETC 모델 ↔ Spec 연결
# ---------------------------------------------------------------------------
class ModelSpecTest(ReviewBase):
    def setUp(self):
        super().setUp()
        from . import model_specs
        self.ms = model_specs
        MasterList.objects.create(name='모델_스위치_DELL', values=['S5248F', 'S5224F-ON', 'S5148F-ON', 'X9999'])
        MasterList.objects.create(name='Spec_스위치_DELL', values=[
            'SFP(1/10/25G)*48 & QSFP(100G)*4 & QSFP-DD(200G)*2', 'SFP(1/10/25G)*24 & QSFP(100G)*4',
            'SFP(10/25G)*48 & QSFP(40/100G)*6', 'SFP(1/10/25Gb) * 24, QSFP(100GbE) * 4'])

    def test_signature(self):
        sig = self.ms.signature
        self.assertEqual(sig('SFP(1/10/25G)*24 & QSFP(100G)*4'), sig('SFP(1/10/25Gb) * 24, QSFP(100GbE) * 4'))
        self.assertEqual(sig('SFP28(25G)*24 & QSFP28(100G)*4'), sig('SFP(1/10/25G)*24 & QSFP(100G)*4'))
        self.assertNotEqual(sig('SFP(1/10/25G)*24 & QSFP(100G)*4'), sig('SFP(1/10/25G)*48 & QSFP(100G)*4'))
        self.assertNotEqual(sig('QSFP-DD(200G)*2'), sig('QSFP(200G)*2'))
        self.assertNotEqual(sig('FC(8/16/32)*48 (24Active)'), sig('FC(8/16/32)*48'))  # 포트 밖 글자도 비교
        self.assertEqual(self.ms.norm_model('S5248F-ON'), self.ms.norm_model('s5248f'))

    def test_load_defaults_uses_list_values(self):
        from catalog.models import ModelSpecLink
        r = self.json('post', '/api/reviews/model-specs/load/', {}).json()
        self.assertIn('DELL S5248F', r['added'])          # 목록의 모델 이름(-ON 없음)으로
        links = {(o.maker, o.model): o for o in ModelSpecLink.objects.all()}
        # 같은 포트 구성이 목록에 있으면 그 값을 씀 (S5148F-ON = 목록의 'SFP(10/25G)*48 & QSFP(40/100G)*6')
        self.assertEqual(links[('DELL', 'S5148F-ON')].spec, 'SFP(10/25G)*48 & QSFP(40/100G)*6')
        self.assertEqual(links[('DELL', 'S5224F-ON')].spec, 'SFP(1/10/25G)*24 & QSFP(100G)*4')
        self.assertEqual(links[('DELL', 'S5248F')].status, 'DRAFT')
        self.assertEqual(r['spec_added'], [])               # 목록에 있는 모델은 모두 같은 구성이 있었음
        # 목록에 없는 모델(S4148F-ON)은 연결만 만들고 선택 목록은 그대로
        self.assertIn(('DELL', 'S4148F-ON'), links)
        self.assertNotIn('S4148F-ON', MasterList.objects.get(name='모델_스위치_DELL').values)
        # 다시 눌러도 그대로, 화면에서 고친 모델·지운 모델은 건드리지 않음
        o = links[('DELL', 'S5224F-ON')]
        self.json('put', f'/api/reviews/model-specs/{o.id}/', dict(self.ms.link_dict(o), status='OK'))
        d = links[('DELL', 'S5212F-ON')]
        self.json('delete', f'/api/reviews/model-specs/{d.id}/', {'admin_username': 'boss', 'admin_password': 'bosspw'})
        r = self.json('post', '/api/reviews/model-specs/load/', {}).json()
        self.assertEqual((r['added'], r['updated']), ([], []))
        self.assertIn('DELL S5224F-ON', r['kept'])
        self.assertFalse(ModelSpecLink.objects.filter(model='S5212F-ON').exists())

    def test_overview_missing_and_master(self):
        self.json('post', '/api/reviews/model-specs/load/', {})
        d = self.c.get('/api/reviews/model-specs/').json()
        self.assertEqual([m['model'] for m in d['missing']], ['X9999'])
        listed = {i['model']: i['listed'] for i in d['items']}
        self.assertTrue(listed['S5248F'])
        self.assertFalse(listed['S4148F-ON'])
        # 구매 사양 화면용: 기준정보 응답에 모델 Spec이 열쇠와 함께 들어감
        m = self.c.get('/api/reviews/master/').json()['model_specs']
        hit = [x for x in m if x['key'] == self.ms.link_key('스위치', 'dell', 'S5248F-ON')]
        self.assertEqual(hit[0]['spec'], 'SFP(1/10/25G)*48 & QSFP(100G)*4 & QSFP-DD(200G)*2')

    def test_save_adds_to_lists_and_rejects_duplicate(self):
        body = {'group': '스위치', 'maker': 'DELL', 'model': 'S5296F-ON', 'spec': 'SFP(1/10/25G)*96 & QSFP(100G)*8',
                'status': 'OK', 'source': 'https://www.dell.com/', 'checked_on': '2026-12-07'}
        r = self.json('post', '/api/reviews/model-specs/', body)
        self.assertEqual((r.status_code, r.json()['status'], r.json()['checked_on']), (201, 'OK', '2026-12-07'))
        self.assertIn('S5296F-ON', MasterList.objects.get(name='모델_스위치_DELL').values)
        self.assertIn('SFP(1/10/25G)*96 & QSFP(100G)*8', MasterList.objects.get(name='Spec_스위치_DELL').values)
        self.assertEqual(self.json('post', '/api/reviews/model-specs/', dict(body, model='s5296f')).status_code, 400)
        self.assertEqual(self.json('post', '/api/reviews/model-specs/', dict(body, model='S1', group='NW')).status_code, 400)
        self.assertEqual(self.json('post', '/api/reviews/model-specs/', dict(body, model='S2', checked_on='12/7')).status_code, 400)
        hist = self.c.get(f"/api/reviews/master/history/?kind=modelspecs&id={r.json()['id']}").json()['items']
        self.assertEqual(hist[0]['type'], 'Created')

    def test_duplicates_and_merge(self):
        from catalog.models import ModelSpecLink, ValueAlias
        old = 'SFP(1/10/25Gb) * 24, QSFP(100GbE) * 4'
        new = 'SFP(1/10/25G)*24 & QSFP(100G)*4'
        open_case = ReviewCase.objects.create(title='진행 중')
        done_case = ReviewCase.objects.create(title='완료', status='DONE')
        nw = dict(block='nw', kind='25G L3 Switch', maker='DELL', model='S5224F-ON')
        a = SpecItem.objects.create(case=open_case, data={'spec': old}, **nw)
        b = SpecItem.objects.create(case=done_case, data={'spec': old}, **nw)
        c = SpecItem.objects.create(case=open_case, block='etc', kind='Rack', maker='DELL', data={'spec': old})  # 다른 구분
        ModelSpecLink.objects.create(group='스위치', maker='DELL', model='S5224F-ON', spec=old)
        dup = self.c.get('/api/reviews/model-specs/').json()['duplicates']
        self.assertEqual(len(dup), 1)
        self.assertEqual(sorted(v['value'] for v in dup[0]['values']), sorted([old, new]))
        self.assertEqual(dup[0]['keep'], old)   # 모델 Spec에 연결된 값을 남기자고 제안
        r = self.json('post', '/api/reviews/model-specs/merge/', {'list_name': 'Spec_스위치_DELL', 'keep': new, 'drop': [old]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()['items_changed'], r.json()['items_skipped_done'], r.json()['links_changed']), (1, 1, 1))
        self.assertNotIn(old, MasterList.objects.get(name='Spec_스위치_DELL').values)
        self.assertEqual(ValueAlias.objects.get(list_name='Spec_스위치_DELL', alias=old).value, new)
        a.refresh_from_db(); b.refresh_from_db(); c.refresh_from_db()
        self.assertEqual((a.data['spec'], b.data['spec'], c.data['spec']), (new, old, old))
        self.assertEqual(ModelSpecLink.objects.get(model='S5224F-ON').spec, new)
        self.assertEqual(self.c.get('/api/reviews/model-specs/').json()['duplicates'], [])
        bad = self.json('post', '/api/reviews/model-specs/merge/', {'list_name': 'Spec_스위치_DELL', 'keep': new, 'drop': ['없는 값']})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.json('post', '/api/reviews/model-specs/merge/', {'list_name': '모델_스위치_DELL', 'keep': 'S5248F', 'drop': ['X9999']}).status_code, 400)

    def test_status_change_does_not_touch_lists(self):
        from catalog.models import ModelSpecLink
        o = ModelSpecLink.objects.create(group='스위치', maker='DELL', model='S4148F-ON', spec='SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4')
        r = self.json('put', f'/api/reviews/model-specs/{o.id}/', dict(self.ms.link_dict(o), status='OK', checked_on='2026-12-07'))
        self.assertEqual(r.json()['status'], 'OK')
        self.assertNotIn('S4148F-ON', MasterList.objects.get(name='모델_스위치_DELL').values)


# ---------------------------------------------------------------------------
# SW-수량산정 시트 과제 구분, 엑셀 미리 보기 (2026-12-08)
# ---------------------------------------------------------------------------
class SwSheetProjectTest(TestCase):
    def test_sw_sheet_task_column_split_by_project(self):
        items = [dict(server('Denodo1'), project=1), dict(server('Denodo2'), project=1), dict(server('LLM', os_name='RHEL 9'), project=2)]
        wb = spec.build_workbook('AMADEUS', items, spec.Master(), projects=PROJECTS)
        ws = wb['SW-수량산정']
        self.assertEqual([ws[f'A{r}'].value for r in (5, 7)], ['AMADEUS 가상화', 'AMADEUS LLM'])
        self.assertIn('A5:A6', {str(m) for m in ws.merged_cells.ranges})
        self.assertEqual(ws['A8'].value, '소계')

    def test_single_project_sw_sheet_unchanged(self):
        wb = spec.build_workbook('DMS25', [server('A'), server('B')], spec.Master())
        ws = wb['SW-수량산정']
        self.assertEqual(ws['A5'].value, 'DMS25')
        self.assertIn('A5:A6', {str(m) for m in ws.merged_cells.ranges})
        self.assertEqual(ws['A1'].value, '업무')   # 빈 A열 없음 (2026-12-08)


class ExcelPreviewTest(ReviewBase):
    def setUp(self):
        super().setUp()
        self.case_id = self.json('post', '/api/reviews/', {'title': 'AMADEUS', 'product': 'AMADEUS'}).json()['id']
        self.url = f'/api/reviews/{self.case_id}/preview/excel/'

    def test_needs_items(self):
        r = self.c.post(self.url, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)

    def test_preview_sheets_with_merges_and_hidden_columns(self):
        ps = self.json('put', f'/api/reviews/{self.case_id}/', {'projects': [{'name': '가상화'}, {'name': 'LLM'}]}).json()['projects']
        self.json('put', f'/api/reviews/{self.case_id}/items/', {'items': two_project_items(ps[0]['id'], ps[1]['id'])})
        r = self.c.post(self.url, HTTP_X_CSRFTOKEN=self.token)     # 템플릿 없어도 됨
        self.assertEqual(r.status_code, 200, r.content)
        sheets = r.json()['sheets']
        self.assertEqual([s['name'] for s in sheets], ['구매 사양', 'SW-수량산정', '리소스 산정'])   # 숨긴 '과제' 시트는 빼고
        sw = sheets[1]
        texts = [[c['t'] for c in row] for row in sw['rows']]
        self.assertTrue(any('가상화' in row for row in texts))
        self.assertTrue(any('LLM' in row for row in texts))
        head = sw['rows'][0]
        self.assertTrue(any(c.get('rs') == 4 for c in head))          # 업무 머리글 4행 병합
        self.assertTrue(all(c.get('b') for c in head if c['t']))     # 머리글 굵게
        self.assertTrue(any(c.get('bg') for c in head))
        self.assertNotIn('P', sw['cols'])                             # 수량 없는 SW 열은 숨김 (A열부터라 한 칸 앞)
        self.assertEqual(sw['cols'][0], 'A')                          # 2026-12-08부터 업무가 A열
        self.assertFalse(ReviewOutput.objects.exists())

    def test_uploaded_excel_case(self):
        f = SimpleUploadedFile('spec.xlsx', _xlsx_bytes())
        case = ReviewCase.objects.get(id=self.case_id)
        case.input_mode = 'EXCEL'
        case.source_excel.save('spec.xlsx', f, save=True)
        r = self.c.post(self.url, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sheets'][0]['name'], '구매 사양')


def _xlsx_bytes():
    wb = spec.build_workbook('업로드', [server('U1')], spec.Master())
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class CatalogLinkTest(TestCase):
    """2026-12-08 DB 재설계: 구매 사양 줄 ↔ 기준정보 FK, 이름 바뀌면 글자도 따라 바뀜"""

    def setUp(self):
        from catalog.models import ModelSpecLink, ServerSlotSpec
        self.case = ReviewCase.objects.create(title='T')
        self.cpu = CpuSpec.objects.create(name='Gold 6430', clock='2.1', cores='32')
        self.common = PartCode.objects.create(name='R760', key='code_R760', cis_code='C-1')
        self.dell = PartCode.objects.create(name='R760', key='code_R760', vendor='DELL', cis_code='C-2')
        self.slot = ServerSlotSpec.objects.create(model='R760', maker='DELL')
        self.link = ModelSpecLink.objects.create(group='스위치', maker='Dell', model='S5248F-ON', spec='25G 48P')

    def test_links_on_save(self):
        it = SpecItem.objects.create(case=self.case, block='server', maker='Dell', model='R760', data={'cpu': 'Gold 6430'})
        self.assertEqual((it.part_code, it.cpu_spec, it.slot_spec), (self.dell, self.cpu, self.slot))
        # 벤더 줄이 없는 제조사는 공통 줄
        it2 = SpecItem.objects.create(case=self.case, block='server', maker='HPE', model='R760')
        self.assertEqual(it2.part_code, self.common)
        nw = SpecItem.objects.create(case=self.case, block='nw', maker='Dell', model='s5248f on')
        self.assertEqual(nw.model_spec, self.link)

    def test_unknown_values_leave_links_empty(self):
        it = SpecItem.objects.create(case=self.case, block='server', model='없는모델', data={'cpu': '없는 CPU'})
        self.assertIsNone(it.part_code)
        self.assertIsNone(it.cpu_spec)
        self.assertIsNone(it.slot_spec)

    def test_cpu_rename_follows(self):
        it = SpecItem.objects.create(case=self.case, block='server', model='R760', data={'cpu': 'Gold 6430'})
        self.cpu.name = 'Xeon Gold 6430'
        self.cpu.save()
        it.refresh_from_db()
        self.assertEqual((it.data['cpu'], it.cpu_spec_id), ('Xeon Gold 6430', self.cpu.id))

    def test_model_rename_follows(self):
        it = SpecItem.objects.create(case=self.case, block='server', maker='Dell', model='R760')
        self.slot.model = 'R760xs'
        self.slot.save()
        it.refresh_from_db()
        self.assertEqual(it.model, 'R760xs')
        # 이름이 바뀐 뒤에도 슬롯 연결은 그대로
        self.assertEqual(it.slot_spec_id, self.slot.id)

    def test_delete_master_keeps_line(self):
        it = SpecItem.objects.create(case=self.case, block='server', model='R760', data={'cpu': 'Gold 6430'})
        self.cpu.delete()
        it.refresh_from_db()
        self.assertIsNone(it.cpu_spec)
        self.assertEqual(it.data['cpu'], 'Gold 6430')


class ResourceSheetTest(TestCase):
    """'리소스 산정' 시트 틀 (2026-12-08, 매크로 엑셀 V2.1 배치): 신규 서버만, VM 수만큼 VM GUEST 칸,
    디스크(같은 사양 A/S 묶음)·스토리지(디스크 종류별)·DB 샘플·VM 외부 스토리지 틀"""

    def setUp(self):
        self.master = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        old = server('OLD-SVR', vm_win=1)
        old['origin'] = 'existing'
        self.items = SAMPLE_ITEMS + [old]

    def rows(self, ws, col):
        return [ws[f'{col}{r}'].value for r in range(1, ws.max_row + 1)]

    def test_sheet_made_with_new_servers_only(self):
        wb = spec.build_workbook('DMS25', self.items, self.master)
        self.assertIn(spec.RESOURCE_SHEET, wb.sheetnames)
        ws = wb[spec.RESOURCE_SHEET]
        self.assertEqual(ws['E4'].value, '신규/증설서버\nVM GUEST')   # 엔진이 찾는 머리글
        hosts = self.rows(ws, 'D')
        self.assertIn('DB-A', hosts)
        self.assertIn('VM-HOST', hosts)
        # (2026-12-17) 기존 장비도 신규 아래에 회색 음영 (참고, 노란 입력 칸 아님)
        o = hosts.index('OLD-SVR') + 1
        self.assertGreater(o, hosts.index('VM-HOST') + 1)
        self.assertEqual(ws[f'D{o}'].fill.fgColor.rgb[-6:], 'EDEDED')
        self.assertEqual(ws[f'C{o}'].fill.fgColor.rgb[-6:], 'EDEDED')
        self.assertEqual(ws[f'AP{o}'].value, '기존 장비 (참고)')
        r = hosts.index('DB-A') + 1
        self.assertEqual(r, spec.RES_FIRST_ROW)
        self.assertEqual(ws[f'F{r}'].value, 'B.M')
        self.assertEqual(ws[f'O{r}'].value, 'Xeon Gold 5515 * 2')
        self.assertEqual((ws[f'P{r}'].value, ws[f'Q{r}'].value), (16, 32))
        self.assertEqual(ws[f'Z{r}'].value, 128)
        self.assertIsNone(ws[f'C{r}'].value)          # 기준서버는 사용자가 채움
        self.assertEqual(ws[f'C{r}'].fill.fgColor.rgb[-6:], 'FFF2CC')
        self.assertTrue(str(ws[f'U{r}'].value).startswith('=IFERROR('))   # 예상 사용율 수식

    def test_vm_guest_rows_follow_vm_count(self):
        ws = spec.build_workbook('DMS25', self.items, self.master)[spec.RESOURCE_SHEET]
        hosts = self.rows(ws, 'D')
        r = hosts.index('VM-HOST') + 1
        self.assertEqual((ws[f'E{r}'].value, ws[f'F{r}'].value), ('Hypervisor', 'VM'))
        guests = []
        rr = r + 1
        while ws[f'F{rr}'].value == 'VM' and not ws[f'D{rr}'].value:
            guests.append(rr)
            rr += 1
        self.assertEqual(len(guests), 5)               # Windows 3 + Linux 2
        self.assertTrue(all(ws[f'E{g}'].value is None for g in guests))   # 이름 칸만
        self.assertEqual(ws[f'T{guests[0]}'].value, f'=IF(OR($R${r}="",S{guests[0]}=""),"",IFERROR($R${r}/$Q${r}*S{guests[0]},""))')

    def test_storage_one_table_row_per_disk(self):
        """(2026-12-10) 스토리지마다 표 하나, 디스크 종류마다 한 줄. 디스크가 섞이면 압축률 칸 없음"""
        ws = spec.build_workbook('DMS25', self.items, self.master)[spec.RESOURCE_SHEET]
        d = [str(v or '') for v in self.rows(ws, 'D')]
        self.assertEqual(d.count('ADMS-Unity'), 1)                                   # 표 하나
        top = d.index('ADMS-Unity') + 1
        self.assertEqual(ws[f'J{top - 1}'].value, 'SingleDisk\n Size(GB)')        # SSD+SATA 섞임: 압축률 없음
        self.assertEqual([ws[f'E{top + i}'].value for i in range(2)], ['(SSD 800GB)', '(SATA 6TB)'])
        self.assertEqual([(ws[f'J{top + i}'].value, ws[f'K{top + i}'].value) for i in range(2)], [(800, 7), (6000, 12)])
        self.assertAlmostEqual(ws[f'M{top + 1}'].value, 0.8)                         # (2026-12-11) 가용율 = 구매 사양 값 (RAID 2개 제외 기준)
        self.assertEqual(ws[f'N{top + 1}'].value, f'=IFERROR(J{top + 1}*(K{top + 1}-2)*M{top + 1},"")')
        # (2026-12-17) VM 호스트가 있으면 첫 스토리지 표에 'VM Image · rolling' 줄 (VM 외부 스토리지 계)
        self.assertEqual((ws[f'E{top + 2}'].value, ws[f'F{top + 2}'].value), ('VM Image', 'rolling'))
        self.assertEqual(ws[f'I{top + 3}'].value, f'=SUM(I{top}:I{top + 2})')       # 합계 줄
        self.assertTrue(any(str(rng).startswith(f'D{top}:D{top + 2}') for rng in ws.merged_cells.ranges))

    def test_storage_same_disk_added_one_row(self):
        """(2026-12-10) 기존 SSD 5 + 증설 SSD 15 (같은 종류·용량) → 한 줄, 개수 '=5+15', 비고 '기존 5 + 증설 15'"""
        st = {'block': 'storage', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1, 'origin': 'existing',
              'data': {'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 5, 'ratio': 0.8, 'purpose': 'DB 저장용'},
                                 {'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 15, 'ratio': 0.8, 'add': True, 'purpose': 'DB 저장용'},
                                 {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 13, 'ratio': 0.8, 'purpose': 'DATA 저장용'}]}}
        ws = spec.build_workbook('ADMS27', [st], self.master)[spec.RESOURCE_SHEET]
        d = [str(v or '') for v in self.rows(ws, 'D')]
        top = d.index('ADMS-Unity') + 1
        self.assertEqual(ws[f'K{top}'].value, '=5+15')
        self.assertEqual(ws[f'O{top}'].value, '기존 5 + 증설 15')
        self.assertEqual(ws[f'O{top}'].font.color.rgb, '00FF0000')
        # (2026-12-11) 용도 = 구매 사양 디스크 줄의 '디스크 용도' (합친 줄은 한 번만)
        self.assertEqual([ws[f'E{top + i}'].value for i in range(2)], ['DB 저장용', 'DATA 저장용'])
        self.assertIsNone(ws[f'E{top + 2}'].value)                                  # 다음은 합계 줄
        # 화면 저장 때 디스크 용도가 남음
        from .services import _clean_data
        self.assertEqual([d.get('purpose') for d in _clean_data('storage', st['data'])['disks']], ['DB 저장용', 'DB 저장용', 'DATA 저장용'])

    def test_titles_one_line(self):
        """(2026-12-10) 제목·안내 글은 B~I를 합쳐 한 줄 (B열이 좁아 세로로 접히던 것)"""
        ws = spec.build_workbook('DMS25', self.items, self.master)[spec.RESOURCE_SHEET]
        b = [str(v or '') for v in self.rows(ws, 'B')]
        r = b.index('■ 디스크 도입 용량 산정 기준') + 1
        merged = {str(x) for x in ws.merged_cells.ranges}
        self.assertIn(f'B{r}:I{r}', merged)
        self.assertIn(f'B{r + 1}:I{r + 1}', merged)                                  # '흰색 영역은 수정 금지'
        self.assertFalse(ws[f'B{r}'].alignment.wrap_text)

    def test_preview_percent_and_formula_values(self):
        """(2026-12-10) 엑셀 미리 보기: % 서식은 24.3%, 수식은 계산값 (LibreOffice가 있을 때)"""
        from openpyxl import Workbook
        from .services import sheet_preview, recalc_values, _preview_value
        self.assertEqual(_preview_value(0.243, '0.0%'), '24.3%')
        self.assertEqual(_preview_value(0.7, '0%'), '70%')
        wb = Workbook()
        ws = wb.active
        ws['A1'], ws['B1'], ws['C1'], ws['D1'] = 65, 0.243, 126, '=IFERROR(A1*B1/C1,"")'
        ws['B1'].number_format = '0%'
        ws['D1'].number_format = '0.0%'
        vals = recalc_values(wb)
        if vals is None:
            self.skipTest('LibreOffice 없음')
        row = [c['t'] for c in sheet_preview(ws, vals[ws.title])['rows'][0]]
        self.assertEqual(row, ['65', '24%', '126', '12.5%'])

    def test_disk_db_and_vm_storage_frames(self):
        ws = spec.build_workbook('DMS25', self.items, self.master)[spec.RESOURCE_SHEET]
        b = [str(v or '') for v in self.rows(ws, 'B')]
        self.assertIn('DB-A\n로컬디스크', b)
        self.assertNotIn('OLD-SVR\n로컬디스크', b)
        self.assertTrue(any('DB서버 Storage' in v for v in b))
        r = b.index('DB서버\nStorage') + 1                                      # 가이드 표 그대로
        self.assertEqual([ws[f'E{r + i}'].value for i in range(3)], ['/users', '/trace', '/Maxgauge_log'])
        self.assertEqual(ws[f'F{r + 7}'].value, 120)
        k = [str(v or '') for v in self.rows(ws, 'K')]
        self.assertTrue(any(v.startswith(' 1. Oracle을 사용하는 경우') for v in k))   # DB 메모
        self.assertTrue(any(v.startswith('디스크 도입 용량 작성 가이드') for v in k))   # 디스크 메모
        self.assertIn('◼ Virtual Machine external storage', b)
        self.assertEqual(self.rows(ws, 'F').count(spec.VM_OS_GB), 5)               # VM마다 OS 200GB

    def test_disk_groups_pair_same_spec_servers(self):
        def row(name):
            return (server(name), None, '업무')
        groups = spec._disk_groups([row('T1-DB-A'), row('T1-DB-S'), row('T1-SVR-01'), row('T1-SVR-02'),
                                    row('T1-SVR-03'), row('BLUECATS')])
        self.assertEqual(groups, ['T1-DB-A/S', 'T1-SVR-01~03', 'BLUECATS'])

    def test_engine_reads_vms_after_user_fills_names(self):
        import io
        import openpyxl
        from .engine.make_ppt import read_vms
        wb = spec.build_workbook('DMS25', self.items, self.master)
        ws = wb[spec.RESOURCE_SHEET]
        self.assertEqual(read_vms(wb), [])            # 이름이 비어 있으면 VM 없음
        r = self.rows(ws, 'D').index('VM-HOST') + 1
        ws[f'E{r + 1}'], ws[f'E{r + 3}'] = 'WEB-01', 'DB-01'    # 일부만 채워도 끝까지 읽음
        buf = io.BytesIO()
        wb.save(buf)
        got = read_vms(openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True))
        self.assertEqual(got, [('VM-HOST', ['WEB-01', 'DB-01'])])

    def test_engine_reads_real_v21_layout(self):
        """매크로 엑셀 V2.1과 ITAM 시트 모두 같은 머리글(E열 VM GUEST)이라 엔진이 같은 방식으로 읽음"""
        from .engine.make_ppt import RESOURCE_SHEET
        self.assertEqual(RESOURCE_SHEET, spec.RESOURCE_SHEET)


class ArchSameHostTest(TestCase):
    """구성도: 꼬리표 없이 같은 장비명이 두 줄(HA-Proxy 1대 × 2줄)이면 TypeError로 구성도 전체가 빠지던 문제 (2026-12-08)"""

    def test_same_name_without_tag_merges(self):
        from .engine.make_ppt import group_servers_by_role
        sv = lambda h: {'host': h, 'qty': 1, 'manuf': 'HPE', 'model': 'DL320 Gen12', 'os': 'Windows 2025',  # noqa: E731
                        'speed': '2.2', 'core': '12', 'cpu_qty': '1', 'mem': '32GB'}
        out = group_servers_by_role([sv('Denodo1'), sv('Denodo2'), sv('HA-Proxy'), sv('HA-Proxy'), sv('LLM')])
        self.assertEqual([(o['host'], o['qty']) for o in out], [('Denodo1/2', 2), ('HA-Proxy', 2), ('LLM', 1)])
        self.assertEqual(out[1]['members'], ['HA-Proxy', 'HA-Proxy'])


def aegis_items():
    """AEGIS 랙 실장도(원본 PPT 16쪽)와 같은 장비 구성. 합계: 6270W · LAN 21 · P.IP 11(+DB-A 1) · Private 31"""
    def s(i, name, model='DL360 Gen11', qty=1, nic=2, os_name='Windows 2022', gpu=False, **d):
        data = {'os': os_name, 'cpu': 'Xeon Gold 5515', 'cpu_qty': 2, 'mem': 'DDR5 32', 'mem_qty': 4,
                'nics': [{'model': '10G 2Port', 'qty': nic}] if nic else [],
                'gpus': [{'model': 'L40S', 'qty': 2}] if gpu else []}
        data.update(d)
        return {'id': i, 'block': 'server', 'name': name, 'maker': 'HPE', 'model': model, 'qty': qty, 'origin': 'new', 'data': data}
    return [
        s(1, 'P4M-AGS-ANZ-A/S', qty=2, os_name='vSphere 8.0', vm_win=3), s(2, 'P4M-AGS-ANZ-OFF', os_name='vSphere 8.0', vm_win=2),
        s(3, 'P4M-AGS-DL-01~02', model='DL380 Gen11', qty=2, nic=0, gpu=True, os_name='RHEL 9'),
        s(4, 'P4M-AGS-DB-A/S', qty=2), s(5, 'P4M-AGS-ANZ-01/02', qty=2),
        s(6, 'P4M-AGS-MST-A/S', qty=2, os_name='vSphere 8.0', vm_win=5), s(7, 'P4M-BLUECATS', os_name='RHEL 9'),
        s(8, 'P4M-AGS-CTR', model='DL20 Gen11'),
        {'id': 9, 'block': 'storage', 'name': 'P4M-AGS-X20', 'maker': 'PureStorage', 'model': 'X20', 'qty': 1, 'origin': 'new',
         'data': {'disks': [{'type': 'NVMe', 'size': 4.5, 'unit': 'TB', 'count': 10, 'ratio': 0.71}]}},
        {'id': 10, 'block': 'nw', 'kind': '10G L2 Switch', 'name': 'DELL 10G Switch', 'model': 'S4148F-ON', 'qty': 1, 'origin': 'new', 'data': {}},
        {'id': 11, 'block': 'etc', 'kind': 'SAN', 'name': 'SAN Switch', 'model': 'MDS9148T', 'qty': 2, 'origin': 'new', 'data': {}},
        {'id': 12, 'block': 'etc', 'kind': 'KVM', 'name': 'KVM', 'model': 'CL5716M', 'qty': 1, 'origin': 'new', 'data': {}},
        {'id': 13, 'block': 'etc', 'kind': 'Rack', 'name': 'Rack', 'model': 'Adv G2 Kit Pllt Rack', 'qty': 1, 'origin': 'new',
         'data': {'spec': '42U/600mm x 1075mm/32A PDU * 4ea'}},
        {'id': 14, 'block': 'server', 'name': 'OLD', 'model': 'DL360 Gen10', 'qty': 1, 'origin': 'existing', 'data': {}},
    ]


class RackLayoutTest(TestCase):
    """랙 실장도 자동 배치·값·요약표 (2026-12-08, reviews/rack.py)"""

    def lay(self, data=None):
        from . import rack
        # AEGIS 원본 실장도와 비교: 기존 장비 견본(OLD)은 빼고 (기존 장비 배치는 RackExisting1210Test)
        return rack.layout([it for it in aegis_items() if it.get('name') != 'OLD'], data, 'AGS')

    def test_auto_layout_matches_aegis(self):
        lay = self.lay({'units': {'4#0': {'pip': 2}}})
        by = {d['host']: d for d in lay['devices']}
        self.assertEqual([by[h]['u'] for h in ('DELL 10G Switch', 'SAN Switch (1/2)', 'SAN Switch (2/2)')], [42, 41, 40])
        self.assertEqual((by['P4M-AGS-X20']['u'], by['P4M-AGS-DL-01']['u'], by['P4M-AGS-DL-02']['u']), (1, 3, 5))
        self.assertEqual((by['KVM']['u'], by['P4M-AGS-CTR']['u']), (22, 21))
        self.assertEqual((by['P4M-AGS-ANZ-A']['u'], by['P4M-AGS-ANZ-S']['u']), (7, 8))   # A/S 2대 → 대별 이름
        self.assertEqual(by['P4M-AGS-CTR']['val']['lan'], 1)                  # 엔트리급 1회선
        self.assertEqual(by['P4M-AGS-DL-01']['val']['lan'], 0)                # NIC 없음
        self.assertEqual((by['P4M-AGS-MST-A']['val']['vm'], by['P4M-AGS-MST-S']['val']['vm']), (3, 2))   # VM 5개를 나눔
        self.assertEqual(lay['totals']['w'], 6270)
        self.assertEqual((lay['totals']['lan'], lay['totals']['pip'], lay['totals']['priv']), (21, 12, 31))
        rk = lay['racks'][0]
        self.assertEqual(rk['size_text'], '42U x 600 x 1075 mm ( H x W x D)')
        self.assertIn('7040W * 4EA', rk['pdu_text'])
        self.assertEqual(rk['pdu_capacity'], 14080)
        power = next(t for t in lay['summary'] if t['key'] == 'power')
        self.assertEqual(power['rows'][0], {'label': 'AGS 1U Server, Control PC', 'per': 330, 'count': 11, 'total': 3630})

    def test_edits_fixed_position_and_size(self):
        lay = self.lay({'units': {'7#0': {'u': 30}, '9#0': {'size': 3}}})
        by = {d['host']: d for d in lay['devices']}
        self.assertEqual(by['P4M-BLUECATS']['u'], 30)
        self.assertEqual((by['P4M-AGS-X20']['size'], by['P4M-AGS-DL-01']['u']), (3, 4))   # 스토리지 3U → GPU가 위로
        self.assertEqual(by['P4M-BLUECATS']['edited'], ['u'])

    def test_overflow_goes_to_second_rack_or_warns(self):
        from . import rack
        items = aegis_items()
        items[12]['qty'] = 2                                                   # 랙 2개
        items.append({'id': 20, 'block': 'server', 'name': 'BIG', 'model': 'R760', 'qty': 25, 'origin': 'new', 'data': {}})
        lay = rack.layout(items, None, 'AGS')
        self.assertEqual(len(lay['racks']), 2)
        self.assertTrue(any(d['rack'] == 2 for d in lay['devices']))
        self.assertEqual(lay['unplaced'], [])

    def test_clean_data_keeps_only_changed_values(self):
        from . import rack
        data = rack.clean_data({'units': {'4#0': {'pip': 1, 'ha': 1, 'x': 5}, '7#0': {'w': 330}, 'bad': {'u': 1}},
                                'spec': {'1': {'pdu': '직접 입력'}}}, aegis_items())
        self.assertEqual(data, {'units': {'4#0': {'ha': 1}}, 'spec': {'1': {'pdu': '직접 입력'}}})

    def test_unit_names(self):
        from .rack import unit_names
        self.assertEqual(unit_names('X-A/S', 2), ['X-A', 'X-S'])
        self.assertEqual(unit_names('X-01~03', 3), ['X-01', 'X-02', 'X-03'])
        self.assertEqual(unit_names('HA-Proxy', 2), ['HA-Proxy (1/2)', 'HA-Proxy (2/2)'])

    def test_sheet_and_ppt_slide(self):
        from .engine import make_ppt
        wb = spec.build_workbook('AEGIS', aegis_items(), spec.Master(), rack_data={}, product='AGS')
        self.assertIn('랙 실장', wb.sheetnames)
        with tempfile.TemporaryDirectory() as d:
            wb.save(f'{d}/in.xlsx')
            Path(f'{d}/tpl.pptx').write_bytes(blank_template())
            _, log = make_ppt.run(f'{d}/in.xlsx', f'{d}/tpl.pptx', f'{d}/out.pptx')
            self.assertTrue(any(line.startswith('[완료] 랙 실장도: 랙 1 장비 19대') for line in log), log)
            prs = Presentation(f'{d}/out.pptx')
            tables = [sh.table for sl in prs.slides for sh in sl.shapes if sh.has_table]
            self.assertTrue(any(t.cell(0, 2).text == 'HOST' and len(t.rows) == 44 for t in tables))
        # 편집값이 없어도(None 아님) 시트를 만들고, None이면 만들지 않는다 (예전 호출 호환)
        self.assertNotIn('랙 실장', spec.build_workbook('AEGIS', aegis_items(), spec.Master()).sheetnames)


class RackApiTest(ReviewBase):
    def setUp(self):
        super().setUp()
        self.case_id = self.json('post', '/api/reviews/', {'title': 'AEGIS', 'product': 'AGS'}).json()['id']
        items = [{k: v for k, v in it.items() if k != 'id'} for it in aegis_items()]
        self.items = self.json('put', f'/api/reviews/{self.case_id}/items/', {'items': items}).json()['items']
        self.url = f'/api/reviews/{self.case_id}/diagrams/rack/'

    def test_get_calc_save_and_versions(self):
        r = self.c.get(self.url)
        self.assertEqual(r.status_code, 200, r.content)
        lay = r.json()['layout']
        self.assertEqual(lay['totals']['w'], 6270 + 330)   # 기존 OLD 포함 (2026-12-10)
        self.assertEqual(r.json()['versions'], [])
        db = next(d for d in lay['devices'] if d['host'] == 'P4M-AGS-DB-A')
        self.assertEqual(db['product'], 'AGS')
        data = {'units': {db['key']: {'pip': 2, 'u': 30}}}
        r = self.json('post', self.url + 'calc/', {'data': data})
        moved = next(d for d in r.json()['layout']['devices'] if d['key'] == db['key'])
        self.assertEqual((moved['u'], moved['val']['pip']), (30, 2))
        self.assertFalse(ReviewDiagram.objects.exists())                       # 계산만, 저장 안 함
        r = self.json('put', self.url, {'data': data})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ReviewDiagram.objects.get().data, data)
        self.assertEqual(len(r.json()['versions']), 1)
        self.assertEqual(r.json()['versions'][0]['count'], 2)
        # 저장한 편집값은 PPT용 엑셀 '랙 실장' 시트에 들어간다
        from .services import build_spec_excel
        import openpyxl
        with tempfile.TemporaryDirectory() as d:
            path = build_spec_excel(ReviewCase.objects.get(id=self.case_id), Path(d) / 's.xlsx')
            ws = openpyxl.load_workbook(path)['랙 실장']
            rows = [r for r in ws.iter_rows(values_only=True) if r[0] == 'DEV']
            self.assertIn((30, 1, 'AGS', 'P4M-AGS-DB-A', 330, 2, 2), [r[1:8] for r in rows])

    def test_devices_have_stencil_face_like_maintenance(self):
        """편집 화면 랙 그림도 유지보수 랙 실장도와 같은 스텐실 그림 (2026-12-23). 그림 폴더가 없거나 맞는 그림이 없으면 None"""
        from django.test import override_settings
        from assets import rack_faces
        self.addCleanup(rack_faces._cache.update, mtime=None, faces=[])
        with tempfile.TemporaryDirectory() as tmp, override_settings(DATA_DIR=Path(tmp)):
            rack_faces._cache.update(mtime=None, faces=[])
            devs = self.c.get(self.url).json()['layout']['devices']
            self.assertTrue(devs and all(d['face'] is None for d in devs))
            rack_faces.root().mkdir()
            (rack_faces.root() / 'index.json').write_text(json.dumps([
                {'vendor': 'HPE', 'name': 'DL360 Gen11 8SFF front', 'kind': 'front', 'u': 1, 'ratio': 10, 'file': 'HPE/dl360.webp',
                 'group': 'server', 'family': 'PROLIANT'}]), encoding='utf-8')
            for r in (self.c.get(self.url), self.json('post', self.url + 'calc/', {'data': {}})):   # 끌어 옮긴 뒤(calc)에도 그대로
                for d in r.json()['layout']['devices']:
                    want = rack_faces.for_rack_device(d['model'], d['maker'], d['size'], d['kind'])
                    self.assertEqual(d['face'], rack_faces.public(want), d['host'])
                self.assertTrue(any(d['face'] and d['face']['file'] == 'HPE/dl360.webp' for d in r.json()['layout']['devices']))

    def test_bad_data_is_ignored(self):
        r = self.json('put', self.url, {'data': {'units': {'zz': {'u': 1}, '1#0': {'u': 'abc'}}}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ReviewDiagram.objects.get().data, {})


class RackMergeTest(TestCase):
    """바탕 PPT: 랙 실장도 쪽 바꾸기·넣기 (2026-12-08)"""

    def run_merge(self, orig_titles):
        from . import ppt_merge
        from .engine import make_ppt
        with tempfile.TemporaryDirectory() as d:
            wb = spec.build_workbook('AEGIS', aegis_items(), spec.Master(), rack_data={}, product='AGS')
            wb.save(f'{d}/in.xlsx')
            Path(f'{d}/tpl.pptx').write_bytes(blank_template())
            _, elog = make_ppt.run(f'{d}/in.xlsx', f'{d}/tpl.pptx', f'{d}/gen.pptx')
            prs = Presentation()
            for t in orig_titles:
                prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
            prs.save(f'{d}/orig.pptx')
            log = ppt_merge.merge(f'{d}/orig.pptx', f'{d}/gen.pptx', f'{d}/out.pptx', elog)
            out = Presentation(f'{d}/out.pptx')
            return log, [[sh.has_table for sh in sl.shapes] for sl in out.slides], [sl.shapes.title.text if sl.shapes.title else '' for sl in out.slides]

    def test_replace_existing_rack_slide(self):
        log, tables, titles = self.run_merge(['표지', '[별첨] AEGIS Rack 실장도', '끝'])
        self.assertIn('[바꿈] 랙 실장도: 슬라이드 [2] 쪽 전체', log)
        self.assertEqual(len(titles), 4)               # LAN/IP 필요 사항 쪽이 맨 뒤에 붙음
        self.assertTrue(any(tables[1]))
        self.assertEqual(titles[2], '끝')

    def test_append_when_missing(self):
        log, tables, titles = self.run_merge(['표지', '끝'])
        self.assertTrue(any(line.startswith('[추가] 랙 실장도') for line in log), log)
        self.assertTrue(any(line.startswith('[추가] LAN/IP 필요 사항') for line in log), log)
        self.assertEqual(len(titles), 4)                 # 랙 실장도 + LAN/IP 필요 사항
        self.assertTrue(any(tables[2]))
        self.assertIn('LAN/IP', titles[3])

    def test_replace_existing_lanip_slide(self):
        """바탕 PPT의 견본 'LAN/IP 필요 사항' 쪽(예: AEGIS 표)이 새 표로 바뀜"""
        log, tables, titles = self.run_merge(['표지', '[별첨] AEGIS Rack 실장도', '[별첨] AEGIS LAN/IP 필요 사항', '끝'])
        self.assertIn('[바꿈] LAN/IP 필요 사항: 슬라이드 3 쪽 전체', log)
        self.assertEqual(len(titles), 4)
        self.assertIn('LAN/IP 필요 사항', titles[2])
        self.assertTrue(any(tables[2]))
        self.assertEqual(titles[3], '끝')


class ResourceTabTest(TestCase):
    """구성도 편집 '리소스 산정' 탭: 노란 칸·VM 이름 저장 → 엑셀 '리소스 산정' 시트 → 엔진 VM 목록 (2026-12-08)"""

    def test_rows_clean_and_sheet(self):
        from . import resource
        from .engine.make_ppt import read_vms
        items = aegis_items()
        rows = {r['host']: r for r in resource.rows(items)}
        mst = rows['P4M-AGS-MST-A/S']
        self.assertTrue(mst['vm'])
        self.assertEqual(len(mst['guests']), mst['guest_auto'])
        self.assertFalse(rows['P4M-AGS-DB-A/S']['vm'])
        raw = {'rows': {
            mst['key']: {'host': {'C': ' OLD-MST ', 'M': '45%', 'R': 'abc', 'ZZ': 1},
                         'guests': [{'E': 'AGS-MST-WEB-01', 'S': '4', 'AA': 16}, {'E': 'AGS-MST-WEB-02'}]},
            rows['P4M-AGS-ANZ-OFF']['key']: {'guests': [{} for _ in range(rows['P4M-AGS-ANZ-OFF']['guest_auto'])]},
            '99999': {'host': {'C': 'x'}}}}
        data = resource.clean_data(raw, items)
        self.assertEqual(data, {'rows': {mst['key']: {
            'host': {'C': 'OLD-MST', 'M': 45},
            'guests': [{'E': 'AGS-MST-WEB-01', 'S': 4, 'AA': 16}, {'E': 'AGS-MST-WEB-02'}]}}})   # 기본과 같은 빈 VM 줄·없는 줄은 버림
        wb = spec.build_workbook('AEGIS', items, spec.Master(), res_data=data)
        ws = wb[spec.RESOURCE_SHEET]
        host_r = next(r for r in range(8, 60) if ws[f'D{r}'].value == 'P4M-AGS-MST-A/S')
        self.assertEqual((ws[f'C{host_r}'].value, ws[f'M{host_r}'].value), ('OLD-MST', 0.45))
        self.assertEqual([ws[f'E{host_r + k}'].value for k in (1, 2)], ['AGS-MST-WEB-01', 'AGS-MST-WEB-02'])
        self.assertNotEqual(ws[f'F{host_r + 3}'].value, 'VM')    # VM 줄 수 = 저장한 줄 수 (2)
        self.assertEqual(ws[f'S{host_r + 1}'].value, 4)
        self.assertIn(('P4M-AGS-MST-A/S', ['AGS-MST-WEB-01', 'AGS-MST-WEB-02']), read_vms(wb))


class SwArchTest(TestCase):
    """구성도 편집 'SW 아키텍처' 탭 → 'SW 구성' 시트 → 엔진 fill_sw_config (2026-12-08)"""

    def setUp(self):
        from . import resource
        self.items = aegis_items()
        rows = {r['host']: r for r in resource.rows(self.items)}
        self.res = {'rows': {rows['P4M-AGS-MST-A/S']['key']: {'guests': [
            {'E': 'AGS-MST-WEB-01'}, {'E': 'AGS-MST-WEB-02'}, {'E': 'AGS-MST-FILE-A'}, {'E': 'AGS-MST-FILE-S'}]}}}

    def test_auto_boxes(self):
        from . import swarch
        lay = swarch.layout(self.items, {}, self.res, 'AEGIS', 'DM')
        by = {b['key']: b for b in lay['boxes']}
        self.assertEqual(lay['title'], 'AEGIS - DM')
        self.assertIn('P4M-AGS-DB-A/S', by)
        self.assertEqual(by['P4M-AGS-DB-A/S']['os'], 'Windows Server 2022')
        mst = by['P4M-AGS-MST-A/S']
        self.assertEqual([v['name'] for v in mst['vms']], ['AGS-MST-WEB-01/02', 'AGS-MST-FILE-A/S'])
        self.assertTrue(mst['os'].startswith('VMware vSphere'))
        self.assertNotIn('VMware vSphere Standard', mst['programs'])   # OS 칸이 하이퍼바이저면 프로그램에 다시 넣지 않음
        # 기존 서버는 AS-IS, 신규는 TO-BE (2026-12-09)
        self.assertTrue(all((b['origin'] == '기존') == (b['row'] == 'asis') for b in lay['boxes']))
        self.assertTrue(any(b['row'] == 'tobe' for b in lay['boxes']))

    def test_clean_keeps_only_changes_and_draws(self):
        from . import swarch
        from .engine import make_ppt
        auto = swarch.layout(self.items, {}, self.res, 'AEGIS', 'DM')['boxes']
        keys = [b['key'] for b in auto]
        raw = {'title': 'AEGIS - DM', 'order': keys[::-1], 'split': 'one',
               'boxes': {b['key']: {f: b[f] for f in swarch.BOX_FIELDS} for b in auto}}
        raw['boxes']['P4M-AGS-DB-A/S']['programs'] = ['Rose HA', 'Oracle Enter. 19C']
        raw['boxes']['P4M-AGS-CTR']['public'] = False
        raw['boxes']['없는 박스'] = {'programs': ['x']}
        data = swarch.clean_data(raw, self.items, self.res, 'AEGIS', 'DM')
        self.assertEqual(data, {'order': keys[::-1], 'split': 'one', 'boxes': {
            'P4M-AGS-DB-A/S': {'programs': ['Rose HA', 'Oracle Enter. 19C']}, 'P4M-AGS-CTR': {'public': False}}})
        lay = swarch.layout(self.items, data, self.res, 'AEGIS', 'DM')
        self.assertEqual([b['key'] for b in lay['boxes']], keys[::-1])
        wb = spec.build_workbook('AEGIS', self.items, spec.Master(), product='DM', res_data=self.res, sw_data=data)
        cfg = make_ppt.read_sw_config(wb)
        db = next(b for b in cfg['boxes'] if b['title'] == 'P4M-AGS-DB-A/S')
        self.assertEqual((db['programs'], db['os']), (['Rose HA', 'Oracle Enter. 19C'], 'Windows Server 2022'))
        self.assertFalse(next(b for b in cfg['boxes'] if b['title'] == 'P4M-AGS-CTR')['public'])
        mst = next(b for b in cfg['boxes'] if b['title'] == 'P4M-AGS-MST-A/S')
        self.assertEqual(len(mst['vms']), 2)
        # 엔진: 새 쪽에 그리고, 결과 그룹에 'Private Network' 글이 있어 바탕 PPT 합치기도 알아봄
        from pptx import Presentation
        from . import ppt_merge
        prs = Presentation()
        log = []
        make_ppt.fill_sw_config(prs, cfg, log, 'AEGIS')
        self.assertTrue(log[-1].startswith('[완료] SW 구성도: 편집값 서버 박스'), log)
        self.assertTrue(ppt_merge.is_sw_arch(prs.slides[0]))
        self.assertEqual(ppt_merge.drawn_arch_slides(log)['SW구성도'], {1})
        # 같은 쪽에 다시 그리면 그 자리(그룹)를 바꿈 — 쪽이 늘지 않음
        make_ppt.fill_sw_config(prs, cfg, log, 'AEGIS')
        self.assertEqual(len(prs.slides), 1)
        groups = [sh.name for sh in arch_items(prs.slides[0]) if sh.shape_type == 6]
        asis = any(b.get('asis') for b in cfg['boxes'])
        self.assertEqual(sorted(groups), sorted([make_ppt.SW_GROUP_TOBE] + ([make_ppt.SW_GROUP_ASIS] if asis else [])))


class DiagramTabsApiTest(ReviewBase):
    def setUp(self):
        super().setUp()
        self.case_id = self.json('post', '/api/reviews/', {'title': 'AEGIS', 'product': 'DM'}).json()['id']
        items = [{k: v for k, v in it.items() if k != 'id'} for it in aegis_items()]
        self.json('put', f'/api/reviews/{self.case_id}/items/', {'items': items})
        self.base = f'/api/reviews/{self.case_id}/diagrams/'

    def excel_sheets(self):
        from .services import build_spec_excel
        import openpyxl
        with tempfile.TemporaryDirectory() as d:
            path = build_spec_excel(ReviewCase.objects.get(id=self.case_id), Path(d) / 's.xlsx')
            wb = openpyxl.load_workbook(path)
            return wb.sheetnames, wb

    def test_res_then_sw(self):
        r = self.c.get(self.base + 'res/')
        self.assertEqual(r.status_code, 200, r.content)
        mst = next(x for x in r.json()['rows'] if x['host'] == 'P4M-AGS-MST-A/S')
        r = self.json('put', self.base + 'res/', {'data': {'rows': {mst['key']: {'guests': [{'E': 'AGS-MST-WEB-01'}, {'E': 'AGS-MST-WEB-02'}]}}}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['versions']), 1)
        self.assertIn('SW 구성', self.excel_sheets()[0])           # SW 아키텍처는 저장 전에도 자동값으로 그림 (2026-12-08)
        r = self.c.get(self.base + 'sw/')
        self.assertEqual(r.status_code, 200, r.content)
        box = next(b for b in r.json()['layout']['boxes'] if b['key'] == 'P4M-AGS-MST-A/S')
        self.assertEqual([v['name'] for v in box['vms']], ['AGS-MST-WEB-01/02'])   # 리소스 산정 VM 이름
        r = self.json('post', self.base + 'sw/calc/', {'data': {'boxes': {'P4M-AGS-MST-A/S': {'programs': ['IIS']}}}})
        self.assertEqual(r.json()['layout']['boxes'][[b['key'] for b in r.json()['layout']['boxes']].index('P4M-AGS-MST-A/S')]['programs'], ['IIS'])
        self.assertFalse(ReviewDiagram.objects.filter(kind='sw').exists())
        r = self.json('put', self.base + 'sw/', {'data': {'boxes': {'P4M-AGS-MST-A/S': {'programs': ['IIS']}}}})
        self.assertEqual(r.status_code, 200, r.content)
        names, wb = self.excel_sheets()
        self.assertIn('SW 구성', names)
        tags = [(row[0], row[1]) for row in wb['SW 구성'].iter_rows(values_only=True)]
        self.assertIn(('PRG', 'IIS'), tags)
        self.assertIn(('VM', 'AGS-MST-WEB-01/02'), tags)


class HwArchTest(TestCase):
    """구성도 편집 'HW 아키텍처' 탭 → 'HW 구성' 시트 → 엔진 fill_hw_config (2026-12-08)"""

    def test_auto_clean_sheet_and_draw(self):
        from . import hwarch, resource
        from .engine import make_ppt
        items = aegis_items()
        rows = {r['host']: r for r in resource.rows(items)}
        res = {'rows': {rows['P4M-AGS-MST-A/S']['key']: {'guests': [{'E': 'AGS-MST-WEB-01'}, {'E': 'vCenter'}]}}}
        boxes, devs = hwarch.auto_items(items, res, spec.Master())
        by = {b['key']: b for b in boxes}
        self.assertEqual(by['P4M-AGS-DB-A/S']['qty'], 2)
        self.assertEqual(by['P4M-AGS-DB-A/S']['nets'], {'act': True, 'stb': True, 'mgmt': True, 'san': False, 'mir': True})
        self.assertEqual(by['P4M-AGS-CTR']['nets']['stb'], False)          # 엔트리급은 1회선
        self.assertEqual(by['P4M-AGS-MST-A/S']['vmhosts'], [{'host': 'P4M-AGS-MST-A/S', 'vms': ['AGS-MST-WEB-01', 'vCenter']}])
        self.assertEqual(sorted(d['kind'] for d in devs), ['san', 'storage', 'switch'])
        keys = [b['key'] for b in boxes]
        raw = {'order': keys[::-1], 'boxes': {b['key']: {'status': b['status'], 'nets': b['nets']} for b in boxes + devs}}
        raw['boxes']['P4M-AGS-DB-A/S'] = {'status': '증설', 'nets': dict(by['P4M-AGS-DB-A/S']['nets'], san=True)}
        raw['boxes']['P4M-AGS-CTR'] = {'status': '없는 상태'}
        data = hwarch.clean_data(raw, items, res)
        self.assertEqual(data, {'order': keys[::-1], 'boxes': {'P4M-AGS-DB-A/S': {
            'status': '증설', 'nets': dict(by['P4M-AGS-DB-A/S']['nets'], san=True)}}})
        wb = spec.build_workbook('AEGIS', items, spec.Master(), res_data=res, hw_data=data)
        cfg = make_ppt.read_hw_config(wb)
        db = next(s for s in cfg['servers'] if s['title'] == 'P4M-AGS-DB-A/S')
        self.assertEqual((db['status'], db['nets']['san'], db['qty']), ('증설', True, 2))
        self.assertEqual(cfg['servers'][0]['title'], keys[-1])
        mst = next(s for s in cfg['servers'] if s['title'] == 'P4M-AGS-MST-A/S')
        self.assertEqual(mst['vmhosts'], [('P4M-AGS-MST-A/S', ['AGS-MST-WEB-01', 'vCenter'])])
        self.assertEqual(len(cfg['devices']), 3)
        from pptx import Presentation
        from . import ppt_merge
        prs, log = Presentation(), []
        make_ppt.fill_hw_config(prs, cfg, log)
        self.assertTrue(log[-1].startswith('[완료] HW 구성도: TO-BE 편집값'), log)
        self.assertEqual(ppt_merge.drawn_arch_slides(log)['HW구성도'], {1})


class HwApiTest(ReviewBase):
    def test_get_put(self):
        case_id = self.json('post', '/api/reviews/', {'title': 'AEGIS', 'product': 'DM'}).json()['id']
        items = [{k: v for k, v in it.items() if k != 'id'} for it in aegis_items()]
        self.json('put', f'/api/reviews/{case_id}/items/', {'items': items})
        url = f'/api/reviews/{case_id}/diagrams/hw/'
        r = self.c.get(url)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(any(b['key'] == 'P4M-AGS-DB-A/S' for b in r.json()['layout']['boxes']))
        from .services import build_spec_excel
        import openpyxl
        case = ReviewCase.objects.get(id=case_id)
        with tempfile.TemporaryDirectory() as d:
            self.assertIn('HW 구성', openpyxl.load_workbook(build_spec_excel(case, Path(d) / 'a.xlsx')).sheetnames)   # 저장 전에도 자동값
        r = self.json('put', url, {'data': {'boxes': {'P4M-AGS-DB-A/S': {'status': '증설'}}}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ReviewDiagram.objects.get(kind='hw').data, {'boxes': {'P4M-AGS-DB-A/S': {'status': '증설'}}})
        with tempfile.TemporaryDirectory() as d:
            self.assertIn('HW 구성', openpyxl.load_workbook(build_spec_excel(case, Path(d) / 'a.xlsx')).sheetnames)


class SwFramesTest(TestCase):
    """SW 아키텍처: 과제(제품)가 둘이면 바깥 틀을 과제마다 (2026-12-08)"""

    def test_frames_per_project(self):
        from . import swarch
        from .engine import make_ppt
        items = [dict(server('Denodo1'), id=1, project=1), dict(server('Denodo2'), id=2, project=1),
                 dict(server('LLM', os_name='RHEL 9'), id=3, project=2)]
        lay = swarch.layout(items, {}, None, 'AMADEUS', 'AMD', PROJECTS)
        self.assertEqual([(f['title'], f['boxes']) for f in lay['frames']],
                         [('AMADEUS 가상화 - AMADEUS', ['Denodo1/2']), ('AMADEUS LLM - AMADEUS', ['LLM'])])
        data = swarch.clean_data({'titles': {'2': 'LLM 서버'}, 'order': ['LLM', 'Denodo1/2']}, items, None, 'AMADEUS', 'AMD', PROJECTS)
        self.assertEqual(data['titles'], {'2': 'LLM 서버'})
        lay = swarch.layout(items, data, None, 'AMADEUS', 'AMD', PROJECTS)
        self.assertEqual([b['key'] for b in lay['boxes']], ['Denodo1/2', 'LLM'])   # 틀 순서가 먼저
        wb = spec.build_workbook('AMADEUS', items, spec.Master(), projects=PROJECTS, sw_data=data)
        cfg = make_ppt.read_sw_config(wb)
        self.assertEqual([(f['title'], [b['title'] for b in f['boxes']]) for f in cfg['frames']],
                         [('AMADEUS 가상화 - AMADEUS', ['Denodo1/2']), ('LLM 서버', ['LLM'])])
        from pptx import Presentation
        prs, log = Presentation(), []
        make_ppt.fill_sw_config(prs, cfg, log)
        self.assertTrue(log[-1].startswith('[완료] SW 구성도'))


class LanIpTemplateTest(TestCase):
    """템플릿 견본 'LAN/IP 필요 사항' 쪽: 제목의 예시 업무명·표를 이 심의건 값으로 바꿈 (2026-12-08)"""

    def test_template_slide_replaced(self):
        from pptx import Presentation
        from pptx.util import Inches
        from .engine import make_ppt
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[5])
        sl.shapes.title.text_frame.text = '[별첨] AEGIS LAN/IP 필요 사항'
        sub = sl.shapes.add_textbox(Inches(0.5), Inches(1.6), Inches(4), Inches(0.4))
        sub.text_frame.text = '■ 삼성 Infra 신청 정보'
        sl.shapes.add_table(3, 3, Inches(0.5), Inches(2.2), Inches(6), Inches(1))
        items = aegis_items()
        wb = spec.build_workbook('AMADEUS', items, spec.Master(), rack_data={}, product='AMD')
        log = []
        make_ppt.fill_lanip(prs, wb, log, 'AMADEUS')
        self.assertEqual(len(prs.slides), 1)                                   # 새 쪽을 만들지 않고 견본 쪽을 씀
        self.assertEqual(sl.shapes.title.text_frame.text, '[별첨] AMADEUS LAN/IP 필요 사항')
        texts = [sh.text_frame.text for sh in sl.shapes if sh.has_text_frame]
        self.assertIn('■ 삼성 Infra 신청 정보', texts)                          # 템플릿 소제목은 그대로
        self.assertNotIn('■ Infra 신청 정보', texts)
        tables = [sh for sh in sl.shapes if sh.has_table]
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0].table.cell(0, 0).text, '제품')
        self.assertTrue(log[-1].startswith('[완료] LAN/IP 필요 사항'))


class OutputDeleteTest(ReviewBase):
    """만든 자료 지우기 (2026-12-08)"""

    def test_delete_output_and_files(self):
        from django.core.files.base import ContentFile
        case = ReviewCase.objects.create(title='AEGIS')
        o = ReviewOutput.objects.create(case=case, log='x')
        o.pptx.save('a.pptx', ContentFile(b'p'))
        o.xlsx.save('a.xlsx', ContentFile(b'x'))
        paths = [Path(o.pptx.path), Path(o.xlsx.path)]
        keep = ReviewOutput.objects.create(case=case, log='y')
        self.assertTrue(all(p.exists() for p in paths))
        r = self.c.delete(f'/api/reviews/outputs/{o.id}/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([x['id'] for x in r.json()['outputs']], [keep.id])
        self.assertFalse(ReviewOutput.objects.filter(id=o.id).exists())
        self.assertFalse(any(p.exists() for p in paths))
        self.assertEqual(self.c.delete(f'/api/reviews/outputs/{o.id}/', HTTP_X_CSRFTOKEN=self.token).status_code, 404)


class OutputNameTest(ReviewBase):
    def test_download_name_has_no_random_suffix(self):
        from django.core.files.base import ContentFile
        case = ReviewCase.objects.create(title='AMADEUS', line='P4M', product='AMD_가상화')
        a = ReviewOutput.objects.create(case=case)
        a.pptx.save('P4M_AMD_가상화_20261208.pptx', ContentFile(b'1'))
        b = ReviewOutput.objects.create(case=case)
        b.pptx.save('P4M_AMD_가상화_20261208.pptx', ContentFile(b'2'))     # 저장소가 임의 글자를 붙임
        self.assertNotEqual(a.pptx.name, b.pptx.name)
        r = self.c.get(f'/api/reviews/outputs/{b.id}/pptx/')
        self.assertEqual(r.status_code, 200)
        from urllib.parse import quote
        from django.utils import timezone
        day = timezone.localtime(b.created_at).strftime('%Y%m%d')
        self.assertIn(quote(f'P4M_AMD_가상화_{day}.pptx'), r['Content-Disposition'])


class QtyBasisTest(TestCase):
    """수량 산정 근거 쪽 (2026-12-08)"""

    def test_lines_and_slide_after_resource_page(self):
        from pptx import Presentation
        from .engine import make_ppt
        P = [{'id': 1, 'name': 'AMADEUS_가상화', 'product': 'AMD_가상화'}, {'id': 2, 'name': 'AMADEUS_LLM', 'product': 'LLM'}]
        items = [dict(server(n), id=i, project=1) for i, n in enumerate(['Denodo1', 'Denodo2', '설정', 'HA-Proxy1', 'HA-Proxy2'], 1)]
        items.append(dict(server('LLM', os_name='RHEL 9.5'), id=6, project=2))
        wb = spec.build_workbook('AMADEUS', items, spec.Master(), projects=P)
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET]) if hasattr(make_ppt, 'Sheet') else None
        prs = Presentation()
        for t in ('표지', 'Ⅱ. 추진 계획 – 3. 자원 현황 (HW, NW)', '끝'):
            prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
        import tempfile as tf
        with tf.TemporaryDirectory() as d:
            wb.save(f'{d}/a.xlsx')
            prs.save(f'{d}/t.pptx')
            _, log = make_ppt.run(f'{d}/a.xlsx', f'{d}/t.pptx', f'{d}/o.pptx')
            out = Presentation(f'{d}/o.pptx')
        self.assertTrue(any(line.startswith('[완료] 수량 산정 근거: 서버 6대 → 슬라이드 3') for line in log), log)
        text = '\n'.join(s.text_frame.text for s in out.slides[2].shapes if s.has_text_frame)
        self.assertIn('자원 현황', out.slides[2].shapes.title.text_frame.text)
        self.assertIn('■ 수량 산정 근거 (AMD 가상화+ LLM)', text)
        self.assertIn('가상화 서버 : 5ea = Denodo 2ea + 설정 1ea + HA-Proxy 2ea', text)
        self.assertIn('LLM 서버 : 1ea', text)
        self.assertNotIn('LLM 서버 : 1ea =', text)
        self.assertIn('EOS, EOSL 미정', text)
        _ = sh


def make_2024_excel():
    """2024 양식 구매 사양 엑셀 (P4 DAMS 2024-09-30 배치): 시트 '1.구매 사양', A열 번호, HBA·NIC에 Port 칸, NIC 02"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = '1.구매 사양'
    h1 = {'B': '업무', 'C': '유형', 'D': '장비명', 'E': '장비\n구분', 'F': '제조사', 'G': 'Model', 'H': '수량', 'I': 'Guest 수량',
          'J': 'OS', 'K': 'CPU', 'O': 'MEMORY', 'R': 'Disk(GB)', 'V': 'Disk2(GB)', 'Z': 'HBA', 'AC': 'NIC 01', 'AF': 'NIC 02',
          'AI': 'GPU', 'AK': '비고'}
    h2 = {'K': '모델', 'L': '속도(Ghz)', 'M': 'core', 'N': '수량', 'O': 'Total(GB)', 'P': '사양(GB)', 'Q': '수량', 'R': 'Total(GB)',
          'S': 'Type', 'T': '구매 사양', 'U': '수량', 'V': 'Total(GB)', 'W': 'Type', 'X': '구매 사양', 'Y': '수량', 'Z': '제품',
          'AA': 'Port', 'AB': '수량', 'AC': '종류', 'AD': 'Port', 'AE': '수량', 'AF': '제품', 'AG': 'Port', 'AH': '수량',
          'AI': '제품', 'AJ': '수량'}
    for k, v in h1.items():
        ws[f'{k}1'] = v
    for k, v in h2.items():
        ws[f'{k}2'] = v
    rows = [
        {'A': 1, 'B': 'DAMS', 'C': '서버', 'D': 'P4F-DAM-DB-01', 'E': 'Hypervisor', 'F': 'DELL', 'G': 'R650', 'H': 1, 'I': 4,
         'J': 'vSphere 8.0', 'K': 'Xeon-Silver 4309Y', 'L': '2.8', 'M': '8', 'N': '2', 'O': 192, 'P': 32, 'Q': 6, 'R': 960,
         'S': 'M.2', 'T': 480, 'U': 2, 'Z': 16, 'AA': 1, 'AB': 2, 'AC': 10, 'AD': 2, 'AE': 2, 'AF': 25, 'AG': 2, 'AH': 1},
        {'A': 2, 'C': '서버', 'D': 'P4F-DAM-Control', 'E': 'BareMetal', 'F': 'DELL', 'G': 'R360', 'H': 1, 'J': 'Windows 2022',
         'K': 'Xeon E-2436', 'N': '1', 'O': 32, 'P': 16, 'Q': 2, 'Z': '-', 'AA': '-', 'AC': 10, 'AD': 2, 'AE': 1, 'AK': '관리용'},
        {'A': 3, 'C': '서버 소계', 'H': 2},
        {'A': 4, 'B': '업무', 'C': '유형', 'D': '장비명', 'E': '용도', 'F': '제조사', 'G': 'Model', 'H': '수량', 'I': 'Type',
         'J': 'Total', 'K': 'Disk Size', 'L': ' 수량', 'M': '가용율', 'O': 'usable'},
        {'A': 5, 'B': 'Storage', 'C': '스토리지', 'D': 'P4F-DAM-X20', 'E': 'DB 스토리지', 'F': 'PURESTORAGE', 'G': 'X20', 'H': 1,
         'I': 'NVME', 'J': 22, 'K': 2.2, 'L': 10, 'M': 0.575},
        {'A': 6, 'B': '업무', 'C': '유형', 'D': '장비명', 'E': '용도', 'F': '제조사', 'G': 'Model', 'H': '수량', 'J': '버전',
         'K': 'Edition', 'L': '라이선스'},
        {'A': 7, 'B': 'License', 'C': 'SW', 'D': 'vSphere', 'E': 'Hypervisor', 'F': 'VMWare', 'G': 'vSphere', 'H': 10, 'J': 8,
         'K': 'Standard', 'L': 'Perpetual', 'AK': 'OEM'},
    ]
    for i, row in enumerate(rows, start=3):
        for k, v in row.items():
            ws[f'{k}{i}'] = v
    for r in (3, 4):
        ws[f'T{r}'].number_format = '0"GB"'
    return wb


class Excel2024Test(ReviewBase):
    """2024 양식 구매 사양 엑셀 올리기 (2026-12-14): '1.구매 사양' 시트, Port 칸, NIC 02"""

    def test_find_sheet_with_number_prefix(self):
        wb = make_2024_excel()
        wb.create_sheet('2.SW-수량산정')
        self.assertEqual(spec.find_sheet(wb, spec.SRC_SHEET), '1.구매 사양')
        self.assertEqual(spec.find_sheet(wb, spec.SW_SHEET), '2.SW-수량산정')
        self.assertIsNone(spec.find_sheet(wb, '리소스 산정'))

    def test_read_2024_layout(self):
        wb = make_2024_excel()
        items, _ = spec.read_items(wb, wb)
        by = {it['name'] or it['model']: it for it in items}
        db = by['P4F-DAM-DB-01']['data']
        self.assertEqual(db['hbas'], [{'model': '16G 1Port', 'qty': 2}])
        self.assertEqual(db['nics'], [{'model': '10G 2Port', 'qty': 2}, {'model': '25G 2Port', 'qty': 1}])
        self.assertEqual(db['gpus'], [])
        self.assertEqual((db['os'], db['mem'], db['mem_qty']), ('vSphere 8.0', '32', 6))   # 숫자 메모리도 글자로
        self.assertEqual(db['disks'], [{'type': 'M.2', 'size': 480, 'unit': 'GB', 'qty': 2}])
        ctl = by['P4F-DAM-Control']
        self.assertEqual((ctl['data']['hbas'], ctl['data']['nics'], ctl['note']), ([], [{'model': '10G 2Port', 'qty': 1}], '관리용'))
        self.assertEqual(by['P4F-DAM-X20']['data']['disks'][0]['type'], 'NVME')
        self.assertEqual((by['vSphere']['note'], by['vSphere']['data']['version']), ('OEM', '8'))

    def test_current_layout_unchanged(self):
        wb = spec.build_workbook('T', SAMPLE_ITEMS, spec.Master())
        self.assertIsNone(spec.legacy_parts(wb[spec.SRC_SHEET]))

    def test_upload_2024_switches_to_form(self):
        cid = self.json('post', '/api/reviews/', {'title': 'P4 DAMS'}).json()['id']
        r = self.upload(f'/api/reviews/{cid}/upload/', _wb_bytes(make_2024_excel()), name='P4_DAMS_2024.xlsx')
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertIn('2024 양식', d['notice'])
        self.assertEqual(d['input_mode'], 'FORM')
        self.assertEqual(d['source_name'], 'P4_DAMS_2024.xlsx')
        self.assertEqual(d['item_count'], 4)
        # 새 심의건 만들 때 같이 올려도 같음
        r = self.upload('/api/reviews/', _wb_bytes(make_2024_excel()), name='P4.xlsx', title='P4 DAMS 2')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()['input_mode'], r.json()['item_count']), ('FORM', 4))
        self.assertTrue(r.json()['notice'])
        # 옮긴 구매 사양으로 PPT·엑셀이 만들어짐 (메모리 '32' 같은 숫자 칸 포함)
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', make_irb_ppt())},
                    HTTP_X_CSRFTOKEN=self.token)
        r = self.c.post(f"/api/reviews/{r.json()['id']}/generate/", HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['output']['ok'])


class PptDashDiskTest(ReviewBase):
    """PPT 비용 표 'R360 – Mainboard'(긴 대시)도 서버로, 'M.2 480GB' 디스크 읽기 (2026-12-14, P4 DAMS 2024 PPT)"""

    def test_part_and_disk_patterns(self):
        from .ppt_read import _disk, _part
        for prod in ('R360 - Mainboard', 'R360 – Mainboard', 'R360 — Mainboard', 'R360 −CPU'):
            self.assertIn(_part(prod), ('MAINBOARD', 'CPU'), prod)
        self.assertEqual(_disk('M.2 480GB'), {'type': 'M.2', 'size': 480, 'unit': 'GB'})
        self.assertEqual(_disk('SSD3.84TB'), {'type': 'SSD', 'size': 3.84, 'unit': 'TB'})
        self.assertEqual(_disk('NL-SAS 6TB'), {'type': 'NL-SAS', 'size': 6, 'unit': 'TB'})

    def test_en_dash_cost_rows_read_as_server(self):
        from . import ppt_read
        prs = Presentation(io.BytesIO(make_irb_ppt()))
        n = 0
        for sl in prs.slides:
            for sh in sl.shapes:
                if sh.has_table:
                    for row in sh.table.rows:
                        for cell in row.cells:
                            for para in cell.text_frame.paragraphs:
                                for run in para.runs:
                                    if ' - ' in run.text:
                                        run.text = run.text.replace(' - ', ' – ')
                                        n += 1
        self.assertGreater(n, 0)
        before = ppt_read.read_ppt(make_irb_ppt(), {})['items']
        after = ppt_read.read_ppt(_ppt_bytes(prs), {})['items']
        self.assertEqual([(i['block'], i['name'], i['model']) for i in after],
                         [(i['block'], i['name'], i['model']) for i in before])


class QtyBasisStorageTest(TestCase):
    """수량 산정 근거 쪽 스토리지 줄 (2026-12-11, 분석실 ADMS27 수정본 양식)"""

    def build(self, fill=True):
        from pptx import Presentation
        from .engine import make_ppt
        items = [dict(server('MANL-ADMS-DB'), id=1), dict(server('MANL-ADMS-SVC'), id=2),
                 {'id': 3, 'block': 'storage', 'kind': '스토리지', 'name': 'ADMS-STG', 'maker': 'DELL', 'model': 'PowerStore',
                  'qty': 1, 'data': {'disks': [{'type': 'NL-SAS', 'size': 6, 'unit': 'TB', 'count': 13, 'ratio': 0.8},
                                               {'type': 'SSD', 'size': 0.8, 'unit': 'TB', 'count': 22, 'usable_in': 14}]}}]
        wb = spec.build_workbook('ADMS27', items, spec.Master())
        ws = wb[spec.RESOURCE_SHEET]
        start = next(r for r in range(1, ws.max_row + 1) if str(ws[f'B{r}'].value or '').startswith('■ Storage'))
        rows = [r for r in range(start, start + 12) if ws[f'D{r}'].value or ws[f'E{r}'].value and ws[f'I{r}'].value]
        data_rows = [r for r in range(start, start + 12) if str(ws[f'I{r}'].value or '').startswith('=IF(G')]
        self.assertEqual(len(data_rows), 2)
        if fill:   # 사람이 채우는 노란 칸: 필요량(GB)·여유율
            ws[f'G{data_rows[0]}'], ws[f'H{data_rows[0]}'] = 31750, 0.2
            ws[f'G{data_rows[1]}'], ws[f'H{data_rows[1]}'] = '=695+7692', 0.2
        prs = Presentation()
        for t in ('표지', 'Ⅱ. 추진 계획 – 3. 자원 현황 (HW, NW)', '끝'):
            prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
        with tempfile.TemporaryDirectory() as d:
            wb.save(f'{d}/a.xlsx')
            prs.save(f'{d}/t.pptx')
            _, log = make_ppt.run(f'{d}/a.xlsx', f'{d}/t.pptx', f'{d}/o.pptx')
            out = Presentation(f'{d}/o.pptx')
        _ = rows
        box = next(s for s in out.slides[2].shapes if s.has_text_frame and '수량 산정 근거' in s.text_frame.text)
        return box, log

    def test_storage_lines_like_manual_slide(self):
        box, log = self.build()
        text = box.text_frame.text
        self.assertIn('서버 : 2ea = MANL-ADMS-DB 1ea + MANL-ADMS-SVC 1ea', text)
        # 6TB × (13 - 2) × 80% = 52.8 → 53TB, 31.75TB ÷ (1 - 20%) = 39.69TB
        self.assertIn('- 스토리지 : 53TB = Disk 6TB * 13ea * 가용율 80% > 최종 필요량 39.69TB(필요량 31.75TB * 여유율 20%)', text)
        # usable 직접 입력 14TB → 가용율 = 14 ÷ 17.6 = 80%, 필요량 두 개는 GB로 이어서
        self.assertIn('14TB = SSD 0.8TB * 22ea * 가용율 80% > 최종 필요량 10.48TB(필요량 695GB + 7692GB * 여유율 20%)', text)
        self.assertTrue(any('수량 산정 근거: 서버 2대 · 스토리지 2줄 → 슬라이드 3' in line for line in log), log)
        # 색: 사용 가능 용량은 빨강, 숫자는 파랑
        runs = [r for p in box.text_frame.paragraphs for r in p.runs]
        self.assertEqual(str(next(r for r in runs if r.text == '53').font.color.rgb), 'FF0000')
        self.assertEqual(str(next(r for r in runs if r.text == '39.69').font.color.rgb), '0000FF')

    def test_usable_shortage_warning(self):
        """최종 필요량 > usable → 슬라이드 숫자 노란 표시 + 실행 기록 [확인] + 엑셀 빨간 칸 (2026-12-11)"""
        from pptx import Presentation
        from .engine import make_ppt
        from .revision import merge_excel
        items = [{'id': 3, 'block': 'storage', 'kind': '스토리지', 'name': 'STG', 'maker': 'DELL', 'model': 'PowerStore',
                  'qty': 1, 'data': {'disks': [{'type': 'NL-SAS', 'size': 6, 'unit': 'TB', 'count': 13, 'ratio': 0.8}]}},
                 {'id': 4, 'block': 'storage', 'kind': '스토리지', 'name': 'FLASH', 'maker': 'DELL', 'model': 'PowerStore',
                  'qty': 1, 'data': {'disks': [{'type': 'SSD', 'size': 1.92, 'unit': 'TB', 'count': 6, 'ratio': 0.8}]}}]
        wb = spec.build_workbook('T', items, spec.Master())
        ws = wb[spec.RESOURCE_SHEET]
        rows = [r for r in range(1, ws.max_row + 1) if str(ws[f'I{r}'].value or '').startswith('=IF(G')]
        self.assertEqual(len(rows), 2)
        ws[f'G{rows[0]}'] = 50000            # × 1.25 = 62.5TB > usable 52.8TB → 부족 9.7TB
        ws[f'G{rows[1]}'] = 8000             # × 1.25 = 10TB > usable 7.68TB, 그러나 압축률 0.5 → 예상 5TB (부족 아님)
        ws[f'J{rows[1]}'] = 0.5
        rules = {str(cf.sqref): cf.rules[0].formula[0] for cf in ws.conditional_formatting}
        self.assertIn(f'I{rows[0]}', rules)
        self.assertIn(f'I{rows[0]}>', rules[f'I{rows[0]}'])
        self.assertTrue(any('K' in k for k in rules))   # 플래시는 예상 사용량 칸도
        # 바탕 엑셀에 합쳐도 조건부 서식 유지
        base = openpyxl.Workbook()
        merged, _ = merge_excel(_wb_bytes(base), wb)
        self.assertEqual(len(list(merged[spec.RESOURCE_SHEET].conditional_formatting)), len(rules))
        prs = Presentation()
        for t in ('표지', 'Ⅱ. 추진 계획 – 3. 자원 현황 (HW, NW)', '끝'):
            prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
        with tempfile.TemporaryDirectory() as d:
            wb.save(f'{d}/a.xlsx')
            prs.save(f'{d}/t.pptx')
            _, log = make_ppt.run(f'{d}/a.xlsx', f'{d}/t.pptx', f'{d}/o.pptx')
            out = Presentation(f'{d}/o.pptx')
        warn = [line for line in log if 'usable 부족' in line]
        self.assertEqual(len(warn), 1, log)
        self.assertIn('STG Disk 6TB: 최종 필요량 62.5TB > usable 53TB (부족 9.7TB)', warn[0])
        box = next(s for s in out.slides[2].shapes if s.has_text_frame and '수량 산정 근거' in s.text_frame.text)
        hl = [r.text for p in box.text_frame.paragraphs for r in p.runs
              if r._r.rPr is not None and r._r.rPr.find(qn('a:highlight')) is not None]
        self.assertEqual(hl, ['62.5'])

    def test_default_margin_20_percent(self):
        """여유율 기본 20% → 필요량만 넣으면 최종 필요량 = 필요량 × 1.25"""
        from .engine import make_ppt
        items = [{'id': 3, 'block': 'storage', 'kind': '스토리지', 'name': 'STG', 'maker': 'DELL', 'model': 'PowerStore',
                  'qty': 1, 'data': {'disks': [{'type': 'NL-SAS', 'size': 6, 'unit': 'TB', 'count': 13, 'ratio': 0.8}]}}]
        wb = spec.build_workbook('T', items, spec.Master())
        ws = wb[spec.RESOURCE_SHEET]
        row = next(r for r in range(1, ws.max_row + 1) if str(ws[f'I{r}'].value or '').startswith('=IF(G'))
        self.assertEqual((ws[f'H{row}'].value, ws[f'H{row}'].number_format), (0.2, '0%'))
        ws[f'G{row}'] = 10000
        lines = make_ppt._sto_lines(wb, wb, make_ppt.Sheet(wb[make_ppt.SRC_SHEET]))
        self.assertEqual(round(lines[0][6]), 12500)   # 10,000GB × 1.25

    def test_empty_inputs_show_oo(self):
        box, log = self.build(fill=False)   # 필요량만 비고 여유율은 기본 20%
        self.assertIn('53TB = Disk 6TB * 13ea * 가용율 80% > 최종 필요량 ooTB(필요량 ooTB * 여유율 20%)', box.text_frame.text)
        self.assertTrue(any('필요량 빈 줄 2개는 oo' in line for line in log), log)


class OutputVersionTest(TestCase):
    def test_next_version_and_name(self):
        from .services import next_version, doc_name, output_name
        case = ReviewCase.objects.create(title='AMADEUS', line='P4M', product='AMD')
        self.assertEqual(next_version(case), '0.1')
        for v in ('0.1', '0.2', '0.9'):
            ReviewOutput.objects.create(case=case, version=v)
        self.assertEqual(next_version(case), '1.0')                 # 지운 번호가 있어도 가장 큰 버전 다음
        ReviewOutput.objects.create(case=case, version='1.9')
        self.assertEqual(next_version(case), '2.0')
        self.assertEqual(doc_name(case, '20261208', '0.3'), 'P4M_AMD_v0.3_20261208')
        o = ReviewOutput.objects.create(case=case, version='2.0')
        self.assertTrue(output_name(o, 'pptx').startswith('P4M_AMD_v2.0_'))


# ---------------------------------------------------------------------------
# 2026-12-09 버그 수정: S/W만 구매·자사SW, 구성도 AS-IS·쪽 나눔, 바탕 PPT 쪽 빼기·업무명
# ---------------------------------------------------------------------------
def _arch_template():
    """'구분/구성' 표(AS-IS·TO-BE)가 있는 HW 구성도 쪽 + AS-IS/TO-BE 칸이 있는 SW 구성도 쪽 + 자원 현황 쪽"""
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.33), Inches(7.5)
    sw = prs.slides.add_slide(prs.slide_layouts[6])
    sw.shapes.add_textbox(Inches(0.2), Inches(0.1), Inches(8), Inches(0.5)).text_frame.text = 'Technical Architecture 변화 (SW Configuration)'
    sw.shapes.add_textbox(Inches(0.2), Inches(0.8), Inches(5), Inches(0.4)).text_frame.text = '■ AEGIS'
    sw.shapes.add_textbox(Inches(0.3), Inches(2.4), Inches(1), Inches(0.4)).text_frame.text = '[ AS-IS ]'
    sw.shapes.add_textbox(Inches(0.3), Inches(6), Inches(1), Inches(0.4)).text_frame.text = '[ TO-BE ]'
    sw.shapes.add_shape(1, Inches(1.4), Inches(1.5), Inches(11.3), Inches(5.8))
    sw.shapes.add_connector(1, Inches(1.4), Inches(4.3), Inches(12.7), Inches(4.3))
    sw.shapes.add_textbox(Inches(6.8), Inches(2.8), Inches(0.5), Inches(0.3)).text_frame.text = 'N/A'
    g = sw.shapes.add_group_shape()
    g.shapes.add_textbox(Inches(1.6), Inches(4.5), Inches(10.6), Inches(2.5)).text_frame.text = 'Private Network'
    hw = prs.slides.add_slide(prs.slide_layouts[6])
    hw.shapes.add_textbox(Inches(0.2), Inches(0.8), Inches(5), Inches(0.4)).text_frame.text = '■ AEGIS : 신규 구축'
    t = hw.shapes.add_table(3, 2, Inches(0.5), Inches(1.3), Inches(12.3), Inches(5.7)).table
    for (r, c), v in {(0, 0): '구분', (0, 1): '구성', (1, 0): 'AS-IS', (1, 1): 'N/A', (2, 0): 'TO-BE'}.items():
        t.cell(r, c).text = v
    t.rows[0].height, t.rows[1].height, t.rows[2].height = Inches(0.4), Inches(2.65), Inches(2.65)
    t.columns[0].width, t.columns[1].width = Inches(1), Inches(11.3)
    # TO-BE 칸 경계에 걸친 견본 스토리지 (남던 것)
    hw.shapes.add_textbox(Inches(6), Inches(6.6), Inches(1.5), Inches(0.5)).text_frame.text = 'Storage NETAPP 44TB'
    res = prs.slides.add_slide(prs.slide_layouts[6])
    res.shapes.add_textbox(Inches(0.2), Inches(0.8), Inches(5), Inches(0.4)).text_frame.text = '■AEGIS HW 자원 현황'
    old = prs.slides.add_slide(prs.slide_layouts[6])
    old.shapes.add_textbox(Inches(0.2), Inches(0.8), Inches(5), Inches(0.4)).text_frame.text = '■ 이전 제품 소개'
    return _ppt_bytes(prs)


class BugFix1209Test(ReviewBase):
    def setUp(self):
        super().setUp()
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('t.pptx', _arch_template())}, HTTP_X_CSRFTOKEN=self.token)

    def make_case(self, title, items):
        cid = self.json('post', '/api/reviews/', {'title': title, 'product': 'P'}).json()['id']
        r = self.json('put', f'/api/reviews/{cid}/items/', {'items': items})
        self.assertEqual(r.status_code, 200, r.content)
        return cid

    def generate(self, cid):
        r = self.c.post(f'/api/reviews/{cid}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()['output']
        prs = Presentation(io.BytesIO(b''.join(self.c.get(f"/api/reviews/outputs/{out['id']}/pptx/").streaming_content)))
        return prs, out['log']

    def test_own_sw_kind_and_sw_only_tables(self):
        """6번: 자사 SW(유형 SW + 제조사 미래로시스템, 2026-12-15 '자사SW'에서 바꿈) / 2번: 서버 없이 S/W만 사도 SW 자원 현황·비용·업무명"""
        kinds = self.c.get(f"/api/reviews/{self.make_case('X', [])}/items/").json()['kinds']['license']
        self.assertIn('SW', kinds)
        self.assertNotIn('자사SW', kinds)
        self.assertEqual(MasterList.objects.get(name='제조사_SW').values, ['미래로시스템'])
        self.assertFalse(MasterList.objects.filter(name='제조사_자사SW').exists())
        items = [{'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'BATCH+', 'qty': 1, 'data': {}},
                 {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 4, 'data': {}}]
        wb = spec.build_workbook('BATCH+', items, spec.Master())
        self.assertEqual(wb.properties.title, 'BATCH+')
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        sw = [r['cells'][2] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual(sw, ['BATCH+', 'Windows Server Volume'])
        cost = [r['cells'][3] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if r['cells'][0] == 'SW']
        self.assertIn('BATCH+', cost)
        names = [r['cells'][1] for b in make_ppt.build_추진내용(sh)[0] for r in b]
        self.assertIn('BATCH+', names)
        cid = self.make_case('BATCH+', items)
        prs, log = self.generate(cid)
        self.assertIn("[완료] 제목 업무명 → 'BATCH+'", log)
        hw = prs.slides[1]
        texts = [sh.text_frame.text for sh in hw.shapes if sh.has_text_frame]
        self.assertNotIn('Storage NETAPP 44TB', texts)   # 7번: 견본 스토리지가 남지 않음
        self.assertIn('N/A', ''.join(make_ppt._el_text(sh._element) for sh in hw.shapes))

    def test_manual_sw_box(self):
        """5번: 서버 없이 SW 박스를 직접 넣어 SW 구성도에 그림"""
        cid = self.make_case('BATCH+', [{'block': 'license', 'kind': '자사SW', 'maker': '미래로시스템', 'model': 'BATCH+', 'qty': 1, 'data': {}}])
        url = f'/api/reviews/{cid}/diagrams/sw/'
        self.assertEqual(self.c.get(url).json()['layout']['boxes'], [])
        box = {'key': 'm:1', 'title': 'BATCH-SVR', 'os': 'Windows Server 2022', 'programs': ['BATCH+'], 'vms': [],
               'public': False, 'private': True, 'row': 'tobe'}
        r = self.json('put', url, {'data': {'extra': [box, {'key': 'bad'}]}})
        self.assertEqual(r.status_code, 200, r.content)
        lay = r.json()['layout']
        self.assertEqual([(b['key'], b['title'], b['manual']) for b in lay['boxes']], [('m:1', 'BATCH-SVR', True)])
        prs, log = self.generate(cid)
        self.assertIn('[완료] SW 구성도: 편집값 서버 박스 1개', log)
        self.assertIn('BATCH-SVR', make_ppt._el_text(prs.slides[0].shapes._spTree))

    def servers(self):
        return [dict(server('DB-A'), origin='existing'), dict(server('DB-S'), origin='existing'), server('WEB01'), server('WEB02'),
                {'block': 'nw', 'kind': '10G L2 Switch', 'name': 'L2', 'maker': 'DELL', 'model': 'S5224F', 'qty': 1, 'data': {}}]

    def test_existing_goes_to_asis_and_groups(self):
        """1번: 기존 장비는 HW·SW 구성도 AS-IS로 / 7번: 서버·장비는 그룹(선 포함), 스위치 그림"""
        from . import hwarch, swarch
        items = self.servers()
        hw = hwarch.layout(items)
        self.assertEqual({b['title']: b['row'] for b in hw['boxes']}, {'DB-A/S': 'asis', 'WEB01/02': 'tobe'})
        self.assertEqual([b['row'] for b in swarch.layout(items)['boxes']], ['asis', 'tobe'])
        prs, log = self.generate(self.make_case('AMD', items))
        self.assertIn('(AS-IS 서버 1묶음·장비 0개)', log)
        self.assertIn('(AS-IS 1개)', log)
        sw_slide, hw_slide = prs.slides[0], prs.slides[1]
        self.assertEqual(sorted(sh.name for sh in arch_items(sw_slide) if sh.shape_type == 6),
                         [make_ppt.SW_GROUP_ASIS, make_ppt.SW_GROUP_TOBE])
        self.assertFalse(any(sh.has_text_frame and sh.text_frame.text == 'N/A' for sh in sw_slide.shapes))   # AS-IS 견본 N/A 지움
        tbl = next(sh for sh in hw_slide.shapes if sh.has_table).table
        self.assertEqual(tbl.cell(1, 1).text, '')
        groups = {sh.name: sh for sh in arch_items(hw_slide) if sh.shape_type == 6}
        self.assertEqual(sorted(groups), ['HW DB-A/S', 'HW L2', 'HW WEB01/02'])
        self.assertTrue(any(x.shape_type == 9 for x in groups['HW WEB01/02'].shapes))   # 세로 망 선이 그룹 안에
        self.assertGreater(len(groups['HW L2'].shapes), 2)                             # 스위치 그림 + 라벨
        # (2026-12-10) 기존 장비는 AS-IS 줄과 TO-BE 줄 모두에, 신규는 TO-BE 줄에만
        mid = tbl.rows[0].height + tbl.rows[1].height + next(sh for sh in hw_slide.shapes if sh.has_table).top
        tops = lambda n: sorted(sh.top < mid for sh in arch_items(hw_slide) if sh.shape_type == 6 and sh.name == n)  # noqa: E731
        self.assertEqual(tops('HW DB-A/S'), [False, True])   # AS-IS 1 + TO-BE 1
        self.assertEqual(tops('HW WEB01/02'), [False])       # TO-BE만
        # TO-BE 줄에서 서버 순서 = 기존 → 신규
        tobe = sorted((sh.left, sh.name) for sh in arch_items(hw_slide) if sh.shape_type == 6 and sh.top >= mid and sh.name != 'HW L2')
        self.assertEqual([n for _, n in tobe], ['HW DB-A/S', 'HW WEB01/02'])
        # AS-IS 줄은 지금 모습(흰색), TO-BE 줄 신규 = 신규 색
        fills = lambda g: {x.fill.fore_color.rgb for x in g.shapes if x.shape_type == 1 and x.fill.type == 1}  # noqa: E731
        a_db = next(sh for sh in arch_items(hw_slide) if sh.shape_type == 6 and sh.name == 'HW DB-A/S' and sh.top < mid)
        self.assertIn('FFFFFF', {str(c) for c in fills(a_db)})
        self.assertFalse({'CFEEFD', 'D9F2D0'} & {str(c) for c in fills(a_db)})
        self.assertIn('CFEEFD', {str(c) for c in fills(groups['HW WEB01/02'])})
        # SW: TO-BE 칸에 기존 박스(DB-A/S)도 같이 (박스 색은 칠하지 않음)
        sw_g = {sh.name: sh for sh in arch_items(sw_slide) if sh.shape_type == 6}
        tobe_txt = make_ppt._el_text(sw_g[make_ppt.SW_GROUP_TOBE]._element)
        self.assertIn('DB-A/S', tobe_txt)
        self.assertIn('WEB01/02', tobe_txt)
        self.assertNotIn('WEB01/02', make_ppt._el_text(sw_g[make_ppt.SW_GROUP_ASIS]._element))
        self.assertFalse({'E6F4FB', 'E2F5DC'} & {str(x.fill.fore_color.rgb) for x in sw_g[make_ppt.SW_GROUP_TOBE].shapes
                                                 if x.shape_type == 1 and x.fill.type == 1})

    def test_split_pages(self):
        """(추가 1번) AS-IS·TO-BE 한 쪽씩"""
        cid = self.make_case('AMD', self.servers())
        self.json('put', f'/api/reviews/{cid}/diagrams/hw/', {'data': {'split': 'two'}})
        self.json('put', f'/api/reviews/{cid}/diagrams/sw/', {'data': {'split': 'two'}})
        prs, log = self.generate(cid)
        self.assertIn('→ 슬라이드 1, 2 (AS-IS·TO-BE 쪽 나눔)', log)
        self.assertIn('→ 슬라이드 3, 4 (AS-IS·TO-BE 쪽 나눔)', log)
        names = lambda sl: [sh.text_frame.text for sh in sl.shapes if sh.has_text_frame]  # noqa: E731
        self.assertNotIn('[ TO-BE ]', names(prs.slides[0]))
        self.assertNotIn('[ AS-IS ]', names(prs.slides[1]))
        rows = lambda sl: [r.cells[0].text for r in next(sh for sh in sl.shapes if sh.has_table).table.rows]  # noqa: E731
        self.assertEqual(rows(prs.slides[2]), ['구분', 'AS-IS'])
        self.assertEqual(rows(prs.slides[3]), ['구분', 'TO-BE'])

    def test_base_ppt_skip_pages_and_retitle(self):
        """3번: 미리 보기에서 뺀 원본 쪽은 지움 / 4번: 원본에 남는 쪽 제목의 이전 업무명을 바꿈"""
        cid = self.make_case('BATCH+', [server('WEB01')])
        r = self.c.post(f'/api/reviews/{cid}/upload/', {'file': SimpleUploadedFile('old.pptx', _arch_template())},
                        HTTP_X_CSRFTOKEN=self.token)
        case = ReviewCase.objects.get(id=cid)
        if not case.source_ppt:   # 업로드가 심의건 내용을 읽지 못하면 원본만 붙임
            from .services import attach_ppt
            attach_ppt(case, _arch_template(), 'old.pptx')
            case.save()
        from . import ppt_merge
        pages = ppt_merge.source_pages(case.source_ppt.path)
        old = next(p['id'] for p in pages if '이전 제품' in p['title'])
        r = self.json('put', f'/api/reviews/{cid}/source-skip/', {'ids': [old, 99999]})
        self.assertEqual(r.json()['source_skip'], [old])
        prs, log = self.generate(cid)
        self.assertIn('[뺌] 미리 보기에서 뺀 원본 쪽 1개', log)
        texts = [sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame]
        self.assertNotIn('■ 이전 제품 소개', texts)
        self.assertIn('■BATCH+ HW 자원 현황', texts)
        self.assertNotIn('■AEGIS HW 자원 현황', texts)
        prev = self.c.post(f'/api/reviews/{cid}/preview/', HTTP_X_CSRFTOKEN=self.token).json()
        self.assertEqual([p['src_no'] for p in prev['pages'] if p['skipped']], [4])


# ---------------------------------------------------------------------------
# 2026-12-09: PPT 안에 구매 사양 숨겨 넣기(NIC·HBA 살리기) · 심의건 복사 · 비용 표 NIC·HBA 줄(설정)
# ---------------------------------------------------------------------------
class EmbedCopy1209Test(ReviewBase):
    def setUp(self):
        super().setUp()
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('t.pptx', _arch_template())}, HTTP_X_CSRFTOKEN=self.token)
        self.cid = self.json('post', '/api/reviews/', {'title': 'AMD', 'product': 'P'}).json()['id']
        items = [server('DB-A', hba='16Gb FC 2Port', hba_qty=1), server('WEB01'),
                 {'block': 'nw', 'kind': '10G L2 Switch', 'name': 'L2', 'maker': 'DELL', 'model': 'S5224F', 'qty': 1, 'data': {}}]
        self.assertEqual(self.json('put', f'/api/reviews/{self.cid}/items/', {'items': items}).status_code, 200)

    def test_embed_and_fill_on_reimport(self):
        from . import ppt_embed
        r = self.c.post(f'/api/reviews/{self.cid}/generate/', HTTP_X_CSRFTOKEN=self.token)
        out = r.json()['output']
        self.assertIn('[완료] 구매 사양을 PPT 안에 숨겨 넣음', out['log'])
        data = b''.join(self.c.get(f"/api/reviews/outputs/{out['id']}/pptx/").streaming_content)
        hidden = ppt_embed.read(data)
        self.assertEqual(hidden['title'], 'AMD')
        db = next(it for it in hidden['items'] if it['name'] == 'DB-A')
        self.assertEqual(db['data']['nics'], [{'model': '10G 2Port', 'qty': 2}])
        self.assertTrue(db['data']['hbas'])
        Presentation(io.BytesIO(data))   # 넣은 뒤에도 PPT로 열림
        # 다시 넣으면 바꿈 (Custom XML 하나만)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'x.pptx'
            p.write_bytes(data)
            ppt_embed.write(p, ppt_embed.payload('B', []))
            import zipfile
            names = [n for n in zipfile.ZipFile(p).namelist() if n.startswith('customXml/')]
            self.assertEqual(len(names), 1)
            self.assertEqual(ppt_embed.read(p.read_bytes())['title'], 'B')
        # 표로 읽은 서버 줄(NIC·HBA 없음)에 채움 — 이름이 같은 줄만, 이미 있는 값은 그대로
        read = [{'block': 'server', 'name': 'DB-A', 'data': {'nics': [], 'hbas': []}},
                {'block': 'server', 'name': 'WEB01', 'data': {'nics': [{'model': 'X', 'qty': 1}]}},
                {'block': 'server', 'name': 'NEW', 'data': {}}]
        self.assertEqual(ppt_embed.fill_parts(read, hidden), 1)
        self.assertEqual(read[0]['data']['nics'], [{'model': '10G 2Port', 'qty': 2}])
        self.assertEqual(read[1]['data']['nics'], [{'model': 'X', 'qty': 1}])
        self.assertNotIn('nics', read[2]['data'])

    def test_copy_case(self):
        from .models import ReviewDiagram
        items = self.c.get(f'/api/reviews/{self.cid}/items/').json()['items']
        db, l2 = items[0], items[2]
        ReviewDiagram.objects.create(case_id=self.cid, kind='rack', data={'units': {f"{db['id']}#0": {'u': 10}}, 'spec': {'1': {'pdu': 'x'}}})
        ReviewDiagram.objects.create(case_id=self.cid, kind='hw', data={'dorder': [f"dev:{l2['id']}"], 'boxes': {f"dev:{l2['id']}": {'status': '증설'}, 'DB-A': {'status': '해지'}}})
        r = self.json('post', f'/api/reviews/{self.cid}/copy/', {'title': 'AMD 2027'})
        self.assertEqual(r.status_code, 200, r.content)
        n = r.json()
        self.assertEqual((n['title'], n['item_count']), ('AMD 2027', 3))
        new_items = self.c.get(f"/api/reviews/{n['id']}/items/").json()['items']
        self.assertTrue(all(it['origin'] == 'existing' for it in new_items))
        self.assertEqual(new_items[0]['data']['nics'], db['data']['nics'])
        nd, nl2 = new_items[0]['id'], new_items[2]['id']
        rack = ReviewDiagram.objects.get(case_id=n['id'], kind='rack').data
        self.assertEqual(rack, {'units': {f'{nd}#0': {'u': 10}}, 'spec': {'1': {'pdu': 'x'}}})
        hw = ReviewDiagram.objects.get(case_id=n['id'], kind='hw').data
        self.assertEqual(hw, {'dorder': [f'dev:{nl2}'], 'boxes': {f'dev:{nl2}': {'status': '증설'}, 'DB-A': {'status': '해지'}}})
        # 원본은 그대로
        self.assertTrue(all(it['origin'] == 'new' for it in self.c.get(f'/api/reviews/{self.cid}/items/').json()['items']))
        # 기존으로 바꾸지 않기
        n2 = self.json('post', f'/api/reviews/{self.cid}/copy/', {'title': 'X', 'as_existing': False}).json()
        self.assertTrue(all(it['origin'] == 'new' for it in self.c.get(f"/api/reviews/{n2['id']}/items/").json()['items']))

    def test_cost_nic_hba_rows_option(self):
        items = self.c.get(f'/api/reviews/{self.cid}/items/').json()['items']
        wb = spec.build_workbook('AMD', items, spec.Master())
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        prods = lambda: [r['cells'][3] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 3]  # noqa: E731
        self.assertFalse(any(p.endswith(('- NIC', '- HBA')) for p in prods()))
        old = make_ppt.COST_NIC_HBA
        make_ppt.COST_NIC_HBA = True
        try:
            p = prods()
        finally:
            make_ppt.COST_NIC_HBA = old
        self.assertIn('R660 - NIC', p)
        self.assertIn('R660 - HBA', p)

    def test_existing_items_from_hidden(self):
        from . import ppt_embed
        hidden = {'items': [{'block': 'server', 'name': 'OLD-A', 'model': 'R660', 'origin': 'existing', 'data': {'nics': [{'model': 'N', 'qty': 2}]}},
                            {'block': 'server', 'name': 'GONE', 'model': 'R660', 'origin': 'existing', 'data': {}},
                            {'block': 'server', 'name': 'MISS', 'model': 'R760', 'origin': 'existing', 'data': {}}]}
        items = [{'block': 'storage', 'name': 'OLD-A', 'origin': 'existing', 'data': {}}]
        self.assertEqual(ppt_embed.add_existing(items, hidden, {'OLDA', 'MISS'}), 2)
        self.assertEqual([(it['block'], it['name'], it['model']) for it in items], [('server', 'OLD-A', 'R660'), ('server', 'MISS', 'R760')])
        self.assertEqual(items[0]['data']['nics'], [{'model': 'N', 'qty': 2}])

    def test_extra_original_arch_page_removed(self):
        """원본(바탕 PPT)에 SW 구성도 쪽이 더 있으면 이전 문서 견본으로 보고 지움"""
        from . import ppt_merge
        orig = Presentation(io.BytesIO(_arch_template()))
        make_ppt.duplicate_slide(orig, orig.slides[0], 0)
        gen = Presentation(io.BytesIO(_arch_template()))
        log = []
        ppt_merge.merge_arch(orig, gen, 'SW구성도', {1}, log)
        self.assertEqual(sum(1 for s in orig.slides if ppt_merge.is_sw_arch(s)), 1)
        self.assertTrue(any(l.startswith('[뺌] SW 구성도') for l in log), log)

    def test_own_sw_blank_qty_kept(self):
        """자사SW 줄은 수량을 비워도 SW 자원 현황·비용·과제 개요에 들어가고 수량 칸만 빈칸 (영업에서 작성).
        다른 License는 수량이 없으면 '수량 없음' 표시"""
        items = [{'block': 'license', 'kind': '자사SW', 'maker': '미래로시스템', 'model': 'BATCH+', 'qty': None, 'data': {}},
                 {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': None, 'data': {}}]
        rows = spec.compute(items)['rows']
        self.assertEqual((rows[0]['qty'], rows[0]['qty_blank_ok'], rows[0]['qty_missing']), (None, True, False))
        self.assertEqual((rows[1]['qty'], rows[1]['qty_missing']), (None, True))
        wb = spec.build_workbook('BATCH+', items, spec.Master())
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual([(c[2], c[10], c[11]) for c in sw], [('BATCH+', '', '')])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 3]
        self.assertIn(('BATCH+', ''), [(c[3], c[5]) for c in cost])
        self.assertIn(['S/W', 'BATCH+', ''], [r['cells'] for b in make_ppt.build_추진내용(sh)[0] for r in b])
        # 수량을 넣으면 그대로
        items[0]['qty'] = 3
        sh = make_ppt.Sheet(spec.build_workbook('BATCH+', items, spec.Master())[make_ppt.SRC_SHEET])
        self.assertEqual([r['cells'][10] for b in make_ppt.build_SW(sh)[0] for r in b], ['3'])


class SwKindMirero1215Test(ReviewBase):
    """License 유형 '자사SW' → 'SW' 통일, 미래로 제조사 표기 → '미래로시스템' (2026-12-15)"""

    def test_mirero_names(self):
        for m in ['미래로', '미래로시스템', '(주)미래로시스템', '㈜ 미래로 시스템', '주식회사 미래로시스템', 'mirero', 'MIRERO', 'Mirero System']:
            self.assertTrue(spec.is_mirero(m), m)
        for m in ['', 'RedHat', '미래', 'MicroSoft']:
            self.assertFalse(spec.is_mirero(m), m)

    def test_save_normalizes_kind_and_maker(self):
        """화면·API로 저장하면 예전 '자사SW'·'미래로'도 'SW'·'미래로시스템'으로 저장"""
        case = ReviewCase.objects.create(title='DAMS')
        r = self.json('put', f'/api/reviews/{case.id}/items/', {'items': [
            {'block': 'license', 'kind': '자사SW', 'maker': '미래로', 'model': 'DAMS', 'qty': 1, 'data': {}},
            {'block': 'license', 'kind': 'SW', 'maker': 'mirero', 'model': 'BATCH+', 'qty': None, 'data': {}},
            {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': 1, 'data': {}}]})
        self.assertEqual(r.status_code, 200, r.content)
        got = list(SpecItem.objects.filter(case=case).order_by('order', 'id').values_list('kind', 'maker'))
        self.assertEqual(got, [('SW', '미래로시스템'), ('SW', '미래로시스템'), ('OS', 'RedHat')])
        rows = self.c.get(f'/api/reviews/{case.id}/items/').json()['calc']['rows']
        self.assertTrue(rows[1]['qty_blank_ok'])           # 자사 SW 수량 빈칸 허용은 제조사로 판단
        self.assertFalse(rows[2].get('qty_blank_ok'))

    def test_own_sw_by_maker_blank_qty(self):
        """유형 SW + 제조사 미래로시스템 = 수량 빈칸 허용. 다른 회사 SW는 '수량 없음'"""
        items = [{'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'BATCH+', 'qty': None, 'data': {}},
                 {'block': 'license', 'kind': 'SW', 'maker': 'Veeam', 'model': 'Backup', 'qty': None, 'data': {}}]
        rows = spec.compute(items)['rows']
        self.assertEqual((rows[0]['qty_blank_ok'], rows[0]['qty_missing']), (True, False))
        self.assertEqual((rows[1]['qty_blank_ok'], rows[1]['qty_missing']), (False, True))
        sh = make_ppt.Sheet(spec.build_workbook('BATCH+', items, spec.Master())[make_ppt.SRC_SHEET])
        self.assertEqual([(r['cells'][2], r['cells'][10]) for b in make_ppt.build_SW(sh)[0] for r in b], [('BATCH+', '')])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(sh.ws.parent))[0] for r in b if len(r['cells']) > 3]
        self.assertIn(('BATCH+', ''), [(c[3], c[5]) for c in cost])

    def test_ppt_import_mirero_maker(self):
        """PPT 제조사 '미래로'·'(주)미래로시스템'·'mirero' → 유형 SW, 제조사 미래로시스템, 제품 목록과 맞춤"""
        MasterList.objects.filter(name='SW_미래로시스템').update(values=['DAMS', 'BATCH+'])
        MasterList.objects.create(name='DAMS_ver', values=['3.0'])
        ppt = make_cost_ppt([
            ['SW', 'License', '미래로', 'DAMS', '3.0', '1', '', '', 'Q430-200001', 'N/A', '', ''],
            ['', 'License', '(주)미래로시스템', 'BATCH+', '-', '1', '', '', 'Q430-200002', 'N/A', '', ''],
            ['', 'License', 'mirero', 'RED+', '-', '1', '', '', '', 'N/A', '', '']])
        f = SimpleUploadedFile('DAMS.pptx', ppt, content_type=PPTX)
        r = self.c.post('/api/reviews/', {'file': f, 'title': 'DAMS'}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 201, r.content)
        lic = list(SpecItem.objects.filter(case_id=r.json()['id'], block='license').order_by('order', 'id')
                   .values_list('kind', 'maker', 'model'))
        self.assertEqual(lic, [('SW', '미래로시스템', 'DAMS'), ('SW', '미래로시스템', 'BATCH+'), ('SW', '미래로시스템', 'RED+')])
        warns = r.json()['import_warnings']
        self.assertFalse(any('제조사' in w and '미래로' in w for w in warns), warns)   # 제조사는 목록과 맞음
        self.assertTrue(any('RED+' in w for w in warns), warns)                          # 목록에 없는 제품은 알려 줌
        # PPT 비용 표 CIS로 자동 등록된 자사 품목은 분류 '미래로'
        self.assertEqual(PartCode.objects.get(cis_code='Q430-200002').category, 'mirero')


class Page1Title1209Test(TestCase):
    def test_head_title_and_no_duplicate_sw_row(self):
        """1쪽 소제목 '▣ 제품 – 업무명기능'을 바꾸고, 업무명과 같은 S/W 줄이 있으면 업무명 줄은 넣지 않음"""
        from pptx.util import Inches
        prs = Presentation()
        tb = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(Inches(0.3), Inches(0.3), Inches(6), Inches(0.4))
        p = tb.text_frame.paragraphs[0]
        for t in ['▣ ', 'AMADEUS', ' ', '– ', 'AMADEUS 가상화', '기능']:
            p.add_run().text = t
        tb2 = prs.slides[0].shapes.add_textbox(Inches(0.3), Inches(1), Inches(6), Inches(0.4))
        tb2.text_frame.text = '▣ 과제 내용'
        log = []
        make_ppt.retitle_head(prs, 'BATCH', 'BATCH+', log)
        self.assertEqual(tb.text_frame.text, '▣ BATCH – BATCH+기능')
        self.assertEqual(tb2.text_frame.text, '▣ 과제 내용')
        self.assertEqual(log, ["[완료] 과제 소제목 → 'BATCH' – 'BATCH+' (1곳)"])
        items = [{'block': 'license', 'kind': '자사SW', 'maker': '미래로시스템', 'model': 'BATCH+', 'qty': None, 'data': {}}]
        wb = spec.build_workbook('BATCH+', items, spec.Master(), product='BATCH')
        self.assertEqual(wb.properties.subject, 'BATCH')
        rows = [r['cells'] for b in make_ppt.build_추진내용(make_ppt.Sheet(wb[make_ppt.SRC_SHEET]))[0] for r in b]
        self.assertEqual(rows, [['S/W', 'BATCH+', '']])

    def test_summary_and_todo_marks(self):
        """추진 배경·추진 내용 노란 칸, 직접 고칠 곳 노란색 (빈 단가·금액·CIS, 내용 없는 '추진 사유')"""
        from pptx.util import Inches
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        tf = sl.shapes.add_textbox(Inches(0.3), Inches(0.3), Inches(6), Inches(2)).text_frame
        tf.text = '    - 추진 배경 : 화성·평택 Data 가상화 HW 신규 납품'
        for t in ('    - 추진 사유', ' 2. 추진 내용', '    - Data 가상화 1Set Setup'):
            tf.add_paragraph().add_run().text = t
        log = []
        make_ppt.fill_summary(prs, 'P4M BATCH+ S/W 신규 도입', 'BATCH+ 1Set Setup', log)
        self.assertEqual([p.text for p in tf.paragraphs], ['    - 추진 배경 : P4M BATCH+ S/W 신규 도입', '    - 추진 사유',
                                                           ' 2. 추진 내용', '    - BATCH+ 1Set Setup'])
        t = sl.shapes.add_table(3, 12, Inches(0.3), Inches(3), Inches(9), Inches(1)).table
        for c, h in enumerate(['구분', '항목', '제조사명', '제품명', '사양', '수량', '단가(원)', '금액(원)', 'CIS CODE', '장비 표준 여부', '예가확인 방식', '내역']):
            t.cell(0, c).text = h
        for c, v in enumerate(['SW', '자사 SW', '미래로시스템', 'BATCH+', '', '', '', '1,000', '확인필요', '', '', '']):
            t.cell(1, c).text = v
        t.cell(2, 0).text = 'SW 소계'
        log = []
        make_ppt.mark_todo(prs, log)
        self.assertEqual(log, ['[표시] 직접 고칠 곳 노란색: 표 칸 4개, 글 1줄'])   # 단가·CIS·표준 여부·예가확인 (금액은 있음)
        self.assertEqual(str(t.cell(1, 6).fill.fore_color.rgb), 'FFFF00')
        self.assertIsNone(t.cell(1, 7)._tc.tcPr.find(qn('a:solidFill')) if t.cell(1, 7)._tc.tcPr is not None else None)
        self.assertIn('a:highlight', tf.paragraphs[1].runs[0]._r.xml.replace('<a:highlight', 'a:highlight'))


class Expand1209Test(TestCase):
    """기존 스토리지 디스크 증설 + 증설 빨간 글씨 (화면·엑셀·PPT, 2026-12-09)"""
    def items(self):
        return [{'block': 'storage', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1, 'origin': 'existing',
                 'data': {'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 7, 'ratio': 0.8},
                                    {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 13, 'ratio': 0.8},
                                    {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 8, 'ratio': 0.8, 'add': True}]}},
                {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': 4, 'origin': 'existing',
                 'data': {'version': '9.5', 'edition': 'Enterprise'}}]

    def test_calc_excel_ppt(self):
        items = self.items()
        rows = spec.compute(items)['rows']
        self.assertEqual(rows[0]['origin'], 'mixed')
        self.assertEqual([d['add'] for d in rows[0]['disks']], [False, False, True])
        # 신규 스토리지면 '증설' 표시 없음
        new = [dict(items[0], origin='new')]
        self.assertEqual(spec.compute(new)['rows'][0]['origin'], 'new')
        wb = spec.build_workbook('ADMS', items, spec.Master())
        ws = wb[make_ppt.SRC_SHEET]
        r0 = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'ADMS-Unity')
        self.assertEqual(ws[f'{spec.ORIGIN_COL}{r0}'].value, '변경(증설)')
        self.assertEqual(str(ws[f'{spec.ORIGIN_COL}{r0}'].font.color.rgb)[-6:], 'FF0000')
        self.assertEqual([ws[f'{spec.DISK_ADD_COL}{r0 + i}'].value for i in range(3)], [None, None, '증설'])
        self.assertEqual(str(ws[f'K{r0 + 2}'].font.color.rgb)[-6:], 'FF0000')
        self.assertNotEqual(str(ws[f'K{r0 + 1}'].font.color.rgb if ws[f'K{r0 + 1}'].font.color else '')[-6:], 'FF0000')
        sh = make_ppt.Sheet(ws)
        hw = [r for b in make_ppt.build_HW(sh, make_ppt.CpuDB(wb))[0] for r in b]
        self.assertEqual(hw[0]['cells'][0], '변경(증설)')
        self.assertEqual(hw[0]['cells'][6:], ['1', '-', '증설', '1'])
        # (2026-12-11) 같은 종류·크기(기존 SATA 6TB 13 + 증설 8)는 한 줄 '6TB * 13 + 6TB * 8 (증설)', 그 줄이 빨강
        self.assertTrue(hw[0]['cells'][4].split('\n')[1].startswith('6TB * 13 + 6TB * 8 (증설)'))
        self.assertEqual(len(hw[0]['cells'][4].split('\n')), 2)
        self.assertEqual((hw[0]['red'], hw[0]['red_lines']), ({0, 8}, {4: {1}}))
        plan = [r['cells'] for b in make_ppt.build_추진내용(sh)[0] for r in b]
        self.assertIn(['H/W', 'Storage 증설(DISK)', '1ea'], plan)
        cost = [r for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 3]
        sto = [r['cells'][3] for r in cost if r['cells'][1] == 'ADMS-Unity']
        self.assertEqual(sto, ['Disk (증설)'])   # 본체·워런티 없이 증설 디스크만
        self.assertTrue(all(r['red'] for r in cost if r['cells'][1] == 'ADMS-Unity'))
        plan = [r for b in make_ppt.build_추진내용(sh)[0] for r in b]
        self.assertIn(['H/W', 'Storage 증설(DISK)', '1ea'], [r['cells'] for r in plan])   # (2026-12-11) 무엇을 증설했는지
        self.assertNotIn('Storage', [r['cells'][1] for r in plan])

    def test_ppt_red_runs(self):
        from lxml import etree
        from pptx.util import Inches
        prs = Presentation()
        t = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_table(2, 3, Inches(0.3), Inches(0.3), Inches(6), Inches(1))
        for c, h in enumerate(['a', 'b', 'c']):
            t.table.cell(0, c).text = h
            t.table.cell(1, c).text = 'x'
        make_ppt.fill_table(t, [make_ppt.R(['변경(증설)', 'L1\nL2', 'q'], red=(0,), red_lines={1: {1}})], {})
        xml = lambda c: t.table.cell(1, c)._tc.xml  # noqa: E731
        self.assertIn('FF0000', xml(0))
        ps = list(t.table.cell(1, 1)._tc.iter(qn('a:p')))
        self.assertNotIn('FF0000', etree.tostring(ps[0]).decode())
        self.assertIn('FF0000', etree.tostring(ps[1]).decode())
        self.assertNotIn('FF0000', xml(2))

    def test_disk_add_kept_on_save(self):
        from .services import _clean_data as clean_data
        d = clean_data('storage', {'disks': [{'type': 'SATA', 'add': True}, {'type': 'SSD', 'add': 'yes'}]})
        self.assertEqual([x.get('add') for x in d['disks']], [True, None])

    def test_server_growth_and_dae(self):
        """기존 서버 부품 증설(메모리·디스크·NIC·HBA·GPU), 스토리지 줄 안 DAE 증설"""
        srv = server('DB-A')
        srv['origin'] = 'existing'
        srv['data']['mem_add'] = 4
        srv['data']['disks'] = [{'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 2},
                                {'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 2, 'add': True}]
        srv['data']['hbas'] = [{'model': '16Gb FC 2Port', 'qty': 1, 'add': True}]
        sto = self.items()[0]
        sto['data']['disks'].append({'type': 'DAE 25SFF', 'count': 1, 'dae': True, 'add': True})
        items = [srv, sto]
        from .services import _clean_data
        cleaned = _clean_data('server', srv['data'])
        self.assertEqual([p.get('add') for p in cleaned['disks']], [None, True])
        self.assertEqual((cleaned['mem_add'], cleaned['hbas'][0].get('add')), (4, True))
        self.assertTrue(_clean_data('storage', sto['data'])['disks'][-1]['dae'])
        rows = spec.compute(items)['rows']
        self.assertEqual((rows[0]['origin'], rows[1]['origin']), ('mixed', 'mixed'))
        self.assertIsNone(spec.server_grow(dict(srv, origin='new')))
        wb = spec.build_workbook('X', items, spec.Master())
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        hw = {r['cells'][3]: r for b in make_ppt.build_HW(sh, make_ppt.CpuDB(wb))[0] for r in b}
        db = hw['DB-A']
        self.assertEqual(db['cells'][0], '변경(증설)')
        self.assertIn('\n증설: ', db['cells'][4])
        grown = db['cells'][4].split('\n')[1]
        self.assertIn('NVMe 3.2TB * 2', grown)
        self.assertIn('16Gb FC 2Port * 1', grown)
        self.assertIn('* 4', grown)   # 메모리 4개
        self.assertEqual(db['red_lines'], {4: {1}})
        self.assertIn('DAE 25SFF * 1 (증설)', hw['ADMS-Unity']['cells'][4])
        cost = [r['cells'] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 3]
        dbc = [c[3] for c in cost if c[1] == 'DB-A']
        self.assertTrue(dbc and all(x.endswith('(증설)') for x in dbc), dbc)
        self.assertFalse(any('Mainboard' in x or 'Service' in x or 'CPU' in x for x in dbc))
        self.assertIn('R660 - HBA (증설)', dbc)
        self.assertIn(('DAE (증설)', 'DAE 25SFF'), [(c[3], c[4]) for c in cost if c[1] == 'ADMS-Unity'])
        plan = [r['cells'][1] for b in make_ppt.build_추진내용(sh)[0] for r in b]
        self.assertIn('Server 증설', plan)


class PreviewTextOutline1209Test(TestCase):
    """미리 보기 PDF: 투명 글자 윤곽선(alpha 0)을 지워 서버 LibreOffice에서 글이 사라지지 않게 (2026-12-09)"""

    def test_strip_clear_outline(self):
        import tempfile
        from pptx import Presentation
        from pptx.util import Inches
        from lxml import etree
        from .services import strip_clear_text_outline, _A
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[6])
        tb = sl.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1))
        tb.text_frame.text = 'ADMS'
        tb2 = sl.shapes.add_textbox(Inches(1), Inches(3), Inches(3), Inches(1))
        tb2.text_frame.text = 'keep'
        ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        clear = etree.fromstring(f'<a:ln {ns}><a:solidFill><a:srgbClr val="5B9BD5"><a:alpha val="0"/></a:srgbClr></a:solidFill></a:ln>')
        solid = etree.fromstring(f'<a:ln {ns}><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln>')
        tb.text_frame.paragraphs[0].runs[0].font._rPr.append(clear)
        tb2.text_frame.paragraphs[0].runs[0].font._rPr.append(solid)
        with tempfile.TemporaryDirectory() as d:
            p = f'{d}/t.pptx'
            prs.save(p)
            self.assertEqual(strip_clear_text_outline(p), 1)
            s = Presentation(p).slides[0]
            runs = [sh.text_frame.paragraphs[0].runs[0] for sh in s.shapes]
            self.assertEqual([r.text for r in runs], ['ADMS', 'keep'])
            self.assertIsNone(runs[0]._r.find(_A + 'rPr/' + _A + 'ln'))
            self.assertIsNotNone(runs[1]._r.find(_A + 'rPr/' + _A + 'ln'))   # 보이는 윤곽선은 그대로


class SofficePath1209Test(TestCase):
    """공식 RPM 최신판(/opt/libreoffice<버전>)을 dnf 판보다 먼저 쓴다"""

    def test_prefers_newest_opt(self):
        from unittest import mock
        from . import services
        files = ['/opt/libreoffice7.6/program/soffice', '/opt/libreoffice26.2/program/soffice',
                 '/opt/libreoffice25.8/program/soffice']
        with mock.patch.dict('os.environ', {'ITAM_SOFFICE': ''}), \
                mock.patch('glob.glob', return_value=files), mock.patch('os.path.isfile', return_value=True):
            self.assertEqual(services.soffice_path(), '/opt/libreoffice26.2/program/soffice')
        with mock.patch.dict('os.environ', {'ITAM_SOFFICE': '/x/soffice'}), mock.patch('os.path.isfile', return_value=True):
            self.assertEqual(services.soffice_path(), '/x/soffice')
        with mock.patch.dict('os.environ', {'ITAM_SOFFICE': ''}), mock.patch('glob.glob', return_value=[]), \
                mock.patch('shutil.which', side_effect=lambda n: '/usr/bin/soffice' if n == 'soffice' else None):
            self.assertEqual(services.soffice_path(), '/usr/bin/soffice')


class SubheadFormat1210Test(TestCase):
    """PPT 소제목 모양 (2026-12-10): 소제목 굵게, 수량 산정 근거 EOS 줄 중복·굵기, LAN/IP 소제목 왼쪽 정렬"""

    def test_bold_subheads(self):
        from pptx import Presentation
        from pptx.util import Inches
        from .engine import make_ppt
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[6])

        def box(parts):
            tb = sl.shapes.add_textbox(Inches(0.5), Inches(1), Inches(6), Inches(0.4))
            p = tb.text_frame.paragraphs[0]
            for t, b in parts:
                r = p.add_run()
                r.text = t
                r.font.bold = b
            return p
        heads = [box([('▣ ', False), ('과제 내용', False)]),
                 box([('■ ', True), ('ADMS27 ', None), ('HW ', True), ('자원 현황', True)]),
                 box([('■ ', None), ('ADMS27 SW ', None), ('자원 현황', None)]),
                 box([('■ ADMS27 : 증설', None)]),
                 box([('■ Infra 신청 정보', None)])]
        cost = box([('■비용 ', True), ('000', None), ('원', True)])          # 값이 섞인 줄은 그대로
        body = box([('  - 서버 : 2ea', False)])
        log = []
        self.assertEqual(make_ppt.bold_subheads(prs, log), 5)
        for p in heads:
            self.assertTrue(all(r.font.bold for r in p.runs), p.runs[0].text)
        self.assertEqual([r.font.bold for r in cost.runs], [True, None, True])
        self.assertFalse(body.runs[0].font.bold)
        self.assertEqual(make_ppt.bold_subheads(prs, log), 0)               # 이미 굵으면 다시 세지 않음

    def test_qty_eos_once_and_thin(self):
        from pptx import Presentation
        from pptx.util import Inches
        from .engine import make_ppt
        items = aegis_items()
        wb = spec.build_workbook('AMADEUS', items, spec.Master(), rack_data={}, product='AMD')
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        prs = Presentation()
        sl = prs.slides.add_slide(prs.slide_layouts[5])
        sl.shapes.title.text = 'Ⅱ. 추진 계획 – 3. 자원 현황 (HW, NW)'
        sl.shapes.add_textbox(Inches(0.5), Inches(5), Inches(8), Inches(1)).text_frame.text = '■ 수량 산정 근거 (AEGIS)'
        sl.shapes.add_textbox(Inches(0.5), Inches(6.5), Inches(2), Inches(0.3)).text_frame.text = '※ 서버 EOS, EOSL 미정'
        sl.shapes.add_textbox(Inches(2.5), Inches(6.6), Inches(2), Inches(0.3)).text_frame.text = 'EOS, EOSL 계획 표기'
        log = []
        make_ppt.fill_qty_basis(prs, wb, sh, make_ppt.CpuDB(wb), log, 'AMADEUS')
        texts = [s.text_frame.text for s in sl.shapes if s.has_text_frame]
        self.assertNotIn('※ 서버 EOS, EOSL 미정', texts)                    # 겹치던 템플릿 글상자 지움
        self.assertIn('EOS, EOSL 계획 표기', texts)                           # 검토 메모는 그대로
        self.assertEqual(sum(t.count('EOSL 미정') for t in texts), 1)
        tgt = next(s for s in sl.shapes if s.has_text_frame and '수량 산정 근거' in s.text_frame.text)
        eos = next(p for p in tgt.text_frame.paragraphs if 'EOSL 미정' in ''.join(r.text for r in p.runs))
        self.assertFalse(any(r.font.bold for r in eos.runs))                  # 설명 줄은 가는 글씨
        self.assertTrue(tgt.text_frame.paragraphs[0].runs[0].font.bold)

    def test_lanip_subhead_left_bold(self):
        from pptx import Presentation
        from pptx.enum.text import PP_ALIGN
        from .engine import make_ppt
        prs = Presentation()
        prs.slide_width, prs.slide_height = 12192000, 6858000
        sl = prs.slides.add_slide(prs.slide_layouts[5])
        sl.shapes.title.text_frame.text = '[별첨] AEGIS LAN/IP 필요 사항'
        wb = spec.build_workbook('AMADEUS', aegis_items(), spec.Master(), rack_data={}, product='AMD')
        make_ppt.fill_lanip(prs, wb, [], 'AMADEUS')
        sub = next(s for s in sl.shapes if s.has_text_frame and s.text_frame.text == '■ Infra 신청 정보')
        p = sub.text_frame.paragraphs[0]
        self.assertEqual(p.alignment, PP_ALIGN.LEFT)
        self.assertTrue(p.runs[0].font.bold)
        self.assertEqual(p.runs[0].font.size.pt, 16)
        self.assertTrue(sub.text_frame.word_wrap)
        self.assertLess(sub.left, prs.slide_width * 0.06)


class StorageUsable1210Test(TestCase):
    """HW 구성도 스토리지 라벨: 모델 아래 usable. 모르면 '(Usable ooTB)', 화면에서 입력 (2026-12-10)"""
    def st(self, disks, **kw):
        return {'id': 1, 'block': 'storage', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1,
                'data': {'disks': disks}, **kw}

    def dev(self, items, data=None):
        from . import hwarch
        return next(d for d in hwarch.layout(items, data)['devices'] if d['kind'] == 'storage')

    def test_auto_and_blank(self):
        from . import hwarch
        # 단위가 섞이면 TB로 합: 800GB*(7-2)*0.5 = 2000GB = 2TB, 6TB*(12-2)*0.8 = 48TB → 50TB
        self.assertEqual(self.dev([dict(x, id=i) for i, x in enumerate(SAMPLE_ITEMS)])['usable'], '50TB')
        self.assertEqual(self.dev([self.st([{'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 12, 'ratio': 0.8}])])['usable'], '48TB')
        # 디스크 정보가 없거나 가용율을 모르면 빈 값 → 줄은 ooTB
        for disks in ([], [{'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 12}]):
            d = self.dev([self.st(disks)])
            self.assertEqual(d['usable'], '')
            self.assertEqual(hwarch.usable_line(d['usable']), '(Usable ooTB)')
        self.assertEqual(hwarch.usable_line('32.3'), '(Usable 32.3TB)')
        self.assertEqual(hwarch.usable_line('500 GB'), '(Usable 500GB)')

    def test_edit_sheet_and_ppt(self):
        from openpyxl import Workbook
        from pptx import Presentation as P
        from . import hwarch
        items = [self.st([]), dict(server('DB-A'), id=2)]
        # 입력값 저장: 자동값과 같으면 버리고, 스토리지가 아닌 장비의 usable은 버림
        clean = hwarch.clean_data({'boxes': {'dev:1': {'usable': '40TB'}, 'DB-A': {'usable': '1'}}}, items)
        self.assertEqual(clean, {'boxes': {'dev:1': {'usable': '40TB'}}})
        self.assertEqual(hwarch.clean_data({'boxes': {'dev:1': {'usable': ''}}}, items), {})
        for data, want in ((None, '(Usable ooTB)'), (clean, '(Usable 40TB)')):
            ws = Workbook().active
            hwarch.write_sheet(ws, hwarch.layout(items, data))
            row = next(r for r in ws.iter_rows(values_only=True) if r[0] == 'DEV')
            self.assertEqual(row[2:4], ('DELL Unity380H', want))
            # 엔진이 라벨 끝 줄에 그림
            wb = Workbook()
            hwarch.write_sheet(wb.create_sheet(hwarch.SHEET), hwarch.layout(items, data))
            prs = P(io.BytesIO(_arch_template()))
            make_ppt.fill_hw_config(prs, make_ppt.read_hw_config(wb), [])
            self.assertIn(want, make_ppt._el_text(prs.slides[1].shapes._spTree))


class RackExisting1210Test(TestCase):
    """랙 실장도·LAN/IP 별첨(Infra 신청 정보)에 기존 장비도 넣고 기존 + 신규 합계 (2026-12-10)"""
    def items(self):
        old = lambda i, n, **kw: dict(server(n, nics=[{'model': '10G 2Port', 'qty': 2}]), id=i, origin='existing', **kw)  # noqa: E731
        return [old(1, 'MANL-ADMS-DB'), old(2, 'MANL-ADMS-SVC'),
                dict(old(3, 'MANL-ADMS-CTR'), model='DL20 Gen11'),
                {'id': 4, 'block': 'storage', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1,
                 'origin': 'existing', 'data': {}},
                {'id': 5, 'block': 'nw', 'kind': '25G L2 Switch', 'name': 'L2', 'maker': 'DELL', 'model': 'S5224F', 'qty': 1,
                 'origin': 'existing', 'data': {}},
                dict(server('MANL-ADMS-DB-S', nics=[{'model': '10G 2Port', 'qty': 2}]), id=6),
                dict(server('MANL-ADMS-SVC-S', nics=[{'model': '10G 2Port', 'qty': 2}]), id=7)]

    def test_layout_and_ppt(self):
        from openpyxl import Workbook
        from pptx import Presentation as P
        from . import rack
        items = self.items()
        lay = rack.layout(items, {}, 'ADMS27')
        hosts = {d['host']: d for d in lay['devices']}
        self.assertEqual(set(hosts), {'MANL-ADMS-DB', 'MANL-ADMS-SVC', 'MANL-ADMS-CTR', 'ADMS-Unity', 'L2',
                                      'MANL-ADMS-DB-S', 'MANL-ADMS-SVC-S'})
        self.assertTrue(all(hosts[h]['u'] for h in hosts))                      # 모두 랙에 놓임
        self.assertTrue(hosts['MANL-ADMS-DB']['existing'])
        # 기존 장비가 먼저 (스토리지 U1-2, 기존 서버 U3·U4), 신규 서버는 그 위 U5·U6
        self.assertEqual([hosts[h]['u'] for h in ('ADMS-Unity', 'MANL-ADMS-DB', 'MANL-ADMS-SVC', 'MANL-ADMS-DB-S', 'MANL-ADMS-SVC-S')],
                         [1, 3, 4, 5, 6])
        self.assertFalse(hosts['MANL-ADMS-DB-S']['existing'])
        self.assertEqual(lay['totals']['lan'], 2 * 4 + 1)                       # 서버 4대 2회선 + CTR 1회선
        wb = Workbook()
        rack.write_sheet(wb.create_sheet(make_ppt.RACK_SHEET), lay)
        racks, _ = make_ppt.read_rack(wb)
        self.assertEqual(sum(d['existing'] for d in racks[0]['devs']), 5)
        prs = P()
        log = []
        make_ppt.fill_rack(prs, wb, log, 'ADMS27')
        text_ = ''.join(make_ppt._el_text(s.shapes._spTree) for s in prs.slides)
        self.assertIn('MANL-ADMS-DB', text_.replace('MANL-ADMS-DB-S', ''))
        prs2 = P()
        make_ppt.fill_lanip(prs2, wb, log, 'ADMS27')
        lan_txt = ''.join(make_ppt._el_text(s.shapes._spTree) for s in prs2.slides)
        for h in ('MANL-ADMS-DB-S', 'MANL-ADMS-SVC-S', 'MANL-ADMS-CTR'):
            self.assertIn(h, lan_txt)
        self.assertIn('MANL-ADMS-SVC', lan_txt.replace('MANL-ADMS-SVC-S', ''))   # 기존 서버도 표에
        self.assertTrue(any(x.startswith('[완료] LAN/IP 필요 사항: LAN 9 · P.IP 5') for x in log), log)   # 기존 4 + 신규 4 + CTR 1


class HwPair1210Test(TestCase):
    """HW 구성도: 기존 'X' + 신규 'X-S' 같은 용도·같은 사양 → TO-BE 한 박스 'X-A/S' (2026-12-10)"""
    def items(self, svc_mem='DDR5 32'):
        nic = [{'model': '10G 2Port', 'qty': 2}]
        old = lambda i, n, **kw: dict(server(n, nics=nic, **kw), id=i, origin='existing')  # noqa: E731
        return [old(1, 'MANL-ADMS-DB'), old(2, 'MANL-ADMS-SVC'), old(3, 'MANL-ADMS-CTR'),
                dict(server('MANL-ADMS-DB-S', nics=nic), id=6), dict(server('MANL-ADMS-SVC-S', nics=nic, mem=svc_mem), id=7),
                dict(server('MANL-ADMS-NEW', nics=nic), id=8)]

    def test_merge_and_side_by_side(self):
        from . import hwarch
        lay = hwarch.layout(self.items(svc_mem='DDR5 64'))
        by = {b['title']: b for b in lay['boxes']}
        self.assertEqual((by['MANL-ADMS-DB-S']['pair_with'], by['MANL-ADMS-DB-S']['pair']), ('MANL-ADMS-DB', True))
        self.assertEqual((by['MANL-ADMS-SVC-S']['pair_with'], by['MANL-ADMS-SVC-S']['pair']), ('MANL-ADMS-SVC', False))   # 사양 다름
        self.assertNotIn('pair_with', by['MANL-ADMS-NEW'])
        t = hwarch.tobe_servers(lay['boxes'])
        self.assertEqual([(b['title'], b['qty'], b['status']) for b in t],
                         [('MANL-ADMS-DB-A/S', 2, '증설'), ('MANL-ADMS-SVC', 1, '투자없음'), ('MANL-ADMS-SVC-S', 1, '신규'),
                          ('MANL-ADMS-CTR', 1, '투자없음'), ('MANL-ADMS-NEW', 1, '신규')])
        # 합침 끄기 → 기존 바로 옆
        clean = hwarch.clean_data({'boxes': {'MANL-ADMS-DB-S': {'pair': False}}}, self.items(svc_mem='DDR5 64'))
        self.assertEqual(clean, {'boxes': {'MANL-ADMS-DB-S': {'pair': False}}})
        t = hwarch.tobe_servers(hwarch.layout(self.items(svc_mem='DDR5 64'), clean)['boxes'])
        self.assertEqual([b['title'] for b in t][:2], ['MANL-ADMS-DB', 'MANL-ADMS-DB-S'])

    def test_sheet_and_ppt(self):
        from openpyxl import Workbook
        from pptx import Presentation as P
        from . import hwarch
        wb = Workbook()
        hwarch.write_sheet(wb.create_sheet(hwarch.SHEET), hwarch.layout(self.items()))
        cfg = make_ppt.read_hw_config(wb)
        self.assertEqual(cfg['opts']['tobe'], 'full')
        self.assertEqual([s['title'] for s in cfg['servers'] if s['asis']], ['MANL-ADMS-DB', 'MANL-ADMS-SVC', 'MANL-ADMS-CTR'])
        self.assertEqual([(s['title'], s['qty']) for s in cfg['servers'] if not s['asis']],
                         [('MANL-ADMS-DB-A/S', 2), ('MANL-ADMS-SVC-A/S', 2), ('MANL-ADMS-CTR', 1), ('MANL-ADMS-NEW', 1)])
        prs = P(io.BytesIO(_arch_template()))
        log = []
        make_ppt.fill_hw_config(prs, cfg, log)
        sl = prs.slides[1]
        # (2026-12-17) 구성도는 'architecture' 그룹 하나에. 같은 쪽에 다시 그려도 그룹이 늘지 않음
        self.assertEqual([g.name for g in sl.shapes if g.shape_type == 6], ['architecture'])
        n_slides = len(prs.slides)
        make_ppt.fill_hw_config(prs, cfg, [])
        self.assertEqual(len(prs.slides), n_slides)
        self.assertEqual([g.name for g in sl.shapes if g.shape_type == 6], ['architecture'])
        self.assertEqual(sum(1 for g in arch_items(sl) if g.shape_type == 6 and g.name == 'HW MANL-ADMS-NEW'), 1)
        tbl = next(sh for sh in sl.shapes if sh.has_table)
        mid = tbl.top + tbl.table.rows[0].height + tbl.table.rows[1].height
        tobe = sorted((g.left, g.name, sum(1 for x in g.shapes if x.shape_type == 1 and x.fill.type == 1 and str(x.fill.fore_color.rgb) == 'D9D9D9'))
                      for g in arch_items(sl) if g.shape_type == 6 and g.top >= mid)
        self.assertEqual([(n, k) for _, n, k in tobe],
                         [('HW MANL-ADMS-DB-A/S', 2), ('HW MANL-ADMS-SVC-A/S', 2), ('HW MANL-ADMS-CTR', 1), ('HW MANL-ADMS-NEW', 1)])   # 서버 그림 2대
        lab = next(g for g in arch_items(sl) if g.shape_type == 6 and g.name == 'HW MANL-ADMS-DB-A/S')
        self.assertIn('D9F2D0', {str(x.fill.fore_color.rgb) for x in lab.shapes if x.shape_type == 1 and x.fill.type == 1})   # 증설 색


class SwPair1210Test(TestCase):
    """SW 구성도: 기존 'X' + 신규 'X-S' 같은 용도·같은 OS·프로그램 → TO-BE 한 박스 'X-A/S' (2026-12-10)"""
    def items(self, svc_sw=None):
        old = lambda i, n, **kw: dict(server(n, **kw), id=i, origin='existing')  # noqa: E731
        return [old(1, 'MANL-ADMS-DB', sw={'oracle_se': 1}), old(2, 'MANL-ADMS-SVC'),
                dict(server('MANL-ADMS-DB-S', sw={'oracle_se': 1}), id=6),
                dict(server('MANL-ADMS-SVC-S', **({'sw': svc_sw} if svc_sw else {})), id=7)]

    def test_merge_sheet_and_ppt(self):
        from openpyxl import Workbook
        from pptx import Presentation as P
        from . import swarch
        lay = swarch.layout(self.items(svc_sw={'mssql': 1}))
        by = {b['title']: b for b in lay['boxes']}
        self.assertEqual((by['MANL-ADMS-DB-S']['pair_with'], by['MANL-ADMS-DB-S']['pair']), ('MANL-ADMS-DB', True))
        self.assertEqual((by['MANL-ADMS-SVC-S']['pair_with'], by['MANL-ADMS-SVC-S']['pair']), ('MANL-ADMS-SVC', False))   # 프로그램 다름
        self.assertEqual([(b['title'], b['mark']) for b in swarch.tobe_boxes(lay['boxes'])],
                         [('MANL-ADMS-DB-A/S', '증설'), ('MANL-ADMS-SVC', ''), ('MANL-ADMS-SVC-S', '추가')])
        wb = Workbook()
        swarch.write_sheet(wb.create_sheet(swarch.SHEET), lay)
        cfg = make_ppt.read_sw_config(wb)
        self.assertEqual(cfg['opts']['tobe'], 'full')
        self.assertEqual([b['title'] for b in cfg['boxes'] if b['asis']], ['MANL-ADMS-DB', 'MANL-ADMS-SVC'])
        prs = P(io.BytesIO(_arch_template()))
        log = []
        make_ppt.fill_sw_config(prs, cfg, log, 'ADMS')
        g = {sh.name: sh for sh in arch_items(prs.slides[0]) if sh.shape_type == 6}
        tobe = make_ppt._el_text(g[make_ppt.SW_GROUP_TOBE]._element)
        self.assertIn('MANL-ADMS-DB-A/S', tobe)
        self.assertNotIn('MANL-ADMS-DB-S', tobe)
        self.assertIn('MANL-ADMS-SVC-S', tobe)
        fills = {str(x.fill.fore_color.rgb) for x in g[make_ppt.SW_GROUP_TOBE].shapes if x.shape_type == 1 and x.fill.type == 1}
        self.assertFalse({'E6F4FB', 'E2F5DC', 'CFEEFD', 'D9F2D0'} & fills)   # SW는 HW 상태 색을 쓰지 않음
        self.assertNotIn('A/S', make_ppt._el_text(g[make_ppt.SW_GROUP_ASIS]._element))
        # 합침 끄기 → 기존 바로 옆
        data = swarch.clean_data({'boxes': {'MANL-ADMS-DB-S': {'pair': False}}}, self.items())
        t = swarch.tobe_boxes(swarch.layout(self.items(), data)['boxes'])
        self.assertEqual([b['title'] for b in t][:2], ['MANL-ADMS-DB', 'MANL-ADMS-DB-S'])


class PptFeedback1211Test(TestCase):
    """분석실 ADMS27 v0.3 직접 수정본에서 옮긴 규칙 (2026-12-11)"""
    def test_nic_ports_lan(self):
        """같은 속도 NIC 포트 4개 이상 = Public (LAN 2·P.IP 1), 아니면 MIRERO 회선만 (속도가 다르면 합치지 않음)"""
        from . import rack
        srv = lambda i, n, nics: dict(server(n, nics=nics), id=i)  # noqa: E731
        lay = rack.layout([srv(1, 'P4x1', [{'model': '10G 4Port', 'qty': '1'}]), srv(2, 'P2x2', [{'model': '10G 2Port', 'qty': 2}]),
                           srv(3, 'P2x1', [{'model': '10G 2Port', 'qty': 1}]),
                           srv(4, 'MIX', [{'model': '10G 2Port', 'qty': 1}, {'model': '1G 1Port', 'qty': 2}]),
                           srv(5, 'G1x4', [{'model': '1G 4Port', 'qty': 1}])], {}, 'T')
        by = {d['host']: (d['auto']['lan'], d['auto']['pip']) for d in lay['devices']}
        self.assertEqual(by, {'P4x1': (2, 1), 'P2x2': (2, 1), 'P2x1': (0, 0), 'MIX': (0, 0), 'G1x4': (2, 1)})
        why = {d['host']: d['why']['lan'] for d in lay['devices']}
        self.assertEqual(why['MIX'], 'NIC 10G 2포트, 1G 2포트 → 같은 속도 4포트 미만, MIRERO 회선만')

    def test_license_unit_and_cost_spec(self):
        items = [{'block': 'license', 'kind': 'HA', 'maker': 'RoseDataSystems', 'model': 'RoseHA SAN', 'qty': 1, 'origin': 'new',
                  'data': {'version': '10', 'edition': 'Linux', 'basis': 'roseha_linux'}}]
        c = spec.compute(items)['rows'][0]
        self.assertEqual(c['unit'], '이중화 구성 당 1 Copy')   # SW 수량 산정이 비어 직접 입력이어도 단위
        wb = spec.build_workbook('ADMS', items, spec.Master())
        sh = make_ppt.Sheet(wb[make_ppt.SRC_SHEET])
        sw = [r['cells'] for b in make_ppt.build_SW(sh)[0] for r in b]
        self.assertEqual(sw[0][6], '이중화 구성 당 1 Copy')
        cost = [r['cells'] for b in make_ppt.build_비용(sh, make_ppt.CpuDB(wb))[0] for r in b if len(r['cells']) > 4]
        self.assertEqual(next(x for x in cost if x[3] == 'RoseHA SAN')[4], 'For Linux')

    def test_no_gbic_line(self):
        """Backbone GBIC 줄은 넣지 않음 (사용자가 직접)"""
        from openpyxl import Workbook
        from pptx import Presentation as P
        from . import rack
        items = [dict(server('A', nics=[{'model': '10G 2Port', 'qty': 2}]), id=1),
                 {'id': 2, 'block': 'nw', 'kind': '25G L2 Switch', 'name': 'L2', 'maker': 'DELL', 'model': 'S5224F', 'qty': 1, 'data': {}}]
        wb = Workbook()
        rack.write_sheet(wb.create_sheet(make_ppt.RACK_SHEET), rack.layout(items, {}, 'T'))
        prs = P()
        make_ppt.fill_lanip(prs, wb, [], 'T')
        txt = ''.join(make_ppt._el_text(s.shapes._spTree) for s in prs.slides)
        self.assertIn('- Virtual IP', txt)
        self.assertNotIn('Backbone GBIC', txt)


class ExcelFormula1211Test(TestCase):
    """usable 직접 입력 → 가용율 역계산, 배포용 엑셀 수식 (심의위원 검토용, 2026-12-11)"""
    def items(self):
        st = {'block': 'storage', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity380H', 'qty': 1, 'origin': 'existing',
              'data': {'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 7, 'purpose': 'DB 저장용', 'usable_in': 14, 'usable_unit': 'TB'},
                                 {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 13, 'purpose': 'DATA 저장용', 'usable_in': 53.13, 'usable_unit': 'TB'},
                                 {'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 15, 'add': True, 'purpose': 'DB 저장용'}]}}
        srv = dict(server('DB-S', os_name='RHEL 9.5', cpu_qty=1, mem='DDR5 32', mem_qty=2,
                          disks=[{'type': 'NVMe', 'size': 3.2, 'unit': 'TB', 'qty': 2}]), id=1)
        lic = {'block': 'license', 'kind': 'OS', 'maker': 'RedHat', 'model': 'RedHatLinux 구독', 'qty': None, 'origin': 'new',
               'data': {'version': '9.5', 'edition': 'Enterprise', 'basis': 'rhel'}}
        return [srv, st, lic]

    def test_usable_back_calc(self):
        c = spec.compute(self.items())['rows'][1]['disks']
        self.assertAlmostEqual(c[0]['ratio'], round(14000 / (800 * 22), 4))   # 가용율 = usable ÷ Total (SSD 기존 7 + 증설 15)
        self.assertEqual((c[0]['usable'], c[2]['usable']), (14000, None))            # 묶음 usable은 첫 줄에
        self.assertAlmostEqual(c[1]['ratio'], round(53.13 / (6 * 13), 4))

    def test_purchase_sheet(self):
        for dist in (False, True):
            ws = spec.build_workbook('ADMS27', self.items(), spec.Master(), dist=dist)[make_ppt.SRC_SHEET]
            r0 = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'ADMS-Unity')
            self.assertEqual([ws[f'H{r0 + i}'].value for i in range(3)], ['SSD', 'SSD', 'SATA'])   # 같은 종류 붙여서
            self.assertIn(f'L{r0}:L{r0 + 1}', {str(m) for m in ws.merged_cells.ranges})
            self.assertEqual(ws[f'N{r0}'].value, 14)
            if dist:
                self.assertEqual(ws[f'I{r0}'].value, f'=J{r0}*K{r0}')
                self.assertEqual(ws[f'L{r0}'].value, f'=IFERROR(N{r0}*1000/SUM(I{r0}:I{r0 + 1}),"")')
                srv_r = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'DB-S')
                self.assertEqual(ws[f'N{srv_r}'].value, f'=32*P{srv_r}')
                self.assertEqual(ws[f'Q{srv_r}'].value, f'=S{srv_r}*T{srv_r}')
                lic_r = next(r for r in range(1, ws.max_row + 1) if ws[f'F{r}'].value == 'RedHatLinux 구독')
                self.assertTrue(str(ws[f'G{lic_r}'].value).startswith("='SW-수량산정'!"))
            else:
                self.assertAlmostEqual(ws[f'L{r0}'].value, round(14000 / 17600, 4))   # 엔진용은 값

    def test_dist_values_match(self):
        """배포용 엑셀 수식을 LibreOffice로 계산한 값 = 엔진용 엑셀 값"""
        from .services import recalc_values
        wb_v = spec.build_workbook('ADMS27', self.items(), spec.Master())
        wb_f = spec.build_workbook('ADMS27', self.items(), spec.Master(), dist=True)
        vals = recalc_values(wb_f)
        if vals is None:
            self.skipTest('LibreOffice 없음')
        for name in (make_ppt.SRC_SHEET, spec.SW_SHEET):
            wf, wv, calc = wb_f[name], wb_v[name], vals[name]
            for row in wf.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.startswith('=') and 'SW-수량산정' not in cell.value:
                        got, want = calc[cell.coordinate].value, wv[cell.coordinate].value
                        if isinstance(want, (int, float)):
                            self.assertAlmostEqual(float(got), float(want), places=3, msg=f'{name}!{cell.coordinate} {cell.value}')
        src = wb_f[make_ppt.SRC_SHEET]
        lic_r = next(r for r in range(1, src.max_row + 1) if src[f'F{r}'].value == 'RedHatLinux 구독')
        self.assertEqual(vals[make_ppt.SRC_SHEET][f'G{lic_r}'].value, 1)            # RHEL 1소켓 → 1
        rs = wb_f[spec.RESOURCE_SHEET]
        d = [str(rs[f'D{r}'].value or '') for r in range(1, rs.max_row + 1)]
        top = d.index('ADMS-Unity') + 1
        rv = vals[spec.RESOURCE_SHEET]
        self.assertEqual((rs[f'K{top}'].value, rs[f'N{top}'].value), ('=7+15', 14000))
        self.assertAlmostEqual(rv[f'M{top}'].value, 14000 / 17600, places=4)        # usable ÷ Purchasing Capacity
        self.assertAlmostEqual(rv[f'M{top + 1}'].value, 53130 / 78000, places=4)


class UsableImport1211Test(TestCase):
    def test_round_trip_usable_input(self):
        """usable을 직접 넣은 심의건: 배포용 엑셀(수식)을 그대로 다시 올려도 usable·묶음이 살아남"""
        import io as io_
        from .services import _fill_formula_values, recalc_values
        import openpyxl as ox
        wb = spec.build_workbook('ADMS27', ExcelFormula1211Test().items(), spec.Master(), dist=True)
        if recalc_values(wb) is None:
            self.skipTest('LibreOffice 없음')
        buf = io_.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
        values = _fill_formula_values(ox.load_workbook(io_.BytesIO(data), data_only=True), ox.load_workbook(io_.BytesIO(data)))
        items, _ = spec.read_items(values, ox.load_workbook(io_.BytesIO(data)))
        st = next(it for it in items if it['block'] == 'storage')
        self.assertEqual([(d['type'], d.get('usable_in')) for d in st['data']['disks'][:2]], [('SSD', 14), ('SSD', None)])
        c = spec.compute(items)['rows'][items.index(st)]['disks']
        self.assertAlmostEqual(c[0]['ratio'], round(14000 / 17600, 4))   # SSD 묶음 (기존 7 + 증설 15)
        self.assertAlmostEqual(spec.num(c[2]['usable']), 53.13, places=2)   # SATA: 가용율 80.5%로 읽어도 usable 같음


# ---------------------------------------------------------------------------
# 수정본 올리기 (2026-12-11, reviews/revision.py)
# ---------------------------------------------------------------------------
def _dl(c, output_id, kind):
    return b''.join(c.get(f'/api/reviews/outputs/{output_id}/{kind}/').streaming_content)


def _set_cost_qty(prs, part, qty):
    """비용 내역 표에서 '... - {part}' 줄의 수량 칸을 바꿈 (사람이 PPT에서 고친 것처럼)"""
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_table:
                for row in sh.table.rows:
                    if len(row.cells) > 5 and row.cells[3].text.endswith(part):
                        row.cells[5].text = str(qty)


def _wb_bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class RevisionTest(ReviewBase):
    def make_case(self, title='DMS'):
        r = self.upload('/api/reviews/', make_irb_ppt(), name='원본.pptx', title=title)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()['id']

    def setUp(self):
        super().setUp()
        # 비용 내역·추진 내용 표가 있는 PPT를 템플릿으로 (빈 템플릿이면 엔진이 표를 만들지 않음)
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', make_irb_ppt())},
                    HTTP_X_CSRFTOKEN=self.token)

    def generate(self, case_id):
        r = self.c.post(f'/api/reviews/{case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['output']

    def test_check_before_upload(self):
        """올리기 전 확인 (2026-12-15): check는 아무것도 저장하지 않고, 올리기에서 고른 것만 반영"""
        cid = self.make_case()
        db = SpecItem.objects.get(case_id=cid, name='DMS-DB-A')
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        data = _ppt_bytes(prs)
        name = 'X_DMS_v0.2_20261215.pptx'
        before = (ReviewOutput.objects.filter(case_id=cid).count(), ReviewCase.objects.get(id=cid).source_ppt_name)
        r = self.c.post(f'/api/reviews/{cid}/revision/check/', {'file': SimpleUploadedFile(name, data)}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual((d['plan']['version'], d['plan']['file_version'], d['plan']['next_version']), ('0.1', '0.2', '0.3'))
        self.assertEqual([c['path'] for c in d['report']['changes']], ['data.mem_qty'])
        key = d['report']['changes'][0]['key']
        # 확인만 하고 닫으면 아무것도 바뀌지 않음
        self.assertEqual((ReviewOutput.objects.filter(case_id=cid).count(), ReviewCase.objects.get(id=cid).source_ppt_name), before)
        # 올리기 + 고른 것 반영 (한 번에)
        r = self.c.post(f'/api/reviews/{cid}/revision/', {'file': SimpleUploadedFile(name, data), 'keys': json.dumps([key])},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['applied'], r.json()['output']['file_version']), (1, '0.2'))
        self.assertEqual(SpecItem.objects.get(id=db.id).data['mem_qty'], 8)
        self.assertEqual(ReviewCase.objects.get(id=cid).source_ppt_name, name)

    def test_disk_added_in_ppt_and_excel_is_one_pick(self):
        """2026-12-21: ITAM엔 Disk 1종, 문서(PPT·엑셀)에서 Disk를 더해 함께 올림 → 한 줄로 합쳐 기본 선택, 반영하면 2종.
        (엑셀 빈 Disk2 칸에 적은 3.2를 GB로 읽어 PPT 3.2TB와 '다르게 고친 칸'이 되고 체크가 빠져, 만들기 때 1종으로 돌아가던 문제)"""
        import copy as _copy
        cid = self.make_case()
        db = SpecItem.objects.get(case_id=cid, name='DMS-DB-A')
        db.data['disks'] = db.data['disks'][:1]
        db.save()
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        done = False
        for s in prs.slides:
            for sh in s.shapes:
                if not sh.has_table or done:
                    continue
                for i, row in enumerate(sh.table.rows):
                    if len(row.cells) > 5 and row.cells[3].text == 'R660 - Disk':
                        row._tr.addnext(_copy.deepcopy(row._tr))
                        new = sh.table.rows[i + 1]
                        new.cells[4].text, new.cells[5].text = 'NVME 3.2TB', '4'
                        done = True
                        break
        self.assertTrue(done)
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        ws = wb[spec.SRC_SHEET]
        r = next(r for r in range(1, 20) if ws[f'C{r}'].value == 'DMS-DB-A')
        ws[f'V{r}'], ws[f'W{r}'], ws[f'X{r}'] = 'NVME', 3.2, 4   # 사람이 빈 칸에 적음 (단위 형식 없음)
        r = self.c.post(f'/api/reviews/{cid}/revision/', {'file': [SimpleUploadedFile('X_DMS_v0.2_20261221.pptx', _ppt_bytes(prs)),
                                                                   SimpleUploadedFile('X_DMS_v0.2_20261221.xlsx', _wb_bytes(wb))]},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        ch = r.json()['report']['changes']
        self.assertEqual([(c['src'], c['path'], c['after'], c['pick']) for c in ch],
                         [('PPT·엑셀', 'data.disks', 'SSD 960GB×2, NVME 3.2TB×4', True)])
        # 반영 전: 만들기 전 확인·화면 알림에 남아 있음
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending'][0]['count'], 1)
        r = self.json('post', f"/api/reviews/{cid}/revision/{r.json()['output']['id']}/apply/", {'keys': [ch[0]['key']]})
        self.assertEqual(r.json()['applied'], 1)
        disks = SpecItem.objects.get(id=db.id).data['disks']
        self.assertEqual([(d['type'], d['size'], d['unit'], d['qty']) for d in disks], [('SSD', 960, 'GB', 2), ('NVME', 3.2, 'TB', 4)])
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending'], [])

    def test_ppt_and_excel_same_edits_merge(self):
        """2026-12-21: PPT·엑셀을 함께 고쳐 올렸을 때 같은 변경은 한 줄로 합쳐 기본 선택
        - CPU: PPT의 '(-Core -Ghz)' 꼬리를 떼어 엑셀 값과 같게
        - 스토리지 디스크 개수: PPT 가용율은 Usable 글자에서 거꾸로 셈한 값 → Usable 그대로면 ITAM 가용율 유지
        - 서버 대수: PPT HW 자원 현황 표의 구매 수량을 읽음"""
        cid = self.make_case()
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        for s in prs.slides:
            for sh in s.shapes:
                if not sh.has_table:
                    continue
                for row in sh.table.rows:
                    t = [c.text for c in row.cells]
                    if len(t) == 12 and t[3] == 'R660 - CPU':
                        row.cells[4].text = 'Xeon_Gold_6526Y (-Core -Ghz)'
                    elif len(t) == 12 and t[3] == 'Disk' and t[4] == 'SSD 7.68TB':
                        row.cells[5].text = '12'
                    elif len(t) == 12 and t[3] == 'DMS-DB-A':   # HW 자원 현황 TO-BE 구매·최종 수량
                        row.cells[10].text = row.cells[11].text = '2'
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        ws = wb[spec.SRC_SHEET]
        row = lambda name: next(r for r in range(1, 30) if ws[f'C{r}'].value == name)
        ws[f"J{row('DMS-DB-A')}"], ws[f"G{row('DMS-DB-A')}"], ws[f"K{row('DMS-UNITY')}"] = 'Xeon_Gold_6526Y', 2, 12
        r = self.c.post(f'/api/reviews/{cid}/revision/check/', {'file': [SimpleUploadedFile('X_DMS_v0.2_1.pptx', _ppt_bytes(prs)),
                                                                         SimpleUploadedFile('X_DMS_v0.2_1.xlsx', _wb_bytes(wb))]},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        got = sorted((c['target'], c['path'], c['after'], c['src'], c['pick']) for c in r.json()['report']['changes'])
        self.assertEqual(got, [('DMS-DB-A', 'data.cpu', 'Xeon_Gold_6526Y', 'PPT·엑셀', True),
                               ('DMS-DB-A', 'qty', '2', 'PPT·엑셀', True),
                               ('DMS-UNITY', 'data.disks', 'SSD 7.68TB×12', 'PPT·엑셀', True)])
        disk = next(c for c in r.json()['report']['changes'] if c['path'] == 'data.disks')
        self.assertEqual(disk['value'][0]['ratio'], 0.701)   # 가용율은 ITAM 값 그대로

    def test_license_rename_and_texts(self):
        """라이선스 줄: '제조사 · 제품명', 수정본 칸 '기존 · 19C Enterprise · 수량 1', 제품명만 바뀐 줄 (2026-12-15)"""
        from . import revision
        lic = lambda model, **kw: {'block': 'license', 'maker': 'Oracle', 'model': model, 'qty': 1, 'origin': 'existing',
                                   'data': {'version': '19C', 'edition': 'Enterprise'}, **kw}
        out = revision._diff_items([lic('Oracle')], [lic('Oracle Database')], [], [], 'pptx')
        self.assertEqual(len(out), 1)
        c = out[0]
        self.assertEqual((c['type'], c['target'], c['label'], c['after']),
                         ('add', 'Oracle · Oracle Database', '줄 추가 (제품명 변경)', '기존 · 19C Enterprise · 수량 1'))
        self.assertIn("앞 파일의 'Oracle' 줄에서 제품명만 바뀐 줄", c['caution'])
        self.assertIn('SW 자원 현황', c['caution'])
        self.assertNotIn('NIC', c['caution'])
        # ITAM에 앞 이름으로 있으면 '제품명' 고치기 (줄 삭제·추가가 아님)
        out = revision._diff_items([lic('Oracle')], [lic('Oracle Database')], [], [lic('Oracle', id=7)], 'pptx')
        self.assertEqual([(c['type'], c['label'], c['before'], c['after'], c['item_id']) for c in out],
                         [('field', '제품명', 'Oracle', 'Oracle Database', 7)])
        # 장비 줄 추가 안내: NIC·HBA는 엑셀에만
        out = revision._diff_items([], [{'block': 'server', 'name': 'S1', 'model': 'R760', 'qty': 2}], [], [], 'pptx')
        self.assertEqual(out[0]['after'], '서버 R760 · 수량 2')
        self.assertIn('배포용 엑셀에만', out[0]['caution'])

    def test_file_version_chain(self):
        """직접 고친 final 문서 버전(v0.4·v0.5)을 수정본 버전으로: 다음 만들기 v0.6, 앞 버전과 비교 (2026-12-15)"""
        cid = self.make_case()
        db = SpecItem.objects.get(case_id=cid, name='DMS-DB-A')
        self.generate(cid); self.generate(cid)
        o3 = self.generate(cid)
        self.assertEqual(o3['version'], '0.3')
        prs = Presentation(io.BytesIO(_dl(self.c, o3['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='(미래로)분석실_DMS_v0.4_20261212.pptx')
        d4 = r.json()
        self.assertEqual((d4['output']['version'], d4['output']['file_version'], d4['output']['edit_no']), ('0.3', '0.4', 1))
        self.assertIn('[버전] 파일 이름의 v0.4로 등록 (원본 v0.3에서 이어 고친 파일)', d4['output']['log'])
        self.assertEqual(d4['report']['base'], 'orig')   # 앞 버전 수정본이 없으면 원본과
        self.assertEqual([c['path'] for c in d4['report']['changes']], ['data.mem_qty'])
        self.assertEqual(d4['case']['next_version'], '0.5')
        self.assertIn('_v0.4_', d4['output']['pptx_name'])
        # v0.4를 이어 고친 v0.5: 메모리 그대로(반영 안 함) + CPU 수량만 더 고침
        _set_cost_qty(prs, 'CPU', 4)
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='(미래로)분석실_DMS_v0.5_20261214.pptx')
        d5 = r.json()
        self.assertEqual(d5['output']['file_version'], '0.5')
        self.assertEqual(d5['case']['next_version'], '0.6')
        rep = d5['report']
        self.assertEqual((rep['base'], rep['base_label'], rep['prior_label']), ('edit', 'v0.4 수정본', 'v0.4 수정본'))
        self.assertEqual([c['path'] for c in rep['changes']], ['data.cpu_qty'])   # 이미 본 메모리는 다시 안 나옴
        # 원본과 비교하면 앞 버전에서 반영하지 않은 메모리도
        out5 = d5['output']['id']
        rep = self.c.get(f'/api/reviews/{cid}/revision/{out5}/?base=orig').json()
        self.assertEqual(rep['base'], 'orig')
        self.assertEqual(sorted(c['path'] for c in rep['changes']), ['data.cpu_qty', 'data.mem_qty'])
        mem = next(c for c in rep['changes'] if c['path'] == 'data.mem_qty')
        r = self.json('post', f'/api/reviews/{cid}/revision/{out5}/apply/', {'keys': [mem['key']], 'base': 'orig'})
        self.assertEqual(r.json()['applied'], 1)
        self.assertEqual(SpecItem.objects.get(id=db.id).data['mem_qty'], 8)
        # 만들기 전 확인은 원본 기준 (반영 안 한 CPU가 남아 있음)
        pend = self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending']
        self.assertEqual([c['label'] for p in pend for c in p['changes']], ['CPU 수'])
        # 같은 버전 다시 올림 → '수정본 2', 낮은 번호 → 안내
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='(미래로)분석실_DMS_v0.5_20261215.pptx')
        self.assertEqual((r.json()['output']['file_version'], r.json()['output']['edit_no']), ('0.5', 2))
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='(미래로)분석실_DMS_v0.4_20261215.pptx')
        self.assertIn('이미 있는 v0.5보다 낮은 번호', r.json()['output']['log'])
        o6 = self.generate(cid)
        self.assertEqual(o6['version'], '0.6')
        # 원본 버전과 같은 이름(v0.6 파일 이름 그대로 고침)이면 파일 버전 없음 → 'v0.6 수정 1'
        prs6 = Presentation(io.BytesIO(_dl(self.c, o6['id'], 'pptx')))
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs6), name=o6['pptx_name'])
        self.assertEqual((r.json()['output']['version'], r.json()['output']['file_version']), ('0.6', ''))

    def test_ppt_revision_keeps_items_and_applies_picked(self):
        cid = self.make_case()
        db = SpecItem.objects.get(case_id=cid, name='DMS-DB-A')
        ReviewDiagram.objects.create(case_id=cid, kind='rack', data={'units': {f'{db.id}#1': {'u': 10}}})
        ids = sorted(SpecItem.objects.filter(case_id=cid).values_list('id', flat=True))
        o1 = self.generate(cid)
        # 만든 PPT 안에 심의건 id·버전이 숨어 있음
        from . import ppt_embed
        mark = ppt_embed.read(_dl(self.c, o1['id'], 'pptx'))
        self.assertEqual((mark['case_id'], mark['version']), (cid, '0.1'))
        self.assertIn(db.id, [it.get('id') for it in mark['items']])

        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, 100, 100).text_frame.text = '다른 파트 일정 수정본'
        r = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='v0.1_고침.pptx')
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d['output']['kind'], 'edit')
        self.assertEqual(d['output']['version'], '0.1')
        self.assertEqual(d['case']['source_ppt_name'], 'v0.1_고침.pptx')   # 바탕 PPT가 수정본으로
        self.assertEqual(sorted(SpecItem.objects.filter(case_id=cid).values_list('id', flat=True)), ids)   # 줄은 그대로
        ch = {c['path']: c for c in d['report']['changes']}
        self.assertEqual(list(ch), ['data.mem_qty'])   # 표 읽기 손실(License 버전 등)은 원본과 같이 지워짐
        self.assertEqual((ch['data.mem_qty']['before'], ch['data.mem_qty']['after'], ch['data.mem_qty']['status']), ('4', '8', 'ok'))
        self.assertTrue(ch['data.mem_qty']['pick'])

        out_id = d['output']['id']
        r = self.json('post', f'/api/reviews/{cid}/revision/{out_id}/apply/', {'keys': [ch['data.mem_qty']['key']]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['applied'], 1)
        self.assertEqual(r.json()['report']['changes'], [])   # 반영 뒤에는 남은 것이 없음
        self.assertEqual(SpecItem.objects.get(id=db.id).data['mem_qty'], 8)
        self.assertEqual(sorted(SpecItem.objects.filter(case_id=cid).values_list('id', flat=True)), ids)
        self.assertEqual(ReviewDiagram.objects.get(case_id=cid, kind='rack').data, {'units': {f'{db.id}#1': {'u': 10}}})
        self.assertIn('[반영]', ReviewOutput.objects.get(id=out_id).log)

        o2 = self.generate(cid)
        self.assertEqual(o2['version'], '0.2')
        self.assertNotIn('[오류]', o2['log'])   # 만든 PPT가 바탕이어도 LAN/IP 쪽을 바꿔 끼움
        prs2 = Presentation(io.BytesIO(_dl(self.c, o2['id'], 'pptx')))
        self.assertIn('다른 파트 일정 수정본', '\n'.join(_texts(prs2)))   # 사람이 더한 쪽은 그대로
        outs = self.c.get(f'/api/reviews/{cid}/').json()['outputs']
        self.assertEqual([(o['version'], o['kind']) for o in outs], [('0.2', 'gen'), ('0.1', 'edit'), ('0.1', 'gen')])
        self.assertTrue(outs[1]['pptx_name'].endswith('_v0.1_' + outs[1]['created_at'][:10].replace('-', '') + '_수정본.pptx'))

    def test_conflict_when_itam_also_changed(self):
        cid = self.make_case()
        o1 = self.generate(cid)
        items = self.c.get(f'/api/reviews/{cid}/items/').json()['items']
        for it in items:
            if it['name'] == 'DMS-DB-A':
                it['data']['mem_qty'] = 6   # 만든 뒤 ITAM에서도 고침
        self.json('put', f'/api/reviews/{cid}/items/', {'items': items})
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        d = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='고침.pptx').json()
        c = next(c for c in d['report']['changes'] if c['path'] == 'data.mem_qty')
        self.assertEqual((c['status'], c['current'], c['pick']), ('conflict', '6', False))

    def test_other_case_file_needs_force(self):
        a, b = self.make_case('A'), self.make_case('B')
        o = self.generate(a)
        data = _dl(self.c, o['id'], 'pptx')
        r = self.upload(f'/api/reviews/{b}/revision/', data, name='a.pptx')
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()['mismatch'])
        self.assertIn("'A'", r.json()['error'])
        self.assertEqual(ReviewOutput.objects.filter(case_id=b).count(), 0)
        r = self.upload(f'/api/reviews/{b}/revision/', data, name='a.pptx', force='1')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['report']['changes'], [])
        self.assertTrue(any('다른 심의건' in n for n in r.json()['report']['notes']))

    def test_file_without_mark_only_becomes_base(self):
        cid = self.make_case()
        r = self.upload(f'/api/reviews/{cid}/revision/', make_irb_ppt(), name='예전.pptx')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['output']['version'], '')
        self.assertTrue(any('어느 버전' in n for n in r.json()['report']['notes']))
        self.assertEqual(r.json()['case']['source_ppt_name'], '예전.pptx')
        r = self.upload(f'/api/reviews/{cid}/revision/', b'x', name='a.docx')
        self.assertEqual(r.status_code, 400)

    def test_excel_revision_keeps_sheets_and_inputs_and_imports_resource(self):
        cid = self.make_case()
        o1 = self.generate(cid)
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        self.assertEqual(wb['_ITAM'].sheet_state, 'veryHidden')
        ws = wb[spec.RESOURCE_SHEET]
        self.assertEqual(ws['D8'].value, 'DMS-DB-A')
        ws['C8'], ws['M8'] = 'OLD-DB', 0.45            # 서버 리소스 표 노란 칸 → 리소스 산정 탭으로 반영
        disk = next(r for r in range(9, 30) if str(ws[f'B{r}'].value or '').startswith('DMS-DB-A'))
        ws[f'F{disk}'] = 500                             # 디스크 표 노란 칸 → 바탕 엑셀에 그대로
        wb.create_sheet('메모')['A1'] = '사람이 더한 시트'
        r = self.upload(f'/api/reviews/{cid}/revision/', _wb_bytes(wb), name='v0.1_고침.xlsx')
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d['case']['base_excel_name'], 'v0.1_고침.xlsx')
        ch = {c['path']: c for c in d['report']['changes']}
        self.assertEqual(set(ch), {'host.C', 'host.M'})
        self.assertEqual((ch['host.M']['after'], ch['host.M']['group']), ('45', '리소스 산정'))
        r = self.json('post', f"/api/reviews/{cid}/revision/{d['output']['id']}/apply/", {'keys': [c['key'] for c in ch.values()]})
        self.assertEqual(r.json()['applied'], 2)
        sid = str(SpecItem.objects.get(case_id=cid, name='DMS-DB-A').id)
        self.assertEqual(ReviewDiagram.objects.get(case_id=cid, kind='res').data, {'rows': {sid: {'host': {'C': 'OLD-DB', 'M': 45}}}})

        o2 = self.generate(cid)
        self.assertIn('[바탕] 배포용 엑셀 수정본(v0.1_고침.xlsx)', o2['log'])
        self.assertIn('노란 칸 1칸', o2['log'])
        wb2 = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o2['id'], 'xlsx')))
        self.assertEqual(wb2['메모']['A1'].value, '사람이 더한 시트')
        ws2 = wb2[spec.RESOURCE_SHEET]
        self.assertEqual((ws2['C8'].value, ws2['M8'].value, ws2[f'F{disk}'].value), ('OLD-DB', 0.45, 500))
        self.assertEqual(revision_mark(wb2)['version'], '0.2')
        self.assertEqual(wb2.active.title, spec.SRC_SHEET)
        # 미리 보기 엑셀도 같은 바탕을 씀
        from .services import preview_workbook
        self.assertEqual(preview_workbook(ReviewCase.objects.get(id=cid))[spec.RESOURCE_SHEET][f'F{disk}'].value, 500)
        # 바탕 엑셀 빼기
        r = self.c.delete(f'/api/reviews/{cid}/base-excel/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.json()['base_excel_name'], '')
        self.assertNotIn('[바탕] 배포용 엑셀', self.generate(cid)['log'])

    def test_legacy_mark_uses_version_in_file_name(self):
        """12/9~12/11에 만든 PPT: 숨긴 값에 심의건 id·버전이 없음 → 업무명·파일 이름의 _v0.1_로 원본을 찾음"""
        from . import ppt_embed
        cid = self.make_case()
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'old.pptx'
            prs.save(p)
            case = ReviewCase.objects.get(id=cid)
            from .services import case_items
            ppt_embed.write(p, ppt_embed.payload(case.title, [{k: v for k, v in it.items() if k != 'id'}
                                                              for it in case_items(case)], case.product, case.line))
            data = p.read_bytes()
        self.assertNotIn('case_id', ppt_embed.read(data))
        r = self.upload(f'/api/reviews/{cid}/revision/', data, name='P3L_DMS_v0.1_20261211- 수정.pptx')
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d['output']['version'], '0.1')
        self.assertIn('버전 표시가 없어 파일 이름으로 v0.1에서 이어진 파일로 봄', d['output']['log'])
        self.assertEqual([c['path'] for c in d['report']['changes']], ['data.mem_qty'])
        self.assertTrue(any('버전 표시가 없어' in n for n in d['report']['notes']))
        self.assertFalse(any('다른 심의건' in n for n in d['report']['notes']))
        # 이름 규칙이 다르고 업무명도 다르면 알 수 없음 → 바탕으로만
        ReviewCase.objects.filter(id=cid).update(title='다른 업무명')
        r = self.upload(f'/api/reviews/{cid}/revision/', data, name='아무이름.pptx')
        self.assertEqual(r.json()['report']['changes'], [])
        self.assertTrue(any('어느 버전' in n for n in r.json()['report']['notes']))
        # 표시가 없는 파일도 이 심의건 이름 규칙이면 비교 (2026-12-28: 원본의 숨긴 값으로 채워 충돌도 확인)
        prs2 = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs2, 'Memory', 6)
        for rel in [r_ for r_ in prs2.part.rels.values() if r_.reltype == ppt_embed.CUSTOM_XML_REL]:
            prs2.part.drop_rel(rel.rId)
        raw = _ppt_bytes(prs2)
        self.assertIsNone(ppt_embed.read(raw))
        r = self.upload(f'/api/reviews/{cid}/revision/', raw, name='P3L_DMS_v0.1_20261211_고침.pptx')
        d = r.json()
        self.assertEqual([c['path'] for c in d['report']['changes']], ['data.mem_qty'])
        self.assertTrue(any('숨겨 둔 구매 사양이 없어' in n for n in d['report']['notes']))

    def test_storage_inputs_in_base_excel_reach_engine(self):
        """배포용 엑셀 수정본에 채운 스토리지 필요량·여유율 → PPT 엔진 엑셀 → 수량 산정 근거 스토리지 줄 (2026-12-11)"""
        from .engine import make_ppt
        from .services import build_spec_excel
        cid = self.make_case()
        o1 = self.generate(cid)
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        ws = wb[spec.RESOURCE_SHEET]
        row = next(r for r in range(1, ws.max_row + 1) if str(ws[f'I{r}'].value or '').startswith('=IF(G'))
        ws[f'G{row}'], ws[f'H{row}'] = 20000, 0.2
        r = self.upload(f'/api/reviews/{cid}/revision/', _wb_bytes(wb), name='v0.1_고침.xlsx')
        self.assertEqual(r.status_code, 200, r.content)
        with tempfile.TemporaryDirectory() as d:
            path = build_spec_excel(ReviewCase.objects.get(id=cid), Path(d) / 'e.xlsx')
            vals = openpyxl.load_workbook(path, data_only=True)
            self.assertEqual(vals[spec.RESOURCE_SHEET][f'G{row}'].value, 20000)
            lines = make_ppt._sto_lines(vals, openpyxl.load_workbook(path), make_ppt.Sheet(vals[make_ppt.SRC_SHEET]))
        self.assertEqual([(n, round(f / 1000, 2), w) for n, _, w, *_x, f, _need, _m, _short in lines], [('DMS-UNITY', 25.0, 'SSD')])

    def test_pending_before_generate(self):
        """만들기 전 확인: 수정본에 ITAM과 다른 값이 있으면 목록, 반영하거나 한 번 만들고 나면 비움 (2026-12-11)"""
        cid = self.make_case()
        o1 = self.generate(cid)
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending'], [])
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        out = self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='고침.pptx').json()['output']
        p = self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending']
        self.assertEqual([(x['output_id'], x['file_kind'], x['count']) for x in p], [(out['id'], 'pptx', 1)])
        self.assertEqual({k: p[0]['changes'][0][k] for k in ('target', 'label', 'after', 'current')},
                         {'target': 'DMS-DB-A', 'label': '메모리 수', 'after': '8', 'current': '4'})
        # 반영하면 다른 값이 없어짐
        key = self.c.get(f"/api/reviews/{cid}/revision/{out['id']}/").json()['changes'][0]['key']
        self.json('post', f"/api/reviews/{cid}/revision/{out['id']}/apply/", {'keys': [key]})
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending'], [])
        # 다시 다른 값이 생겨도 그 뒤 한 번 만들고 나면(확인 후 진행) 다시 묻지 않음
        _set_cost_qty(prs, 'Memory', 6)
        self.upload(f'/api/reviews/{cid}/revision/', _ppt_bytes(prs), name='고침2.pptx')
        self.assertEqual(len(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending']), 1)
        self.generate(cid)
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending'], [])

    def _set_files(self, cid, *files, force=False):
        data = {'file': [SimpleUploadedFile(n, b) for b, n in files]}
        if force:
            data['force'] = '1'
        return self.c.post(f'/api/reviews/{cid}/revision/', data, HTTP_X_CSRFTOKEN=self.token)

    def test_set_upload_ppt_and_excel_together(self):
        """PPT·배포용 엑셀을 함께 올리면 수정본 한 줄, 비교도 한 창에 (2026-12-11)"""
        cid = self.make_case()
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        wb[spec.RESOURCE_SHEET]['C8'] = 'OLD-DB'
        r = self._set_files(cid, (_ppt_bytes(prs), 'a.pptx'), (_wb_bytes(wb), 'a.xlsx'))
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(ReviewOutput.objects.filter(case_id=cid, kind='edit').count(), 1)
        self.assertTrue(d['output']['pptx_name'] and d['output']['xlsx_name'])
        self.assertEqual(d['output']['version'], '0.1')
        self.assertEqual(d['report']['kinds'], ['pptx', 'xlsx'])
        got = {(c['src'], c['path']) for c in d['report']['changes']}
        self.assertEqual(got, {('PPT', 'data.mem_qty'), ('배포용 엑셀', 'host.C')})
        self.assertEqual(d['case']['source_ppt_name'], 'a.pptx')
        self.assertEqual(d['case']['base_excel_name'], 'a.xlsx')

    def test_single_uploads_pair_into_one_set(self):
        """하나씩 따로 올려도(예외) 마지막으로 만든 뒤 짝이 빈 수정본에 묶음. 같은 종류를 또 올리면 새 줄"""
        cid = self.make_case()
        o1 = self.generate(cid)
        ppt, xlsx = _dl(self.c, o1['id'], 'pptx'), _dl(self.c, o1['id'], 'xlsx')
        r1 = self._set_files(cid, (ppt, 'a.pptx')).json()
        self.assertFalse(r1['paired'])
        r2 = self._set_files(cid, (xlsx, 'a.xlsx')).json()
        self.assertTrue(r2['paired'])
        self.assertEqual(r2['output']['id'], r1['output']['id'])
        self.assertIn('[세트] 먼저 올린 PPT 수정본과 한 세트로 묶음', r2['output']['log'])
        self.assertEqual(ReviewOutput.objects.filter(case_id=cid, kind='edit').count(), 1)
        r3 = self._set_files(cid, (ppt, 'b.pptx')).json()   # 같은 종류를 다시 → 새 줄 (이력)
        self.assertFalse(r3['paired'])
        self.assertEqual((r1['output']['edit_no'], r3['output']['edit_no']), (1, 2))   # v0.1 수정 1·2
        self.assertEqual(self.c.get(f'/api/reviews/{cid}/').json()['next_version'], '0.2')
        self.assertEqual(ReviewOutput.objects.filter(case_id=cid, kind='edit').count(), 2)
        # 버전이 다른 세트는 묶지 않고 막음
        self.generate(cid)   # v0.2
        o3 = self.generate(cid)   # v0.3
        r = self._set_files(cid, (ppt, 'a.pptx'), (_dl(self.c, o3['id'], 'xlsx'), 'b.xlsx'))
        self.assertEqual(r.status_code, 400)
        self.assertIn('서로 다른 버전', r.json()['error'])

    def test_legacy_renamed_found_by_content_or_chosen(self):
        """예전 파일(심의건 id 없는 표시)을 v0.4로 이름을 바꿔 올려도 내용으로 원본을 찾음. 표시가 없으면 골라서 비교"""
        from django.core.files.base import ContentFile
        from . import ppt_embed
        from .services import case_items
        cid = self.make_case()
        case = ReviewCase.objects.get(id=cid)
        o1 = self.generate(cid)
        old = ppt_embed.payload(case.title, [{k: v for k, v in it.items() if k != 'id'} for it in case_items(case)],
                                case.product, case.line)
        # 원본(v0.1)도 예전 방식 표시였던 것처럼 바꿈 (12/9~12/11 PPT)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'o.pptx'
            p.write_bytes(_dl(self.c, o1['id'], 'pptx'))
            ppt_embed.write(p, old)
            ReviewOutput.objects.get(id=o1['id']).pptx.save('o.pptx', ContentFile(p.read_bytes()))
            prs = Presentation(str(p))
        _set_cost_qty(prs, 'Memory', 8)
        r = self._set_files(cid, (_ppt_bytes(prs), 'P3L_DMS_v0.4_20261211.pptx')).json()
        self.assertEqual(r['output']['version'], '0.1')
        self.assertIn('내용을 맞대어 v0.1', r['output']['log'])
        self.assertEqual([c['path'] for c in r['report']['changes']], ['data.mem_qty'])
        # 표시도 없고 이름도 다른 엑셀 → 원본 버전을 고르게 함
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        del wb['_ITAM']
        wb[spec.RESOURCE_SHEET]['C8'] = 'OLD-DB'
        r = self._set_files(cid, (_wb_bytes(wb), '고침본.xlsx')).json()
        self.assertTrue(r['paired'])                   # 방금 올린 PPT 수정본과 세트 → 세트 버전(v0.1)으로 비교
        self.assertIn('배포용 엑셀: 버전 표시가 없어 같은 세트의 v0.1으로 봄', r['output']['log'])
        self.assertFalse(r['report']['need_version'])
        self.assertEqual({c['src'] for c in r['report']['changes']}, {'PPT', '배포용 엑셀'})
        # 짝 없이 따로 올린(같은 종류 다시) 표시 없는 엑셀 → 원본 버전을 고르게 함
        r = self._set_files(cid, (_wb_bytes(wb), '고침본2.xlsx')).json()
        self.assertFalse(r['paired'])
        self.assertTrue(r['report']['need_version'])
        self.assertEqual(r['report']['versions'], ['0.1'])
        self.assertEqual(r['report']['changes'], [])
        pend = self.c.get(f'/api/reviews/{cid}/revision/pending/').json()['pending']
        self.assertTrue(pend[0]['need_version'])
        r = self.json('post', f"/api/reviews/{cid}/revision/{r['output']['id']}/version/", {'version': '0.1'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['report']['need_version'])
        self.assertEqual({c['src'] for c in r.json()['report']['changes']}, {'배포용 엑셀'})
        r = self.json('post', f"/api/reviews/{cid}/revision/{r.json()['report']['output_id']}/version/", {'version': '9.9'})
        self.assertEqual(r.status_code, 400)

    def test_same_cell_changed_differently_in_ppt_and_excel(self):
        cid = self.make_case()
        o1 = self.generate(cid)
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        wb = openpyxl.load_workbook(io.BytesIO(_dl(self.c, o1['id'], 'xlsx')))
        ws = wb[spec.SRC_SHEET]
        row = next(r for r in range(1, ws.max_row + 1) if ws[f'C{r}'].value == 'DMS-DB-A')
        col = next(c.column_letter for c in ws[2] if str(c.value or '').strip() == '수량' and c.column > 14)
        ws[f'{col}{row}'] = 6
        d = self._set_files(cid, (_ppt_bytes(prs), 'a.pptx'), (_wb_bytes(wb), 'a.xlsx')).json()
        mem = [c for c in d['report']['changes'] if c['path'] == 'data.mem_qty']
        self.assertEqual(sorted(c['after'] for c in mem), ['6', '8'])
        self.assertTrue(all('다르게 고친 칸' in c['caution'] and not c['pick'] for c in mem))

    def test_rows_for_renamed_devices_go_to_reference(self):
        """원본을 만든 뒤 ITAM에서 장비명을 바꾸면 그 장비의 고친 값은 표가 아니라 '참고'로 (2026-12-14)"""
        cid = self.make_case()
        o1 = self.generate(cid)
        items = self.c.get(f'/api/reviews/{cid}/items/').json()['items']
        for it in items:
            if it['name'] == 'DMS-DB-A':
                it['name'] = 'DMS-DB-X'
        self.json('put', f'/api/reviews/{cid}/items/', {'items': items})
        prs = Presentation(io.BytesIO(_dl(self.c, o1['id'], 'pptx')))
        _set_cost_qty(prs, 'Memory', 8)
        d = self._set_files(cid, (_ppt_bytes(prs), 'a.pptx')).json()
        self.assertEqual(d['report']['changes'], [])
        self.assertEqual([(g['target'], g['label'], g['after']) for g in d['report']['gone']], [('DMS-DB-A', '메모리 수', '8')])


def revision_mark(wb):
    from . import revision
    return revision.read_excel_mark(wb)


class RevisionUnitTest(TestCase):
    def test_disk_size_unit(self):
        """디스크 크기 단위 (2026-12-21): 표시 형식 → '3.2TB' 글자 → 크기(100 미만 TB, 이상 GB)"""
        ws = openpyxl.Workbook().active
        c = ws['A1']
        self.assertEqual(spec._size_unit(c, 3.2), (3.2, 'TB'))
        self.assertEqual(spec._size_unit(c, 960), (960, 'GB'))
        self.assertEqual(spec._size_unit(c, '1.92 TB'), (1.92, 'TB'))
        self.assertEqual(spec._size_unit(c, '480GB'), (480, 'GB'))
        self.assertEqual(spec._size_unit(c, None), (None, ''))
        c.number_format = '0"GB"'
        self.assertEqual(spec._size_unit(c, 3.2), (3.2, 'GB'))   # 형식이 있으면 형식대로

    def test_diff_items_add_remove_and_keys(self):
        from .revision import _diff_items
        a = dict(server('A'), id=None)
        nw = {'block': 'nw', 'kind': '10G L2 Switch', 'name': 'SW1', 'maker': 'DELL', 'model': 'S4128F', 'qty': 1, 'data': {}}
        lic = {'block': 'license', 'kind': 'OS', 'name': '', 'maker': 'RedHat', 'model': 'RHEL', 'qty': 1, 'data': {}}
        cur = [dict(a, id=1), dict(nw, id=2), dict(lic, id=3)]
        orig = [a, nw, lic]
        edit = [a, dict(lic, qty=3), dict(nw, name='SW2', model='S5248F')]   # SW1 지움, SW2(다른 모델) 더함, License 수량
        out = {(c['type'], c['target'], c['label']): c for c in _diff_items(orig, edit, cur, cur, 'xlsx')}
        self.assertIn(('remove', 'SW1', '줄 삭제'), out)
        self.assertIn(('add', 'SW2', '줄 추가'), out)
        q = out[('field', 'RedHat · RHEL', '수량')]
        self.assertEqual((q['before'], q['after'], q['item_id']), ('1', '3', 3))
        self.assertTrue(q['caution'])   # 배포용 엑셀 License 수량은 합계
        self.assertTrue(out[('remove', 'SW1', '줄 삭제')]['caution'])

    def test_diff_ignores_list_order_and_ppt_guessed_fields(self):
        """디스크 순서만 바뀐 것은 변경 아님, PPT의 OS·VM 수·비고(추정값)는 비교하지 않음 (2026-12-14)"""
        from .revision import _diff_items
        st = {'block': 'storage', 'kind': '스토리지', 'name': 'ADMS-Unity', 'maker': 'DELL', 'model': 'Unity', 'qty': 1,
              'data': {'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 7},
                                 {'type': 'SATA', 'size': 6, 'unit': 'TB', 'count': 13},
                                 {'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 15}]}}
        moved = dict(st, data={'disks': [st['data']['disks'][0], st['data']['disks'][2], st['data']['disks'][1]]})
        cur = [dict(st, id=1)]
        self.assertEqual(_diff_items([st], [moved], cur, cur, 'xlsx'), [])
        sv = dict(server('SVC-S'), id=None)
        sv['data'] = dict(sv['data'], os='RHEL 9.5')
        no_os = dict(sv, note='VM: Linux', data=dict(sv['data'], os='', vm_linux=2))
        cur = [dict(sv, id=2)]
        self.assertEqual(_diff_items([sv], [no_os], cur, cur, 'pptx'), [])
        got = {c['label'] for c in _diff_items([sv], [no_os], cur, cur, 'xlsx')}
        self.assertEqual(got, {'OS', 'RHEL VM 수', '비고'})

    def test_merge_excel_replaces_own_sheets_only(self):
        from .revision import merge_excel
        base = openpyxl.Workbook()
        base.active.title = spec.SRC_SHEET
        base[spec.SRC_SHEET]['A1'] = '예전'
        base.create_sheet('사람 시트')['A1'] = 'keep'
        base.create_sheet(spec.PROJECT_SHEET)['A1'] = '예전 과제'
        new = openpyxl.Workbook()
        new.active.title = spec.SRC_SHEET
        new[spec.SRC_SHEET]['A1'] = '새 값'
        new[spec.SRC_SHEET].merge_cells('A2:C2')
        new[spec.SRC_SHEET].column_dimensions.group('AF', 'XFD', hidden=True)
        wb, log = merge_excel(_wb_bytes(base), new)
        self.assertEqual(wb.sheetnames, [spec.SRC_SHEET, '사람 시트'])   # 이번에 안 만든 '과제' 시트는 지움
        self.assertEqual(wb[spec.SRC_SHEET]['A1'].value, '새 값')
        self.assertIn('A2:C2', [str(r) for r in wb[spec.SRC_SHEET].merged_cells.ranges])
        self.assertTrue(wb[spec.SRC_SHEET].column_dimensions['AF'].hidden)
        self.assertEqual(wb['사람 시트']['A1'].value, 'keep')
        self.assertIn('그대로 둔 시트: 사람 시트', log[0])


class FreeLinuxTest(TestCase):
    """무상 Linux (Ubuntu·CentOS·Rocky 등, 2026-12-14): VM 수에만 들어가고 RHEL 라이선스는 없음, SW 아키텍처에 VM OS 칸"""

    def srv(self, name, os_name, **data):
        return {'id': name, 'block': 'server', 'name': name, 'qty': 1, 'origin': 'new', 'model': 'R760',
                'data': {'os': os_name, 'cpu': 'Xeon Gold 5515', 'cpu_qty': 2, **data}}

    def test_names(self):
        for n in ('Ubuntu 22.04', 'CentOS 7.9', 'centos', 'Rocky Linux 9', 'AlmaLinux 9', 'Oracle Linux 8'):
            self.assertTrue(spec.is_free_linux(n), n)
        for n in ('RHEL 9.5', 'Red Hat Enterprise Linux', 'Windows 2022', 'vSphere 8.0', ''):
            self.assertFalse(spec.is_free_linux(n), n)

    def test_counts(self):
        m = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        items = [self.srv('H1', 'vSphere 8.0', vm_win='2', vm_linux='2', vm_free='4'),
                 self.srv('H2', 'vSphere 8.0', vm_free='4'),
                 self.srv('B1', 'Windows 2022', vm_linux='0')]
        rows = spec.compute(items, m)['rows']
        self.assertEqual((rows[0]['guest'], rows[0]['sw']['rhel']), (8, 1))   # 무상 VM도 VM 수, RHEL은 RHEL VM만
        self.assertEqual((rows[1]['guest'], rows[1]['sw']['rhel']), (4, 0))
        self.assertEqual(rows[2]['sw']['rhel'], 0)   # 베어메탈 Linux 0 → RHEL 0 (예전: CPU 수로 1)

    def test_excel_round_trip(self):
        m = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        items = [self.srv('H1', 'vSphere 8.0', vm_linux='2', vm_free='3')]
        wb = spec.build_workbook('T', items, m)
        got, warns = spec.read_items(wb, wb)
        d = next(it for it in got if it['name'] == 'H1')['data']
        self.assertEqual((d['vm_linux'], d['vm_free']), (2, 3))
        self.assertFalse([w for w in warns if '무상' in w])

    def test_old_sheet_without_free_column(self):
        """무상 칸이 없는 예전 엑셀: RHEL 라이선스가 0인 Linux VM = 무상 Linux로 (2024 P4 양식 등)"""
        m = spec.Master({'Xeon Gold 5515': ('3.2', '8')})
        items = [self.srv('H1', 'vSphere 8.0', vm_linux='4'), self.srv('H2', 'vSphere 8.0', vm_linux='2')]
        wb = spec.build_workbook('T', items, m)
        ws = wb[spec.SW_SHEET]
        hdr = {c: ' '.join(str(ws.cell(r, c).value or '') for r in range(1, 5)) for c in range(1, ws.max_column + 1)}
        free_c = next(c for c, h in hdr.items() if '무상' in h)
        rhel_c = next(c for c, h in hdr.items() if 'Red Hat' in h)
        name_c = next(c for c, h in hdr.items() if '장비명' in h)
        for m in [str(m) for m in ws.merged_cells.ranges if m.min_col == free_c]:
            ws.unmerge_cells(m)
        for r in range(1, ws.max_row + 1):
            ws.cell(r, free_c).value = None
            if ws.cell(r, name_c).value == 'H1':
                ws.cell(r, rhel_c).value = 0
        got, warns = spec.read_items(wb, wb)
        by = {it['name']: it['data'] for it in got if it['block'] == 'server'}
        self.assertEqual((by['H1']['vm_linux'], by['H1']['vm_free']), (0, 4))
        self.assertEqual(by['H2']['vm_linux'], 2)   # RHEL 라이선스가 있으면 그대로 RHEL
        self.assertTrue(any('무상 Linux' in w and 'H1' in w for w in warns))

    def test_sw_arch_vm_os(self):
        from . import swarch
        from .engine import make_ppt
        items = [self.srv('DAM-MST-01', 'vSphere 8.0', vm_free='4'), self.srv('DAM-WIN', 'Windows 2022')]
        lay = swarch.layout(items, {})
        by = {b['title']: b for b in lay['boxes']}
        mst = by['DAM-MST-01']
        self.assertEqual((mst['vm_os'], mst['free_linux']), ('Linux', True))
        self.assertEqual((by['DAM-WIN']['vm_os'], by['DAM-WIN']['free_linux']), ('', False))
        data = swarch.clean_data({'boxes': {mst['key']: {'vm_os': 'Ubuntu 22.04'}}}, items)
        self.assertEqual(data, {'boxes': {mst['key']: {'vm_os': 'Ubuntu 22.04'}}})
        wb = spec.build_workbook('T', items, spec.Master(), sw_data=data)
        cfg = make_ppt.read_sw_config(wb)
        box = next(b for b in cfg['boxes'] if b['title'] == 'DAM-MST-01')
        self.assertEqual(box['programs'][-1], 'OS Ubuntu 22.04')   # 하이퍼바이저(OS) 바로 위 막대
        self.assertTrue(box['os'].startswith('VMware'))
        self.assertEqual(swarch.vm_os_line('OS Rocky 9'), 'OS Rocky 9')
        self.assertEqual(swarch.vm_os_line(' '), '')


class CpuSpecScoreSheetTest(TestCase):
    """'리소스 산정' 신규 CPU Spec(R열) = SPEC CPU2017 점수 (2026-12-15 강재규)"""

    def setUp(self):
        from catalog import spec_score
        from catalog.tests import SAMPLE, row, write_csv
        spec_score.import_file(write_csv(SAMPLE + [
            row(b, 'Intel Xeon Gold 5515+', 2, v) for b, v in
            (('CINT2017rate', 180), ('CFP2017rate', 250), ('CINT2017', 12), ('CFP2017', 170))]))
        self.items = [server('DB-A', vm_win=1, core=16), server('VM-HOST', os_name='vSphere 8.0', vm_win=2, core=8)]
        self.items[0]['id'], self.items[1]['id'] = 11, 12

    def sheet(self, items=None, res=None):
        wb = spec.build_workbook('DMS25', items or self.items, spec.Master.from_db(), res_data=res)
        ws = wb[spec.RESOURCE_SHEET]
        hosts = [ws[f'D{r}'].value for r in range(1, ws.max_row + 1)]
        return ws, {h: i + 1 for i, h in enumerate(hosts) if h}

    def test_r_filled_with_score(self):
        ws, at = self.sheet()
        r = at['DB-A']
        # 5515+(2칩): (180 + 250 + 12 + 170 + int rate 샘플 200·100) → int rate 평균 (200+100+180)/3 = 160
        self.assertEqual(ws[f'R{r}'].value, round((160 + 250 + 12 + 170) / 4, 1))
        self.assertIsNone(ws[f'R{r}'].comment)                          # 셀 메모는 넣지 않음
        self.assertEqual(ws[f'R{r}'].fill.fgColor.rgb[-6:], 'FFF2CC')   # 노란 칸 그대로 (고칠 수 있음)
        h = at['VM-HOST']
        self.assertEqual(ws[f'R{h}'].value, ws[f'R{r}'].value)         # VM 호스트도 (vCore Spec 계산에 씀)
        self.assertIn(f'IFERROR($R${h}/$Q${h}', str(ws[f'T{h + 1}'].value))   # (2026-12-17) CPU Spec·vCore가 비면 빈칸

    def test_saved_value_wins(self):
        ws, at = self.sheet(res={'rows': {'11': {'host': {'R': 123.4}}}})
        self.assertEqual(ws[f"R{at['DB-A']}"].value, 123.4)

    def test_unknown_cpu_left_for_user(self):
        items = [dict(self.items[0], data=dict(self.items[0]['data'], cpu='Xeon Gold 9999'))]
        ws, at = self.sheet(items)
        r = at['DB-A']
        self.assertIsNone(ws[f'R{r}'].value)
        self.assertIn('SPEC 점수 없음', ws[f'AP{r}'].value)

    def test_no_lookup_no_change(self):
        """기준정보 없이 만든 엑셀(Master())은 예전처럼 빈 칸"""
        ws = spec.build_workbook('DMS25', self.items, spec.Master())[spec.RESOURCE_SHEET]
        self.assertIsNone(ws[f'R{spec.RES_FIRST_ROW}'].value)
        self.assertIsNone(ws[f'R{spec.RES_FIRST_ROW}'].comment)

    def test_resource_tab_rows(self):
        from . import resource
        rows = {r['host']: r for r in resource.rows(self.items, None, spec.Master.from_db())}
        self.assertEqual(rows['DB-A']['auto']['R'], round((160 + 250 + 12 + 170) / 4, 1))
        self.assertIn('5515+', rows['DB-A']['auto']['R_note'])


class WorkspaceDraftTest(ReviewBase):
    """구성도 편집 + 미리 보기 한 창 (2026-12-15): 저장 전 편집값으로 미리 보기, 엑셀 노란 칸 입력, PPT 문구·도형, GPU 칸 숨김"""

    def setUp(self):
        super().setUp()
        self.case_id = self.json('post', '/api/reviews/', {'title': 'DMS25', 'product': 'DMS'}).json()['id']
        self.json('put', f'/api/reviews/{self.case_id}/items/', {'items': SAMPLE_ITEMS})
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', blank_template())},
                    HTTP_X_CSRFTOKEN=self.token)
        self.case = ReviewCase.objects.get(id=self.case_id)

    def excel(self, drafts=None):
        from unittest import mock
        from . import services
        with mock.patch.object(services, 'recalc_values', return_value=None):
            r = self.json('post', f'/api/reviews/{self.case_id}/preview/excel/', {'drafts': drafts} if drafts else {})
        self.assertEqual(r.status_code, 200, r.content)
        return {s['name']: s for s in r.json()['sheets']}

    def test_excel_preview_uses_unsaved_res_and_marks_inputs(self):
        from . import resource
        key = next(r['key'] for r in resource.rows(self.case.spec_items and services_items(self.case)) if r['host'] == 'DB-A')
        sh = self.excel({'res': {'rows': {key: {'host': {'C': 'OLD-DB', 'M': 40}}}}})[spec.RESOURCE_SHEET]
        cells = [c for row in sh['rows'] for c in row]
        host = next(c for c in cells if c.get('k') == f'h|{key}|C')
        self.assertEqual((host['t'], host['v']), ('OLD-DB', 'OLD-DB'))
        self.assertEqual(next(c for c in cells if c.get('k') == f'h|{key}|M')['p'], 1)
        self.assertTrue(any(c.get('k', '').startswith('g|') for c in cells))     # VM 줄
        lower = [c for c in cells if c.get('k', '').startswith('c|')]
        self.assertTrue(lower)                                                  # 디스크·스토리지 표 노란 칸
        self.assertFalse(ReviewDiagram.objects.exists())                        # 저장하지 않음
        # 아래 표 칸: 이름표 키로 저장 → 시트에 들어감 (% 칸은 20 → 0.2)
        pct = next((c for c in lower if c.get('p')), None)
        plain = next(c for c in lower if not c.get('p'))
        cells_raw = {}
        for c, v in ((plain, '123'), (pct, '25') if pct else (None, None)):
            if c is None:
                continue
            _, sig, col = c['k'].split('|')
            cells_raw.setdefault(sig, {})[col] = v
        r = self.json('put', f'/api/reviews/{self.case_id}/diagrams/res/', {'data': {'cells': cells_raw}})
        self.assertEqual(r.status_code, 200, r.content)
        saved = r.json()['data']['cells']
        sh = self.excel()[spec.RESOURCE_SHEET]
        got = {c['k']: c for row in sh['rows'] for c in row if c.get('k')}
        self.assertEqual(got[plain['k']]['v'], 123)
        if pct:
            self.assertEqual(got[pct['k']]['v'], 0.25)
            self.assertEqual(got[pct['k']]['t'], '25%')
        self.assertEqual(len(saved), len(cells_raw))
        # 리소스 산정 탭 저장(rows만 보냄)으로 아래 표 칸이 지워지지 않도록 화면은 cells를 같이 보냄 → 서버도 cells 유지
        r = self.json('put', f'/api/reviews/{self.case_id}/diagrams/res/', {'data': {'rows': {key: {'host': {'C': 'X'}}}, 'cells': saved}})
        self.assertEqual(r.json()['data']['cells'], saved)

    def test_gpu_columns_hidden_when_no_gpu(self):
        ws = spec.build_workbook('T', SAMPLE_ITEMS, spec.Master())[spec.RESOURCE_SHEET]
        self.assertTrue(all(ws.column_dimensions[c].hidden for c in ('AD', 'AJ', 'AO')))
        gpu = server('GPU-01', gpus=[{'model': 'NVIDIA L40S', 'qty': 2}])
        ws = spec.build_workbook('T', SAMPLE_ITEMS + [gpu], spec.Master())[spec.RESOURCE_SHEET]
        self.assertFalse(any(ws.column_dimensions[c].hidden for c in ('AD', 'AJ', 'AO')))

    def test_preview_tables_with_rack_draft_and_titles(self):
        from unittest import mock
        from . import services
        with mock.patch.object(services, 'soffice_path', return_value=None):
            base = self.json('post', f'/api/reviews/{self.case_id}/preview/', {}).json()
            titles = [t['title'] for t in base['titles']]   # 표 없는 쪽(SW·HW 구성도)까지 모든 쪽
            self.assertIn('[별첨] DMS25 Rack 실장도', titles)
            self.assertTrue(any('SW Configuration' in t for t in titles))
            lay = self.c.get(f'/api/reviews/{self.case_id}/diagrams/rack/').json()['layout']
            dev = lay['devices'][0]
            r = self.json('post', f'/api/reviews/{self.case_id}/preview/',
                          {'drafts': {'rack': {'units': {dev['key']: {'w': 9999}}}}})
        self.assertEqual(r.status_code, 200, r.content)
        flat = json.dumps(r.json()['slides'], ensure_ascii=False)
        self.assertIn('9999', flat)
        self.assertNotIn('9999', json.dumps(base['slides'], ensure_ascii=False))
        self.assertFalse(ReviewDiagram.objects.exists())

    def test_bad_draft_is_rejected(self):
        r = self.json('post', f'/api/reviews/{self.case_id}/preview/excel/', {'drafts': {'ppt': {'slides': 'x'}}})
        self.assertEqual(r.status_code, 400)

    def test_ppt_text_and_position_edit(self):
        from unittest import mock
        from . import services
        url = f'/api/reviews/{self.case_id}/diagrams/ppt/'
        d = self.c.get(url).json()
        sl = next(x for x in d['slides'] if x['title'] == '[별첨] DMS25 Rack 실장도')
        no = sl['no'] - 1
        tx = next(s for s in sl['shapes'] if s['top'] and s['text'] and s['kind'] == 'shape')
        data = {'slides': {sl['key']: {tx['key']: {'text': '새 제목\n둘째 줄', 'x': 3.5, 'y': '', 'w': -1}}}}
        r = self.json('put', url, {'data': data})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['data'], {'slides': {sl['key']: {tx['key']: {'text': '새 제목\n둘째 줄', 'x': 3.5}}}})
        # 목록은 편집 전 자동값 + 편집값
        d2 = self.c.get(url).json()
        s2 = next(s for s in d2['slides'][no]['shapes'] if s['key'] == tx['key'])
        self.assertEqual((s2['text'], s2['edit']['x']), (tx['text'], 3.5))
        # PPT 만들기에 반영 (쪽 제목이 바뀌어도 키는 만들기 전 제목으로 찾음)
        r = self.c.post(f'/api/reviews/{self.case_id}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('[편집] PPT 문구·도형 편집값 1개 반영', r.json()['output']['log'])
        prs = Presentation(ReviewOutput.objects.get().pptx.path)
        no = next(i for i, x in enumerate(prs.slides)   # 만든 PPT에선 쪽 번호가 다를 수 있음 (미리 보기엔 DBMS 쪽이 더 있음)
                  if any(sh.has_text_frame and sh.text_frame.text.startswith('새 제목') for sh in x.shapes))
        texts = [sh.text_frame.text for sh in prs.slides[no].shapes if sh.has_text_frame]
        self.assertTrue(any(t.startswith('새 제목') and '둘째 줄' in t for t in texts))
        moved = next(sh for sh in prs.slides[no].shapes if sh.name == tx['name'])
        self.assertEqual(round(moved.left / 360000, 2), 3.5)
        # 사라진 키는 쓰지 않고 목록에 '사라짐'
        self.json('put', url, {'data': {'slides': {'없는 쪽#0': {'x#0': {'x': 1}}}}})
        self.assertEqual(self.c.get(url).json()['stale'], ['없는 쪽#0 · x#0'])
        with mock.patch.object(services, 'soffice_path', return_value=None):
            r = self.json('post', f'/api/reviews/{self.case_id}/preview/', {'drafts': {'ppt': data}})
        self.assertIn('[편집] PPT 문구·도형 편집값 1개 반영', r.json()['log'])


def services_items(case):
    from .services import case_items
    return case_items(case)


def dbms_template():
    """'Ⅰ. 과제 개요 – 3. DBMS 구성' 견본 쪽이 있는 템플릿 (제목 + 구성 종류 글 + 오른쪽 서버 그림 + 견본 표)"""
    from PIL import Image
    from pptx.util import Inches
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.33), Inches(7.5)
    sl = prs.slides.add_slide(prs.slide_layouts[5])
    sl.shapes.title.text = 'Ⅰ. 과제 개요 – 3. DBMS 구성'
    sl.shapes.title.top, sl.shapes.title.height = 0, Inches(0.9)
    tb = sl.shapes.add_textbox(Inches(0.5), Inches(1.0), Inches(5), Inches(0.4))
    tb.text_frame.text = '■ DBMS 구성 종류'
    sl.shapes.add_table(3, 3, Inches(0.5), Inches(2), Inches(5), Inches(3)).table.cell(1, 2).text = '견본 100명'
    buf = io.BytesIO()
    Image.new('RGB', (40, 60), (200, 200, 200)).save(buf, 'PNG')
    buf.seek(0)
    sl.shapes.add_picture(buf, Inches(9), Inches(2.5), Inches(0.8), Inches(1.2))
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


class DbmsPageTest(TestCase):
    """DBMS 구성 쪽 (2026-12-15): DB 서버 고르기·기본값·발생량 계산·그림 형태·엔진이 그 쪽을 채움"""

    def setUp(self):
        self.items = aegis_items()
        for it in self.items:
            if it['name'] == 'P4M-AGS-DB-A/S':
                it['data']['sw'] = {'oracle_ee': 1}
                it['data']['os'] = 'RHEL 9'
        self.res = {'cells': {json.dumps(['■ Storage 용량 산정 근거', '', ['x'], 0], ensure_ascii=False):
                              {'E': 'DM DB', 'F': 365, 'G': 1700, 'H': 0.2}}}

    def page(self, items=None, data=None):
        from . import dbms
        return dbms.pages(items or self.items, data or {}, self.res, spec.Master(), None, 'AEGIS')

    def test_auto_values(self):
        p = self.page()[0]
        v = p['val']
        self.assertEqual([g['name'] for g in p['groups']], ['P4M-AGS-DB-A/S'])     # DBMS 라이선스가 잡힌 서버
        self.assertEqual((v['kind'], v['mode'], v['arch']), ('신규', 'Active/Standby', 'san'))   # SAN 스위치가 있음
        self.assertEqual((v['rto'], v['hours'], v['trans'], v['source']), ('4시간 이내', '상시(24hr)', 'OLTP', '정규형'))
        self.assertEqual((v['backup'], v['dr'], v['users']), ('스토리지 스냅샷 기능 활용', '없음', ''))
        self.assertEqual((v['dbtype'], v['os']), ('Oracle Enterprise 19c', 'RHEL 9'))
        self.assertEqual((v['daily'], v['total']), ('4.66GB / 12개월', '2.1TB'))   # 1700 ÷ 365, 1700 ÷ 0.8
        self.assertTrue(v['storage'].startswith('PureStorage X20, Usable'))

    def test_name_rule_and_pick_and_shapes(self):
        from . import dbms
        items = json.loads(json.dumps(self.items))
        for it in items:
            it.get('data', {}).pop('sw', None)
        self.assertEqual(dbms.auto_db_ids(items), [it['id'] for it in items if it['name'] == 'P4M-AGS-DB-A/S'])   # 이름에 DB
        no_san = [it for it in items if not (it['block'] == 'etc' and it.get('kind') == 'SAN')]
        self.assertEqual(self.page(no_san)[0]['val']['arch'], 'das')
        one = next(it for it in items if it['name'] == 'P4M-AGS-CTR')
        p = self.page(items, {'servers': [one['id']], 'pages': {'': {'async': True}}})[0]
        self.assertEqual((p['n'], p['val']['arch'], p['val']['mode']), (1, 'single', 'Active'))
        self.assertEqual(p['val']['dr'], 'DR Storage에 A-Sync')

    def test_kind_change(self):
        items = json.loads(json.dumps(self.items))
        old = dict(next(it for it in items if it['name'] == 'P4M-AGS-DB-A/S'), id=999, name='OLD-DB-A/S', origin='existing')
        self.assertEqual(self.page(items + [old])[0]['val']['kind'], '변경(교체)')
        # 같은 용도 서버를 더하면 증설 (ADMS27: 기존 DB + 신규 DB-S)
        same = json.loads(json.dumps(items))
        db = next(it for it in same if it['name'] == 'P4M-AGS-DB-A/S')
        db.update(name='MANL-ADMS-DB-S', qty=1)
        same.append(dict(db, id=998, name='MANL-ADMS-DB', origin='existing'))
        self.assertEqual(self.page(same)[0]['val']['kind'], '변경(증설)')

    def test_clean_and_strip_auto(self):
        from . import dbms
        raw = {'pages': {'': {'users': '100명 / 50명', 'rto': '4시간 이내', 'kind': '없는값', 'zz': 1, 'arch': 'das'}}}
        data = dbms.clean_data(raw, self.items)
        data = dbms.strip_auto(data, self.page(data=data))
        self.assertEqual(data, {'pages': {'': {'users': '100명 / 50명', 'arch': 'das'}}})   # 기본값과 같은 RTO·모르는 칸은 버림

    def test_engine_fills_template_page(self):
        from . import dbms
        data = {'pages': {'': {'users': '100명 / 50명'}}}
        wb = spec.build_workbook('AEGIS', self.items, spec.Master(), product='DM', res_data=self.res, dbms_data=data)
        self.assertEqual(wb[dbms.SHEET].sheet_state, 'hidden')
        with tempfile.TemporaryDirectory() as d:
            x, t, o = Path(d) / 'a.xlsx', Path(d) / 't.pptx', Path(d) / 'o.pptx'
            wb.save(x)
            t.write_bytes(dbms_template())
            _, log = make_ppt.run(x, t, o)
            self.assertIn('[완료] DBMS 구성: 슬라이드 1', log)
            sl = Presentation(str(o)).slides[0]
            texts = '\n'.join(sh.text_frame.text for sh in sl.shapes if sh.has_text_frame)
            self.assertIn('DBMS 구성', sl.shapes.title.text_frame.text)          # 제목 띠는 그대로
            self.assertIn('Oracle Enterprise 19c', texts)
            self.assertIn('SAN Switch', texts)
            tbl = next(sh.table for sh in sl.shapes if sh.has_table)
            cells = [tbl.cell(r, 2).text for r in range(len(tbl.rows))]
            self.assertIn('100명 / 50명', cells)
            self.assertNotIn('견본 100명', cells)                                   # 견본 표는 지움
            self.assertEqual(sum(1 for sh in sl.shapes if sh.shape_type == 13), 2)   # 템플릿 서버 그림을 2대로

    def test_not_made_until_saved(self):
        wb = spec.build_workbook('AEGIS', self.items, spec.Master(), res_data=self.res)   # dbms_data 없음
        from . import dbms
        self.assertNotIn(dbms.SHEET, wb.sheetnames)

    def test_gpu_formula(self):
        gpu = server('GPU-01', gpus=[{'model': 'L40', 'qty': 1}])
        ws = spec.build_workbook('T', [gpu], spec.Master())[spec.RESOURCE_SHEET]
        r = spec.RES_FIRST_ROW
        self.assertEqual(ws[f'AN{r}'].value, f'=IFERROR(AG{r}*AH{r}/AM{r},"")')
        self.assertEqual(ws[f'AJ{r}'].value, 'L40')

    def test_gpu_spec_auto(self):
        """GPU Spec (2026-12-21): 신규 GPU FP32·MEM = 사양 × 장수, 기준 GPU는 넣은 모델·수량으로. 직접 넣으면 그 값"""
        from catalog import gpu_spec
        from . import resource
        self.assertEqual({k: gpu_spec.find(k)['name'] for k in ('L4', 'NVIDIA L40S 48GB', 'L40', 'RTX PRO6000', 'NVIDIA RTX PRO 6000 Blackwell',
                                                                 'A100 40GB', 'A100 PCIe 80GB', 'H100 NVL', 'A10')},
                         {'L4': 'L4', 'NVIDIA L40S 48GB': 'L40S', 'L40': 'L40', 'RTX PRO6000': 'RTX PRO 6000 Blackwell Server Edition',
                          'NVIDIA RTX PRO 6000 Blackwell': 'RTX PRO 6000 Blackwell Server Edition', 'A100 40GB': 'A100 40GB PCIe',
                          'A100 PCIe 80GB': 'A100 80GB PCIe', 'H100 NVL': 'H100 NVL', 'A10': 'A10'})
        self.assertIsNone(gpu_spec.find('MI300X'))
        self.assertEqual({k: v for k, v in gpu_spec.total('RTX PRO6000', 2).items() if k != 'note'}, {'fp32': 240, 'mem': 192})
        a = dict(server('VectorDB', gpus=[{'model': 'L4', 'qty': 1}]), id=1)
        b = dict(server('LLM', gpus=[{'model': 'RTX PRO6000', 'qty': 2}]), id=2)
        c = dict(server('X', gpus=[{'model': 'MI300X', 'qty': 1}]), id=3)
        rows = {r['host']: r['auto'] for r in resource.rows([a, b, c])}
        self.assertEqual([(rows[h]['AL'], rows[h]['AM']) for h in ('VectorDB', 'LLM', 'X')], [(30.3, 24), (240, 192), (None, None)])
        self.assertIn('직접 입력', rows['X']['G_note'])
        res = {'rows': {'1': {'host': {'AD': 'T4', 'AE': 2}}, '2': {'host': {'AD': 'L40S', 'AE': 1, 'AM': 150}}}}
        ws = spec.build_workbook('T', [a, b, c], spec.Master(), res_data=res)[spec.RESOURCE_SHEET]
        got = {ws[f'D{r}'].value: tuple(ws[f'{col}{r}'].value for col in ('AF', 'AG', 'AL', 'AM'))
               for r in range(spec.RES_FIRST_ROW, spec.RES_FIRST_ROW + 3)}
        self.assertEqual(got, {'VectorDB': (16.2, 32, 30.3, 24), 'LLM': (91.6, 48, 240, 150), 'X': (None, None, None, None)})
        self.assertEqual(len(gpu_spec.table()), len(gpu_spec.GPUS))


class DbmsApiTest(ReviewBase):
    def test_get_save_and_preview_draft(self):
        from unittest import mock
        from . import services
        cid = self.json('post', '/api/reviews/', {'title': 'AEGIS', 'product': 'DM'}).json()['id']
        items = aegis_items()
        self.json('put', f'/api/reviews/{cid}/items/', {'items': items})
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', blank_template())}, HTTP_X_CSRFTOKEN=self.token)
        url = f'/api/reviews/{cid}/diagrams/dbms/'
        d = self.c.get(url).json()
        self.assertFalse(d['saved'])
        self.assertEqual(len(d['pages']), 1)
        with mock.patch.object(services, 'soffice_path', return_value=None):
            r = self.json('post', f'/api/reviews/{cid}/preview/', {})
            self.assertTrue(any('DBMS' in t['title'] for t in r.json()['titles']))    # 미리 보기는 저장 전에도 보임
        r = self.c.post(f'/api/reviews/{cid}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertNotIn('DBMS 구성: 슬라이드', r.json()['output']['log'])                 # PPT 만들기는 저장한 뒤에만
        with mock.patch.object(services, 'soffice_path', return_value=None):
            r = self.json('post', f'/api/reviews/{cid}/preview/', {'drafts': {'dbms': {'pages': {'': {'users': '10명'}}}}})
            self.assertTrue(any('DBMS' in t['title'] for t in r.json()['titles']))     # 화면 값으로 미리 보기
        r = self.json('put', url, {'data': {'pages': {'': {'users': '10명', 'rto': '4시간 이내'}}}})
        self.assertEqual(r.json()['data'], {'pages': {'': {'users': '10명'}}})
        self.assertTrue(r.json()['saved'])
        r = self.c.post(f'/api/reviews/{cid}/generate/', HTTP_X_CSRFTOKEN=self.token)
        self.assertIn('[완료] DBMS 구성: 슬라이드', r.json()['output']['log'])


class DbmsBaseValuesTest(DbmsPageTest):
    """기준 파일(수정본)의 DBMS 쪽 값을 기본값으로 (2026-12-15): v0.5 PPT에 사람이 채운 사용자 수·발생량이 화면에 비던 것"""

    def made_ppt(self, d, data):
        wb = spec.build_workbook('AEGIS', self.items, spec.Master(), product='DM', res_data=self.res, dbms_data=data)
        x, t, o = Path(d) / 'a.xlsx', Path(d) / 't.pptx', Path(d) / 'o.pptx'
        wb.save(x)
        t.write_bytes(dbms_template())
        make_ppt.run(x, t, o)
        return o

    def test_read_back_from_ppt(self):
        from . import dbms
        with tempfile.TemporaryDirectory() as d:
            o = self.made_ppt(d, {'pages': {'': {'users': 'ADMS27 : 50 / 25명', 'dr': 'DAQ Storage에 A-Sync', 'rto': '1시간 이내'}}})
            got = dbms.read_ppt_values(o)
        self.assertEqual(len(got), 1)
        v = got[0]
        self.assertEqual((v['users'], v['rto'], v['daily'], v['total']), ('ADMS27 : 50 / 25명', '1시간 이내', '4.66GB / 12개월', '2.1TB'))
        self.assertEqual((v['backup'], v['dr'], v['dbtype']), ('스토리지 스냅샷 기능 활용', 'DAQ Storage에 A-Sync', 'Oracle Enterprise 19c'))
        self.assertEqual(v['os'], 'RHEL 9')
        # 기준 PPT 값이 자동값보다 우선, 화면에서 고친 값이 그보다 우선
        res, self.res = self.res, {}
        p = dbms.pages(self.items, {'pages': {'': {'rto': '2시간 이내'}}}, {}, spec.Master(), None, 'AEGIS', base={'ppt': got})[0]
        self.res = res
        self.assertEqual((p['val']['users'], p['val']['daily'], p['val']['rto']), ('ADMS27 : 50 / 25명', '4.66GB / 12개월', '2시간 이내'))
        self.assertEqual((p['src']['users'], p['src']['daily']), ('ppt', 'ppt'))

    def test_excel_cells_used_when_not_saved(self):
        from . import dbms
        from . import resource
        ws = spec.build_workbook('AEGIS', self.items, spec.Master())[spec.RESOURCE_SHEET]
        sig = next(k.split('|')[1] for k in resource.input_map(ws, self.items).values() if k.startswith('c|') and 'Storage' in k)
        wb = spec.build_workbook('AEGIS', self.items, spec.Master(),
                                 res_data={'cells': {sig: {'E': 'DM DB', 'F': 365, 'G': 1700, 'H': 0.2}}})   # 수정본 엑셀에 사람이 넣은 값
        buf = io.BytesIO()
        wb.save(buf)
        cells = dbms.read_excel_cells(buf.getvalue())
        self.assertTrue(cells)
        p = dbms.pages(self.items, {}, {}, spec.Master(), None, 'AEGIS', base={'cells': cells})[0]
        self.assertEqual((p['val']['daily'], p['src']['daily']), ('4.66GB / 12개월', 'excel'))


class SofficeLockTest(TestCase):
    """LibreOffice 변환은 한 번에 하나 (2026-12-16, 미리 보기 중 탭을 빠르게 누르면 502)"""

    def test_second_waits_then_gives_up(self):
        import threading
        from assets.services import ValidationError
        from . import services
        hold, done = threading.Event(), threading.Event()

        def holder():
            with services.soffice_lock():
                hold.set()
                done.wait(5)
        t = threading.Thread(target=holder)
        t.start()
        hold.wait(5)
        with self.assertRaises(ValidationError):
            with services.soffice_lock(wait=0.5):
                pass
        done.set()
        t.join()
        with services.soffice_lock(wait=0.5):   # 앞 변환이 끝나면 들어감
            pass


def inline_jobs():
    """미리 보기 PDF 작업을 스레드 대신 그 자리에서 돌림 (테스트 DB 트랜잭션 안에서 보이게)"""
    from unittest import mock
    from . import preview_jobs

    class Now:
        def __init__(self, target=None, **kw):
            self.target = target

        def start(self):
            self.target()
    return mock.patch.object(preview_jobs.threading, 'Thread', Now)


class RunSofficeTest(TestCase):
    """시간 제한이 손주 프로세스(soffice.bin)까지 끝내는지 (2026-12-16, 운영 PDF 502)"""

    def test_timeout_kills_whole_group(self):
        import subprocess
        import tempfile
        import time
        from . import services
        with tempfile.TemporaryDirectory() as tmp:
            # 셸 → 자식 sleep (soffice → soffice.bin과 같은 모양), 자식이 출력 통로를 쥐고 있음
            t = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                services.run_soffice(['sh', '-c', 'sleep 30 & echo $! > pid; wait'], tmp, timeout=1)
            self.assertLess(time.monotonic() - t, 10)
            pid = int((Path(tmp) / 'pid').read_text())
            time.sleep(0.2)
            st = Path(f'/proc/{pid}/status')
            self.assertTrue(not st.exists() or 'State:\tZ' in st.read_text())   # 없거나 좀비(이미 죽음)


class RhelPremiumMigrationTests(TestCase):
    """catalog 0008·reviews 0028: RHEL 에디션 Enterprise → Premium (2026-12-16)"""

    def test_forward(self):
        import importlib
        from django.apps import apps
        from catalog.models import MasterList, PartCode, ValueAlias
        PartCode.objects.create(name='RedHatLinux 구독 9.5 Enterprise', key='code_RedHatLinux_구독_9_5_Enterprise', cis_code='Q430-138665')
        PartCode.objects.create(name='RedHatLinux 구독 9.4 Enterprise', key='code_RedHatLinux_구독_9_4_Enterprise', cis_code='Q430-1')
        PartCode.objects.create(name='RedHatLinux 구독 9.4 Premium', key='code_RedHatLinux_구독_9_4_Premium', cis_code='')
        PartCode.objects.create(name='Oracle 19C Enterprise', key='code_Oracle_19C_Enterprise', cis_code='Q430-9')
        MasterList.objects.create(name='RedHatLinux_구독_Edition', values=['Enterprise', 'Premium'])
        MasterList.objects.create(name='Oracle_Edition', values=['Enterprise', 'Standard'])
        case = ReviewCase.objects.create(title='rhel')
        row = SpecItem.objects.create(case=case, order=0, block='license', kind='OS', maker='RedHat', model='RedHatLinux 구독',
                                      data={'version': '9.5', 'edition': 'Enterprise', 'basis': 'rhel'})
        ora = SpecItem.objects.create(case=case, order=1, block='license', kind='DBMS', maker='Oracle', model='Oracle',
                                      data={'version': '19C', 'edition': 'Enterprise', 'basis': 'oracle_ee'})
        importlib.import_module('catalog.migrations.0008_rhel_premium').forward(apps, None)
        importlib.import_module('reviews.migrations.0028_rhel_premium').forward(apps, None)
        codes = {p.name: (p.key, p.cis_code) for p in PartCode.objects.all()}
        self.assertEqual(codes['RedHatLinux 구독 9.5 Premium'], ('code_RedHatLinux_구독_9_5_Premium', 'Q430-138665'))
        self.assertEqual(codes['RedHatLinux 구독 9.4 Premium'][1], 'Q430-1')        # 이미 있던 Premium에 코드만 옮김
        self.assertFalse(any(n.startswith('RedHatLinux') and n.endswith('Enterprise') for n in codes))
        self.assertIn('Oracle 19C Enterprise', codes)                               # Oracle은 그대로
        self.assertEqual(MasterList.objects.get(name='RedHatLinux_구독_Edition').values, ['Premium', 'Standard'])
        self.assertEqual(MasterList.objects.get(name='Oracle_Edition').values, ['Enterprise', 'Standard'])
        self.assertEqual(ValueAlias.objects.get(list_name='RedHatLinux_구독_Edition', alias='Enterprise').value, 'Premium')
        row.refresh_from_db(); ora.refresh_from_db()
        self.assertEqual((row.data['edition'], ora.data['edition']), ('Premium', 'Enterprise'))
