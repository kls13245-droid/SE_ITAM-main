"""사이트 기준표 맞추기 + 랙 임시 정리(arrange_sites) 테스트 (2026-12-16)"""
import json
import re
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from .models import Building, Campus, FieldAsset, Rack, ServerAsset
from .site_arrange import arrange, undo
from .site_standard import SITE_STANDARD, find_building, match_building, match_site, tokens


def site(code):
    return next(s for s in SITE_STANDARD if s["code"] == code)


class SiteStandardTest(TestCase):
    def test_match_rules(self):
        self.assertEqual(match_site("화성")["code"], "H")
        self.assertEqual(match_site(" c ")["code"], "C")
        self.assertIsNone(match_site("Foundry"))
        H, P = site("H"), site("P")
        self.assertEqual(match_building(H, "16L"), ("16", "line"))
        self.assertEqual(match_building(H, "16"), ("16", "dc"))
        self.assertEqual(match_building(H, "H16L"), ("16", "line"))
        self.assertEqual(match_building(H, "SRD"), ("SRD", "dc"))      # 끝 D 를 떼지 않고 먼저 그대로
        self.assertEqual(match_building(P, "P1D"), ("P1", "dc"))
        self.assertEqual(match_building(P, "p2 l"), ("P2", "line"))
        self.assertEqual(match_building(P, "P2F"), ("P2", "wing"))
        # 'P1 D/C' 처럼 띄어쓰기·/ 가 있는 이름 (2026-12-16 실제 서버에서 '기타'로 빠지던 것)
        self.assertEqual(match_building(P, "P1 D/C"), ("P1", "dc"))
        self.assertEqual(match_building(P, "P2 d/c"), ("P2", "dc"))
        self.assertEqual(match_building(P, "P1DC"), ("P1", "dc"))
        self.assertEqual(match_building(P, "P1-L"), ("P1", "line"))
        self.assertEqual(match_building(P, "P3 라인"), ("P3", "line"))
        self.assertEqual(match_building(H, "16 D/C"), ("16", "dc"))
        self.assertIsNone(match_building(P, "P1 D/C 2층"))
        self.assertIsNone(match_building(H, "AI 클러스터동"))
        self.assertIsNone(match_building(H, "16L, 17L"))
        # 낱말 → 사이트 (건물 코드는 사이트끼리 겹치지 않음)
        self.assertEqual(find_building("15L")[0]["code"], "H")
        self.assertEqual(find_building("5L")[0]["code"], "K")
        self.assertEqual(find_building("S2")[0]["code"], "S")
        self.assertIsNone(find_building("5", numbers_ok=False))         # 위치 글의 숫자만 낱말은 안 봄
        self.assertEqual(find_building("5L", numbers_ok=False)[1], "5")
        self.assertEqual(tokens("16L, 17L BlueCats"), ["16L", "17L", "BLUECATS"])

    def test_same_table_as_screen(self):
        """화면 siteStandard.js 의 표와 같아야 한다."""
        js = (Path(settings.BASE_DIR) / "frontend/src/components/siteStandard.js").read_text(encoding="utf-8")
        rows = re.findall(r"\{ code: '(\w)', name: '([^']+)', region: '([^']+)', buildings: \[([^\]]*)\] \}", js)
        self.assertEqual([(c, n, r, re.findall(r"'([^']+)'", b)) for c, n, r, b in rows],
                         [(s["code"], s["name"], s["region"], s["buildings"]) for s in SITE_STANDARD])


