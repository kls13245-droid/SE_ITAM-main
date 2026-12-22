"""CIS 코드 관리 탭 (2026-12-22): PPT에서 채우기 · ETC 세부 구분 · 단위·Spec 표시 · 벤더 표기 통일"""
from django.core.files.base import ContentFile

from catalog.models import CpuSpec, MasterList, ModelSpecLink, PartCode, ValueAlias

from .models import ReviewCase, SpecItem
from .tests import ReviewBase, make_cost_ppt


def cost(*rows):
    """[(제품, 사양, CIS)] → 비용 표 PPT"""
    return make_cost_ppt([['HW', 'SVR', 'DELL', prod, sp, '1', '', '', cis, 'N/A', '', ''] for prod, sp, cis in rows])


class FillFromPptTest(ReviewBase):
    def case(self, title, ppt=None):
        c = ReviewCase.objects.create(title=title, source_ppt_name=f'{title}.pptx' if ppt else '')
        if ppt:
            c.source_ppt.save(f'{title}.pptx', ContentFile(ppt))
        return c

    def server(self, case, maker, **data):
        PartCode.objects.get_or_create(name=f'{maker}서버 WAR', defaults={'key': f'code_{maker}서버_WAR', 'cis_code': 'Q430-000009'})
        return SpecItem.objects.create(case=case, block='server', name=maker, maker=maker, data=data)

    def ppt(self, case):
        r = self.c.post('/api/reviews/master/codes/ppt/', {'case': case.id}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def apply(self, d):
        rows = [{'match_id': e['match']['id'] if e['match'] else None, 'name': e['name'], 'key': e['key'], 'cis': e['cis'],
                 'category': e['category'], 'vendor': e.get('target_vendor', '')} for e in d['rows'] if e['checked']]
        return self.json('post', '/api/reviews/master/codes/apply/', {'source': 'ppt', 'source_note': 'x', 'rows': rows})

    def missing(self):
        return self.c.get('/api/reviews/master/?missing=1').json()['missing_codes']

    def test_same_gpu_on_two_makers(self):
        """DELL·HPE 서버가 같은 GPU를 쓰면 채우기가 '이미 있습니다' 오류로 전부 취소되던 것"""
        c = self.case('A', cost(('GPU', 'L4', 'Q430-000001')))
        for mk in ('DELL', 'HPE'):
            self.server(c, mk, gpus=[{'model': 'L4', 'qty': 1}])
        r = self.apply(self.ppt(c))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.missing(), [])

    def test_empty_common_code_on_two_makers(self):
        PartCode.objects.create(name='L4', key='code_L4', cis_code='', category='gpu')
        c = self.case('A', cost(('GPU', 'L4', 'Q430-000001')))
        for mk in ('DELL', 'HPE'):
            self.server(c, mk, gpus=[{'model': 'L4', 'qty': 1}])
        r = self.apply(self.ppt(c))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(PartCode.objects.get(name='L4').cis_code, 'Q430-000001')

    def test_disk_missing_is_per_vendor(self):
        """DISK는 벤더마다 한 줄: 한 심의건에서 DELL·HPE가 같이 없으면 둘 다 보여 준다 (하나 채우면 다른 하나가 새로 나오던 것)"""
        c = self.case('A')
        for mk in ('DELL', 'HPE'):
            self.server(c, mk, disks=[{'type': 'M.2', 'size': '480', 'unit': 'GB', 'qty': 2}])
        self.assertEqual([(m['name'], m['vendor']) for m in self.missing()], [('M.2 480', 'DELL'), ('M.2 480', 'HPE')])

    def test_blank_common_with_other_vendor_row(self):
        """공통 줄이 비어 있고 DELL 줄만 있으면 HPE 줄이 없는 것으로 알려 준다"""
        PartCode.objects.create(name='M.2 480', key='code_M_2_480', category='disk')
        PartCode.objects.create(name='M.2 480', key='code_M_2_480', category='disk', vendor='DELL', cis_code='Q430-000001')
        c = self.case('A')
        for mk in ('DELL', 'HPE'):
            self.server(c, mk, disks=[{'type': 'M.2', 'size': '480', 'unit': 'GB', 'qty': 2}])
        self.assertEqual([(m['name'], m['vendor']) for m in self.missing()], [('M.2 480', 'HPE')])

    def test_fill_all_cases_at_once_with_reasons(self):
        a = self.case('A', cost(('GPU', 'L4', 'Q430-000001')))
        b = self.case('B', cost(('GPU', 'L4', 'Q430-000001'), ('GPU', 'A30', 'Q430-000002')))
        n = self.case('N')
        self.server(a, 'DELL', gpus=[{'model': 'L4', 'qty': 1}, {'model': 'L40', 'qty': 1}])
        self.server(b, 'HPE', gpus=[{'model': 'L4', 'qty': 1}, {'model': 'A30', 'qty': 1}])
        self.server(n, 'HPE', gpus=[{'model': 'A16', 'qty': 1}])
        d = self.c.get('/api/reviews/master/codes/fillable/').json()
        self.assertEqual(sorted((e['name'], e['cis'], e['checked']) for e in d['rows']),
                         [('A30', 'Q430-000002', True), ('L4', 'Q430-000001', True)])
        self.assertEqual({u['name']: u['reason'] for u in d['unresolved']},
                         {'L40': 'PPT 비용 표에 이 품목의 CIS가 없음', 'A16': '올린 원본 PPT가 없는 심의건'})
        self.assertEqual(self.apply(d).status_code, 200)
        d = self.c.get('/api/reviews/master/codes/fillable/').json()
        self.assertEqual(d['rows'], [])                       # 채운 뒤에는 남지 않는다
        self.assertEqual({m['name'] for m in self.missing()}, {'L40', 'A16'})

    def test_different_codes_between_cases_are_not_checked(self):
        for t, cis in (('A', 'Q430-000001'), ('B', 'Q430-000002')):
            self.server(self.case(t, cost(('GPU', 'L4', cis))), 'DELL', gpus=[{'model': 'L4', 'qty': 1}])
        d = self.c.get('/api/reviews/master/codes/fillable/').json()
        self.assertEqual([(e['action'], e['checked']) for e in d['rows']], [('conflict', False)] * 2)
        self.assertEqual({e['case_title'] for e in d['rows']}, {'A', 'B'})

    def test_broken_ppt_does_not_stop_others(self):
        self.server(self.case('BAD', b'not a ppt'), 'DELL', gpus=[{'model': 'L40', 'qty': 1}])
        self.server(self.case('OK', cost(('GPU', 'L4', 'Q430-000001'))), 'DELL', gpus=[{'model': 'L4', 'qty': 1}])
        d = self.c.get('/api/reviews/master/codes/fillable/').json()
        self.assertEqual([e['name'] for e in d['rows']], ['L4'])
        self.assertIn('PPT 파일을 열 수 없습니다', d['unresolved'][0]['reason'])

    def test_disk_shared_by_two_makers_needs_check(self):
        """PPT 한 줄의 DISK 코드를 DELL·HPE 둘 다에 자동으로 넣지 않는다"""
        c = self.case('A', cost(('NVMe', '3.84TB', 'Q430-000001')))
        for mk in ('DELL', 'HPE'):
            self.server(c, mk, disks=[{'type': 'NVMe', 'size': '3.84', 'unit': 'TB', 'qty': 2}])
        d = self.c.get('/api/reviews/master/codes/fillable/').json()
        self.assertEqual([(e['vendor'], e['checked'], e['vendor_check']) for e in d['rows']], [('DELL', False, True), ('HPE', False, True)])
        from .cis_sync import auto_fill_from_ppt
        with c.source_ppt.open('rb') as f:
            self.assertEqual(auto_fill_from_ppt(c, f.read()), [])


