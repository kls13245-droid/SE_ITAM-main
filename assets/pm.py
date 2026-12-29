"""고객사 H/W 의 PM 현황 (2026-12-29 박정식): 대상 구분·주기·이번 기간 완료 판정

- 구분: 유지보수 계약(CONTRACT) / 영업 판단(SALES) / 비대상('')
- 주기는 달력 기준: 월별 = 매월 1일부터, 분기·반기·연별 = 1월 1일부터 3·6·12개월씩
- 이번 기간 안에 PM 한 날짜가 있으면 완료, 없으면 미완료. 기간이 바뀌면 저절로 미완료로 돌아간다 (저장하지 않고 매번 계산)
- 지난 기간에 못 한 PM 은 따지지 않는다 (현 기간에 아직 안 한 것만 본다)
"""
import calendar
import datetime as dt

from django.utils import timezone

from .services import ValidationError

BASES = {'CONTRACT': '유지보수 계약', 'SALES': '영업 판단'}
CYCLES = {'MONTH': ('월별', 1), 'QUARTER': ('분기별', 3), 'HALF': ('반기별', 6), 'YEAR': ('연별', 12)}


def period(cycle, on):
    """그 날이 든 기간 (첫날, 마지막 날, 이름)"""
    n = CYCLES[cycle][1]
    no = (on.month - 1) // n                 # 0부터 센 기간 번호
    last = (no + 1) * n
    start = dt.date(on.year, no * n + 1, 1)
    end = dt.date(on.year, last, calendar.monthrange(on.year, last)[1])
    label = {'MONTH': f'{on.year}년 {on.month}월', 'QUARTER': f'{on.year}년 {no + 1}분기',
             'HALF': f'{on.year}년 {"상" if no == 0 else "하"}반기', 'YEAR': f'{on.year}년'}[cycle]
    return start, end, label


def pm_info(basis, cycle, pm_date, plan_date, on=None):
    """화면에 보일 PM 상태. state: NONE(비대상) | DONE(완료) | TODO(미완료) | LATE(미완료 + 예정일 지남)"""
    if basis not in BASES or cycle not in CYCLES:
        return {'state': 'NONE', 'period': '', 'start': None, 'end': None, 'plan': None}
    on = on or timezone.localdate()
    start, end, label = period(cycle, on)
    done = bool(pm_date and start <= pm_date <= end)
    # 예정일: 지난 기간의 것과 이미 끝낸 이번 기간의 것은 보이지 않는다
    plan = plan_date if plan_date and plan_date >= start and not (done and plan_date <= end) else None
    state = 'DONE' if done else 'LATE' if plan and plan < on else 'TODO'
    return {'state': state, 'period': label, 'start': start, 'end': end, 'plan': plan}


def set_target(assets, data, parse_date):
    """고른 장비의 PM 구분·주기·예정일을 한꺼번에 지정. 보낸 항목만 바꾼다. 비대상으로 바꾸면 주기·예정일도 비운다."""
    given = {k: data[k] for k in ('basis', 'cycle', 'plan_date') if k in data}
    if not given:
        raise ValidationError('바꿀 내용이 없습니다.')
    basis, cycle = given.get('basis'), given.get('cycle')
    if basis is not None and basis != '' and basis not in BASES:
        raise ValidationError('PM 구분은 유지보수 계약·영업 판단·비대상 중에서 골라 주세요.')
    if 'cycle' in given and cycle not in CYCLES:
        raise ValidationError('PM 주기는 월별·분기별·반기별·연별 중에서 골라 주세요.')
    plan = parse_date(given.get('plan_date'), 'PM 예정일') if 'plan_date' in given else None
    for a in assets:
        if 'basis' in given:
            a.pm_basis = basis
        if a.pm_basis == '':
            if 'basis' not in given:
                raise ValidationError(f'{a.hostname}: PM 비대상 장비입니다. 먼저 PM 구분을 지정해 주세요.')
            a.pm_cycle, a.pm_plan_date = '', None
        else:
            if 'cycle' in given:
                a.pm_cycle = cycle
            if not a.pm_cycle:
                raise ValidationError(f'{a.hostname}: PM 주기를 골라 주세요.')
            if 'plan_date' in given:
                if plan and plan < period(a.pm_cycle, timezone.localdate())[0]:
                    raise ValidationError('PM 예정일이 이번 기간보다 앞입니다. 이번 기간 안이나 뒤의 날짜로 넣어 주세요.')
                a.pm_plan_date = plan
        a._change_reason = 'PM 대상·일정 지정'
        a.save()
