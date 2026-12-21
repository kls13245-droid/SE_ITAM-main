"""python-pptx XML 이름 변환 결과를 기억 (2026-12-21 강재규 요청, 코드 최적화)

원인: python-pptx는 XML 요소를 찾을 때마다 qn('a:p') 같은 이름을 '{네임스페이스}p'로 바꾸는데, 매번 객체를 새로 만들어
      바꾼다. 심의 PPT 한 번 만들 때 약 33만 번 불려 엔진 시간의 큰 몫을 차지했음.
방법: 같은 입력이면 늘 같은 글자를 돌려주는 함수라 결과를 기억해 다시 쓴다 (만들어지는 PPT는 바뀌지 않음).
      python-pptx 1.0에서만 바꿔 끼움. 이미 qn을 가져간 모듈(pptx.*, 엔진 등)의 이름도 함께 바꿈
"""
import functools
import sys


def install():
    """바꿨으면(또는 이미 바뀌어 있으면) True"""
    import pptx
    from pptx.oxml import ns
    if getattr(ns.qn, '_mism_cached', False):
        return True
    if not pptx.__version__.startswith('1.0.'):
        return False
    orig = ns.qn
    fast = functools.lru_cache(maxsize=4096)(orig)
    fast._mism_cached = True
    fast._mism_original = orig
    for mod in list(sys.modules.values()):
        if getattr(mod, 'qn', None) is orig:
            mod.qn = fast
    return True
