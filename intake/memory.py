"""사내 입고 장비 메모리 확정 (2026-12-22)

예정 값(미리 채움): 납품확인서 부품 원문 → 빈 칸은 채택 견적 → 그래도 없으면 심의(세대·용량만).
확정 값: 사람이 확인하고 저장한 IntakeMemory. 이미 입고돼 있던 장비는 요구하지 않는다 (PM 때 채움).
"""
import datetime

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from catalog import mem_spec

from .models import IntakeMemory

REQUIRED_FROM = datetime.date(2026, 12, 22)     # 이 날부터 올린 서버만 '메모리 없음'으로 표시


def required(server):
    return server.asset_type == 'server' and timezone.localdate(server.created_at) >= REQUIRED_FROM


def plan(server):
    """(미리 채울 줄, 출처 글)"""
    from receiving.services import item_memory, text_memory
    from reviews.quote_service import quote_memory
    u = server.receiving_unit
    if not u or server.asset_type != 'server':
        return [], ''
    quoted = quote_memory(u.spec_item_id)
    got = item_memory(u.source_item) if u.source_item_id else []
    if got:
        rows = mem_spec.fill(got, quoted)
        return rows, '납품확인서' + (' + 채택 견적' if rows != got else '')
    if quoted:
        return quoted, '채택 견적'
    d = (u.spec_item.data or {}) if u.spec_item_id else {}
    rows = text_memory(f"{d.get('mem') or ''} × {d.get('mem_qty') or 1:g}" if isinstance(d.get('mem_qty'), (int, float))
                       else f"{d.get('mem') or ''} × {d.get('mem_qty') or 1}")
    return rows, '심의 (속도·랭크 없음)' if rows else ''


def memory_dict(server):
    saved = list(server.memories.all())
    if saved:
        m = saved[0]
        return {'confirmed': True, 'rows': [x.spec() for x in saved], 'source': '', 'required': required(server),
                'by': m.confirmed_by.username if m.confirmed_by_id else '',
                'at': timezone.localtime(m.confirmed_at).isoformat(), 'label': mem_spec.rows_label([x.spec() for x in saved])}
    rows, source = plan(server)
    return {'confirmed': False, 'rows': rows, 'source': source, 'required': required(server), 'by': '', 'at': '',
            'label': mem_spec.rows_label(rows)}


def save(server, rows, user=None):
    """확정(통째로 바꿈). 빈 목록이면 확정을 푼다. 이전 값은 변경 이력에 남는다."""
    if server.asset_type != 'server':
        raise ValidationError('서버만 메모리를 넣을 수 있습니다.')
    if not isinstance(rows or [], list) or len(rows or []) > 20:
        raise ValidationError('메모리 목록을 확인해 주세요.')
    new = []
    for i, r in enumerate(rows or []):
        s = mem_spec.clean(r)
        try:
            qty = int(r.get('qty') or 0)
        except (TypeError, ValueError):
            qty = 0
        if not s['gb'] or not 1 <= qty <= 128:
            raise ValidationError(f'{i + 1}번째 줄: 용량과 수량을 넣어 주세요.')
        if not s['mts'] or not s['rank']:
            raise ValidationError(f'{i + 1}번째 줄: 속도와 랭크를 넣어 주세요. (모듈 라벨 예: 2Rx4 PC5-6400B)')
        new.append(IntakeMemory(server=server, order=i, gen=s['gen'] or '', gb=s['gb'], mts=s['mts'], rank=s['rank'],
                                width=s['width'], module_type=s['type'] or '', qty=qty,
                                confirmed_by=user if getattr(user, 'is_authenticated', False) else None))
    with transaction.atomic():
        for m in server.memories.all():
            m.delete()
        for m in new:
            m.save()
