"""장비·부품 표기 통일 (2026-12-21 강재규 요청)

같은 장비·부품이 화면 입력, monday CSV, 납품확인서, 견적에서 서로 다른 글자로 들어온다.
여기서 한 가지 표준 표기로 바꾼다. 표준은 기준정보 선택 목록(이름 관리자) 표기를 따른다.

  서버 모델   : Dell = 'R660' (PowerEdge·Server 뺌), HPE = 'DL360 Gen11', 'DL380 Gen10+' (ProLiant·8SFF·CTO 뺌)
  스토리지    : Pure = 'X20R4' (세대 없으면 'X20'), Dell Unity = 'Unity380H', HPE MSA = 'MSA2060 FC'
  부품 이름   : 선택 목록 표기 그대로 (메모리 'DDR5 32' 등 이름 관리자 규칙상 단위 없음, 화면·문서에서 단위를 붙임).
                GPU는 모델만 ('L4 24GB' → 'L4')
  SAN Spec    : 활성 포트 수 '(24Active)'는 라이선스라 Spec에서 떼어 구매 사양 'active' 칸에 둔다
  Rack Spec   : 함께 공급하는 PDU '/32A PDU * 4ea'는 Spec에서 떼어 'pdu_amp'·'pdu_qty' 칸에 둔다 (2026-12-22)
                문서(엑셀·PPT)·랙 실장도·납품 비교에는 doc_spec()으로 다시 이어 쓴 글자를 쓴다

norm_model()은 (표준 표기, 메모)를 돌려준다. 표준을 정할 수 없으면 표기는 그대로 두고 메모에 '확인 필요' 사유.
"""
import re

CHECK = '확인 필요'


