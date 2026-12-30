"""상단 전체 검색 (2026-12-09)

랙 장비·서버 현황은 화면이 이미 갖고 있는 목록에서 찾고 (App.jsx), 그 밖의 메뉴는 여기서 찾는다.
  장애·유지보수 : 제목 · 관련 장비 · 진행 기록 글
  ADB 심의      : 업무명 · 라인명 · 제품 · 과제명 · PJT 코드 · 구매 사양 장비명/모델
  유지보수 파츠 견적 : 업무명 · 라인명 · 제품 · PJT 코드 · 연결한 장애 건 · 견적 내역
  발주·납품 비교 : 프로젝트 코드 · 이름 · 고객사 · 입고 장비 S/N · 호스트명
  기준정보      : PJT 코드 · 고객사 코드(사이트) · 미래로 제품·버전 · 부품(CIS) 코드
결과 한 줄 = {id, title, sub, hint, open}. open 은 화면이 그 항목을 여는 데 쓰는 값
  {'view': 'incidents', 'id'} / {'view': 'reviews', 'id'} / {'view': 'receiving', 'code'} /
  {'view': 'master', 'tab': 'pjt'|'products'|'codes', 'sub': 'pjt'|'cust', 'q': 찾을 글자}
"""
from django.db.models import Q

MIN_LEN = 2
PER_GROUP = 6


def _snip(text, q, width=40):
    """text 에서 q 가 나오는 곳 앞뒤만 ('… 벤더 RMA 접수 (케이스 7788) …')"""
    text = ' '.join(str(text or '').split())
    i = text.lower().find(q.lower())
    if i < 0:
        return text[:width * 2]
    start, end = max(0, i - width), min(len(text), i + len(q) + width)
    return ('…' if start else '') + text[start:end] + ('…' if end < len(text) else '')


def _group(key, label, qs, make):
    total = qs.count()
    if not total:
        return None
    return {'key': key, 'label': label, 'total': total, 'items': [make(x) for x in qs[:PER_GROUP]]}


def _incidents(q):
    from incidents.models import Incident
    qs = (Incident.objects.filter(Q(title__icontains=q) | Q(asset_name__icontains=q) | Q(logs__text__icontains=q)
                                   | Q(pjt_code__icontains=q) | Q(symptom__icontains=q) | Q(cause_text__icontains=q) | Q(action_text__icontains=q))
          .distinct().order_by('-occurred_on', '-id'))

    def make(i):
        hint = ''
        if q.lower() not in f'{i.title} {i.asset_name}'.lower():
            log = i.logs.filter(text__icontains=q).first()
            hint = _snip(log.text, q) if log else ''
        sub = ' · '.join(x for x in (i.get_kind_display(), i.get_status_display(), i.occurred_on.isoformat(), i.asset_name) if x)
        return {'id': i.id, 'title': i.title, 'sub': sub, 'hint': hint, 'open': {'view': 'incidents', 'id': i.id}}
    return _group('incidents', '장애·유지보수 보고', qs, make)


def _reviews(q):
    from reviews.models import ReviewCase
    qs = (ReviewCase.objects.reviews().filter(Q(title__icontains=q) | Q(line__icontains=q) | Q(product__icontains=q)
                                    | Q(projects__name__icontains=q) | Q(pjts__code__icontains=q)
                                    | Q(spec_items__model__icontains=q)
                                    | Q(spec_items__name__icontains=q))
          .distinct().order_by('-id'))

    def make(c):
        hint = ''
        if q.lower() not in f'{c.title} {c.line} {c.product}'.lower():
            p = c.projects.filter(name__icontains=q).first()
            pj = None if p else c.pjts.filter(code__icontains=q).first()
            it = None if p or pj else c.spec_items.filter(Q(model__icontains=q) | Q(name__icontains=q)).first()
            hint = (f'과제 {p.name}' if p else f'PJT {pj.code}' if pj
                    else (f'구매 사양 {it.name or ""} {it.model}'.strip() if it else ''))
        sub = ' · '.join(x for x in (c.year and f'{c.year}년', c.line, c.product, c.get_status_display()) if x)
        return {'id': c.id, 'title': c.title, 'sub': sub, 'hint': hint, 'open': {'view': 'reviews', 'id': c.id}}
    return _group('reviews', 'ADB 심의', qs, make)