class CodeInfoTest(ReviewBase):
    def add(self, **d):
        return self.json('post', '/api/reviews/master/codes/', d)

    def test_unit_spec_and_etc_subtype(self):
        CpuSpec.objects.create(name='Xeon 6515P', clock='2.3', cores='16')
        MasterList.objects.create(name='서버모델_DELL', values=['R670'])
        MasterList.objects.create(name='모델_KVM_ATEN', values=['CL5708'])
        ModelSpecLink.objects.create(group='스위치', maker='DELL', model='S5248F', spec='25G*48')
        ModelSpecLink.objects.create(group='스위치', maker='HPE', model='SN3600B', spec='FC(8/16/32)*24')
        ModelSpecLink.objects.create(group='Rack', maker='HPE', model='G2 Rack', spec='42U/600mm x 1075mm')
        case = ReviewCase.objects.create(title='A')
        SpecItem.objects.create(case=case, block='etc', kind='SAN', model='DS-6620B', qty=1, data={})
        for n, c in (('Xeon 6515P', 'cpu'), ('L4', 'gpu'), ('NVMe 3.84', 'disk'), ('M.2 480', 'disk'), ('DDR5 64', 'memory'), ('R670', 'server'),
                     ('S5248F', 'etc'), ('SN3600B', 'etc'), ('G2 Rack', 'etc'), ('CL5708', 'etc'), ('DS-6620B', 'etc'), ('뭔가', 'etc')):
            PartCode.objects.create(name=n, key='code_' + n, category=c)
        by = {p['name']: p for p in self.c.get('/api/reviews/master/').json()['codes']}
        self.assertEqual({n: by[n]['spec'] for n in ('Xeon 6515P', 'L4', 'NVMe 3.84', 'M.2 480', 'DDR5 64', 'R670', 'S5248F', '뭔가')},
                         {'Xeon 6515P': '16코어 · 2.3GHz', 'L4': 'GPU 메모리 24GB', 'NVMe 3.84': 'NVMe · 용량 3.84TB',
                          'M.2 480': 'M.2 · 용량 480GB', 'DDR5 64': 'DDR5 · 1개 64GB', 'R670': 'DELL', 'S5248F': 'DELL · 25G*48', '뭔가': ''})
        self.assertEqual({n: by[n]['subtype'] for n in ('S5248F', 'SN3600B', 'G2 Rack', 'CL5708', 'DS-6620B', '뭔가', 'L4')},
                         {'S5248F': 'switch', 'SN3600B': 'san', 'G2 Rack': 'rack', 'CL5708': 'kvm', 'DS-6620B': 'san', '뭔가': 'other', 'L4': ''})
        # 직접 고르면 그 값, 분류를 바꾸면 지워진다
        url = f"/api/reviews/master/codes/{by['뭔가']['id']}/"
        d = self.json('put', url, {'subtype': 'pdu'}).json()
        self.assertEqual((d['subtype'], d['subtype_auto']), ('pdu', False))
        self.assertEqual(self.json('put', url, {'subtype': 'xx'}).status_code, 400)
        self.assertEqual(self.json('put', url, {'category': 'server'}).json()['subtype'], '')

    def test_auto_key_matches_what_engine_looks_up(self):
        """이름 관리자 칸 없이 넣어도 심의가 찾는 열쇠와 같아야 한다 (단위를 붙여 적어도)"""
        got = [self.add(name=n, category=c).json() for n, c in (('NL-SAS 12TB', 'disk'), ('M.2 480 GB', 'disk'), ('DDR5 64GB', 'memory'), ('SSD 480TB', 'disk'))]
        self.assertEqual([(g['name'], g['key'], g['unit_name']) for g in got],
                         [('NL-SAS 12', 'code_NL-SAS_12', 'NL-SAS 12TB'), ('M.2 480', 'code_M_2_480', 'M.2 480GB'),
                          ('DDR5 64', 'code_DDR5_64', 'DDR5 64GB'), ('SSD 480TB', 'code_SSD_480', '')])

    def test_name_differs_only_in_spelling(self):
        self.add(name='DL20 Gen11', category='server')
        for n in ('DL20_Gen11', 'dl20gen11', 'DL20-Gen11'):
            self.assertEqual(self.add(name=n, category='server').status_code, 400, n)
        self.add(name='BATCH', category='mirero')
        self.assertEqual(self.add(name='BATCH+', category='mirero').status_code, 201)   # '+'는 다른 제품


