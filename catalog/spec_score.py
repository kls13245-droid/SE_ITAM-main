"""CPU 성능 점수 (SPEC CPU) — 가져오기와 계산 (2026-12-15 강재규)

계산식 (고객사 삼성전자 AI센터 지원그룹 안내, 2025-01 메일 + 받은 값으로 검증):
  1) spec.org CPU2017 전체 결과 파일에서 'Processor'와 '# Chips'가 같은 결과만 고른다
  2) 4종(CINT2017rate · CFP2017rate · CINT2017 · CFP2017)마다 Base Result 평균
  3) 그 4개 값의 평균 = CPU 점수 (Base가 0인 결과(무효·철회)는 뺀다)
  검증: 2025-01-19 파일로 4514Y×2 224.3 · 4514Y×1 123.8 · 4509Y×1 84.4 · E-2436 61.9 · 3408U 47.7 이
       고객사 값과 같음. 4509Y×2 151.4는 2024-11 발표분까지로 자르면 같음 (고객사 파일이 그 무렵 것).
  주의: 파일 전체 줄을 한꺼번에 평균 내면(건수 많은 rate 쪽으로 쏠림) 값이 달라진다. Chips도 꼭 나눈다.

CPU 이름 맞추기: 구매 사양 CPU('Xeon-Silver 4309Y', 'Xeon Gold 5515', 'EPYC 9334' …)에서 모델 번호를 뽑아
  SPEC Processor('Intel Xeon Silver 4309Y', 'Intel Xeon Gold 5515+' …)의 모델 번호와 맞춘다.
  '+'는 없어도 같은 CPU로 본다 (같은 번호에 + 있는 것과 없는 것이 같이 나오지 않음). 후보가 둘 이상이면
  Xeon/EPYC 글자로 고르고, 그래도 여럿이면 맞추지 않는다(점수 없음 → 직접 입력).
"""
import csv
import gzip
import io
import re
from datetime import date
from pathlib import Path

from django.db import transaction
from django.db.models import Avg, Count

from .models import SpecResult, SpecSnapshot

DATA_DIR = Path(__file__).resolve().parent / 'data' / 'spec'
SUITE_BENCHMARKS = {
    'cpu2017': ('CINT2017rate', 'CFP2017rate', 'CINT2017', 'CFP2017'),
    'cpu2026': ('CINT2026rate', 'CFP2026rate', 'CINT2026', 'CFP2026'),
}
DEFAULT_SUITE = 'cpu2017'   # 고객사 기준. 2026은 점수 단위가 달라 섞지 않음
BENCH_LABEL = {'CINT2017rate': 'int rate', 'CFP2017rate': 'fp rate', 'CINT2017': 'int speed', 'CFP2017': 'fp speed',
               'CINT2026rate': 'int rate', 'CFP2026rate': 'fp rate', 'CINT2026': 'int speed', 'CFP2026': 'fp speed'}
COLS = {  # 이 모듈 칸 → spec.org CSV 머리글 (앞뒤 공백·탭은 지우고 비교)
    'benchmark': 'Benchmark', 'vendor': 'Hardware Vendor', 'system': 'System', 'peak': 'Peak Result',
    'base': 'Base Result', 'cores': '# Cores', 'chips': '# Chips', 'threads_per_core': '# Enabled Threads Per Core',
    'processor': 'Processor', 'published': 'Published', 'disclosure': 'Disclosure',
}