def _part_quotes(q):
    from reviews.models import ReviewCase
    from reviews.quote_service import parts_state
    qs = (ReviewCase.objects.filter(kind='PARTS').filter(
        Q(title__icontains=q) | Q(line__icontains=q) | Q(product__icontains=q) | Q(pjts__code__icontains=q)
        | Q(incident__title__icontains=q) | Q(quote_rounds__quotes__lines__desc__icontains=q)).distinct().order_by('-id'))

    def make(c):
        hint = c.incident.title if c.incident_id and q.lower() in c.incident.title.lower() else ''
        sub = ' · '.join(x for x in (c.line, c.product, parts_state(c)['label']) if x)
        return {'id': c.id, 'title': c.title, 'sub': sub, 'hint': hint, 'open': {'view': 'quotes', 'id': c.id}}
    return _group('quotes', '유지보수 파츠 견적', qs, make)


def _receiving(q):
    from receiving.models import Project
    qs = (Project.objects.filter(Q(project_code__icontains=q) | Q(name__icontains=q) | Q(customer__icontains=q)
                                 | Q(units__serial_number__icontains=q) | Q(units__hostname__icontains=q))
          .distinct().order_by('-updated_at'))

    def make(p):
        hint = ''
        if q.lower() not in f'{p.project_code} {p.name} {p.customer}'.lower():
            u = p.units.filter(Q(serial_number__icontains=q) | Q(hostname__icontains=q)).first()
            hint = f'입고 장비 {u.model} · S/N {u.serial_number or "-"} · {u.hostname or "호스트명 없음"}' if u else ''
        sub = ' · '.join(x for x in (p.name, p.customer, p.get_status_display()) if x)
        return {'id': p.project_code, 'title': p.project_code, 'sub': sub, 'hint': hint,
                'open': {'view': 'receiving', 'code': p.project_code}}
    return _group('receiving', '발주·납품 비교', qs, make)


def _master(q):
    from catalog.models import PartCode
    from .models import CustomerCode, PjtCode, ProductVersion
    items, total = [], 0
    pjt = PjtCode.objects.filter(is_active=True).filter(Q(code__icontains=q) | Q(raw_name__icontains=q)).order_by('-sales_year', 'code')
    seen = set()
    for p in pjt[:200]:
        if p.code.upper() in seen:
            continue
        seen.add(p.code.upper())
        total += 1
        if len(items) < PER_GROUP:
            items.append({'id': f'pjt{p.id}', 'title': p.code, 'sub': 'PJT 코드' + (f' · {p.sales_year}년' if p.sales_year else ''),
                          'hint': '', 'open': {'view': 'master', 'tab': 'pjt', 'sub': 'pjt', 'q': p.code}})
    cust = CustomerCode.objects.filter(is_active=True).filter(
        Q(code__icontains=q) | Q(raw_name__icontains=q) | Q(site__icontains=q) | Q(customer__icontains=q)).order_by('code')
    for c in cust[:PER_GROUP]:
        total += 1
        if len(items) < PER_GROUP * 2:
            items.append({'id': f'cust{c.id}', 'title': c.code, 'sub': '고객사 코드' + (f' · 사이트 {c.site}' if c.site else ''),
                          'hint': '', 'open': {'view': 'master', 'tab': 'pjt', 'sub': 'cust', 'q': c.code}})
    prods = ProductVersion.objects.filter(is_active=True).filter(Q(code__icontains=q) | Q(name__icontains=q)).order_by('code')
    for p in prods[:PER_GROUP]:
        total += 1
        if len(items) < PER_GROUP * 3:
            items.append({'id': f'prod{p.id}', 'title': p.code, 'sub': '미래로 제품' + (f' · {p.name}' if p.name else ''),
                          'hint': '', 'open': {'view': 'master', 'tab': 'products', 'q': p.code}})
    parts = PartCode.objects.filter(Q(name__icontains=q) | Q(cis_code__icontains=q) | Q(key__icontains=q)).order_by('name')
    for p in parts[:PER_GROUP]:
        total += 1
        if len(items) < PER_GROUP * 4:
            items.append({'id': f'part{p.id}', 'title': p.name, 'sub': '부품 코드' + (f' · CIS {p.cis_code}' if p.cis_code else ''),
                          'hint': '', 'open': {'view': 'master', 'tab': 'codes', 'q': p.name}})
    if not items:
        return None
    return {'key': 'master', 'label': '기준정보', 'total': total, 'items': items}


def search(q):
    q = (q or '').strip()
    if len(q) < MIN_LEN:
        return []
    return [g for g in (_incidents(q), _reviews(q), _part_quotes(q), _receiving(q), _master(q)) if g]
