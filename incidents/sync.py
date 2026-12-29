"""장애·유지보수 보고 ↔ H/W 현황 연동 (2026-12-17 강민수 요청)

1) 건 → 장비 (apply_incident)
   H/W 현황 장비와 연결되고 원인이 있는 건이
   - 진행 중·대기·보류: 장비 상태를 문제 상태로 (H/W Parts 불량 → 'Parts 교체 필요', F/W(펌웨어)·그 밖 → '확인 필요'),
     불량 부품은 부품 상태 Fault. 처음 바꿀 때 장비의 원래 상태를 건에 적어 둠(asset_status_before)
   - 완료·취소: 같은 장비에 진행 중인 다른 건이 없으면 상태를 원래 값(없으면 '가동')으로, 이 건의 부품은 정상으로
     (다른 진행 중 건이 같은 부품을 잡고 있으면 그대로)
   바꾼 내용은 건의 진행 기록 한 줄과 장비 변경 이력에 남김.

2) 장비 → 건 (asset_changed)
   H/W 현황에서 고치거나(한 대·여러 대) PM 기록을 넣어 부품이 Fault/미사용으로 바뀌거나 상태가 문제 상태로 바뀌면
   - 그 장비에 진행 중인 건이 있으면 진행 기록 한 줄 + 불량 부품 추가
   - 없으면 새 건 (PM 기록에서 → 'PM (후속 조치)', 그 밖 → '장애'), auto_created
   장비가 다시 '가동' + 부품 모두 정상이 되면 자동으로 만든 진행 중 건을 완료로 (진행 기록 남김).

3) 원인이 빈 건 (2026-12-18 강민수, A+B)
   유지보수(MAINT)가 아닌 건을 장비에 연결하면 원인이 비어 있어도 '기타'로 채우고 '확인 필요'로 반영.
   기존 건은 manage.py sync_incident_assets 로 한 번에 맞춤 (확인만 → --apply).

서로 다시 부르지 않음: 건 → 장비 변경은 asset_changed 를 부르지 않고, 장비 → 건 변경은 apply_incident 를 부르지 않는다.
"""
import re

from django.utils import timezone

from assets.models import FieldAsset

from .models import Incident

PART_LABEL = {'cpu': 'CPU', 'memory': 'Memory', 'network': 'Network', 'disk': 'Disk', 'fans': 'Fan', 'cache_battery': 'Cache Battery'}
PROBLEM_STATUSES = ('Parts 교체 필요', '확인 필요', '사용불가')
BAD_HEALTH = ('Fault', 'Disable')
OPEN = Incident.OPEN_STATUSES   # 접수 포함. 완료·취소는 끝난 건


def problem_status(cause):
    return 'Parts 교체 필요' if cause == 'HW' else '확인 필요'


def _parts_text(parts):
    return ', '.join(PART_LABEL.get(p, p) for p in parts)


def _log(inc, text, user=None):
    from .models import IncidentLog
    last = inc.logs.order_by('-order').first()
    IncidentLog.objects.create(incident=inc, date=timezone.localdate(), text=text, level=1,
                               order=(last.order + 1) if last else 1, created_by=user)


def _save_asset(asset, reason):
    from assets.services import sync_rack_server
    asset._change_reason = reason
    asset.locally_modified = True
    asset.save()
    sync_rack_server(asset)


def _open_others(asset, inc):
    from django.db.models import Q
    return (asset.incidents.filter(status__in=OPEN).exclude(id=inc.id)
            .exclude(Q(cause='') & Q(kind='MAINT')))


FW_RE = re.compile(r'F\s*/\s*W|펌웨어|firmware', re.I)


def guess_cause(inc):
    """빈 원인을 채울 값: 제목에 F/W·펌웨어가 있으면 FW, 아니면 기타"""
    return 'FW' if FW_RE.search(inc.title or '') else 'ETC'