# ---------------------------------------------------------------------------
# 가져오기
# ---------------------------------------------------------------------------
def _num(v, kind=float):
    try:
        return kind(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def _open_text(path):
    raw = Path(path).read_bytes()
    if raw[:2] == b'\x1f\x8b':
        raw = gzip.decompress(raw)
    return io.StringIO(raw.decode('utf-8-sig', errors='replace'), newline='')


def read_rows(fh):
    """spec.org CSV(원본 'Dump All Records As CSV' 또는 칸을 줄인 보관본) → dict 목록"""
    reader = csv.reader(fh)
    head = [h.strip() for h in next(reader)]
    idx = {h: i for i, h in enumerate(head)}
    missing = [h for k, h in COLS.items() if h not in idx and k not in ('disclosure', 'vendor', 'system', 'published')]
    if missing:
        raise ValueError(f"spec.org 결과 CSV가 아닙니다 (없는 칸: {', '.join(missing)})")
    out = []
    for row in reader:
        if not row or not row[0].strip():
            continue
        get = lambda h: row[idx[h]].strip() if h in idx and idx[h] < len(row) else ''   # noqa: E731
        disc = get('Disclosure')
        m = re.search(r'HREF="([^"]+\.html)"', disc, re.I)
        out.append({
            'benchmark': get('Benchmark'), 'processor': ' '.join(get('Processor').split()),
            'chips': _num(get('# Chips'), int), 'cores': _num(get('# Cores'), int),
            'threads_per_core': _num(get('# Enabled Threads Per Core'), int),
            'base': _num(get('Base Result')), 'peak': _num(get('Peak Result')),
            'vendor': get('Hardware Vendor')[:100], 'system': get('System')[:255],
            'published': get('Published')[:10], 'disclosure': (m.group(1) if m else disc)[:150],
        })
    return out


def suite_of(rows):
    names = {r['benchmark'] for r in rows}
    for suite, benches in SUITE_BENCHMARKS.items():
        if names & set(benches):
            return suite
    raise ValueError('CPU2017·CPU2026 결과가 없습니다')


def date_from_name(name):
    m = re.search(r'(20\d{2})(\d{2})(\d{2})', name)
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


@transaction.atomic
def import_file(path, note=''):
    """결과 파일 하나를 넣는다. 같은 벤치마크·같은 파일 이름이 있으면 바꿔 넣는다.
    같은 벤치마크에서 받은 날짜가 가장 늦은 파일이 '점수 계산에 사용'이 된다."""
    name = Path(path).name.replace('.csv.gz', '.csv')
    rows = read_rows(_open_text(path))
    suite = suite_of(rows)
    snap, _ = SpecSnapshot.objects.update_or_create(
        suite=suite, file_name=name,
        defaults={'downloaded_on': date_from_name(name), 'row_count': len(rows), 'note': note})
    snap.results.all().delete()
    SpecResult.objects.bulk_create([SpecResult(snapshot=snap, **r) for r in rows], batch_size=2000)
    latest = SpecSnapshot.objects.filter(suite=suite).order_by('-downloaded_on', '-id').first()
    SpecSnapshot.objects.filter(suite=suite).update(is_active=False)
    SpecSnapshot.objects.filter(id=latest.id).update(is_active=True)
    _CACHE.clear()
    snap.refresh_from_db()
    return snap


def bundled_files():
    """저장소에 보관한 결과 파일 (catalog/data/spec/*.csv.gz)"""
    return sorted(DATA_DIR.glob('*.csv.gz'))


# ---------------------------------------------------------------------------
# 점수 계산
# ---------------------------------------------------------------------------
_CACHE = {}


def model_no(name):
    """CPU 이름 → 모델 번호 ('Intel Xeon Silver 4509Y' → '4509Y', 'Xeon E-2436' → 'E-2436', 'Gold 5515+' → '5515+',
    'Xeon E5-2620 v4' → 'E5-2620 V4', 'EPYC 72F3' → '72F3', 'Pentium Gold G5400' → 'G5400').
    숫자가 3개 이상 든 첫 토큰 (DDR5-6400·150W처럼 뒤에 오는 글은 보지 않음)"""
    s = re.sub(r'[_/,()]', ' ', str(name or '').upper())
    # (2026-12-17) 'Xeon-E-2436'·'Xeon-Silver-4309Y'처럼 계열 이름 뒤 하이픈: 한 토큰으로 붙어 모델 번호를 못 찾던 것
    s = re.sub(r'\b(INTEL|AMD|XEON|EPYC|CORE|BRONZE|SILVER|GOLD|PLATINUM|MAX)-', r'\1 ', s)
    # (2026-12-17) 옛 엑셀은 공백·하이픈 대신 '_'를 많이 씀: 'Xeon_E_2436' → 'E 2436', 'E5_2620_v4' → 'E5 2620' 로 갈라져
    #   SPEC 이름('E-2436', 'E5-2620 V4')과 안 맞던 것 → E·E3·E5·E7 다음 숫자 4자리는 하이픈으로 다시 붙임
    s = re.sub(r'\b(E\d?)\s+(\d{4}[A-Z]*)\b', r'\1-\2', s)
    toks = re.findall(r'[A-Z0-9][A-Z0-9+\-]*', s)
    for i, t in enumerate(toks):
        t = t.strip('-')
        if sum(ch.isdigit() for ch in t) < 3 or re.match(r'[A-Z]{3}', t) or not 4 <= len(t) <= 12:
            continue
        if i + 1 < len(toks) and re.fullmatch(r'V\d', toks[i + 1]):
            t += ' ' + toks[i + 1]
        return t
    return ''


def _key(name):
    return ' '.join(str(name or '').upper().split())


def _family(name):
    s = str(name or '').upper()
    return 'EPYC' if 'EPYC' in s else 'XEON' if 'XEON' in s else ''


class Table:
    """점수 계산에 쓰는 결과 파일 하나의 (Processor, Chips)별 4종 Base 평균"""

    def __init__(self, snap):
        self.snap = snap
        benches = SUITE_BENCHMARKS[snap.suite]
        self.groups = {}   # (processor 대문자, chips) → {benchmark: (평균, 건수)}
        self.names = {}    # processor 대문자 → 표시 이름 ('Intel Xeon platinum 8468'과 'Platinum'은 같은 CPU)
        qs = (SpecResult.objects.filter(snapshot=snap, base__gt=0, benchmark__in=benches)
              .values('processor', 'chips', 'benchmark').annotate(avg=Avg('base'), n=Count('id')).order_by('-n'))
        for r in qs:
            k = _key(r['processor'])
            self.names.setdefault(k, r['processor'])
            g = self.groups.setdefault((k, r['chips']), {})
            old = g.get(r['benchmark'])
            if old:   # 대소문자만 다른 이름: 건수로 가중 평균 (= 모든 결과의 평균)
                n = old[1] + r['n']
                g[r['benchmark']] = ((old[0] * old[1] + r['avg'] * r['n']) / n, n)
            else:
                g[r['benchmark']] = (r['avg'], r['n'])
        self.benches = benches
        self.by_model = {}
        for k in self.names:
            self.by_model.setdefault(model_no(k).rstrip('+'), set()).add(k)

    def processor(self, name):
        """구매 사양 CPU 이름 → SPEC Processor 이름 (못 찾으면 '', 후보가 여럿이면 None)"""
        k = _key(name)
        if not k:
            return ''
        if k in self.names:   # 이름이 그대로 같으면 바로
            return self.names[k]
        mno = model_no(k).rstrip('+')
        cands = self.by_model.get(mno, set()) if mno else set()
        fam = _family(k)
        if len(cands) > 1 and fam:
            cands = {p for p in cands if _family(p) == fam}
        if len(cands) > 1:   # 'Xeon 6503P' → 'INTEL XEON 6503P'(이름 끝이 모델 번호와 같은 것)를 고름
            exact = {p for p in cands if p.endswith(' ' + mno) or p.endswith(' ' + mno + '+')}
            cands = exact if len(exact) == 1 else cands
        if len(cands) == 1:
            return self.names[next(iter(cands))]
        return None if cands else ''

    def score(self, name, chips):
        """{'score', 'processor', 'chips', 'parts': [(종류, 평균, 건수)], 'count', 'snapshot', 'date'}
        또는 {'score': None, 'reason': ...}"""
        chips = _num(chips, int)
        proc = self.processor(name)
        base = {'snapshot': self.snap.file_name, 'date': self.snap.downloaded_on, 'suite': self.snap.suite}
        if proc is None:
            return {**base, 'score': None, 'reason': f'SPEC 이름 후보가 여럿 ({model_no(name)})'}
        if not proc:
            return {**base, 'score': None, 'reason': 'SPEC 결과 없음'}
        if not chips:
            return {**base, 'score': None, 'processor': proc, 'reason': 'CPU 수량 없음'}
        g = self.groups.get((_key(proc), chips))
        if not g:
            have = sorted(c for p, c in self.groups if p == _key(proc) and c)
            return {**base, 'score': None, 'processor': proc, 'chips': chips,
                    'reason': f'{chips}칩 결과 없음' + (f" ({', '.join(f'{c}칩' for c in have)}만 있음)" if have else '')}
        parts = [(b, round(g[b][0], 2), g[b][1]) for b in self.benches if b in g]
        score = sum(g[b][0] for b in self.benches if b in g) / len(parts)
        res = {**base, 'score': round(score, 1), 'processor': proc, 'chips': chips, 'parts': parts,
               'count': sum(p[2] for p in parts)}
        if len(parts) < len(self.benches):   # 4종이 다 없으면 있는 것만 평균 (표시로 알림)
            res['partial'] = True
        return res

    def chips_scores(self, name):
        """기준정보 화면용: {칩 수: 점수}"""
        proc = self.processor(name)
        if not proc:
            return {}
        out = {}
        for (p, c) in self.groups:
            if p == _key(proc) and c:
                out[c] = self.score(proc, c)['score']
        return dict(sorted(out.items()))


def table(suite=DEFAULT_SUITE):
    """점수 계산에 쓰는 결과 파일의 Table (없으면 None). 같은 파일이면 다시 읽지 않는다"""
    snap = SpecSnapshot.objects.filter(suite=suite, is_active=True).first()
    if snap is None:
        return None
    key = (snap.id, snap.imported_at)
    if _CACHE.get(suite, (None,))[0] != key:
        _CACHE[suite] = (key, Table(snap))
    return _CACHE[suite][1]


def note(res):
    """엑셀 메모·화면 설명 글"""
    if not res:
        return 'SPEC 결과 파일이 없습니다 (python3 manage.py load_spec_results)'
    when = res.get('date')
    src = f"SPEC CPU{'2017' if res.get('suite') == 'cpu2017' else '2026'} ({when:%Y-%m-%d} 파일)" if when else res.get('snapshot', '')
    if res.get('score') is None:
        return f"CPU Spec 자동 입력 안 됨: {res.get('reason')} — 직접 입력해 주세요. 기준: {src}"
    parts = ' · '.join(f"{BENCH_LABEL.get(b, b)} {v:g}({n}건)" for b, v, n in res['parts'])
    tail = ' ※ 4종 중 일부만 있음' if res.get('partial') else ''
    return (f"{res['processor']} × {res['chips']}칩 = {res['score']:g}\n"
            f"4종 Base 평균의 평균: {parts}{tail}\n기준: {src}")