def _squash(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip()


# ---------------------------------------------------------------------------
# 서버
# ---------------------------------------------------------------------------
_HPE = re.compile(r'\b(DL|ML|BL|XL)\s*(\d{2,3})\s*(?:G(?:EN)?)\s*(\d{1,2})\s*(PLUS|\+)?', re.I)
_HPE_NOGEN = re.compile(r'\b(DL|ML)\s*(\d{2,3})\b', re.I)
_DELL = re.compile(r'\b([RCTM]\d{3,4})(XA|XS|XD|XE|XL)?\b', re.I)
_PC = re.compile(r'조립\s*PC', re.I)


def norm_server_model(text):
    raw = _squash(text)
    if not raw:
        return raw, ''
    # 서버 현황에 서버로 올라 있지만 랙·스위치인 장비: 표기는 그대로 두고 경고도 하지 않음 (2026-12-21 강재규 확인)
    if re.search(r'\bRACK\b', raw, re.I):
        return raw, '랙'
    if re.search(r'INSTANT\s*ON|SWITCH|스위치', raw, re.I):
        return raw, '스위치'
    if _PC.search(raw):
        return '조립PC', ''
    if raw.upper() == 'VM':
        return 'VM', ''
    m = _HPE.search(raw)
    if m:
        return f"{m.group(1).upper()}{m.group(2)} Gen{int(m.group(3))}{'+' if m.group(4) else ''}", ''
    if re.fullmatch(r'gen\s*\d+', raw, re.I):
        return raw, f'{CHECK}: 모델 번호 없음'
    m = _DELL.search(raw)
    if m:
        model = m.group(1).upper() + (m.group(2) or '').upper()
        note = f'{CHECK}: {model}는 Dell 모델 목록에 없는 표기' if m.group(2) else ''
        return model, note
    m = _HPE_NOGEN.search(raw)
    if m:
        return raw, f'{CHECK}: 세대(Gen) 없음'
    return raw, f'{CHECK}: 규칙에 없는 모델'


def check_note(text, kind='server'):
    """화면 표시용: 표준으로 정할 수 없는 모델명이면 사유, 아니면 ''"""
    note = norm_model(text, kind)[1]
    return note if note.startswith(CHECK) else ''


# ---------------------------------------------------------------------------
# 스토리지
# ---------------------------------------------------------------------------
_PURE = re.compile(r'^(?:PURE\s*(?:STORAGE)?\s*)?(?:FA\s*-?\s*)?(X|M|C|XL)\s*(\d{2})\s*(\d?)\s*(?:R\s*(\d))?$', re.I)
_PURE_OLD = re.compile(r'^FA\s*-?\s*(4\d\d)(?:-\d)?$', re.I)
_UNITY = re.compile(r'\bUNITY\s*(\d{3})\s*(H|F|HYBRID)?', re.I)
_MSA = re.compile(r'\bMSA\s*(\d{4})\s*(SAN|FC|ISCSI|SAS)?', re.I)


def norm_storage_model(text):
    raw = _squash(text)
    if not raw:
        return raw, ''
    m = _PURE.match(raw)
    if m:
        series, num, extra, gen = m.group(1).upper(), m.group(2), m.group(3), m.group(4)
        note = f"오타 정정 ('{raw}')" if extra and gen else ''   # 'X204R4' → X20R4
        return f'{series}{num}' + (f'R{gen}' if gen else ''), note
    m = _PURE_OLD.match(raw)
    if m:
        return f'FA-{m.group(1)}', ''
    m = _UNITY.search(raw)
    if m:
        kind = (m.group(2) or '').upper()
        if kind == 'F':
            return f'Unity{m.group(1)}F', ''
        note = '' if kind else "Unity 380 = 하이브리드(H)로 봄"
        return f'Unity{m.group(1)}H', note
    m = _MSA.search(raw)
    if m:
        return f"MSA{m.group(1)}" + (f' {m.group(2).upper()}' if m.group(2) else ''), ''
    if re.fullmatch(r'NS224\w*', raw, re.I):
        return 'NS224', 'NetApp 디스크 선반'
    if re.search(r'STORAGE|스토리지', raw, re.I):
        return raw, f'{CHECK}: 모델 없이 제조사만'
    return raw, f'{CHECK}: 규칙에 없는 모델'


def norm_model(text, kind='server'):
    """kind: server / storage / switch. 그 밖은 그대로"""
    if kind == 'storage':
        return norm_storage_model(text)
    if kind == 'server':
        return norm_server_model(text)
    return _squash(text), ''


# ---------------------------------------------------------------------------
# 부품·Spec 글자
# ---------------------------------------------------------------------------
def gpu_name(name):
    """'L4 24GB' → 'L4' (선택 목록·CIS 코드 표는 모델만, 메모리는 GPU 사양 표에서 붙임)"""
    return re.sub(r'\s*\d+\s*GB$', '', _squash(name), flags=re.I)


_ACTIVE = re.compile(r'\s*\(\s*(\d+)\s*Active\s*\)\s*$', re.I)


def split_active(spec):
    """SAN 스위치 Spec 끝의 활성 포트 라이선스를 뗀다: 'FC(8/16/32)*48 (24Active)' → ('FC(8/16/32)*48', 24)"""
    s = _squash(spec)
    m = _ACTIVE.search(s)
    return (s[:m.start()].strip(), int(m.group(1))) if m else (s, None)


def join_active(spec, active):
    """문서(엑셀·PPT)에 쓰는 글자: Spec + ' (24Active)'. 활성 포트 수가 없으면 Spec 그대로"""
    s = _squash(spec)
    try:
        n = int(float(active))
    except (TypeError, ValueError):
        return s
    return f'{s} ({n}Active)' if s and n > 0 else s


_PDU = re.compile(r'\s*/\s*(\d+)\s*A\s*PDU(?:\s*[*x×]\s*(\d+)\s*(?:ea)?)?\s*$', re.I)


def split_pdu(spec):
    """Rack Spec 끝의 PDU 구성을 뗀다: '42U/600mm x 1075mm/32A PDU * 4ea' → ('42U/600mm x 1075mm', 32, 4)"""
    s = _squash(spec)
    m = _PDU.search(s)
    if not m:
        return s, None, None
    return s[:m.start()].strip(), int(m.group(1)), (int(m.group(2)) if m.group(2) else None)


def join_pdu(spec, amp, qty):
    s = _squash(spec)
    try:
        a = int(float(amp))
    except (TypeError, ValueError):
        return s
    if not s or a <= 0:
        return s
    try:
        n = int(float(qty))
    except (TypeError, ValueError):
        n = 0
    return f'{s}/{a}A PDU' + (f' * {n}ea' if n > 0 else '')


def split_spec(text):
    """엑셀·PPT에서 읽은 Spec 글자 → (Spec, 따로 둘 칸 dict). SAN 활성 포트·Rack PDU"""
    base, active = split_active(text)
    extra = {'active': active} if active else {}
    base, amp, qty = split_pdu(base)
    if amp:
        extra['pdu_amp'] = amp
        if qty:
            extra['pdu_qty'] = qty
    return base, extra


def doc_spec(data):
    """구매 사양 ETC·NW 줄 data → 문서·계산에 쓰는 Spec 글자 (떼어 둔 칸을 다시 이어 붙임)"""
    d = data or {}
    return join_active(join_pdu(d.get('spec'), d.get('pdu_amp'), d.get('pdu_qty')), d.get('active'))