def fill_cause(inc):
    """장비와 연결된, 유지보수가 아닌 건의 빈 원인을 채움 (제목에 F/W·펌웨어 → F/W, 그 밖 → 기타). 채웠으면 True"""
    if inc.field_asset_id and not inc.cause and inc.kind != 'MAINT':
        inc.cause = guess_cause(inc)
        inc.save(update_fields=['cause'])
        return True
    return False


def apply_incident(inc, user=None, old_parts=None):
    """건을 저장한 뒤 부름. 연결된 장비의 상태·부품을 건에 맞춤. 돌려주는 값: 바꾼 내용 글 (없으면 '')"""
    asset = inc.field_asset
    if asset and inc.status in OPEN:
        fill_cause(inc)
    if not asset or not inc.cause:
        return ''
    health = dict(asset.health or {})
    before_status, before_health = asset.status, dict(health)
    others = list(_open_others(asset, inc))
    held = {p for o in others for p in (o.parts or [])}
    if inc.status in OPEN:
        if asset.status not in PROBLEM_STATUSES and not inc.asset_status_before:
            inc.asset_status_before = asset.status or '가동'
            inc.save(update_fields=['asset_status_before'])
        want = problem_status(inc.cause)
        # 이미 더 무거운 문제 상태('Parts 교체 필요'·'사용불가')면 '확인 필요'로 낮추지 않음
        if asset.status != want and not (want == '확인 필요' and asset.status in PROBLEM_STATUSES):
            asset.status = want
        for p in inc.parts or []:
            health[p] = 'Fault'
        for p in set(old_parts or []) - set(inc.parts or []) - held:   # 건에서 뺀 부품은 정상으로
            if health.get(p) == 'Fault':
                health[p] = '정상'
    else:  # 완료·취소
        for p in set(inc.parts or []) | set(old_parts or []):
            if p not in held and health.get(p) in BAD_HEALTH:
                health[p] = '정상'
        if not others and asset.status in PROBLEM_STATUSES:
            asset.status = inc.asset_status_before if inc.asset_status_before not in PROBLEM_STATUSES and inc.asset_status_before else '가동'
    asset.health = health
    changes = []
    if asset.status != before_status:
        changes.append(f"상태 {before_status or '-'} → {asset.status}")
    fixed = [p for p in health if health.get(p) != before_health.get(p)]
    if fixed:
        changes.append(', '.join(f"{PART_LABEL.get(p, p)} {health[p]}" for p in fixed))
    if not changes:
        return ''
    text = f"H/W 현황 자동 반영: {' · '.join(changes)}"
    _save_asset(asset, f"장애·유지보수 #{inc.id} {inc.get_status_display() if inc.status in ('DONE', 'CANCELED') else '진행'}: {' · '.join(changes)}")
    _log(inc, text, user)
    return text


def snapshot(asset):
    return {'status': asset.status or '', 'health': dict(asset.health or {})}