class VendorTest(ReviewBase):
    def setUp(self):
        super().setUp()
        MasterList.objects.create(name='제조사_스토리지', values=['PURESTORAGE', 'NETAPP'])
        MasterList.objects.create(name='제조사_서버', values=['DELL', 'HPE'])

    def add(self, name, vendor, **d):
        return self.json('post', '/api/reviews/master/codes/', {'name': name, 'vendor': vendor, 'category': 'disk', **d})

    def test_saved_with_registered_spelling(self):
        for i, v in enumerate(('PURE', '퓨어', 'Pure Storage', 'purestorage')):
            self.assertEqual(self.add(f'NVMe {i + 1}', v).json()['vendor'], 'PURESTORAGE', v)
        self.assertEqual(self.add('SSD 480', '퓨어스토리지').json()['vendor'], 'PURESTORAGE')
        self.assertEqual(self.add('SSD 480', 'PURE').status_code, 400)               # 같은 품목·같은 벤더

    def test_new_vendor_needs_confirm(self):
        r = self.add('SSD 480', 'SOLIDIGM')
        self.assertEqual(r.status_code, 400)
        self.assertIn('등록되지 않은 벤더', r.json()['error'])
        self.assertEqual(self.add('SSD 480', 'SOLIDIGM', vendor_new=True).status_code, 201)
        self.assertEqual(self.add('SSD 960', 'Solidigm').json()['vendor'], 'SOLIDIGM')   # 다음부터는 등록된 표기

    def test_maker_list_rejects_other_spelling(self):
        r = self.json('post', '/api/reviews/master/lists/add/', {'name': '제조사_스토리지', 'value': 'PURE'})
        self.assertEqual(r.status_code, 400)
        m = MasterList.objects.get(name='제조사_스토리지')
        url = f'/api/reviews/master/lists/{m.id}/'
        self.assertEqual(self.json('put', url, {'values': ['PURESTORAGE', 'NETAPP', '퓨어']}).status_code, 400)
        self.assertEqual(self.json('put', url, {'values': ['PURE', 'NETAPP']}).status_code, 200)      # 이름 바꾸기는 됨

    def test_groups_and_unify(self):
        mk = lambda n, v, c='': PartCode.objects.create(name=n, key='code_' + n.replace(' ', '_'), vendor=v, cis_code=c, category='disk')  # noqa: E731
        mk('A 1', 'PURE'), mk('A 2', '퓨어'), mk('A 3', 'PURESTORAGE'), mk('A 4', 'P사'), mk('A 3', 'P사')
        d = self.c.get('/api/reviews/master/?missing=1').json()
        self.assertEqual([(g['to'], sorted(v['name'] for v in g['variants'])) for g in d['vendor_groups']],
                         [('PURESTORAGE', ['PURE', 'PURESTORAGE', '퓨어'])])
        r = self.json('post', '/api/reviews/master/codes/vendors/', {'to': 'PURESTORAGE', 'from': ['PURE', '퓨어', 'P사']})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['changed'], r.json()['skipped'], r.json()['vendor_groups']), (3, ['A 3 (P사)'], []))
        self.assertEqual(self.add('A 5', 'p사').json()['vendor'], 'P사')      # 못 합친 품목이 남아 있는 동안은 그 표기도 등록된 벤더
        PartCode.objects.filter(vendor='P사').delete()
        self.assertEqual(self.add('A 6', 'p사').json()['vendor'], 'PURESTORAGE')   # 합친 표기를 기억
        self.assertTrue(ValueAlias.objects.filter(list_name='벤더', alias='P사').exists())
        self.assertEqual(self.json('post', '/api/reviews/master/codes/vendors/', {'to': '없는벤더', 'from': ['DELL']}).status_code, 400)
