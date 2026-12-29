"""견적서 디스크·메모리 확인 (2026-12-22 강재규)

- 요약줄 비교: 서버 묶음 머리 줄('… 480GB SSD*2 …')과 상세 품목줄('M.2 480GB (BOSS-N1 …)')의 디스크 종류가 다른지.
  분류는 상세 품목줄을 따른다 (M.2 480과 SSD 480은 CIS 코드가 다름).
- 삼성 제조: 서버의 SSD(M.2·NVMe 포함)와 RAM은 삼성 제조만 납품한다. 품명에 근거가 없으면 '확인 필요'.
  스토리지 디스크와 HDD는 보지 않는다.
- 확인 결과 (2026-12-29): 줄마다 maker_check에 저장. 삼성 확인·예외 인정이면 끝, 교체 요청은 계속 '확인 필요'에 센다.
"""
import re

from catalog import disk_types

# 요약줄 안의 디스크: '480GB SSD*2' · 'M.2 480GB *2' · '3.84TB Nvme*2'
_HEAD_DISK = re.compile(r'(M\.2\s*)?(\d+(?:\.\d+)?)\s*(TB|GB)\s*((?:(?:SATA|SAS)\s*)?(?:SSD|HDD|NVMe|NL-?SAS|M\.2))?\s*[*×xX]\s*\d+', re.I)


# UDIMM: DL20급 소형 서버용. HPE 견적 품목에 'Samsung … Kit HPE' 표기 제품이 없어 예외 후보로 안내
_UDIMM = re.compile(r'\bUNBUFFERED\b|\bUDIMM\b', re.I)


def head_disks(desc):
    """요약줄 → [(GB, 종류, 글자)]. '128GB(32GB*4) RAM'처럼 종류 글자가 없는 것은 메모리로 보고 뺀다"""
    out = []
    for m in _HEAD_DISK.finditer(str(desc or '')):
        kind = disk_types.classify(f'{m.group(1) or ""} {m.group(4) or ""}')
        if kind:
            out.append((disk_types.size_gb(m.group(2), m.group(3)), kind, m.group(0).strip()))
    return out


def check_line(category, desc, heads):
    """상세 품목줄 하나 → {'type', 'head', 'differs', 'samsung', 'need_maker'}"""
    mark = disk_types.samsung_mark(desc)
    if category == 'memory':
        return {'type': 'RAM', 'head': '', 'differs': False, 'samsung': mark, 'need_maker': not mark}
    kind = disk_types.classify(desc)
    m = re.search(r'\d+(?:\.\d+)?\s*(?:TB|GB)', desc, re.I)
    gb = disk_types.size_gb(m.group(0)) if m else None
    same_size = [h for h in heads if h[0] == gb]
    # 같은 용량이 요약줄에 두 번(M.2 960 + SSD 960) 나오면 그중 하나라도 종류가 맞으면 같다고 본다
    differs = bool(kind and same_size and all(h[1] != kind for h in same_size))
    head = next((h[2] for h in same_size if h[1] == kind), same_size[0][2] if same_size else '')
    return {'type': kind, 'head': head, 'differs': differs, 'samsung': mark,
            'need_maker': kind != 'HDD' and not mark}


def quote_parts_check(quote):
    """견적서의 서버 묶음마다 디스크·메모리 줄 확인. 문제 있는 줄뿐 아니라 전부 돌려주고 화면에서 거른다"""
    out = []
    for ln in quote.lines.select_related('group', 'target_group').filter(category__in=('disk', 'memory')):
        g = ln.target_group if ln.target_group_id else ln.group
        if g is None or g.kind != 'server':
            continue
        r = check_line(ln.category, ln.desc, head_disks(g.desc))
        mc = ln.maker_check or {}
        r['maker_check'] = mc
        r['open'] = r['need_maker'] and mc.get('status') not in ('samsung', 'exempt')   # 교체 요청은 새 견적이 올 때까지 남는다
        r['udimm'] = ln.category == 'memory' and bool(_UDIMM.search(ln.desc))
        out.append({'line': ln.id, 'server': g.label or g.desc[:40], 'desc': ln.desc, 'part_no': ln.part_no or '', **r})
    return out
