"""GPU 사양 표 (2026-12-21, 강재규 요청)

리소스 산정 GPU 칸(FP32·MEM)을 모델 이름으로 채운다. CPU Spec(catalog.spec_score)처럼 빈 칸의 기본값이고,
화면·엑셀에서 직접 넣으면 그 값을 쓴다.

  - FP32: 단정밀도 성능(TFLOPS, Tensor 코어 아닌 값), MEM: GPU 메모리(GB). 모두 카드 1장 값이며
    리소스 산정 칸에는 **장수를 곱한 합계**를 넣는다 (예상 사용율 = 기준 GPU MEM × 사용율 ÷ 신규 GPU MEM이
    서버 전체 기준이 되도록. L4 × 1 = 30.3 · 24, RTX PRO 6000 × 2 = 240 · 192).
  - 값 출처: NVIDIA 제품 페이지·데이터시트 (서버용 PCIe 제품 기준). 새 모델은 아래 GPUS에 한 줄 더한다.

이름 맞춤: 대문자·영문·숫자만 남기고 앞의 'NVIDIA'를 뺀 뒤, 표의 키가 들어 있으면서 키 바로 뒤가 숫자가 아닌
가장 긴 키를 고른다 ('L4'가 'L40S'에, 'A10'이 'A100'에 걸리지 않게). 뒤에 붙은 메모리 표기('48GB')는 경계로 본다.
"""
import re

# (키들, 표시 이름, FP32 TFLOPS, 메모리 GB)
GPUS = (
    (('RTXPRO6000', 'RTXPRO6000BLACKWELL'), 'RTX PRO 6000 Blackwell Server Edition', 120, 96),
    (('H200NVL', 'H200'), 'H200 NVL', 60, 141),
    (('H100NVL',), 'H100 NVL', 60, 94),
    (('H100',), 'H100 PCIe 80GB', 51, 80),
    (('A100', 'A10080GB'), 'A100 80GB PCIe', 19.5, 80),
    (('A10040GB',), 'A100 40GB PCIe', 19.5, 40),
    (('L40S',), 'L40S', 91.6, 48),
    (('L40',), 'L40', 90.5, 48),
    (('L4',), 'L4', 30.3, 24),
    (('RTX6000ADA', 'RTX6000'), 'RTX 6000 Ada', 91.1, 48),
    (('RTXA6000',), 'RTX A6000', 38.7, 48),
    (('A40',), 'A40', 37.4, 48),
    (('A30',), 'A30', 10.3, 24),
    (('A16',), 'A16 (GPU 4개 보드)', 18, 64),
    (('A10',), 'A10', 31.2, 24),
    (('A2',), 'A2', 4.5, 16),
    (('T4',), 'T4', 8.1, 16),
)
SOURCE = 'NVIDIA 공식 사양'
_MEM_TAIL = re.compile(r'\d+GB')   # 'L40S 48GB'처럼 뒤에 붙은 메모리 표기는 숫자여도 경계로 봄


def norm(name):
    s = re.sub(r'[^A-Z0-9]', '', str(name or '').upper())
    return s[6:] if s.startswith('NVIDIA') else s


def _keys():
    return sorted(((k, g) for g in GPUS for k in g[0]), key=lambda x: -len(x[0]))


def find(name):
    """모델 이름 → {'name', 'fp32', 'mem'} (카드 1장) 또는 None"""
    s = norm(name)
    if not s:
        return None
    for k, g in _keys():
        i = s.find(k)
        while i >= 0:
            j = i + len(k)
            if (j >= len(s) or not s[j].isdigit() or _MEM_TAIL.match(s, j)) and (i == 0 or not s[i - 1].isdigit()):
                return {'name': g[1], 'fp32': g[2], 'mem': g[3]}
            i = s.find(k, i + 1)
    return None


def _clean(v):
    v = round(float(v), 2)
    return int(v) if v.is_integer() else v


def total(name, qty):
    """모델·장수 → {'fp32', 'mem', 'note'} (장수를 곱한 합계) 또는 None"""
    g = find(name)
    if g is None:
        return None
    try:
        q = float(qty) if qty not in (None, '') else 1.0
    except (TypeError, ValueError):
        q = 1.0
    q = q if q > 0 else 1.0
    qs = _clean(q)
    return {'fp32': _clean(g['fp32'] * q), 'mem': _clean(g['mem'] * q),
            'note': f"{g['name']} 1장 FP32 {_clean(g['fp32'])} TFLOPS · {_clean(g['mem'])}GB × {qs}장 ({SOURCE})"}


def table():
    """화면용 (같은 맞춤 규칙을 화면에서도 씀)"""
    return [{'keys': list(g[0]), 'name': g[1], 'fp32': g[2], 'mem': g[3]} for g in GPUS]
