"""수정본 PPT에 숨긴 구매 사양이 없을 때 (2026-12-28, revision.compare)"""
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from pptx import Presentation

from . import ppt_embed, revision
from .services import doc_name
from .tests import ReviewBase, RevisionTest, _dl, _ppt_bytes, _set_cost_qty, make_irb_ppt
from .models import ReviewCase, SpecItem

_make_case, _generate = RevisionTest.make_case, RevisionTest.generate
del RevisionTest   # 여기서 다시 돌지 않게


def strip_mark(data):
    """PPT에서 ITAM 숨긴 값(Custom XML)만 뺀다"""
    prs = Presentation(io.BytesIO(data))
    pp = prs.part
    for rid, rel in list(pp.rels.items()):
        if rel.reltype == ppt_embed.CUSTOM_XML_REL and not rel.is_external and ppt_embed._is_ours(rel.target_part.blob):
            pp.rels.pop(rid)
    return _ppt_bytes(prs)


class MarkLostTest(ReviewBase):
    make_case, generate = _make_case, _generate

    def setUp(self):
        super().setUp()
        self.c.post('/api/reviews/template/', {'file': SimpleUploadedFile('template.pptx', make_irb_ppt())},
                    HTTP_X_CSRFTOKEN=self.token)

    def check(self, cid, data):
        r = self.c.post(f'/api/reviews/{cid}/revision/check/', {'file': SimpleUploadedFile(doc_name(ReviewCase.objects.get(id=cid), version='0.1') + '.pptx', data)},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['report']

    def make(self):
        cid = self.make_case()
        db = SpecItem.objects.get(case_id=cid, name='DMS-DB-A')
        db.data['nics'] = [{'model': '10G 2Port', 'qty': '2'}]
        db.save()
        return cid, db, _dl(self.c, self.generate(cid)['id'], 'pptx')

    def test_no_false_erase(self):
        """숨긴 값만 사라진 PPT → 바뀐 값 없음 (전에는 NIC·HBA·기존 장비 사양이 '(없음)'으로 나와 기본 체크됨)"""
        cid, _, data = self.make()
        lost = strip_mark(data)
        self.assertIsNone(ppt_embed.read(lost))
        rep = self.check(cid, lost)
        self.assertEqual(rep['changes'], [])
        self.assertTrue(any('숨겨 둔 구매 사양이 없어' in n for n in rep['notes']))

    def test_real_edit_still_found(self):
        """숨긴 값이 없어도 사람이 고친 칸은 그대로 찾음, ITAM에서도 바뀐 칸은 '양쪽 변경'"""
        cid, db, data = self.make()
        prs = Presentation(io.BytesIO(strip_mark(data)))
        _set_cost_qty(prs, 'Memory', 8)
        data = _ppt_bytes(prs)
        rep = self.check(cid, data)
        self.assertEqual([(c['path'], c['status'], c['pick']) for c in rep['changes']], [('data.mem_qty', 'ok', True)])
        db.data['mem_qty'] = 16
        db.save()
        self.assertEqual([(c['status'], c['pick']) for c in self.check(cid, data)['changes']], [('conflict', False)])

    def test_erase_not_picked(self):
        """수정본에서 값이 정말 없어진 칸은 '값 삭제'로, 기본 선택 안 함"""
        row = lambda **d: {'block': 'server', 'name': 'S1', 'model': 'R760', 'qty': 1, 'id': 5, 'data': d}
        full, less = row(cpu='A', cpu_qty=2), row(cpu='A', cpu_qty='')
        out = revision._diff_items([full], [less], [full], [full], 'pptx')
        self.assertEqual([(c['path'], c['after'], c['erase'], bool(c['caution'])) for c in out], [('data.cpu_qty', '(없음)', True, True)])

    def test_renamed_host_keeps_row(self):
        """장비명만 바뀐 줄은 삭제·추가가 아니라 '장비명' 변경 (줄 id 유지 → 랙·리소스 산정 편집값이 남음)"""
        row = lambda name, **kw: {'block': 'server', 'name': name, 'maker': 'HPE', 'model': 'DL360 Gen12', 'qty': 1,
                                  'data': {'cpu': 'A', 'nics': [{'model': '10G', 'qty': 2}]}, **kw}
        old, new = row('VectorDB', id=5), row('P4M-AGS- VDB', data={'cpu': 'B', 'nics': []})
        out = revision._diff_items([old], [new], [old], [old], 'pptx')
        self.assertEqual([(c['type'], c['path'], c['after'], c['item_id']) for c in out],
                         [('field', 'name', 'P4M-AGS-VDB', 5), ('field', 'data.cpu', 'B', 5)])
        # 같은 모델이 둘 이상 바뀌면 짝을 알 수 없음 → 추가·삭제 그대로
        old2, new2 = row('LLM', id=6), row('P4M-AGS-LLM')
        out = revision._diff_items([old, old2], [new, new2], [old, old2], [old, old2], 'pptx')
        self.assertEqual(sorted(c['type'] for c in out), ['add', 'add', 'remove', 'remove'])

    def test_ppt_notation_only(self):
        """PPT에 코어·클럭·용량을 덧붙인 표기 차이는 변경이 아님, 진짜 다른 부품은 변경"""
        same = revision._same_notation
        self.assertTrue(same('data.cpu', 'Xeon 6515P', 'Xeon 6515P (16코어, 2.3GHz)'))
        self.assertFalse(same('data.cpu', 'Xeon 6515P', 'Xeon 6517P (16코어, 2.3GHz)'))
        gpu = lambda m, q=2: [{'model': m, 'qty': q}]
        self.assertTrue(same('data.gpus', gpu('RTX PRO6000', '2'), gpu('RTX PRO 6000 96GB')))
        self.assertFalse(same('data.gpus', gpu('A100 40GB'), gpu('A100 80GB')))
        self.assertFalse(same('data.gpus', gpu('RTX PRO6000'), gpu('RTX PRO 6000 96GB', 4)))

    def test_standard_spec_wins(self):
        """같은 모델은 기준정보 표준 표기 하나로: 문서 표기는 변경이 아니라 안내, ITAM이 표준과 다르면 표준으로 고침 (2026-12-28)"""
        from catalog.models import ModelSpecLink
        std = 'RJ45(1G)*48 & SFP(1G)*4'
        ModelSpecLink.objects.create(group='스위치', maker='ARUBA', model='JL814A InstantON 1830', spec=std)
        sw = {'id': 9, 'block': 'nw', 'kind': '1G L2 Switch', 'name': '', 'maker': 'ARUBA', 'model': 'JL814A InstantON 1830',
              'qty': 1, 'origin': 'existing', 'data': {'spec': 'RJ45(10/100/1000)*48 & SFP(1/10/25GbE)*4'}}
        self.assertEqual(revision._row_key(sw), ('HW', '1GL2스위치'))   # 비운 이름은 자동 이름으로 찾음
        links = revision.standard_specs([sw])
        self.assertEqual(links, {9: std})
        self.assertEqual([(c['src'], c['after']) for c in revision._standard_changes([sw], links)], [('기준정보', std)])
        self.assertEqual(revision._standard_changes([dict(sw, data={'spec': std})], links), [])
        old = {'host': '1G L2 스위치', 'maker': 'ARUBA', 'model': 'JL814A InstantON 1830', 'spec': sw['data']['spec'],
               'use': '', 'qty': 1, 'origin': 'existing'}
        doc = dict(old, model='1830 (JL814A)', spec='10/100/1000 RJ45 ×48, 1G SFP ×4', use='1G 내부망 스위치')
        ch, notes = revision._diff_hw_table([old], [doc], [sw], links)
        self.assertEqual([(c['path'], c['after']) for c in ch], [('data.ppt_use', '1G 내부망 스위치')])
        self.assertEqual([(i['label'], i['value']) for i in notes[0]['items']], [('모델', 'JL814A InstantON 1830'), ('Spec', std)])
        # 엑셀에서 Spec 표기를 바꿔도 표준이 있으면 변경이 아님
        self.assertEqual(revision._diff_items([sw], [dict(sw, data={'spec': '1G*48'})], [], [sw], 'xlsx', links), [])
        # 아예 다른 모델로 고친 것은 확인할 것
        ch, notes = revision._diff_hw_table([old], [dict(old, model='S5248F-ON')], [sw], links)
        self.assertEqual([(c['path'], bool(c['caution'])) for c in ch], [('model', True)])
        self.assertEqual(notes, [])

    def test_switch_kind_from_name(self):
        """스위치 유형은 장비 이름의 속도로 (Spec의 업링크 25GbE 때문에 1G가 25G L3로 읽히던 것)"""
        from .ppt_read import _nw_kind
        self.assertEqual(_nw_kind('1G L2 스위치', 'RJ45(10/100/1000)*48 & SFP(1/10/25GbE)*4'), '1G L2 Switch')
        self.assertEqual(_nw_kind('10G L2 Switch', 'SFP(1/10/25G)*48'), '10G L2 Switch')
        self.assertEqual(_nw_kind('Private Switch', 'SFP(1/10/25G)*48'), '25G L2 Switch')
        self.assertEqual(_nw_kind('25G L3 스위치', 'SFP(1/10/25G)*48'), '25G L3 Switch')   # 적혀 있으면 그대로