class ArrangeSitesTest(TestCase):
    def setUp(self):
        foundry = Campus.objects.create(name="Foundry")
        self.b1617 = Building.objects.create(campus=foundry, name="16L, 17L")
        self.ai = Building.objects.create(campus=foundry, name="AI 클러스터동")
        self.r1 = Rack.objects.create(building=self.b1617, name="BlueCats-RACK-01", location="자동 배치")
        self.r_ai = Rack.objects.create(building=self.ai, name="GPU-RACK-01", location="3층 B열 5번")
        fa = FieldAsset.objects.create(hostname="bc-app", site_group="16L, 17L BlueCats", complex="Foundry")
        self.sv = ServerAsset.objects.create(rack=self.r1, hostname="bc-app", start_u=1, size_u=2, field_asset=fa)
        memory = Campus.objects.create(name="Memory")
        p1d = Building.objects.create(campus=memory, name="P1D")
        self.r_p1d = Rack.objects.create(building=p1d, name="MiDEWS-RACK-01")
        Building.objects.create(campus=memory, name="P4L")               # 랙 없는 빈 건물
        # 이미 기준대로 있는 화성 16L 에 같은 이름 랙
        hs = Campus.objects.create(name="화성")
        self.hs16 = Building.objects.create(campus=hs, name="16L")
        self.r_hs = Rack.objects.create(building=self.hs16, name="BlueCats-RACK-01")
        legacy = Campus.objects.create(name="판교 IDC-1")
        self.r_pg = Rack.objects.create(building=Building.objects.create(campus=legacy, name="A열"), name="CORE-RACK-01")
        # 위치 글로 찾기
        etc = Building.objects.create(campus=legacy, name="임시동")
        self.r_loc = Rack.objects.create(building=etc, name="R-9", location="T1 2층")
        self.fa = fa

    def snapshot(self):
        return {r.id: (r.building.campus.name, r.building.name, r.name) for r in Rack.objects.select_related("building__campus")}

    def test_dry_run_changes_nothing(self):
        before = self.snapshot()
        r = arrange(apply=False)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(r["moved"]), 3)
        self.assertFalse(Campus.objects.filter(name="평택").exists())

    def test_apply_and_undo(self):
        before = self.snapshot()
        r = arrange(apply=True)
        now = self.snapshot()
        # 16L, 17L → 화성 16L (같은 이름 랙이 있어 이름 뒤에 원래 건물)
        self.assertEqual(now[self.r1.id], ("화성", "16L", "BlueCats-RACK-01 (16L, 17L)"))
        self.assertEqual(now[self.r_hs.id], ("화성", "16L", "BlueCats-RACK-01"))
        self.assertEqual(now[self.r_p1d.id], ("평택", "P1D", "MiDEWS-RACK-01"))
        self.assertEqual(now[self.r_loc.id], ("테일러", "T1", "R-9"))
        # 맞는 낱말이 없으면 그대로 ('3층 B열 5번' 의 5 는 기흥 5 로 보지 않음)
        r1 = Rack.objects.get(id=self.r1.id)
        self.assertEqual(r1.location, "16L, 17L · 자동 배치")          # 원래 건물 이름을 위치에 남김
        self.assertEqual(now[self.r_ai.id], ("Foundry", "AI 클러스터동", "GPU-RACK-01"))
        self.assertEqual(now[self.r_pg.id], ("판교 IDC-1", "A열", "CORE-RACK-01"))
        # 빈 건물 P4L 도 평택으로, 비게 된 Memory 캠퍼스·16L,17L 건물·임시동은 지움
        self.assertTrue(Building.objects.filter(campus__name="평택", name="P4L").exists())
        self.assertFalse(Campus.objects.filter(name="Memory").exists())
        self.assertFalse(Building.objects.filter(name="16L, 17L").exists())
        self.assertFalse(Building.objects.filter(name="임시동").exists())
        self.assertTrue(Campus.objects.filter(name="판교 IDC-1").exists())
        # 서버 현황 글자는 그대로, 랙 장비엔 이력
        self.fa.refresh_from_db()
        self.assertEqual((self.fa.complex, self.fa.site_group), ("Foundry", "16L, 17L BlueCats"))
        self.assertIn("사이트 정리(임시)", self.sv.history.first().history_change_reason)

        n = undo(json.loads(json.dumps(r["backup"])))
        self.assertEqual(n, 3)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(Building.objects.filter(campus__name="Memory", name="P4L").exists())
        self.assertFalse(Campus.objects.filter(name__in=["평택", "테일러"]).exists())

    def test_hostname_clash_skips(self):
        ServerAsset.objects.create(rack=self.r_hs, hostname="BC-APP", start_u=10, size_u=1)
        r = arrange(apply=True)
        self.assertEqual(self.snapshot()[self.r1.id][:2], ("Foundry", "16L, 17L"))
        self.assertTrue(any("같은 호스트명" in x for x in r["skipped"]))
        self.assertTrue(Building.objects.filter(name="16L, 17L").exists())

    def test_command(self):
        out = StringIO()
        call_command("arrange_sites", stdout=out)
        self.assertIn("[확인만] 옮김 3개", out.getvalue())
        self.assertEqual(self.snapshot()[self.r1.id][1], "16L, 17L")
