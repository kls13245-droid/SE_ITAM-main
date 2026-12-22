"""장비·부품 표기 통일 (2026-12-21) — catalog.spec_norm, catalog.spec_unify"""
from django.contrib.auth.models import User
from django.test import TestCase

from assets.models import FieldAsset, ServerAsset
from catalog.models import MasterList, ModelSpecLink, ValueAlias
from catalog.spec_norm import check_note, doc_spec, join_active, norm_model, split_active, split_pdu, split_spec
from catalog.spec_unify import run
from intake.models import IntakeRack, IntakeServer
from reviews.models import ReviewCase, SpecItem


class NormModelTest(TestCase):
    def test_server(self):
        cases = {
            'PowerEdge R650 Server': 'R650', 'DELL PowerEdge R750': 'R750', 'R660': 'R660', 'DELL R360': 'R360',
            'ProLiant DL360 Gen10 Plus 8SFF CTO Svr': 'DL360 Gen10+', 'ProLiant DL360 Gen10 8SFF Configure-to-order Server': 'DL360 Gen10',
            'DL360 gen10': 'DL360 Gen10', 'DL380gen9': 'DL380 Gen9', 'DL380 GEN9': 'DL380 Gen9',
            'DL20 Gen10 E-2224 1P 16G 2LFF Svr': 'DL20 Gen10', 'HPE DL380 Gen12': 'DL380 Gen12', 'ML350 Gen10': 'ML350 Gen10',
            '조립 PC': '조립PC', 'C4130': 'C4130',
        }
        for raw, want in cases.items():
            self.assertEqual(norm_model(raw)[0], want, raw)
            self.assertEqual(check_note(raw), '', raw)

    def test_server_check(self):
        """정할 수 없는 것은 그대로 두고 '확인 필요'. 랙·스위치는 그대로 두고 경고 없음"""
        self.assertEqual(norm_model('Gen10'), ('Gen10', '확인 필요: 모델 번호 없음'))
        self.assertTrue(check_note('PowerEdge R350XE Server'))
        for raw in ('42U 600x1075mm Adv G2 Kit Pllt Rack', 'Aruba Instant On 1830 48G Switch'):
            self.assertEqual(norm_model(raw)[0], raw)
            self.assertEqual(check_note(raw), '')

    def test_storage(self):
        cases = {'FA-X20R4': 'X20R4', 'FA X20 R4': 'X20R4', 'X204R4': 'X20R4', 'PURE X20': 'X20', 'FA-M10R2': 'M10R2',
                 'FA-405-2': 'FA-405', 'Unity 380': 'Unity380H', 'UNITY 380H': 'Unity380H',
                 'Unity 380 Hybrid / Unity 3U 15x3.5 DAE': 'Unity380H', 'MSA 2060 FC': 'MSA2060 FC', 'NS224NSM8E': 'NS224'}
        for raw, want in cases.items():
            self.assertEqual(norm_model(raw, 'storage')[0], want, raw)
        self.assertTrue(check_note('NETAPP Storage', 'storage'))
        self.assertEqual(norm_model('S5248F-ON', 'switch'), ('S5248F-ON', ''))   # 스위치는 그대로

    def test_active(self):
        self.assertEqual(split_active('FC(8/16/32)*48 (24Active)'), ('FC(8/16/32)*48', 24))
        self.assertEqual(split_active('SFP(1/10/25G)*24 & QSFP(100G)*4'), ('SFP(1/10/25G)*24 & QSFP(100G)*4', None))
        self.assertEqual(join_active('FC(8/16/32)*48', '24'), 'FC(8/16/32)*48 (24Active)')
        self.assertEqual(join_active('FC(8/16/32)*48', ''), 'FC(8/16/32)*48')

    def test_pdu(self):
        """Rack Spec은 본체만, PDU는 칸으로 (2026-12-22). 문서·랙 실장도에는 이어 붙인 글자"""
        self.assertEqual(split_pdu('42U/600mm x 1075mm/32A PDU * 4ea'), ('42U/600mm x 1075mm', 32, 4))
        self.assertEqual(split_pdu('42U/600 x 1200 x 1991(W x D x H)/63A PDU * 2ea'), ('42U/600 x 1200 x 1991(W x D x H)', 63, 2))
        self.assertEqual(split_pdu('42U/600mm x 1075mm'), ('42U/600mm x 1075mm', None, None))
        self.assertEqual(split_spec('FC(8/16/32)*48 (24Active)'), ('FC(8/16/32)*48', {'active': 24}))
        self.assertEqual(split_spec('42U/600mm x 1075mm/32A PDU * 4ea'), ('42U/600mm x 1075mm', {'pdu_amp': 32, 'pdu_qty': 4}))
        self.assertEqual(doc_spec({'spec': '42U/600mm x 1075mm', 'pdu_amp': 32, 'pdu_qty': 2}), '42U/600mm x 1075mm/32A PDU * 2ea')
        self.assertEqual(doc_spec({'spec': 'FC(8/16/32)*48', 'active': 24}), 'FC(8/16/32)*48 (24Active)')
        self.assertEqual(doc_spec({'spec': '42U/600mm x 1075mm'}), '42U/600mm x 1075mm')

    def test_rack_calc(self):
        """랙 실장도는 PDU 칸을 읽어 전력 계산, Dell 'W x D x H' 표기도 크기를 읽음"""
        from reviews import rack
        items = [{'block': 'etc', 'kind': 'Rack', 'model': 'Netshelter SX AR3300', 'qty': 1,
                  'data': {'spec': '42U/600 x 1200 x 1991(W x D x H)', 'pdu_amp': 63, 'pdu_qty': 4}}]
        r = rack.rack_specs(items)[0]
        self.assertEqual((r['width'], r['depth'], r['amp'], r['pdu_n']), (600, 1200, 63, 4))

    def test_save_normalizes(self):
        """monday CSV·화면·사내 입고 어디서 저장해도 표준 표기"""
        a = FieldAsset.objects.create(hostname='h1', model_name='ProLiant DL360 Gen11 8SFF NC CTO Server')
        self.assertEqual(a.model_name, 'DL360 Gen11')
        rack = IntakeRack.objects.create(name='IN-1')
        s = IntakeServer.objects.create(rack=rack, start_u=1, hostname='x', model_name='FA-X20R4', asset_type='storage')
        self.assertEqual(s.model_name, 'X20R4')


class UnifyTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        MasterList.objects.create(name='Spec_스위치_CISCO', values=['FC(8/16/32)*48 (24Active)'])
        MasterList.objects.create(name='Spec_스위치_DELL', values=['SFP(1/10/25G)*48 & QSFP(100G)*4 & QSFP-DD(200G)*2'])
        MasterList.objects.create(name='GPU_DL360_Gen12', values=['L4 24GB'])
        MasterList.objects.create(name='Spec_Rack_HPE', values=['42U/600mm x 1075mm/32A PDU * 4ea', '42U/600mm x 1075mm/32A PDU * 2ea'])
        ValueAlias.objects.create(list_name='Spec_스위치_CISCO', alias='32G 48Port (24Active)', value='FC(8/16/32)*48 (24Active)')
        case = ReviewCase.objects.create(title='t', created_by=self.user)
        self.san = SpecItem.objects.create(case=case, block='etc', kind='SAN', maker='CISCO', model='MDS9148T',
                                           data={'spec': 'FC(8/16/32)*48 (24Active)'})
        self.sw = SpecItem.objects.create(case=case, block='nw', kind='10G L2 Switch', maker='DELL', model='S4148F ON',
                                          data={'spec': 'SFP(1/10/25G)*48 & QSFP(100G)*4 & QSFP-DD(200G)*2'})
        self.sv = SpecItem.objects.create(case=case, block='server', kind='서버', maker='HPE', model='DL360 Gen12',
                                          data={'gpus': [{'model': 'L4 24GB', 'qty': 1}]})
        self.rk = SpecItem.objects.create(case=case, block='etc', kind='Rack', maker='HPE', model='Adv G2 Kit Pllt Rack',
                                          data={'spec': '42U/600mm x 1075mm/32A PDU * 2ea'})
        # 예전 표기로 들어 있는 장비 (save를 거치지 않고 넣음)
        a = FieldAsset.objects.create(hostname='h1', model_name='R650')
        FieldAsset.objects.filter(id=a.id).update(model_name='PowerEdge R650 Server')
        self.asset = a

    def test_preview_then_apply(self):
        report = run(apply=False)
        self.assertEqual(len(report['assets']), 1)
        self.assertEqual(len(report['items']), 4)
        self.assertEqual(FieldAsset.objects.get(id=self.asset.id).model_name, 'PowerEdge R650 Server')   # 미리 보기는 그대로
        self.assertFalse(ModelSpecLink.objects.exists())

        run(apply=True)
        self.assertEqual(FieldAsset.objects.get(id=self.asset.id).model_name, 'R650')
        self.assertEqual(FieldAsset.objects.get(id=self.asset.id).history.first().history_change_reason, 'Spec 통일')
        self.san.refresh_from_db()
        self.assertEqual(self.san.data, {'spec': 'FC(8/16/32)*48', 'active': 24})
        self.sw.refresh_from_db()
        self.assertEqual(self.sw.data['spec'], 'SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4')
        self.sv.refresh_from_db()
        self.assertEqual(self.sv.data['gpus'][0]['model'], 'L4')
        self.assertEqual(MasterList.objects.get(name='Spec_스위치_CISCO').values, ['FC(8/16/32)*48'])
        self.assertIn('SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4', MasterList.objects.get(name='Spec_스위치_DELL').values)
        self.assertEqual(MasterList.objects.get(name='GPU_DL360_Gen12').values, ['L4'])
        self.rk.refresh_from_db()
        self.assertEqual(self.rk.data, {'spec': '42U/600mm x 1075mm', 'pdu_amp': 32, 'pdu_qty': 2})
        self.assertEqual(MasterList.objects.get(name='Spec_Rack_HPE').values, ['42U/600mm x 1075mm'])
        self.assertEqual(ValueAlias.objects.get(list_name='Spec_Rack_HPE', alias='42U/600mm x 1075mm/32A PDU * 2ea').value, '42U/600mm x 1075mm')
        self.assertEqual(ModelSpecLink.objects.get(group='Rack', maker='HPE').spec, '42U/600mm x 1075mm')
        # 바뀐 값은 별칭으로, 'Active'가 붙은 별칭은 뗀 글자로
        self.assertEqual(ValueAlias.objects.get(list_name='Spec_스위치_CISCO', alias='FC(8/16/32)*48 (24Active)').value, 'FC(8/16/32)*48')
        self.assertEqual(ValueAlias.objects.get(list_name='Spec_스위치_CISCO', alias='32G 48Port').value, 'FC(8/16/32)*48')
        self.assertTrue(ModelSpecLink.objects.filter(maker='CISCO', spec='FC(8/16/32)*48').exists())

        again = run(apply=False)   # 두 번째는 바꿀 것 없음
        self.assertEqual(sum(len(v) for v in again.values()), 0)