def asset_changed(asset, before, source='edit', user=None):
    """H/W 현황에서 장비를 고친 뒤 부름 (before = snapshot(고치기 전)). source: 'edit' | 'bulk' | 'pm'
    돌려주는 값: {'created': id 또는 None, 'logged': id 또는 None, 'closed': [id, …]}"""
    from .models import Incident
    out = {'created': None, 'logged': None, 'closed': []}
    asset.refresh_from_db()
    now_h, old_h = asset.health or {}, before.get('health') or {}
    new_bad = [p for p in FieldAsset.HEALTH_PARTS if now_h.get(p) in BAD_HEALTH and old_h.get(p) not in BAD_HEALTH]
    became_problem = asset.status in PROBLEM_STATUSES and before.get('status') not in PROBLEM_STATUSES
    how = {'pm': 'PM 점검 기록', 'bulk': '한꺼번에 바꾸기', 'edit': '장비 정보 수정'}.get(source, '수정')
    open_incs = list(asset.incidents.filter(status__in=OPEN).order_by('-id'))

    if new_bad or became_problem:
        bits = []
        if new_bad:
            bits.append(f"{_parts_text(new_bad)} {'/'.join(sorted({now_h[p] for p in new_bad}))}")
        if became_problem:
            bits.append(f"상태 {before.get('status') or '-'} → {asset.status}")
        text = f"H/W 현황에서 등록({how}): {' · '.join(bits)}"
        if open_incs:
            inc = open_incs[0]
            if new_bad:
                inc.parts = sorted(set(inc.parts or []) | set(new_bad), key=FieldAsset.HEALTH_PARTS.index)
                if not inc.cause:
                    inc.cause = 'HW'
                inc.save(update_fields=['parts', 'cause', 'updated_at'])
            _log(inc, text, user)
            out['logged'] = inc.id
        else:
            title = f"{asset.hostname} {_parts_text(new_bad)} {'불량' if new_bad else asset.status}".strip()
            inc = Incident.objects.create(
                kind='PM' if source == 'pm' else 'FAULT', title=title[:200], status='IN_PROGRESS',
                occurred_on=timezone.localdate(), asset_name=asset.hostname, field_asset=asset,
                cause='HW' if new_bad else 'ETC', parts=new_bad, auto_created=True,
                asset_status_before=before.get('status') if before.get('status') not in PROBLEM_STATUSES else '가동',
                created_by=user if getattr(user, 'is_authenticated', False) else None)
            _log(inc, text, user if getattr(user, 'is_authenticated', False) else None)
            out['created'] = inc.id

    # 다시 정상: '가동' + 부품 모두 정상(또는 빈 값)이면 자동으로 만든 진행 중 건 완료
    recovered = asset.status == '가동' and not any(now_h.get(p) in BAD_HEALTH for p in FieldAsset.HEALTH_PARTS)
    if recovered and (before.get('status') != '가동' or any(old_h.get(p) in BAD_HEALTH for p in FieldAsset.HEALTH_PARTS)):
        for inc in open_incs:
            if inc.auto_created:
                inc.status, inc.done_on = 'DONE', timezone.localdate()
                inc.save(update_fields=['status', 'done_on', 'updated_at'])
                _log(inc, f"H/W 현황에서 정상으로 바뀌어 자동 완료({how})", user if getattr(user, 'is_authenticated', False) else None)
                out['closed'].append(inc.id)
    return out


def pm_needs_check(asset, pm_date, result, note, done, user=None):
    """PM 결과가 '확인 필요'인데 asset_changed 가 남긴 건·기록이 없으면 (부품·상태를 따로 고르지 않은 때) 유지보수 건으로 잇는다 (2026-12-29 박정식).
    진행 중 건이 있으면 기록 한 줄, 없으면 'PM (후속 조치)' 새 건 + 장비 상태 '확인 필요'. 지난 날짜로 넣은 기록은 건을 만들지 않는다.
    done: asset_changed 가 돌려준 값 (채워서 돌려줌)"""
    from .models import Incident
    asset.refresh_from_db()
    if result != '확인 필요' or done['created'] or done['logged'] or asset.pm_date != pm_date:
        return done
    user = user if getattr(user, 'is_authenticated', False) else None
    text = f"PM 점검 기록({pm_date}) 결과: 확인 필요{' · ' + note if note else ''}"
    inc = asset.incidents.filter(status__in=OPEN).order_by('-id').first()
    if inc:
        _log(inc, text, user)
        return {**done, 'logged': inc.id}
    inc = Incident.objects.create(kind='PM', title=f'{asset.hostname} PM 확인 필요'[:200], status='IN_PROGRESS',
                                  occurred_on=pm_date, asset_name=asset.hostname, field_asset=asset, cause='ETC',
                                  auto_created=True, created_by=user)
    _log(inc, text, user)
    apply_incident(inc, user)
    asset.refresh_from_db()
    return {**done, 'created': inc.id}
