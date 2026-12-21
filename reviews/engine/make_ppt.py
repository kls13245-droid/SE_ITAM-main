# -*- coding: utf-8 -*-
"""
투자심의 PPT 자동 생성 도구
---------------------------------------------------------------------------
기존 VBA 5종(추진내용/변경내용/HW/SW/비용)을 Python으로 옮긴 버전.

  - 엑셀(.xlsx/.xlsm)의 '구매 사양' 시트를 읽어서
  - PPT 템플릿의 표를 '헤더 모양'으로 찾아 채운 뒤
  - 새 PPT 파일로 저장합니다. (원본 템플릿은 건드리지 않음)

사용법
  1) 더블클릭(실행.bat 또는 make_ppt.exe) → 엑셀 선택 창이 뜸
     템플릿은 같은 폴더의 template.pptx → exe 안에 포함된 템플릿 순서로 자동 사용 (없으면 선택 창)
  2) 명령줄: python make_ppt.py 엑셀파일 [템플릿.pptx [출력.pptx]]
  3) exe 만들기: 빌드.bat 실행 (Python이 설치된 PC에서 1회) → dist 폴더의 make_ppt.exe 배포

필요 패키지: pip install python-pptx openpyxl
주의: 엑셀은 Excel에서 한 번 저장된 파일이어야 합니다(수식 결과값을 읽음).
---------------------------------------------------------------------------
"""
import json
import os
import re
import sys
import datetime
from copy import deepcopy
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Emu

# 파일 구성 (위에서부터 순서대로)
#   1. 설정            : 실행 동작을 바꾸는 상수 값
#   2. 엑셀 읽기        : Sheet(셀 읽기), CpuDB(CPU 클럭·코어 조회)
#   3. 표 데이터 만들기  : build_추진내용 / build_변경내용 / build_HW / build_SW / build_비용
#   4. PPT 표 조작      : 표 채우기, 테두리, 행 높이·열 너비 계산, 페이지 분할, 슬라이드 복제
#   5. 구성도           : SW/HW Architecture 슬라이드의 서버 박스·아이콘·VM 상자 작성
#   6. 배포용 엑셀       : .xlsm에서 매크로를 제거한 .xlsx 생성
#   7. 실행             : run()(전체 순서), main()(파일 선택 창 / 명령줄 실행)
# 단위: PPT 위치·크기는 EMU (1pt = 12700 EMU, 1cm = 360000 EMU)

# ===========================================================================
# 설정 (필요하면 여기만 수정)
# ===========================================================================
SCRIPT_VERSION = "2026-12-10 (소제목 굵게·EOS 중복·LAN/IP 소제목)"  # 완료 창 첫 줄에 표시. 어떤 버전이 실행됐는지 확인용
SRC_SHEET = "구매 사양"
CPU_SHEET = "CPU 호환 모델"

# 표가 슬라이드 아래로 넘치면 같은 슬라이드를 복제해서 이어 씀 (행 높이는 글자 길이로 추정)
# 넘칠 때 글자 크기를 이 비율까지 줄여볼 수 있음 (1.0 = 줄이지 않음)
FONT_MIN = {"추진내용": 0.75, "변경내용": 0.75, "HW": 0.85, "SW": 0.9, "비용": 0.9}
# 슬라이드를 나누지 않고 무조건 한 장에 담을 표 (넘치면 경고만 표시)
ONE_PAGE_ONLY = {"추진내용", "변경내용"}
# 열 너비 자동 맞춤(엑셀 열 경계 더블클릭처럼): 내용 길이에 맞춰 넓히고 줄임. 표 전체 너비는 템플릿 그대로
# 데이터가 비어 있는 열(단가·금액 등 손으로 채우는 칸)은 템플릿 너비를 유지
AUTOFIT = {"HW", "SW", "비용"}
# 비어 있는 열(손으로 채우는 칸)의 너비: 템플릿 너비 대비 비율 (1.0 = 그대로 유지)
EMPTY_COL_SCALE = {"HW": 0.6, "SW": 0.6, "비용": 1.0}
# 헤더 문구 수정 (줄바꿈 위치 등)
HEADER_TEXT_FIX = {"비용": [("(예가테이블/메일회신)", "(예가테이블/\n메일회신)")]}
# 헤더에서 위아래 두 칸으로 나뉜 셀을 한 칸으로 병합할 열 (0부터 시작). HW의 '용도 및 / 사용 범위'
HEADER_MERGE = {"HW": [5]}
# 슬라이드 제목의 업무명을 엑셀 '업무' 값으로 바꾸는 규칙 (정규식의 n 자리를 교체, ins 자리 앞에 끼워넣기)
#   템플릿마다 업무명 표기가 달라도(DAQ, DMM25, DM25, DM ...) 제목 형태로 찾아서 바꿈. 본문 내용은 건드리지 않음
TITLE_RULES = [
    r"^\s*▣\s*(?P<n>[^\s(]+(?:\s*\([^)]*\))?)(?:\s*기능)?\s*$",                 # ▣ DAQ (설명) 기능 / ▣ DMM25
    r"^\s*■\s*(?:(?P<n>\S+)\s+)?(?P<ins>[HS]W\s*자원\s*현황)\s*$",               # ■ (DAQ) HW 자원 현황
    r"^\s*■\s*DBMS\s*구성\s*종류\s*\((?P<n>[^)]*)\)",                            # ■ DBMS 구성 종류 (DMM25)
    r"^\s*■\s*(?P<n>[A-Za-z][\w\-+]*)\s*(?::.*)?$",                               # ■ DMM25 / ■ DM : 신규 서버 도입 / ■ BATCH+ / ■ AMADEUS_가상화
    r"^\s*\[별첨\]\s*(?:[A-Z0-9]{2,4}\s+)?(?P<n>\S+)\s+(?:Rack\s*실장도|LAN/IP)",  # [별첨] (C1R) DM25 Rack 실장도
    r"^\s*Ⅰ\.\s*과제\s*개요\s*[–-]\s*3\.\s*(?P<n>\S+)\s*구성\s*$",              # Ⅰ. 과제 개요 – 3. DMM25 구성
]
# 굵게 맞출 소제목 (2026-12-10): 템플릿·원본 PPT마다 소제목 굵기가 제각각이고(▣ 과제 내용 b=0 등),
#   업무명을 바꿔 넣은 글자(■ ADMS27 HW 자원 현황의 'ADMS27')는 가는 글씨로 남아 쪽마다 달랐다.
#   이 규칙에 맞는 문단은 글자 전체를 굵게. 비용 내역 쪽 '■비용 000원 …'처럼 값이 섞인 줄은 규칙에 없어 그대로
SUBHEAD_BOLD = [
    r"^\s*▣\s*\S",                                        # ▣ ADMS27 / ▣ 과제 내용 (과제 개요)
    r"^\s*■\s*(?:\S+\s+)?[HS]W\s*자원\s*현황\s*$",          # ■ ADMS27 HW 자원 현황
    r"^\s*■\s*수량\s*산정\s*근거",                          # ■ 수량 산정 근거 (ADMS27)
    r"^\s*■\s*[A-Za-z][\w\-+]*\s*(?::.*)?$",               # ■ ADMS27 / ■ ADMS27 : 증설 (아키텍처)
    r"^\s*■\s*(?:\S+\s+)?Infra\s*신청\s*정보",              # ■ Infra 신청 정보 (별첨 LAN/IP)
]
# 위 규칙에 걸려도 업무명이 아닌 단어 (바꾸지 않음)
TITLE_STOPWORDS = {"DBMS", "HW", "SW", "NW"}
# 3페이지 체크박스처럼 좁은 칸에서 줄바뀜이 생기는 짧은 문구는 줄바꿈 없이 한 줄로
NOWRAP_TEXTS = {"신규", "변경(증설)", "변경(교체)"}
# SW 자원 현황에 넣는 License 유형 (자사SW = 예전 엑셀의 미래로 제품 유형, 2026-12-15부터 'SW' + 제조사 미래로시스템)
SW_TYPES = ("OS", "HYPERVISOR", "HA", "DBMS", "SW", "LICENSE", "자사SW", "소프트웨어")
MIRERO_KEYS = {"미래로시스템", "미래로", "MIRERO", "MIREROSYSTEM", "MIREROSYSTEMS", "미래로시스템즈"}


def own_sw(t_type, manuf):
    """자사 SW 줄 (수량을 비워도 줄은 넣고 수량 칸만 빈칸): 예전 유형 '자사SW' 또는 유형 SW + 제조사 미래로시스템"""
    if t_type == "자사SW":
        return True
    m = re.sub(r"\(주\)|주식회사|㈜", "", str(manuf or ""))
    return t_type == "SW" and re.sub(r"[^0-9A-Z가-힣]", "", m.upper()) in MIRERO_KEYS
# 배포용 엑셀 '구매 사양' 시트에서 이 열(1부터, 32 = AF)부터 오른쪽 끝까지 숨김. 0이면 숨기지 않음
DIST_HIDE_FROM_COL = 32
# HW 자원 현황 표 '용도 및 사용 범위' 칸에 쓸 구매 사양 열의 1행 머리글 (비고와 따로 둔 칸, 공백 무시)
HW_USE_HEADER = "PPT용도"
# HW 자원 현황 표 서버 사양에 NIC 표기 여부 (구성도에는 그대로 씀)
HW_TABLE_NIC = False
# 비용 표 서버 부품에 NIC·HBA 줄 넣기 (2026-12-09 기본 끔: PPT 안 숨긴 구매 사양으로 다시 올릴 때 채움. 켜면 비용 표에도 보임)
COST_NIC_HBA = False
# 줄바꿈 없이 한 줄로 보여 줄 열 (0부터). 열 너비를 먼저 넓혀 보고, 그래도 넘치면 그 열 글자만 NOWRAP_FONT_MIN까지 줄임
#   (열 전체를 같은 크기로 줄여 줄마다 글자 크기가 달라지지 않게 함). HW 표 4 = 사양
NOWRAP_COLS = {"HW": [4]}
NOWRAP_FONT_MIN = 0.75
# 한 줄 열이 차지할 수 있는 최대 너비 (표 전체 너비 대비). 다른 칸이 너무 좁아지지 않게
NOWRAP_MAX_SHARE = 0.5
# 표 글자 크기 고정 (pt): 템플릿 표마다 글자 크기가 제각각이라 한 가지로 맞춤 (2026-12-07)
#   head: 헤더 칸, body: 내용 기본 크기, body_min: 내용 최소 크기
#   내용은 열마다 body~body_min 사이에서 그 열의 모든 줄이 한 줄에 들어가는 가장 큰 크기로 (열 안에서는 같은 크기).
#   body_min까지 줄여도 넘치면 줄바꿈. 이 표들은 슬라이드 나누기로 넘침을 처리하고 글자를 더 줄이지 않음
TABLE_FONT = {k: {"head": 8, "body": 8, "body_min": 7} for k in ("HW", "SW", "비용")}
# 표를 슬라이드 가로 가운데로 (좌우 여백 같게)
TABLE_CENTER = {"HW", "SW", "비용"}
# 행 높이 계산용 줄 간격(글자 크기 대비). 작을수록 행이 촘촘해짐
LINE_SPACING = 1.2
# 표 아래 한계선: 표 밑에 있는 다른 도형(설명 문구 등) 위까지. 없으면 슬라이드 높이의 이 비율까지
BOTTOM_RATIO = 0.93

# HW 자원 현황 표: True면 사양이 같은 서버를 한 줄로 묶음. 기본은 서버별로 한 줄씩 (구성도 묶기는 ARCH_GROUP_BY_ROLE)
# 기존 VBA처럼 한 대씩 따로 쓰려면 False
HW_GROUP_SAME_SPEC = False

# 구성도(Architecture): 호스트명 끝 꼬리표(A/S 또는 번호)만 다른 서버를 같은 역할로 보고 한 박스로 묶기
#   Master-A + Master-S → Master-A/S,  UI1 + UI2 → UI1/2,  OFF → 단독
#   (A/S 또는 숫자로 끝나는 이름만 묶음. 정확한 구성은 설계자 확인 필요)
ARCH_GROUP_BY_ROLE = True

# PPT 템플릿 파일 이름. 아래 순서로 찾고, 모두 없으면 파일 선택 창을 띄움
#   1) 실행 파일(exe) 또는 make_ppt.py와 같은 폴더에 있는 이 이름의 파일
#   2) exe 빌드 시 안에 포함한 파일 (PyInstaller --add-data)
TEMPLATE_NAME = "라인명_제품_투자심의_미래로시스템_Ver0.1.pptx"  # 빌드.bat의 --add-data 파일 이름과 같아야 함

# 실행할 때 PPT와 함께 매크로 없는 배포용 엑셀(.xlsx)도 만들기
MAKE_DIST_EXCEL = True
# 배포용 엑셀에서 지울 시트 (이름이 이걸로 시작하면 삭제)
DIST_DROP_SHEET_PREFIX = ("(숨김)PPT-",)

# 본문(헤더 아래 데이터 행)을 일반체로 표시할 표. 템플릿 견본 행이 굵게 되어 있어도 굵게를 해제함
#   소계·합계 등 코드에서 bold=True로 지정한 행은 굵게 유지. 헤더 행은 템플릿 서식 그대로
BODY_PLAIN = {"비용"}

# 비용 표: 수량 0인 SW/NW/ETC 행 제외 (기존 VBA는 포함했음)
COST_SKIP_ZERO_QTY = True

# 표 테두리: 모든 칸을 이 색의 얇은 실선으로 통일 (16진수 RGB, C8C8C8 = 연회색). None이면 템플릿 테두리 그대로
TABLE_BORDER_RGB = "C8C8C8"
TABLE_BORDER_PT = 0.75

# 비용 표 맨 끝에 붙는 고정 행
COST_TAIL_ROWS = ["IT기타 (H/W,SW Install)", "비IT기타 (Recipe Setup)", "인건비", "합계"]


# 공백·전각공백·세로탭을 모두 제거한 문자열 반환. 헤더 문구 비교용

def _now_kst():
    """파일 이름용 현재 시각(한국 시간). 서버 OS 시간대와 상관없이 KST."""
    return datetime.datetime.now(ZoneInfo("Asia/Seoul"))

def _norm(s):
    return re.sub(r"[\s\u3000\x0b]", "", s or "")


# 템플릿에서 표를 찾는 기준: 첫 행(헤더) 텍스트. 슬라이드 번호는 필요 없음
# 표 첫 행의 각 칸 텍스트를 _norm 처리한 목록으로 반환
def _hdr(tbl):
    return [_norm(tbl.cell(0, c).text) for c in range(len(tbl.columns))]


# 표 종류별 판별 조건: 첫 행(헤더)의 칸 수와 특정 칸 문구로 템플릿 안의 표를 식별
#   키 = 표 이름, 값 = 헤더 목록을 받아 True/False를 돌려주는 함수
SIGNATURES = {
    "추진내용": lambda h: len(h) == 3 and h[0] == "항목" and h[2] == "내용",
    "변경내용": lambda h: len(h) == 4 and h[0] == "업무" and h[1].startswith("기준서버"),
    "HW": lambda h: len(h) == 10 and h[0] == "구분" and h[3].startswith("Host"),
    "SW": lambda h: len(h) == 12 and h[0] == "구분" and h[3] == "버전",
    "비용": lambda h: len(h) == 12 and h[1] == "항목" and h[2] == "제조사명",
}


# ===========================================================================
# 엑셀 읽기
# ===========================================================================
def fmt_number(v, numfmt):
    """엑셀 .Text 처럼 셀 서식을 반영한 문자열로 변환 (예: 0.0"TB" → 6.4TB)"""
    # 논리값은 엑셀 표기와 같은 TRUE/FALSE
    if isinstance(v, bool):
        return str(v).upper()
    # 숫자가 아니면 문자열 그대로 반환
    if not isinstance(v, (int, float)):
        return str(v)
    # 표시 형식의 첫 번째 구역(양수용)만 사용
    f = (numfmt or "General").split(";")[0]
    if f == "General":
        if float(v).is_integer():
            return str(int(v))
        return ("%.10g" % v)
    # 따옴표로 감싼 문자(예: "GHz", "TB")는 숫자 뒤에 붙일 단위로 따로 보관
    literals = re.findall(r'"([^"]*)"', f)
    core = re.sub(r'"[^"]*"', "", f).replace("\\", "")
    pct = "%" in core
    if pct:
        v = v * 100
    # 숫자 자리 패턴에서 소수 자릿수와 천 단위 쉼표 사용 여부를 읽음
    m = re.search(r"[0#,]+(\.([0#]+))?", core)
    if not m:
        return str(v)
    dec = len(m.group(2) or "")
    comma = "," in m.group(0)
    s = f"{v:,.{dec}f}" if comma else f"{v:.{dec}f}"
    # "#" 형식에서 값이 0이면 엑셀처럼 빈 문자열로 표시
    if "#" in m.group(0) and not m.group(0).startswith("0") and s in ("0", "0.0"):
        s = ""
    suffix = "".join(literals)
    return s + ("%" if pct else "") + suffix


class Sheet:
    """VBA의 Cells(r, c).Value / .Text 를 흉내내는 래퍼 (1부터 시작하는 행/열)"""

    def __init__(self, ws):
        self.ws = ws
        self.max_row = ws.max_row
        # 열 밀림 보정: 원래 양식은 A열=업무, B열=유형. 앞쪽에 빈 열이 끼어 있으면 '유형' 헤더 위치로 칸 수를 계산해 그만큼 건너뜀
        self.off = 0
        for c in range(1, min(ws.max_column, 10) + 1):
            if str(ws.cell(1, c).value or "").strip() == "유형":
                self.off = max(0, c - 2)
                break
        self.max_col = ws.max_column - self.off

    # 셀 값(엑셀 Value). 오류값은 빈 문자열로 바꿔 반환
    def val(self, r, c):
        v = self.ws.cell(r, c + self.off).value
        if isinstance(v, str) and v.startswith("#") and v.endswith(("!", "?", "A")):
            return ""  # #REF!, #NAME?, #N/A 등 오류값은 빈칸 처리
        return v

    # 셀 표시 문자열(엑셀 Text). 셀의 표시 형식을 적용하고 앞뒤 공백 제거
    def txt(self, r, c):
        v = self.val(r, c)
        if v is None or v == "":
            return ""
        return fmt_number(v, self.ws.cell(r, c + self.off).number_format).strip()

    def s(self, r, c):
        """줄바꿈 제거한 텍스트 (VBA Replace(vbLf, ""))"""
        return self.txt(r, c).replace("\r", "").replace("\n", "")

    # 행 숨김 여부
    def hidden(self, r):
        return bool(self.ws.row_dimensions[r].hidden)

    # 셀 값을 숫자로 변환. 숫자로 시작하는 문자열(예: '2EA')은 앞의 숫자만 사용, 실패 시 0.0
    def num(self, r, c):
        v = self.val(r, c)
        try:
            return float(v)
        except (TypeError, ValueError):
            m = re.match(r"\s*(-?\d+(\.\d+)?)", str(v or ""))
            return float(m.group(1)) if m else 0.0

    # 해당 열에서 값이 있는 마지막 행 번호 (엑셀 End(xlUp)과 같은 역할)
    def last_row(self, col):
        for r in range(self.max_row, 0, -1):
            if self.val(r, col) not in (None, ""):
                return r
        return 1


# 수량 표기: 정수면 소수점 없이, 아니면 불필요한 0 없이 표시
def qty_str(q):
    return str(int(q)) if float(q).is_integer() else ("%g" % q)


class CpuDB:
    """CPU 호환 모델 시트 기반 클럭/코어 조회 (VBA UDF GetCPUVersion/GetCPUCoreCount 대체)"""

    def __init__(self, wb):
        # by_full: 풀네임(대문자) → (클럭, 코어), by_model: 모델 번호(예: 6511P) → (클럭, 코어)
        self.by_full, self.by_model = {}, {}
        if CPU_SHEET not in wb.sheetnames:
            return
        ws = wb[CPU_SHEET]
        # 2행부터 A열 풀네임, B열 클럭, C열 코어 수를 읽음. 같은 키가 있으면 먼저 나온 값 유지
        for row in ws.iter_rows(min_row=2, values_only=True):
            name = str(row[0] or "").strip()
            if not name:
                continue
            spec = (row[1], row[2])
            self.by_full.setdefault(name.upper(), spec)
            m = self.model(name)
            if m:
                self.by_model.setdefault(m, spec)

    @staticmethod
    # 문자열에서 '숫자 4자리 + 영문자' 패턴(예: 6511P, 3508U)을 모델 번호로 추출. VBA ExtractCPUModel과 같은 규칙
    def model(txt):
        m = re.search(r"\d{4}[A-Z]*", (txt or "").upper())
        return m.group(0) if m else ""

    # 풀네임으로 먼저 찾고, 없으면 모델 번호로 찾음. 둘 다 없으면 None
    def lookup(self, cpu):
        cpu = (cpu or "").strip()
        if not cpu:
            return None
        return self.by_full.get(cpu.upper()) or self.by_model.get(self.model(cpu))


# 값이 비어 있으면 '-', 있으면 '일반' 서식 문자열로 변환
def _g(v):
    return fmt_number(v, "General") if v not in (None, "") else "-"


# r행 CPU(J열)의 (클럭, 코어 수) 문자열 반환
#   CPU 호환 모델 시트에서 찾으면 그 값을, 못 찾으면 K열(클럭)·L열(코어)에 들어 있는 값을 사용
def cpu_speed_core(sh, cpu_db, r, col_cpu=10, col_speed=11, col_core=12):
    """CPU 이름이 있으면 CPU 호환 모델 시트에서 다시 조회 (매크로 차단으로 K·L열이 #NAME? 인 파일에도 적용됨)"""
    spec = cpu_db.lookup(sh.txt(r, col_cpu))
    if spec:
        return _g(spec[0]), _g(spec[1])
    return sh.s(r, col_speed) or "-", sh.s(r, col_core) or "-"


# 반환: (h1, h2) - 열 번호 → 1행 대분류 / 2행 소분류 헤더 문자열
def header_maps(sh):
    """1행(병합된 대분류는 왼쪽 값으로 채움)과 2행 헤더"""
    h1, h2, last = {}, {}, ""
    for c in range(1, sh.max_col + 1):
        v = str(sh.val(1, c) or "").strip()
        if v:
            last = v
        h1[c] = last
        h2[c] = str(sh.val(2, c) or "").strip()
    return h1, h2


# ===========================================================================
# 표 데이터 만들기 (기존 VBA 로직 이식)
# ===========================================================================
# 기존 장비 / 신규 장비: 1행 헤더가 '기존/신규'인 칸 (ITAMS가 만든 엑셀에만 있음. 없으면 모두 신규)
#   기존 장비는 이미 보유한 장비라 구매하지 않는다 → 추진내용·비용 표에서 빼고, HW 표에는 AS-IS 보유 수량으로 넣는다
#   License 줄: '보유 수량' 칸 = 기존 장비분 수량, 수량(G열) = 구매 수량 (신규 장비분)
def origin_cols(sh):
    """('기존/신규' 열, '보유 수량' 열). 없으면 None"""
    def find(name):
        return next((c for c in range(1, sh.max_col + 1) if sh.txt(1, c).replace(" ", "") == name), None)
    return find("기존/신규"), find("보유수량")


def disk_add_col(sh):
    """'증설' 칸 (기존 스토리지에 더하는 디스크 줄). 없으면 None"""
    return next((c for c in range(1, sh.max_col + 1) if sh.txt(1, c).replace(" ", "") == "증설"), None)


def storage_grow_kind(sh, r):
    """기존 스토리지 증설 줄(r행과 아래 이어진 디스크 행)에서 증설한 것: 'DISK' / 'DAE' / 'DISK·DAE'"""
    ac, kinds, rr = disk_add_col(sh), [], r
    while rr == r or (not str(sh.val(rr, 2) or "").strip() and (sh.txt(rr, 10) or sh.txt(rr, 8))):
        if ac and sh.txt(rr, ac):
            k = "DAE" if sh.txt(rr, 8).upper() == "DAE" else "DISK"
            if k not in kinds:
                kinds.append(k)
        rr += 1
    return "·".join(sorted(kinds, key=["DISK", "DAE"].index)) or "DISK"


def origin_at(sh, r, col):
    """r행의 구분 ('신규' / '기존' / '변경(증설)'). 칸이 없거나 비었으면 '신규'"""
    return (sh.txt(r, col) if col else "") or "신규"


# 과제(PJT) 여러 개를 문서 하나로 묶은 심의 (ITAMS가 만든 엑셀에만 있음, 2026-12-07)
#   '과제' 시트: 1행 업무명(B1), 3행부터 순서·과제명·제품.  '구매 사양' 시트: 1행 머리글이 '과제'인 칸에 줄마다 과제명
#   과제가 2개 이상이면 추진 내용 표를 과제마다 한 쪽씩 만들고, HW·SW 표는 과제가 다른 줄을 합치지 않는다
#   없으면(예전 엑셀·PC용 매크로 엑셀) 지금처럼 과제 하나로 만든다
PROJECT_SHEET = "과제"
PROJECT_HEADER = "과제"


def read_projects(wb):
    """(업무명, [과제명...]). '과제' 시트가 없거나 과제가 2개 미만이면 None"""
    if PROJECT_SHEET not in wb.sheetnames:
        return None
    ws = wb[PROJECT_SHEET]
    names = []
    for r in range(3, ws.max_row + 1):
        v = str(ws.cell(r, 2).value or "").strip()
        if v and v not in names:
            names.append(v)
    if len(names) < 2:
        return None
    return str(ws.cell(1, 2).value or "").strip(), names


def project_col(sh):
    """'구매 사양' 시트에서 1행 머리글이 '과제'인 칸. 없으면 None"""
    return next((c for c in range(1, sh.max_col + 1) if sh.txt(1, c).replace(" ", "") == PROJECT_HEADER), None)


def project_at(sh, r, col):
    """r행의 과제명. 칸이 없으면 ''"""
    return sh.txt(r, col) if col else ""


# 표 한 행을 나타내는 dict 생성
#   cells: 칸별 문자열, group: 세로 병합 기준값, bold: 굵게 여부, hspan: (시작 열, 끝 열) 가로 병합 범위
RED = "FF0000"   # 증설·변경(증설) 글자 (2026-12-09)


def R(cells, group=None, bold=False, hspan=None, red=(), red_lines=None):
    """red: 빨간 글씨로 쓸 칸 번호, red_lines: {칸 번호: 빨간 줄 번호(칸 안 \n 줄)} — 증설·변경(증설) 표시"""
    return {"cells": [str(x) if x is not None else "" for x in cells],
            "group": group, "bold": bold, "hspan": hspan, "red": set(red), "red_lines": red_lines or {}}


def _tc_red(tc, lines=None):
    """칸 글자를 빨강으로 (lines가 있으면 그 문단만)"""
    for i, p in enumerate(tc.iter(qn("a:p"))):
        if lines is not None and i not in lines:
            continue
        for rp in [r.find(qn("a:rPr")) for r in p.findall(qn("a:r"))]:
            if rp is None:
                continue
            for old in rp.findall(qn("a:solidFill")):
                rp.remove(old)
            fill = rp.makeelement(qn("a:solidFill"), {})
            fill.append(fill.makeelement(qn("a:srgbClr"), {"val": RED}))
            ln = rp.find(qn("a:ln"))   # rPr 안 순서: ln 다음에 채우기
            if ln is not None:
                ln.addnext(fill)
            else:
                rp.insert(0, fill)


# [추진내용 표] H/W 종류별 수량 합계와 S/W 제품별 수량 합계를 만듦
#   반환: (블록 목록, 옵션). 블록은 한 페이지에 함께 있어야 하는 행 묶음이며, 여기서는 행 하나가 블록 하나
#   project: 과제명을 주면 그 과제 줄만 센다 (S/W 첫 줄 제목도 과제명). 과제 여러 개를 묶은 심의에서 과제마다 한 쪽
def build_추진내용(sh, project=None):
    # H/W 집계 순서와 항목 이름 (값 = 수량 합계)
    hw = {"Server": 0.0, "Storage": 0.0, "SAN Switch": 0.0, "Switch": 0.0}
    sw, task_name = {}, project or ""
    sw_red = set()   # 변경(증설) License (빨간 글씨)
    own_names = set()   # 자사SW 줄 이름 (업무명 줄과 합칠 후보)
    oc, _ = origin_cols(sh)
    pc = project_col(sh) if project else None
    for r in range(3, sh.last_row(3) + 1):
        if sh.hidden(r):
            continue
        if project and project_at(sh, r, pc) != project:
            continue
        a, b, c = (str(sh.val(r, x) or "").strip() for x in (1, 2, 3))
        # 소계·헤더·구분 행은 제외
        if "소계" in a or "소계" in b or b == "유형" or c == "장비명" or a.upper() in ("H/W", "S/W"):
            continue
        t_type, t_name = b.upper().replace(" ", ""), c.upper()
        manuf, raw_ed = str(sh.val(r, 5) or "").upper().strip(), sh.txt(r, 9)
        qty = sh.num(r, 7)
        own_blank = own_sw(t_type, manuf) and sh.val(r, 7) in (None, "")   # 자사SW 수량 비움: 줄은 넣고 수량은 빈칸
        if qty <= 0 and not own_blank:
            continue
        # A열에 처음 나오는 업무명을 S/W 첫 줄 제목으로 사용 (기존 장비 줄이어도 업무명은 읽음)
        if a and a not in ("업무", "ETC") and a.upper() != "LICENSE" and not task_name:
            task_name = a
        if origin_at(sh, r, oc) == "기존":   # 기존 장비는 구매하지 않으므로 수량에서 뺌
            continue
        # 유형(B열)·장비명(C열) 문구로 서버/스토리지/스위치/소프트웨어를 구분해 수량을 더함
        is_switch = any(k in t_type or k in t_name for k in ("스위치", "SWITCH")) or t_type == "SAN"
        if t_type in ("서버", "SERVER"):
            grow = origin_at(sh, r, oc) == "변경(증설)"   # 기존 서버 부품 증설은 따로 한 줄 (빨강)
            hw["Server 증설" if grow else "Server"] = hw.get("Server 증설" if grow else "Server", 0.0) + qty
        elif t_type in ("스토리지", "STORAGE"):
            grow = origin_at(sh, r, oc) == "변경(증설)"   # 기존 스토리지 디스크 증설은 따로 한 줄 (빨강)
            key = f"Storage 증설({storage_grow_kind(sh, r)})" if grow else "Storage"   # 무엇을 증설했는지 (DISK/DAE, 2026-12-11)
            hw[key] = hw.get(key, 0.0) + qty
        elif is_switch:
            hw["SAN Switch" if ("SAN" in t_type or "SAN" in t_name) else "Switch"] += qty
        elif (t_type in ("OS", "VSPHERE", "DBMS", "ORACLE", "HYPERVISOR", "HA", "SW", "LICENSE", "자사SW")
              or "ROSEHA" in t_type or "ROSEHA" in t_name.replace(" ", "")
              or "VMWARE" in manuf or "ROSE" in manuf):
            # S/W 이름 = F열(모델명), 없으면 C열. Windows가 아니면 I열(에디션)을 뒤에 붙임
            name = (sh.txt(r, 6) or c).replace("_", " ").strip()
            if "WINDOWS" not in name.upper() and "MICROSOFT" not in manuf and raw_ed:
                name = f"{name} {raw_ed}"
            if name:
                sw[name] = sw.get(name, 0) + qty
                if origin_at(sh, r, oc) == "변경(증설)":
                    sw_red.add(name)
                if own_sw(t_type, manuf):
                    own_names.add(name)

    # (2026-12-17 강재규) 자사SW 줄 이름이 업무명의 앞부분이면(License 'DAMS' ↔ 업무명 'DAMS27' 업그레이드) 업무명 한 줄로 합침.
    #   'DAMS27'과 'DAMS'가 두 줄로 나와 기존 제품이 또 들어간 것처럼 보이던 것
    tn = _norm(task_name)
    for n in [x for x in sw if x in own_names]:
        base = _norm(n.split(" ")[0])
        if tn and base and tn != _norm(n) and tn.startswith(base) and task_name not in sw:
            sw[task_name] = sw.pop(n)
            if n in sw_red:
                sw_red.discard(n)
                sw_red.add(task_name)

    rows = [R(["H/W", k, qty_str(v) + "ea"], group="H/W", red=(1, 2) if "증설" in k else ()) for k, v in hw.items() if v > 0]
    sw_rows = []
    # 업무명 줄: 같은 이름의 S/W 줄(예: 자사SW 'BATCH+')이 있으면 넣지 않음 (같은 이름이 두 줄로 나오던 것, 2026-12-09)
    if task_name and _norm(task_name) not in {_norm(n.split(" ")[0]) for n in sw} | {_norm(n) for n in sw}:
        sw_rows.append(R(["S/W", task_name, ""], group="S/W"))
    # Oracle 제품은 S/W 목록 맨 뒤에 배치
    names = [n for n in sw if "ORACLE" not in n.upper()] + [n for n in sw if "ORACLE" in n.upper()]
    sw_rows += [R(["S/W", n, qty_str(sw[n]) + "ea" if sw[n] else ""], group="S/W", red=(1, 2) if n in sw_red else ())
                for n in names]
    # vmerge: 0번 열(H/W, S/W 구분)을 group 값이 같은 행끼리 세로 병합
    return [[x] for x in rows + sw_rows], {"vmerge": [(0, "group")]}


# [변경내용 표] 유형(B열)이 '서버'인 행마다 (업무, 빈칸, 호스트명, 빈칸) 한 줄
#   A열이 비어 있으면 위쪽 업무명을 이어받음
#   기존 장비('기존/신규' 칸이 기존)는 '기준서버 HOST' 칸(2번째), 신규는 '신규/증설 HOST' 칸(3번째)
def build_변경내용(sh):
    rows, task = [], ""
    oc, _ = origin_cols(sh)
    for r in range(3, sh.last_row(3) + 1):
        a = str(sh.val(r, 1) or "").strip()
        if a:
            task = a
        if str(sh.val(r, 2) or "").strip() == "서버":
            host = sh.s(r, 3)
            old = origin_at(sh, r, oc) == "기존"
            rows.append(R([task, host if old else "", "" if old else host, ""], group=task))
    return [[x] for x in rows], {"vmerge": [(0, "group")]}


def server_extra_rows(sh, r, cols):
    """서버 r행 바로 아래에서 유형(B열)이 비어 있고 부품 칸(cols)에 값이 있는 행 번호 목록 (같은 서버의 추가 부품)"""
    rows, nr, last = [], r + 1, sh.last_row(3)
    while nr <= last and not str(sh.val(nr, 2) or "").strip():
        if not sh.hidden(nr):
            if not any(sh.txt(nr, c) not in ("", "-", "0") for c in cols):
                break
            rows.append(nr)
        nr += 1
    return rows


def mem_gb(spec):
    """메모리 사양 끝 숫자에 GB 붙이기 (기준정보 이름은 'DDR5 64'처럼 단위 없음). 'DDR5 64' → 'DDR5 64GB'"""
    return re.sub(r"(\d+(?:\.\d+)?)\s*$", r"\1GB", spec) if spec else spec


# 반환: 장비 dict 목록. kind = server / storage / etc
#   group이 None이면 HW_GROUP_SAME_SPEC 설정을, 값이 있으면 그 값을 '같은 사양 묶기' 여부로 사용
#   nic=False이면 서버 사양에 NIC(랜카드)를 넣지 않음 (HW 자원 현황 표)
def hw_items(sh, cpu_db, group=None, nic=True):
    """구매 사양의 H/W 장비 목록 (HW 표·구성도 공용)"""
    h1, h2 = header_maps(sh)
    # 2행 헤더가 있는 마지막 열 (없으면 40열)
    last_col = max([c for c in h2 if h2[c]] or [40])
    oc, _ = origin_cols(sh)
    pc = project_col(sh)
    # 'PPT 용도' 열: HW 자원 현황 '용도 및 사용 범위' 칸에 씀 (ITAMS가 만든 엑셀에만 있음. 없으면 빈칸)
    #   h1은 병합 머리글을 오른쪽으로 채우므로 1행 값이 실제로 그 열에 있는지 확인
    use_col = next((c for c in sorted(h1) if str(sh.val(1, c) or "").replace(" ", "") == HW_USE_HEADER), None)
    out, r, last = [], 3, sh.last_row(3)
    while r <= last:
        jump = 0
        if sh.hidden(r):
            r += 1
            continue
        a = str(sh.val(r, 1) or "").strip()
        t_type = str(sh.val(r, 2) or "").strip().upper().replace(" ", "")
        t_name = str(sh.val(r, 3) or "").strip()
        qty = sh.num(r, 7)
        # S/W 구간이 시작되면 H/W 목록 읽기를 종료
        if a.upper() == "LICENSE" or t_type in ("OS", "HYPERVISOR", "HA"):
            break
        if (not t_type or "소계" in t_type or "소계" in t_name or t_type == "유형"
                or a.upper() in ("H/W", "S/W") or qty <= 0):
            r += 1
            continue

        # 서버: CPU·메모리·디스크 등 사양 문자열 조립 / 스토리지: 디스크 줄 목록 / 그 외: 첫 번째 사양 칸
        extra = {"kind": "etc"}
        if "서버" in t_type or "SERVER" in t_type:
            speed, core = cpu_speed_core(sh, cpu_db, r)
            extra = {"kind": "server", "os": sh.s(r, 9), "speed": speed, "core": core,
                     "cpu_qty": sh.s(r, 13), "mem": sh.s(r, 14)}
            parts = []
            if speed != "-" and core != "-":
                parts.append(f"{speed}GHz {core}core * {sh.s(r, 13)}")
            # O열(15)부터 2행 헤더가 '구매 사양/종류/제품'인 열의 값을 사양으로 사용 (HBA 열 제외)
            #   바로 왼쪽 열 헤더가 TYPE이면 그 값을 앞에 붙이고, 바로 오른쪽 열 헤더가 수량이면 ' * 수량'을 붙임
            #   아래 행(유형 칸 빈칸)에 이어서 적힌 추가 부품(디스크·NIC·GPU 등)도 같은 서버 사양에 붙임
            spec_cols = [c for c in range(15, last_col + 1)
                         if h1.get(c, "").upper() != "HBA" and h2.get(c) in ("구매 사양", "종류", "제품")
                         and (nic or not h1.get(c, "").upper().startswith("NIC"))]
            # 기존 서버 증설(2026-12-09): '증설' 칸이 찍힌 아래 행은 증설 부품 → 사양 둘째 줄 '증설: …' (빨강). NIC·HBA도 넣음
            all_cols = [c for c in range(15, last_col + 1) if h2.get(c) in ("구매 사양", "종류", "제품")]
            ac = disk_add_col(sh)
            rows_ = [r] + server_extra_rows(sh, r, all_cols)
            add_rows = [rr for rr in rows_ if ac and rr != r and sh.txt(rr, ac)]

            def part_text(rr, cols):
                out_ = []
                for c in cols:
                    spec = sh.txt(rr, c)
                    if not spec or spec == "-":
                        continue
                    if h2.get(c - 1, "").upper() == "TYPE":
                        t = sh.txt(rr, c - 1)
                        if t and t != "-":
                            spec = f"{t} {spec}"
                    if "MEMORY" in h1.get(c, "").upper():
                        spec = mem_gb(spec)
                    q = sh.txt(rr, c + 1) if h2.get(c + 1) == "수량" else ""
                    out_.append(f"{spec} * {q}" if q not in ("", "0", "-") else spec)
                return out_
            for rr in rows_:
                if rr not in add_rows:
                    parts += part_text(rr, spec_cols)
            spec_str = ", ".join(parts)
            if add_rows:
                grown = [x for rr in add_rows for x in part_text(rr, all_cols)]
                spec_str += "\n증설: " + ", ".join(grown)
                extra["add_lines"] = {1}

        elif ("스토리지" in t_type or "STORAGE" in t_type) and "SWITCH" not in t_type and "스위치" not in t_type:
            def disk_line(rr):
                s = f"{sh.s(rr, 10)} * {sh.s(rr, 11)}"
                usable = sh.txt(rr, 13) or sh.txt(rr, 14)
                return s + (f", Usable {usable}" if usable else "")
            # B열이 비어 있고 J열에 값이 있는 아래 행들은 같은 스토리지의 추가 디스크로 보고 이어서 읽음
            #   jump: 다음 반복에서 건너뛸 마지막 행 번호
            lines, nr = [disk_line(r)], r + 1
            while not str(sh.val(nr, 2) or "").strip() and str(sh.val(nr, 10) or "").strip():
                lines.append(disk_line(nr))
                nr += 1
            spec_str, jump = "\n".join(lines), nr - 1
            # 기존 스토리지에 더하는 디스크 줄 (엑셀 '증설' 칸, 2026-12-09) → 사양 줄 끝 '(증설)', 빨간 글씨
            ac = disk_add_col(sh)
            # 같은 종류·크기 디스크(기존 + 증설)는 한 줄로 '800GB * 7 + 800GB * 15 (증설)' (분석실 ADMS27 v0.3 수정본, 2026-12-11)
            groups = []   # [(종류·크기, [(행, 증설?)])]
            for i in range(len(lines)):
                rr = r + i
                k = (sh.txt(rr, 8).upper(), sh.s(rr, 10))
                g = next((g for g in groups if g[0] == k and k[0] != "DAE"), None)
                (g[1] if g else groups.append((k, [])) or groups[-1][1]).append((rr, bool(ac and sh.txt(rr, ac))))
            lines, adds = [], set()
            for _, rows_ in groups:
                parts = [f"{sh.s(rr, 10)} * {sh.s(rr, 11)}" + (" (증설)" if add else "") for rr, add in rows_]
                us = [sh.txt(rr, 13) or sh.txt(rr, 14) for rr, _ in rows_]
                us = [u for u in us if u]
                lines.append(" + ".join(parts) + (f", Usable {' + '.join(us)}" if us else ""))
                if any(add for _, add in rows_):
                    adds.add(len(lines) - 1)
            spec_str = "\n".join(lines)
            extra = {"kind": "storage", "usable": sh.txt(r, 14) or sh.txt(r, 13), "add_lines": adds}
        else:
            # H~Z열에서 두 글자 이상인 첫 번째 값을 사양으로 사용
            spec_str = next((sh.s(r, c) for c in range(8, 27) if len(sh.s(r, c)) > 1), "") or sh.s(r, 9)

        out.append(dict(extra, manuf=sh.s(r, 5), model=sh.s(r, 6), host=sh.s(r, 3),
                        type=str(sh.val(r, 2) or "").strip(), spec=spec_str,
                        use=sh.txt(r, use_col) if use_col else "", qty=qty,
                        origin=origin_at(sh, r, oc), project=project_at(sh, r, pc)))
        r = (jump if jump else r) + 1

    # 같은 사양 묶기: (제조사, 모델, 사양, 용도, OS)가 같으면 호스트명을 '/'로 잇고 수량을 더함
    if HW_GROUP_SAME_SPEC if group is None else group:
        merged = {}
        for o in out:
            k = (o["manuf"], o["model"], o["spec"], o["use"], o.get("os", ""), o.get("origin", "신규"), o.get("project", ""))
            if k in merged:
                merged[k]["host"] += "/" + o["host"]
                merged[k]["qty"] += o["qty"]
            else:
                merged[k] = dict(o)
        out = list(merged.values())
    return out


# [HW 자원 현황 표] 장비 한 대(또는 묶음)당 한 줄
def build_HW(sh, cpu_db):
    out = hw_items(sh, cpu_db, nic=HW_TABLE_NIC)
    rows = []
    for o in out:
        q = qty_str(o["qty"])
        red, red_lines = (), {}
        if o.get("origin") == "기존":   # 기존 장비: AS-IS 보유 수량, 구매 없음
            tail = [q, "-", "-", q]
        elif o.get("origin") == "변경(증설)":   # 기존 장비에 부품(디스크) 증설: 보유 그대로, 신규/추가 = 증설 (빨강)
            tail = [q, "-", "증설", q]
            red, red_lines = (0, 8), {4: o.get("add_lines") or set()}
        else:
            tail = ["-", "-", q, q]
        rows.append(R([o.get("origin") or "신규", o["manuf"], o["model"], o["host"], o["spec"], o["use"], *tail],
                      red=red, red_lines=red_lines))
    return [[x] for x in rows], {"center": [2, 3]}   # 제품명·Host명 가운데 정렬


# [SW 자원 현황 표] 업무(A열)·유형(B열)이 소프트웨어인 행 중 수량이 0보다 큰 행마다 한 줄
def build_SW(sh):
    # 같은 제품(제조사·제품·버전·에디션·라이선스 방식·단위)은 한 줄로 합친다
    #   보유 수량과 구매 수량이 둘 다 있으면 구분 = 변경(증설) (예: 기존 RHEL 5 + 신규 RHEL 2 → 보유 5, 구매 2, 최종 7)
    #   과제 여러 개를 묶은 심의: 과제가 다르면 같은 제품이어도 따로 둔다 (줄은 과제 하나에만 속함)
    merged, sec = {}, ""
    _, hc = origin_cols(sh)
    pc = project_col(sh)
    for r in range(3, sh.last_row(3) + 1):
        if sh.hidden(r):
            continue
        t_task = str(sh.val(r, 1) or "").strip().upper()
        t_type = str(sh.val(r, 2) or "").strip().upper().replace(" ", "")
        t_name = str(sh.val(r, 3) or "").strip()
        qty = sh.num(r, 7)
        if not t_type or "소계" in t_type or "소계" in t_name or t_type == "유형":
            continue
        if t_task:   # 업무(A열)는 구역 첫 줄에만 있으므로 아래 줄로 이어 씀 (자사SW처럼 유형만으로 모르는 줄, 2026-12-09)
            sec = t_task
        is_sw = (sec in ("LICENSE", "S/W", "SW")
                 or t_type in SW_TYPES
                 or "VSPHERE" in t_type or "ORACLE" in t_type)
        # 보유 수량(기존 장비분)이 있으면 AS-IS 보유 수량 칸에, 구매 수량(G열)은 TO-BE 구매 수량 칸에
        held = sh.num(r, hc) if hc else 0.0
        own = own_sw(t_type, sh.val(r, 5)) and sh.val(r, 7) in (None, "")   # 자사SW 수량 비움: 줄은 넣고 수량 칸만 빈칸 (영업이 적음)
        if not (is_sw and (qty > 0 or held > 0 or own)):
            continue
        key = tuple(sh.s(r, c).upper() for c in (5, 6, 9, 10, 11, 12)) + (project_at(sh, r, pc),)
        o = merged.get(key)
        if o is None:
            merged[key] = {"cells": [sh.s(r, c) for c in (5, 6, 9, 10, 11, 12)], "use": [sh.s(r, 4)],
                           "held": held, "qty": qty, "blank": own}
        else:
            o["held"] += held
            o["qty"] += qty
            if sh.s(r, 4) and sh.s(r, 4) not in o["use"]:
                o["use"].append(sh.s(r, 4))
    rows = []
    for o in merged.values():
        held, qty = o["held"], o["qty"]
        label = "변경(증설)" if held > 0 and qty > 0 else "기존" if held > 0 else "신규"
        blank = o.get("blank") and not qty and not held
        rows.append(R([label, *o["cells"], ", ".join(u for u in o["use"] if u),
                       qty_str(held) if held > 0 else "-", "N/A",
                       "" if blank else (qty_str(qty) if qty > 0 else "-"), "" if blank else qty_str(qty + held)],
                      red=(0, 10, 11) if label == "변경(증설)" else ()))   # 증설: 구분·구매·최종 수량 빨강
    return [[x] for x in rows], {}


# [비용 표] 서버·스토리지는 부품별(Mainboard/CPU/Memory/Disk/GPU/Service)로 여러 줄,
#   NW·ETC·SW는 한 줄씩 만들고 구분(HW/NW/SW)이 바뀔 때마다 소계 행, 마지막에 COST_TAIL_ROWS 행을 추가
def build_비용(sh, cpu_db):
    h1, h2 = header_maps(sh)
    # CIS CODE 열 동적 탐색
    cis, first_cis = {}, 9999
    # 1·2행 헤더를 이어 붙인 문자열(공백·-·/ 제거, 대문자)에 아래 문구가 들어 있으면 해당 CIS CODE 열로 기록
    keys = [("SERVERCIS", "svr"), ("CPUCIS", "cpu"), ("RAMCIS", "ram"), ("MEMORYCIS", "ram"),
            ("DISK1CIS", "disk1"), ("DISK2CIS", "disk2"), ("GPUCIS", "gpu"), ("워런티CIS", "war"),
            ("WARRANTYCIS", "war"), ("STORAGECIS", "sto"), ("ETCCIS", "etc"), ("SWCIS", "sw"),
            ("소프트웨어CIS", "sw")]
    for c in range(15, sh.max_col + 1):
        k = re.sub(r"[\s\-/]", "", f"{sh.txt(1, c)}{sh.txt(2, c)}").upper()
        for pat, name in keys:
            if pat in k and name not in cis:
                cis[name] = c
                first_cis = min(first_cis, c)
    if "disk1" not in cis:
        for c in range(15, sh.max_col + 1):
            if "DISKCIS" in re.sub(r"[\s\-/]", "", f"{sh.txt(1, c)}{sh.txt(2, c)}").upper():
                cis["disk1"] = c
                break
    # SW CIS 열이 없으면 ETC CIS 바로 오른쪽 열을 사용
    if "sw" not in cis and "etc" in cis:
        cis["sw"] = cis["etc"] + 1
    if first_cis == 9999:
        first_cis = 30

    # r행의 CIS CODE 값 (해당 열이 없으면 빈 문자열)
    def code(r, name):
        return sh.txt(r, cis[name]) if name in cis else ""

    # 채택 견적 금액 열 (ITAMS 견적 비교, 2026-12-11): 머리글 'XXX 견적금액'. 값 = 그 줄 전체 금액(원)
    price_keys = [("SERVER", "svr"), ("CPU", "cpu"), ("RAM", "ram"), ("DISK1", "disk1"), ("DISK2", "disk2"),
                  ("GPU", "gpu"), ("워런티", "war"), ("STORAGE", "sto"), ("ETC", "etc"), ("SW", "sw")]
    price_col = {}
    for c in range(15, sh.max_col + 1):
        k = re.sub(r"[\s\-/]", "", f"{sh.txt(1, c)}{sh.txt(2, c)}").upper()
        if k.endswith("견적금액"):
            for pat, name in price_keys:
                if k == f"{pat}견적금액" and name not in price_col:
                    price_col[name] = c

    def price(r, name):
        if name not in price_col:
            return None
        v = sh.val(r, price_col[name])
        return None if v in (None, "") else sh.num(r, price_col[name])

    # 줄 금액을 단가·금액 칸(6·7번)에 넣는다. 단가 = 금액 ÷ (표 수량 × 장비 행 수량)
    def with_price(cells, amount, rows=1.0):
        if amount is None:
            return cells
        try:
            q = float(str(cells[5]).replace(",", "") or 1) * (rows or 1)
        except ValueError:
            q = rows or 1
        cells[6] = f"{(amount / q if q else amount):,.0f}"
        cells[7] = f"{amount:,.0f}"
        return cells

    # 비용 표 한 줄(12칸) 생성. c9(CIS 값)이 '표준/비표준' 또는 두 자리 이하 숫자면 10번째 칸, 그 외는 9번째 칸에 넣음
    def item(cat, eq, manuf, prod, spec, qty, c9):
        cells = [cat, eq, manuf, prod, spec, qty, "", "", "", "", "", ""]
        if c9 and c9 != "0":
            if c9 in ("표준", "비표준") or (c9.isdigit() and len(c9) <= 2):
                cells[9] = c9
            else:
                cells[8] = c9
        return cells

    # gid: 장비 하나에서 나온 여러 줄을 같은 그룹으로 묶는 번호 (세로 병합·페이지 분할 단위)
    blocks, prev_cat, cur_task, gid = [], "", "", 0
    oc, _ = origin_cols(sh)
    r, last = 3, sh.last_row(3)
    while r <= last:
        jump = 0
        if sh.hidden(r):
            r += 1
            continue
        va, vb, vc = (str(sh.val(r, x) or "").strip() for x in (1, 2, 3))
        if not vb or "소계" in vb or "업무" in va or "유형" in vb:
            r += 1
            continue
        if va:
            cur_task = va.upper()
        if vb.upper() in ("OS", "소프트웨어"):
            cur_task = "SW"
        # 기존 장비는 구매하지 않으므로 비용 표에서 뺌 (아래 행에 이어 적힌 부품·디스크 행은 유형 칸이 비어 저절로 건너뜀)
        if origin_at(sh, r, oc) == "기존":
            r += 1
            continue
        t_task, t_type = cur_task, vb.upper().replace(" ", "")
        eq = vb if vc in ("", "-") else vc
        manuf, model = sh.s(r, 5), sh.s(r, 6)
        # 구분 결정: 서버·스토리지·ETC = HW, 업무가 NW = NW, 나머지 = SW
        if "서버" in t_type or "스토리지" in t_type or t_task == "ETC":
            cat = "HW"
        elif t_task == "NW":
            cat = "NW"
        else:
            cat = "SW"

        buf = []
        red_rows = origin_at(sh, r, oc) == "변경(증설)"   # 증설(License 기존+신규 등) 줄은 빨간 글씨
        if "서버" in t_type or "SERVER" in t_type:
            grow_s = red_rows   # 기존 서버 부품 증설: 본체·CPU·워런티 없이 증설 부품 행만 (2026-12-09)
            if not grow_s:
                g_qty = sh.num(r, 7) or 1
                buf.append(with_price(item("HW", eq, manuf, f"{model} - Mainboard", model, "1", code(r, "svr")),
                                      price(r, "svr"), g_qty))
                speed, core = cpu_speed_core(sh, cpu_db, r)
                buf.append(with_price(item("HW", eq, manuf, f"{model} - CPU",
                                           f"{sh.txt(r, 10)} ({core}Core {speed}Ghz)" if sh.txt(r, 10) else "-",
                                           sh.txt(r, 13), code(r, "cpu")), price(r, "cpu"), g_qty))
            # O열부터 첫 CIS 열 앞까지 부품 사양 열을 읽어 1행 대분류(MEMORY/DISK/GPU)에 따라 줄 추가
            #   행마다 두 번째 디스크 열은 DISK2 CIS, 나머지는 DISK1 CIS 사용
            #   아래 행(유형 칸 빈칸)에 이어서 적힌 추가 부품도 같은 서버의 줄로 추가
            part_cols = [c for c in range(15, first_cis)
                         if (COST_NIC_HBA or grow_s or h1.get(c, "").upper() != "HBA") and h2.get(c) in ("구매 사양", "종류", "제품")]
            extra_rows = server_extra_rows(sh, r, part_cols)
            ac = disk_add_col(sh)
            for rr in [r] + extra_rows:
                is_add = bool(ac and rr != r and sh.txt(rr, ac))
                if grow_s and not is_add:
                    continue
                n0 = len(buf)
                disk_idx = 0
                for c in part_cols:
                    g = h1.get(c, "").upper()
                    if "DISK" in g:
                        disk_idx += 1
                    spec = sh.txt(rr, c)
                    if not spec or spec == "-":
                        continue
                    if h2.get(c - 1, "").upper() == "TYPE":
                        t = sh.txt(rr, c - 1)
                        if t and t != "-":
                            spec = f"{t} {spec}"
                    q = sh.txt(rr, c + 1) or "1"
                    gq = sh.num(r, 7) or 1
                    if "MEMORY" in g:
                        buf.append(with_price(item("HW", eq, manuf, f"{model} - Memory", mem_gb(spec), q, code(rr, "ram")),
                                              price(rr, "ram"), gq))
                    elif "DISK" in g:
                        dk = "disk2" if disk_idx == 2 else "disk1"
                        buf.append(with_price(item("HW", eq, manuf, f"{model} - Disk", spec, q, code(rr, dk)),
                                              price(rr, dk), gq))
                    elif "GPU" in g:
                        buf.append(with_price(item("HW", eq, manuf, f"{model} - GPU", f"NVIDIA {spec}", q, code(rr, "gpu")),
                                              price(rr, "gpu"), gq))
                    elif (COST_NIC_HBA or grow_s) and ("NIC" in g or "HBA" in g):
                        buf.append(item("HW", eq, manuf, f"{model} - {'NIC' if 'NIC' in g else 'HBA'}", spec, q, ""))
                if is_add:   # 증설 부품: 제품명 끝 '(증설)'
                    for x in buf[n0:]:
                        x[3] += " (증설)"
            if extra_rows:
                jump = extra_rows[-1]
            if not grow_s:
                buf.append(with_price(item("HW", eq, manuf, f"{model} - Service", "WARRANTY 5yr", "1", code(r, "war")),
                                      price(r, "war"), sh.num(r, 7) or 1))

        elif ("스토리지" in t_type or "STORAGE" in t_type) and "SWITCH" not in t_type:
            # 기존 스토리지에 디스크 증설(변경(증설)): 본체·워런티 없이 증설 디스크 줄만, 빨간 글씨 (2026-12-09)
            grow, ac = origin_at(sh, r, oc) == "변경(증설)", disk_add_col(sh)
            if not grow:
                buf.append(with_price(item("HW", eq, manuf, "Controller", model, "1", code(r, "sto")),
                                      price(r, "sto"), sh.num(r, 7) or 1))
            nr = r
            while nr == r or (not str(sh.val(nr, 2) or "").strip() and sh.txt(nr, 10)):
                if not grow or (ac and sh.txt(nr, ac)):
                    dae = sh.txt(nr, 8).upper() == "DAE"   # 스토리지 줄 안 DAE(디스크 선반)
                    name_ = ("DAE" if dae else "Disk") + (" (증설)" if grow else "")
                    buf.append(with_price(item("HW", eq, manuf, name_,
                                               sh.txt(nr, 10) if dae else f"{sh.txt(nr, 8)} {sh.txt(nr, 10)}".strip(),
                                               sh.txt(nr, 11), "" if dae else code(nr, "disk1")),
                                          None if dae else price(nr, "disk1"), sh.num(r, 7) or 1))
                nr += 1
            if not grow:
                buf.append(with_price(item("HW", eq, manuf, "Service", "WARRANTY 5yr", "1", code(r, "war")),
                                      price(r, "war"), sh.num(r, 7) or 1))
            red_rows = grow
            if nr > r + 1:
                jump = nr - 1

        elif t_task in ("ETC", "NW"):
            q = sh.num(r, 7)
            if not (COST_SKIP_ZERO_QTY and q <= 0):
                buf.append(with_price(item("HW" if t_task == "ETC" else "NW", eq, manuf, model, sh.s(r, 9),
                                           qty_str(q), code(r, "etc")), price(r, "etc")))
        else:
            q = sh.num(r, 7)
            own = own_sw(t_type, sh.val(r, 5)) and sh.val(r, 7) in (None, "")   # 자사SW 수량 비움: 수량 칸 빈칸으로 넣음
            if own or not (COST_SKIP_ZERO_QTY and q <= 0):
                ed = sh.s(r, 10)   # 에디션이 OS 이름이면 사양 = 'For Linux' (RoseHA 등, 분석실 ADMS27 v0.3 수정본, 2026-12-11)
                spec_ = f"For {ed}" if ed.upper() in ("LINUX", "WINDOWS") else sh.s(r, 4)
                buf.append(with_price(item("SW", eq, manuf, model, spec_, "" if own else qty_str(q), code(r, "sw")),
                                      price(r, "sw")))

        # 구분이 바뀌면 이전 구분의 소계 행을 먼저 넣고, 현재 장비의 줄 묶음을 한 블록으로 추가
        if buf:
            if prev_cat and prev_cat != cat:
                blocks.append([R([f"{prev_cat} 소계"], bold=True, hspan=(0, 6))])
            gid += 1
            blocks.append([R(x, group=gid, red=range(1, 6) if red_rows else ()) for x in buf])
            prev_cat = cat
        r = (jump if jump else r) + 1

    if prev_cat:
        blocks.append([R([f"{prev_cat} 소계"], bold=True, hspan=(0, 6))])
    for t in COST_TAIL_ROWS:
        blocks.append([R([t], bold=True, hspan=(0, 6))])
    # vmerge: 0번 열은 같은 값끼리, 1·2번 열(장비명·제조사)은 같은 장비 그룹끼리 세로 병합
    return blocks, {"vmerge": [(0, "value"), (1, "group"), (2, "group")]}


# ===========================================================================
# PPT 표 조작
# ===========================================================================
# 표의 헤더 행 수 계산: 1행에서 시작해 세로 병합으로 아래 행까지 이어진 범위를 포함
def header_row_count(tbl):
    n, changed = 1, True
    while changed:
        changed = False
        for r in range(n):
            for c in range(len(tbl.columns)):
                cell = tbl.cell(r, c)
                if cell.is_merge_origin and r + cell.span_height > n:
                    n, changed = r + cell.span_height, True
    return n


def _style_of(tc):
    """셀의 첫 문단 pPr, 첫 run rPr 복사"""
    p = tc.find(qn("a:txBody") + "/" + qn("a:p"))
    ppr = rpr = None
    if p is not None:
        ppr = p.find(qn("a:pPr"))
        rpr = p.find(qn("a:r") + "/" + qn("a:rPr"))
        if rpr is None:
            rpr = p.find(qn("a:endParaRPr"))
    return (deepcopy(ppr) if ppr is not None else None,
            deepcopy(rpr) if rpr is not None else None)


# 표 칸(a:tc)의 텍스트를 교체. 줄바꿈(\n)마다 문단을 나누고 style(pPr, rPr)을 각 문단에 적용
def _set_tc_text(tc, text, style, bold=False):
    ppr, rpr = style
    body = tc.find(qn("a:txBody"))
    for p in body.findall(qn("a:p")):
        body.remove(p)
    for line in (text.split("\n") if text else [""]):
        p = body.makeelement(qn("a:p"), {})
        if ppr is not None:
            p.append(deepcopy(ppr))
        if line:
            run = p.makeelement(qn("a:r"), {})
            rp = deepcopy(rpr) if rpr is not None else run.makeelement(qn("a:rPr"), {"lang": "ko-KR"})
            rp.tag = qn("a:rPr")
            if bold:
                rp.set("b", "1")
            run.append(rp)
            t = run.makeelement(qn("a:t"), {})
            t.text = line
            run.append(t)
            p.append(run)
        if rpr is not None:
            end = deepcopy(rpr)
            end.tag = qn("a:endParaRPr")
            p.append(end)
        body.append(p)


# 템플릿 표의 헤더는 그대로 두고, 데이터 행을 모두 지운 뒤 rows 내용으로 다시 만듦
#   첫 데이터 행을 견본으로 복사해 칸 서식(글꼴·정렬·여백)을 유지
#   heights: 행 높이 목록(EMU), font_scale: 글자 크기 배율, opts['vmerge']: 세로 병합할 열과 기준
def fill_table(shape, rows, opts, heights=None, font_scale=1.0):
    tbl = shape.table
    tbl_el = tbl._tbl
    trs = tbl_el.findall(qn("a:tr"))
    hr = header_row_count(tbl)
    # 견본 행: 헤더 바로 아래 행 (없으면 마지막 행). 견본의 병합 속성은 제거
    tmpl = deepcopy(trs[hr] if len(trs) > hr else trs[-1])
    for tc in tmpl.findall(qn("a:tc")):
        for att in ("rowSpan", "gridSpan", "hMerge", "vMerge"):
            if att in tc.attrib:
                del tc.attrib[att]
    styles = [_style_of(tc) for tc in tmpl.findall(qn("a:tc"))]
    # 글자 서식(rPr)이 없는 칸은 다른 칸의 글자 서식을 사용
    fallback = next((s for s in styles if s[1] is not None), (None, None))
    styles = [s if s[1] is not None else (s[0], fallback[1]) for s in styles]
    if opts.get("body_plain"):  # 본문 글자 서식에서 굵게(b) 해제
        styles = [(pp, deepcopy(rp)) for pp, rp in styles]
        for _, rp in styles:
            if rp is not None:
                rp.set("b", "0")

    for tr in trs[hr:]:
        tbl_el.remove(tr)

    if font_scale < 1.0:
        styles = [(pp, _scaled(rp, font_scale)) for pp, rp in styles]
    for c, s in (opts.get("col_scale") or {}).items():   # 한 줄 열: 그 열 글자만 더 줄임
        if c < len(styles) and s < 1.0:
            styles[c] = (styles[c][0], _scaled(styles[c][1], s))
    for i, row in enumerate(rows):
        tr = deepcopy(tmpl)
        if heights:
            tr.set("h", str(int(heights[i])))
        tbl_el.append(tr)
        tcs = tr.findall(qn("a:tc"))
        for i, tc in enumerate(tcs):
            txt = row["cells"][i] if i < len(row["cells"]) else ""
            _set_tc_text(tc, txt, styles[i], bold=row["bold"])
            if i in row.get("red", ()):
                _tc_red(tc)
            elif i in row.get("red_lines", {}):
                _tc_red(tc, row["red_lines"][i])

    # 가로 병합: hspan 범위의 칸을 비운 뒤 합침 (소계·합계 행)
    # 세로 병합: 기준값(group 또는 칸 값)이 연속으로 같은 행들을 합침
    # 병합
    ncol = len(tbl.columns)
    for i, row in enumerate(rows):
        if row["hspan"]:
            c1, c2 = row["hspan"]
            for k in range(c1 + 1, min(c2, ncol - 1) + 1):
                _set_tc_text(tbl.cell(hr + i, k)._tc, "", styles[k])
            tbl.cell(hr + i, c1).merge(tbl.cell(hr + i, min(c2, ncol - 1)))
    # 가운데 정렬할 열 (예: HW 표의 제품명·Host명)
    for col in opts.get("center", []):
        for i in range(len(rows)):
            if col >= ncol:
                continue
            for p in tbl.cell(hr + i, col)._tc.iter(qn("a:p")):
                ppr = p.find(qn("a:pPr"))
                if ppr is None:
                    ppr = p.makeelement(qn("a:pPr"), {})
                    p.insert(0, ppr)
                ppr.set("algn", "ctr")
    for col, mode in opts.get("vmerge", []):
        start = 0
        for i in range(1, len(rows) + 1):
            def key(k):
                rr = rows[k]
                if rr["hspan"]:
                    return None
                return rr["group"] if mode == "group" else rr["cells"][col]
            if i == len(rows) or key(i) != key(start) or key(start) in (None, ""):
                if i - 1 > start and key(start) not in (None, ""):
                    for k in range(start + 1, i):  # 병합 전 아래 칸 비우기 (python-pptx는 텍스트를 합침)
                        _set_tc_text(tbl.cell(hr + k, col)._tc, "", styles[col])
                    tbl.cell(hr + start, col).merge(tbl.cell(hr + i - 1, col))
                start = i

    # 표 도형 높이 = 모든 행 높이의 합
    shape.height = sum(int(tr.get("h")) for tr in tbl_el.findall(qn("a:tr")))
    set_table_border(tbl, TABLE_BORDER_RGB, TABLE_BORDER_PT)


# 테두리 두께 단위: 1pt = 12700 EMU. 칸마다 lnL(왼)·lnR(오른)·lnT(위)·lnB(아래)를 새로 만들어 넣음
def set_table_border(tbl, rgb, pt):
    """표의 모든 칸(헤더 포함) 상하좌우 테두리를 같은 색·두께의 실선으로 설정"""
    if not rgb:
        return
    w = str(int(pt * 12700))
    for tr in tbl._tbl.findall(qn("a:tr")):
        for tc in tr.findall(qn("a:tc")):
            pr = tc.find(qn("a:tcPr"))
            if pr is None:
                pr = tc.makeelement(qn("a:tcPr"), {})
                body = tc.find(qn("a:txBody"))
                if body is not None:
                    body.addnext(pr)
                else:
                    tc.insert(0, pr)
            for side in ("lnL", "lnR", "lnT", "lnB"):
                old = pr.find(qn("a:" + side))
                if old is not None:
                    pr.remove(old)
            for i, side in enumerate(("lnL", "lnR", "lnT", "lnB")):  # tcPr 안에서 이 순서로 맨 앞에 와야 함
                ln = pr.makeelement(qn("a:" + side), {"w": w, "cap": "flat", "cmpd": "sng", "algn": "ctr"})
                fill = ln.makeelement(qn("a:solidFill"), {})
                fill.append(fill.makeelement(qn("a:srgbClr"), {"val": rgb}))
                ln.append(fill)
                ln.append(ln.makeelement(qn("a:prstDash"), {"val": "solid"}))
                ln.append(ln.makeelement(qn("a:round"), {}))
                ln.append(ln.makeelement(qn("a:headEnd"), {"type": "none", "w": "med", "len": "med"}))
                ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "none", "w": "med", "len": "med"}))
                pr.insert(i, ln)


# 글자 서식(rPr)의 크기(sz, 1/100pt)를 f배로 줄인 복사본 반환. 최소 6pt, 0.5pt 단위로 내림
def _scaled(rpr, f):
    if rpr is None:
        return None
    rp = deepcopy(rpr)
    if rp.get("sz"):
        rp.set("sz", str(max(600, int(int(rp.get("sz")) * f / 50) * 50)))
    return rp


def _text_em(s):
    """글자 폭 대략치(em 단위): 한글/전각 1.0, 영문·숫자 0.55"""
    return sum(1.0 if ord(ch) > 0x2E80 else (0.62 if ch.isupper() else 0.55) for ch in s)


_NARROW = set(" ,.:;|!'()[]/-")


def _text_em_fine(s):
    """한 줄 열(사양)용 글자 폭: 공백·쉼표 같은 좁은 글자를 따로 셈 (_text_em보다 실제에 가까움) + 5% 여유"""
    return 1.05 * sum(1.0 if ord(ch) > 0x2E80 else 0.3 if ch in _NARROW else 0.5 if ch == "*"
                      else 0.85 if ch in "mwMW" else 0.64 if ch.isupper() else 0.56 for ch in s)



# PowerPoint는 표의 줄을 a16:rowId 값으로 구분한다. 견본 줄을 복사하면 같은 rowId가 여러 줄에 생겨,
# 아래 줄에서 글자를 입력해도 같은 rowId의 첫 줄이 고쳐진다. 저장 전에 표마다 rowId를 겹치지 않게 다시 매긴다
A16_ROWID = "{http://schemas.microsoft.com/office/drawing/2014/main}rowId"


def fix_row_ids(prs):
    for slide in prs.slides:
        for tbl in slide._element.iter(qn("a:tbl")):
            ids = tbl.iter(A16_ROWID)
            seen, todo = set(), []
            for el in ids:
                v = el.get("val")
                if v in seen or not (v or "").isdigit():
                    todo.append(el)
                else:
                    seen.add(v)
            nxt = max([int(v) for v in seen] or [10000]) + 1
            if nxt + len(todo) >= 2 ** 32:   # unsignedInt 범위
                nxt = 10000
            for el in todo:
                while str(nxt) in seen:
                    nxt += 1
                el.set("val", str(nxt))
                seen.add(str(nxt))
                nxt += 1

# 표가 들어갈 수 있는 세로 공간과 칸별 글꼴·여백을 계산해, 행 높이와 페이지 분할에 사용
class Geometry:
    """템플릿 표의 크기 정보 + 행 높이 추정"""

    def __init__(self, slide, shape, slide_h):
        tbl = shape.table
        trs = tbl._tbl.findall(qn("a:tr"))
        self.hr = header_row_count(tbl)
        self.col_w = [c.width for c in tbl.columns]
        self.head_h = sum(int(tr.get("h")) for tr in trs[:self.hr])
        self.row_h = int(trs[self.hr].get("h")) if len(trs) > self.hr else int(trs[-1].get("h"))
        tcs = (trs[self.hr] if len(trs) > self.hr else trs[-1]).findall(qn("a:tc"))
        self.font = []
        for tc in tcs:
            rp = _style_of(tc)[1]
            self.font.append(int(rp.get("sz")) / 100 if rp is not None and rp.get("sz") else None)
        # 칸별 (좌+우 여백, 위+아래 여백). 지정이 없으면 PowerPoint 기본값 0.1인치/0.05인치
        self.mar = []
        for tc in tcs:
            pr = tc.find(qn("a:tcPr"))
            g = (lambda k, d: int(pr.get(k, d)) if pr is not None else d)
            self.mar.append((g("marL", 91440) + g("marR", 91440), g("marT", 45720) + g("marB", 45720)))
        known = [f for f in self.font if f]
        self.font = [f or (known[0] if known else 10.0) for f in self.font]
        self.top = shape.top
        # 표 아래 한계선: 슬라이드 높이 × BOTTOM_RATIO,
        #   또는 표와 가로로 겹치면서 표 아래쪽에 있는 다른 도형의 윗변 중 더 위쪽 값
        orig_bottom = shape.top + sum(int(tr.get("h")) for tr in trs)
        limit = int(slide_h * BOTTOM_RATIO)
        for o in slide.shapes:
            if o.shape_id == shape.shape_id or o.top is None or o.left is None:
                continue
            overlaps = o.left < shape.left + shape.width and o.left + o.width > shape.left
            if overlaps and o.top >= orig_bottom - 30000:
                limit = min(limit, o.top - 40000)
        # 한계선이 너무 가까우면(헤더+3행도 안 들어가면) 무시
        if limit - self.top < self.head_h + self.row_h * 3:
            limit = int(slide_h * BOTTOM_RATIO)
        self.avail = limit - self.top - self.head_h
        self.col_scale = {}   # 열별 글자 배율 (한 줄 열, set_nowrap)

    def fits(self, c, txt, width, pt):
        """txt가 폭 width 칸에서 글자 pt 크기로 줄마다 한 줄에 들어가는지"""
        cap = (width - self.mar[c][0]) / (pt * 12700)
        return all(_text_em_fine(line) <= cap for line in (txt or "").split("\n"))

    def set_nowrap(self, cols, rows, font_min=None):
        """한 줄 열마다 모든 줄이 한 줄에 들어가는 가장 큰 글자 배율(font_min, 기본 NOWRAP_FONT_MIN 이상)을 정함"""
        font_min = NOWRAP_FONT_MIN if font_min is None else font_min
        for c in cols:
            if c >= len(self.col_w):
                continue
            texts = [r["cells"][c] for r in rows if not r["hspan"] and c < len(r["cells"]) and r["cells"][c]]
            s = 1.0
            while s > font_min + 1e-9 and not all(
                    self.fits(c, t, self.col_w[c], self.font[c] * s) for t in texts):
                s = round(s - 0.05, 2)
            s = max(s, font_min)
            if s < 1.0:
                self.col_scale[c] = s

    # 행 높이 추정: 칸마다 (글자 폭 합 ÷ 칸 너비)로 줄 수를 계산해 가장 많은 줄 수 기준 높이 사용
    #   f: 글자 크기 배율. 결과는 템플릿 행 높이(f<1이면 비례 축소)보다 작아지지 않음
    def row_height(self, row, f=1.0):
        cells = row["cells"]
        idx = list(range(len(self.col_w)))
        widths = list(self.col_w)
        if row["hspan"]:
            c1, c2 = row["hspan"]
            idx = [c1] + idx[c2 + 1:]
            widths = [sum(self.col_w[c1:c2 + 1])] + self.col_w[c2 + 1:]
        need = 0
        for j, i in enumerate(idx):
            txt = cells[j] if j < len(cells) else ""
            pt = self.font[i] * f * (1.0 if row["hspan"] else self.col_scale.get(i, 1.0))
            cap = max(1.0, (widths[j] - self.mar[i][0]) / (pt * 12700))
            n = sum(max(1, -(-_text_em(line) // cap)) for line in (txt.split("\n") if txt else [""]))
            need = max(need, int(n * pt * LINE_SPACING * 12700 + self.mar[i][1]))
        return max(need, int(self.row_h * (1.0 if f >= 1 else f * 0.8)))


def merge_header_col(tbl, col):
    """헤더 영역에서 위아래로 나뉜 한 열을 한 칸으로 병합 (예: '용도 및' + '사용 범위')"""
    hr = header_row_count(tbl)
    if hr < 2 or col >= len(tbl.columns):
        return
    top = tbl.cell(0, col)
    if top.is_merge_origin or top.is_spanned:
        return
    texts = [tbl.cell(r, col).text.strip() for r in range(hr)]
    style = _style_of(top._tc)
    for r in range(1, hr):
        _set_tc_text(tbl.cell(r, col)._tc, "", style)
    top.merge(tbl.cell(hr - 1, col))
    _set_tc_text(top._tc, " ".join(t for t in texts if t), style)


# 공백·'/'로 나눈 단어 중 가장 긴 단어의 폭(em). 열 최소 너비 계산용
def _words_em(txt):
    return max([_text_em(w) for w in re.split(r"[\s/]+", txt or "") if w] or [0])


# 열 너비 계산 기준
#   nat: 줄바꿈 없이 한 줄에 들어가는 폭, mn: 가장 긴 단어가 들어가는 최소 폭
#   데이터가 모두 빈 열은 템플릿 너비 × EMPTY_COL_SCALE로 고정
def autofit_widths(tbl, geo, rows, key=""):
    """엑셀 자동 맞춤처럼 열 너비 계산. 표 전체 너비는 유지"""
    n = len(geo.col_w)
    total = sum(geo.col_w)
    nowrap = NOWRAP_COLS.get(key, [])
    em = [geo.font[c] * 12700 for c in range(n)]
    nat, mn, empty = [0] * n, [0] * n, [True] * n
    for row in rows:
        if row["hspan"]:
            continue
        for c in range(min(n, len(row["cells"]))):
            t = row["cells"][c]
            if t:
                empty[c] = False
                one = _text_em_fine if c in nowrap else (lambda x: _text_em(x) * 1.05)
                nat[c] = max(nat[c], max(one(x) for x in t.split("\n")) * em[c])
                mn[c] = max(mn[c], _words_em(t) * em[c] * 1.05)
    hdr_em = []
    for c in range(n):  # 헤더 글자 크기 (데이터와 다를 수 있음)
        rp = _style_of(tbl.cell(0, c)._tc)[1]
        hdr_em.append(int(rp.get("sz")) / 100 * 12700 if rp is not None and rp.get("sz") else em[c])
    for r in range(geo.hr):  # 헤더는 줄바꿈 단위(엔터) 기준으로 한 줄에 들어가게 → 헤더 높이 유지
        for c in range(n):
            cell = tbl.cell(r, c)
            if cell.is_spanned or (cell.is_merge_origin and cell.span_width > 1):
                continue
            lines = re.split(r"[\n\x0b]", cell.text or "")
            longest = max([_text_em(x.strip()) for x in lines] or [0])
            if longest > 7:  # 긴 헤더(예: '용도 및 사용 범위')는 단어 단위로 줄바꿈 허용
                longest = max(_words_em(cell.text), 4)
            mn[c] = max(mn[c], longest * hdr_em[c] * 1.1)
    scale = EMPTY_COL_SCALE.get(key, 1.0)
    fixed = [None] * n
    for c in range(n):
        mar = geo.mar[c][0] + 20000
        nat[c] = max(nat[c], mn[c]) + mar
        mn[c] = mn[c] + mar
        if c in nowrap and not empty[c]:
            # 한 줄 열: 글자를 NOWRAP_FONT_MIN까지 줄이면 한 줄에 들어가는 폭을 최소 폭으로 (표 너비의 NOWRAP_MAX_SHARE까지).
            #   남는 폭은 아래에서 다른 열의 줄바꿈을 먼저 없애는 데 쓰고, 그다음 이 열을 한 줄 폭까지 넓힘
            mn[c] = max(mn[c], min((nat[c] - mar) * NOWRAP_FONT_MIN + mar, total * NOWRAP_MAX_SHARE))
        if empty[c]:
            fixed[c] = max(mn[c], geo.col_w[c] * scale)
    idx = [c for c in range(n) if fixed[c] is None]
    free = total - sum(f for f in fixed if f)
    if not idx:
        return list(geo.col_w)
    if sum(mn[c] for c in idx) >= free:  # 최소폭도 안 들어가면 최소폭 비율로
        sm = sum(mn[c] for c in idx)
        w = {c: mn[c] * free / sm for c in idx}
    else:
        # 최소폭에서 시작해서, 표 전체 높이(줄 수 합)가 가장 많이 줄어드는 열에 폭을 조금씩 배분
        data = [r for r in rows if not r["hspan"]]
        w = {c: mn[c] for c in idx}

        def lines(c, width):
            if c in nowrap:   # 한 줄 열은 글자를 줄여 늘 한 줄
                return [1] * len(data)
            cap = max(1.0, (width - geo.mar[c][0] - 20000) / (em[c] * 1.05))
            out = []
            for r in data:
                t = r["cells"][c] if c < len(r["cells"]) else ""
                out.append(sum(max(1, -(-_text_em(x) // cap)) for x in (t.split("\n") if t else [""])))
            return out

        cur = {c: lines(c, w[c]) for c in idx}

        def total_lines(cur_map):
            return sum(max(cur_map[c][i] for c in idx) for i in range(len(data))) if data else 0

        step = max(20000, (free - sum(w.values())) / 300)
        remain = free - sum(w.values())
        while remain > step:
            base = total_lines(cur)
            best, best_gain = None, 0
            for c in idx:
                if w[c] >= nat[c]:
                    continue
                trial = dict(cur)
                trial[c] = lines(c, w[c] + step)
                gain = base - total_lines(trial)
                if gain > best_gain:
                    best, best_gain = c, gain
            if best is None:
                break
            w[best] += step
            cur[best] = lines(best, w[best])
            remain -= step
        # 남는 폭: 아직 자연폭에 못 미친 열 우선, 그다음 전체에 내용 길이 비율로
        short = [c for c in idx if w[c] < nat[c]]
        while remain > 1 and short:
            add = remain / len(short)
            for c in list(short):
                inc = min(add, nat[c] - w[c])
                w[c] += inc
                remain -= inc
                if w[c] >= nat[c] - 1:
                    short.remove(c)
        if remain > 1:
            sm = sum(nat[c] for c in idx)
            for c in idx:
                w[c] += remain * nat[c] / sm
    # 반올림 오차는 마지막 열에서 조정해 전체 너비를 원래와 같게 맞춤
    out = [int(fixed[c]) if fixed[c] else int(w[c]) for c in range(n)]
    out[-1] += total - sum(out)
    return out


def task_name(sh):
    """업무명: '서버' 행이 속한 업무(A열) 값. 없으면 첫 번째 업무 값"""
    cur, first = "", ""
    for r in range(3, sh.last_row(3) + 1):
        a = str(sh.val(r, 1) or "").strip()
        if a and a not in ("업무",):
            cur = a
            if not first and a.upper() not in ("ETC", "NW", "LICENSE", "H/W", "S/W"):
                first = a
        if str(sh.val(r, 2) or "").strip() == "서버" and cur:
            return cur
    return first


def _replace_span(para, start, end, new):
    """문단의 [start, end) 글자 구간을 new로 교체 (run 서식 유지)"""
    pos, done = 0, False
    for run in para.runs:
        t = run.text
        a, b = pos, pos + len(t)
        pos = b
        if b <= start or a >= end:
            continue
        s0, e0 = max(start, a) - a, min(end, b) - a
        run.text = t[:s0] + ("" if done else new) + t[e0:]
        done = True


# 텍스트가 있는 도형을 순회. 그룹 도형(shape_type 6)은 안쪽 도형까지 순회
def _iter_text_shapes(shapes):
    for shp in shapes:
        if shp.shape_type == 6:
            yield from _iter_text_shapes(shp.shapes)
        elif shp.has_text_frame:
            yield shp


# 문단의 pos 글자 위치에 new 문자열 삽입 (해당 위치가 속한 run에 삽입)
def _insert_at(para, pos, new):
    acc = 0
    runs = list(para.runs)
    for run in runs:
        if acc <= pos <= acc + len(run.text):
            run.text = run.text[:pos - acc] + new + run.text[pos - acc:]
            return
        acc += len(run.text)


# 모든 슬라이드 문단에 TITLE_RULES를 차례로 적용해, 일치하는 첫 규칙으로 업무명을 교체 또는 삽입
#   n 그룹: 그 자리를 업무명으로 교체 / ins 그룹: 그 앞에 '업무명 ' 삽입
#   slides: 이 슬라이드들만 (과제별 추진 내용 쪽의 제목을 과제명으로). 없으면 모든 슬라이드
def replace_titles(prs, name, log, slides=None, rules=None):
    if not name:
        return
    pats = [re.compile(p) for p in (TITLE_RULES if rules is None else rules)]
    cnt = 0
    for slide in (prs.slides if slides is None else slides):
        for shp in _iter_text_shapes(slide.shapes):
            for para in shp.text_frame.paragraphs:
                text = "".join(r.text for r in para.runs)
                for pat in pats:
                    m = pat.match(text)
                    if not m:
                        continue
                    n = m.groupdict().get("n")
                    if n is not None:
                        if n.strip().upper() in TITLE_STOPWORDS or n == name:
                            break
                        _replace_span(para, m.start("n"), m.end("n"), name)
                    elif "ins" in m.groupdict() and m.group("ins"):
                        _insert_at(para, m.start("ins"), name + " ")
                    else:
                        break
                    cnt += 1
                    break
    if slides is None or cnt:
        log.append(f"[완료] 제목 업무명 → '{name}' ({cnt}곳)")


# 과제 상세 쪽 소제목 '▣ 제품 – 업무명기능' (예: ▣ AMADEUS – AMADEUS 가상화기능)의 제품·업무명 바꾸기 (2026-12-09)
#   TITLE_RULES 첫 규칙은 '▣ 이름' 한 단어만 바꿔, 가운데 '–'가 있는 이 소제목은 이전 문서 이름이 그대로 남았다
HEAD_RULE = re.compile(r"^(?P<lead>\s*▣\s*)(?P<p>[^–\s][^–]*?)\s*[–-]\s*(?P<n>.+?)(?P<suf>\s*기능)?\s*$")
HEAD_DONE = re.compile(r"^\[완료\] 과제 소제목 → '(.*)' – '(.*)' \(\d+곳\)$")


def retitle_head(prs, product, name, log, slides=None):
    if not name:
        return
    cnt = 0
    for slide in (prs.slides if slides is None else slides):
        for shp in _iter_text_shapes(slide.shapes):
            for para in shp.text_frame.paragraphs:
                text = "".join(r.text for r in para.runs)
                m = HEAD_RULE.match(text)
                if not m or m.group("n").strip() in ("과제 내용",):
                    continue
                if m.group("n").strip() != name:
                    _replace_span(para, m.start("n"), m.end("n"), name)
                if product and m.group("p").strip() != product:
                    _replace_span(para, m.start("p"), m.end("p"), product)
                cnt += 1
    log.append(f"[완료] 과제 소제목 → '{product or ''}' – '{name}' ({cnt}곳)")   # 0곳이어도 남김 (바탕 PPT 바꿔 끼우기가 씀)


# 과제 상세 쪽 '추진 배경 : …'과 '2. 추진 내용' 아래 '- …' 노란 칸 (2026-12-09)
#   추진 배경 = '{라인} {업무명} {구매 구분}' (구매 구분: HW 신규 납품 / HW 증설 / S/W 신규 도입 / 변경 사항 없음)
#   추진 내용 = '{업무명} 1Set Setup'. 이전 문서 글(예: 화성·평택 Data 가상화 HW 신규 납품)이 남던 것
BG_RULE = re.compile(r"^(?P<lead>\s*-\s*추진\s*배경\s*:\s*)(?P<v>.+?)\s*$")
CONTENT_HEAD = re.compile(r"^\s*\d+\.\s*추진\s*내용\s*$")
ITEM_RULE = re.compile(r"^(?P<lead>\s*-\s*)(?P<v>.+?)\s*$")
SUMMARY_DONE = re.compile(r"^\[완료\] 과제 상세 추진 배경 → '(.*)' · 추진 내용 → '(.*)' \(\d+곳\)$")


def fill_summary(prs, background, content, log, slides=None):
    cnt = 0
    for slide in (prs.slides if slides is None else slides):
        for shp in _iter_text_shapes(slide.shapes):
            paras = shp.text_frame.paragraphs
            for i, para in enumerate(paras):
                text = "".join(r.text for r in para.runs)
                m = BG_RULE.match(text)
                if m and background and m.group("v") != background:
                    _replace_span(para, m.start("v"), m.end("v"), background)
                    cnt += 1
                if CONTENT_HEAD.match(text) and content and i + 1 < len(paras):
                    nxt = paras[i + 1]
                    t2 = "".join(r.text for r in nxt.runs)
                    m2 = ITEM_RULE.match(t2)
                    if m2 and m2.group("v") != content:
                        _replace_span(nxt, m2.start("v"), m2.end("v"), content)
                        cnt += 1
    log.append(f"[완료] 과제 상세 추진 배경 → '{background}' · 추진 내용 → '{content}' ({cnt}곳)")


def bold_subheads(prs, log=None):
    """SUBHEAD_BOLD에 맞는 소제목 문단을 글자 전체 굵게 (2026-12-10). 표 칸은 건드리지 않음"""
    pats = [re.compile(p) for p in SUBHEAD_BOLD]
    cnt = 0
    for slide in prs.slides:
        for shp in _iter_text_shapes(slide.shapes):
            for para in shp.text_frame.paragraphs:
                text = "".join(r.text for r in para.runs)
                if not any(p.match(text) for p in pats):
                    continue
                if all(r.font.bold for r in para.runs if r.text):
                    continue
                for r in para.runs:
                    r.font.bold = True
                cnt += 1
    if log is not None and cnt:
        log.append(f"[완료] 소제목 굵게 맞춤 ({cnt}곳)")
    return cnt


# NOWRAP_TEXTS에 해당하는 문구만 있는 도형은 자동 줄바꿈 해제
def fix_nowrap(prs):
    for slide in prs.slides:
        for shp in _iter_text_shapes(slide.shapes):
            if shp.text_frame.text.strip().replace(" ", "") in NOWRAP_TEXTS:
                shp.text_frame.word_wrap = False


def layout(blocks, geo, font_min=1.0, one_page=False):
    """블록(붙어 있어야 하는 행 묶음)을 페이지로 나눔 → (pages, heights, font_scale, overflow)"""
    def split(f):
        hs = [[geo.row_height(r, f) for r in b] for b in blocks]
        if one_page:
            return [[r for b in blocks for r in b]], [[h for x in hs for h in x]]
        pages, heights, cur, cur_h, used = [], [], [], [], 0
        for b, h in zip(blocks, hs):
            if cur and used + sum(h) > geo.avail:
                pages.append(cur)
                heights.append(cur_h)
                cur, cur_h, used = [], [], 0
            cur += b
            cur_h += h
            used += sum(h)
        pages.append(cur)
        heights.append(cur_h)
        return pages, heights

    # 글자 배율을 1.0부터 font_min까지 0.05씩 줄이며 분할 결과를 모두 계산한 뒤,
    #   (페이지 수가 적은 것 → 넘치는 높이가 작은 것 → 글자가 큰 것) 순으로 하나 선택
    cands, f = [], 1.0
    while f >= font_min - 1e-9:
        pages, heights = split(f)
        over = max(sum(h) for h in heights) > geo.avail
        excess = max(0, max(sum(h) for h in heights) - geo.avail)
        cands.append((len(pages), excess, -f, pages, heights, f, over))
        f = round(f - 0.05, 2)
    best = min(cands, key=lambda c: (c[0], c[1], c[2]))
    return best[3], best[4], best[5], best[6]


# 슬라이드 복제: 같은 레이아웃으로 새 슬라이드를 만들고 원본 도형을 복사
#   그림 등 관계(rId)는 새 슬라이드에 다시 연결하고, 새 슬라이드를 insert_after_index 바로 뒤로 이동
def duplicate_slide(prs, src_slide, insert_after_index):
    new = prs.slides.add_slide(src_slide.slide_layout)
    for shp in list(new.shapes):
        shp._element.getparent().remove(shp._element)
    rid_map = {}
    for rid, rel in src_slide.part.rels.items():
        if rel.reltype.endswith(("/slideLayout", "/notesSlide")):
            continue
        if rel.is_external:
            rid_map[rid] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            rid_map[rid] = new.part.relate_to(rel.target_part, rel.reltype)
    tree = new.shapes._spTree
    for el in src_slide.shapes._spTree:
        if el.tag.endswith(("}nvGrpSpPr", "}grpSpPr", "}extLst")):
            continue
        el2 = deepcopy(el)
        for node in el2.iter():
            for att in list(node.attrib):
                if att.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"):
                    if node.attrib[att] in rid_map:
                        node.attrib[att] = rid_map[node.attrib[att]]
        tree.append(el2)
    lst = prs.slides._sldIdLst
    el = lst[-1]
    lst.remove(el)
    lst.insert(insert_after_index + 1, el)
    return new


# 슬라이드 목록과 관계에서 해당 슬라이드 제거
def delete_slide(prs, slide):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        if prs.part.related_part(sid.rId) is slide.part:
            prs.part.drop_rel(sid.rId)
            lst.remove(sid)
            return


# SIGNATURES[key] 조건에 맞는 표가 있는 슬라이드 목록 반환: [(슬라이드, 표 도형 이름), ...]
def find_targets(prs, key):
    sig = SIGNATURES[key]
    found = []
    for idx, slide in enumerate(prs.slides):
        for shp in slide.shapes:
            if shp.has_table and sig(_hdr(shp.table)):
                found.append((slide, shp.name))
                break
    return found


# 표 하나(key)를 템플릿에 채우는 전체 순서:
#   1) 표 찾기 → 2) 헤더 병합·문구 수정 → 3) 열 너비 자동 맞춤(AUTOFIT) → 4) 페이지 분할(layout)
#   5) 페이지 수만큼 슬라이드 복제 → 6) 각 슬라이드 표 채우기(fill_table) → 7) 남는 템플릿 슬라이드 삭제
#   targets: 채울 (슬라이드, 표 이름) 하나를 정해 줄 때 (과제별 추진 내용). 이때는 다른 쪽을 지우지 않는다
#   label: 실행 기록에 표 이름 대신 쓸 글
def place(prs, key, blocks, opts, log, targets=None, label=None):
    targets = targets or find_targets(prs, key)
    if not targets:
        log.append(f"[건너뜀] {key}: 템플릿에서 해당 표를 찾지 못함")
        return
    # 같은 표가 여러 장이면 첫 장을 원본으로 삼아 모든 페이지 모양을 통일 (나머지는 마지막에 삭제)
    extra_slides = [sl for sl, _ in targets[1:]]
    slide0, name = targets[0]
    shp0 = next(x for x in slide0.shapes if x.name == name and x.has_table)
    for col in HEADER_MERGE.get(key, []):
        merge_header_col(shp0.table, col)
    fix_header_text(shp0.table, HEADER_TEXT_FIX.get(key, []))
    tf = TABLE_FONT.get(key)
    if tf:
        set_table_font(shp0.table, tf["head"], tf["body"])
    geo = Geometry(slide0, shp0, prs.slide_height)
    if tf:   # 줄 최소 높이도 내용 글자 한 줄 높이로 (템플릿의 큰 글자 기준 높이를 쓰지 않음)
        geo.row_h = min(geo.row_h, int(tf["body"] * LINE_SPACING * 12700 + max(m[1] for m in geo.mar)))
    if key in AUTOFIT:
        widths = autofit_widths(shp0.table, geo, [r for b in blocks for r in b], key)
        for c, w in zip(shp0.table.columns, widths):
            c.width = w
        geo.col_w = widths
    all_rows = [r for b in blocks for r in b]
    if tf:   # 모든 열: body~body_min 사이에서 한 줄에 들어가는 크기. 표 전체 글자는 더 줄이지 않음
        geo.set_nowrap(range(len(geo.col_w)), all_rows, tf["body_min"] / tf["body"])
        font_min = 1.0
    else:
        geo.set_nowrap(NOWRAP_COLS.get(key, []), all_rows)
        font_min = FONT_MIN.get(key, 1.0)
    pages, heights, fscale, overflow = layout(blocks, geo, font_min, key in ONE_PAGE_ONLY)
    targets = [(slide0, name)]
    while len(targets) < len(pages):
        idx = list(prs.slides).index(targets[-1][0])
        targets.append((duplicate_slide(prs, slide0, idx), name))
    for (slide, nm), page, hs in zip(targets, pages, heights):
        shp = next(x for x in slide.shapes if x.name == nm and x.has_table)
        fill_table(shp, page, dict(opts, body_plain=key in BODY_PLAIN, col_scale=geo.col_scale), hs, fscale)
        if key in TABLE_CENTER:
            center_table(shp, prs.slide_width)
    for sl in extra_slides:
        delete_slide(prs, sl)
    nos = [list(prs.slides).index(sl) + 1 for sl, _ in targets]
    note = f" (글자 {int(round(fscale*100))}%)" if fscale < 1 else ""
    if overflow:
        note += " ※ 표가 슬라이드 아래로 넘칠 수 있음, 확인 필요"
    log.append(f"[완료] {label or key}: {sum(len(p) for p in pages)}행 → 슬라이드 {nos}{note}")


def place_projects(prs, key, per_project, opts, log):
    """과제마다 표 한 쪽 (과제 여러 개를 묶은 심의의 추진 내용 표)

    per_project: [(과제명, 블록 목록)]. 템플릿(또는 바탕 PPT)에 같은 표가 여러 쪽이면 앞에서부터 과제 순서대로 쓰고
    (예: 원본 PPT의 과제 상세 1·2쪽), 모자라면 마지막 쪽을 복사해 바로 뒤에 넣는다. 남는 쪽은 지운다.
    쪽마다 제목의 업무명을 과제명으로 바꾼다. 과제 쪽 슬라이드 목록을 돌려준다 (다른 쪽 제목은 업무명으로 바꿈)
    """
    found = find_targets(prs, key)
    if not found:
        log.append(f"[건너뜀] {key}: 템플릿에서 해당 표를 찾지 못함")
        return []
    # 채우기 전에 빈 쪽을 먼저 복사해 둔다 (채운 쪽을 복사하면 표 머리글 손질이 두 번 됨)
    targets = list(found[:len(per_project)])
    while len(targets) < len(per_project):
        last_slide, name = targets[-1]
        idx = list(prs.slides).index(last_slide)
        targets.append((duplicate_slide(prs, found[-1][0], idx), name))
    for (slide, name), (project, blocks) in zip(targets, per_project):
        place(prs, key, blocks, opts, log, targets=[(slide, name)], label=f"{key} ({project})")
        replace_titles(prs, project, log, slides=[slide])
    for slide, _ in found[len(per_project):]:
        delete_slide(prs, slide)
    return [slide for slide, _ in targets]


def _set_runs_size(tc, pt):
    """칸 안 모든 글자(run·문단 끝 서식)의 크기를 pt로"""
    sz = str(int(round(pt * 100)))
    body = tc.find(qn("a:txBody"))
    if body is None:
        return
    for p in body.findall(qn("a:p")):
        for r in p.findall(qn("a:r")):
            rp = r.find(qn("a:rPr"))
            if rp is None:
                rp = r.makeelement(qn("a:rPr"), {"lang": "ko-KR"})
                r.insert(0, rp)
            rp.set("sz", sz)
        end = p.find(qn("a:endParaRPr"))
        if end is None:
            end = p.makeelement(qn("a:endParaRPr"), {"lang": "ko-KR"})
            p.append(end)
        end.set("sz", sz)


def set_table_font(tbl, head_pt, body_pt):
    """헤더 행 글자는 head_pt, 견본 데이터 행(헤더 바로 아래) 글자는 body_pt로 맞춤 (TABLE_FONT)"""
    trs = tbl._tbl.findall(qn("a:tr"))
    hr = header_row_count(tbl)
    for i, tr in enumerate(trs):
        for tc in tr.findall(qn("a:tc")):
            _set_runs_size(tc, head_pt if i < hr else body_pt)


def center_table(shape, slide_w):
    """표를 슬라이드 가로 가운데로 (도형 너비 = 열 너비 합)"""
    width = sum(c.width for c in shape.table.columns)
    shape.width = width
    shape.left = max(0, int((slide_w - width) / 2))


# 헤더 칸 문구가 rules의 old와 같으면(공백 무시) new로 교체. 서식은 유지
def fix_header_text(tbl, rules):
    hr = header_row_count(tbl)
    for r in range(hr):
        for c in range(len(tbl.columns)):
            cell = tbl.cell(r, c)
            if cell.is_spanned:
                continue
            for old, new in rules:
                if _norm(cell.text) == _norm(old):
                    _set_tc_text(cell._tc, new, _style_of(cell._tc))



# ===========================================================================
# 구성도 (Architecture 슬라이드) - TO-BE 서버 박스를 서버 목록만큼 그림
# ===========================================================================
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# 슬라이드 안 도형 id 최대값 다음 번호부터 차례로 생성 (복사한 도형의 id 중복 방지)
def _id_gen(slide):
    ids = [int(e.get("id")) for e in slide.shapes._spTree.iter() if e.tag.endswith("}cNvPr") and e.get("id", "").isdigit()]
    n = max(ids or [1000])
    while True:
        n += 1
        yield n


# 복사한 도형의 id를 새 번호로 바꾸고, 연결선의 시작/끝 연결 정보(stCxn/endCxn)는 제거
def _reid(el, gen):
    for e in el.iter():
        if e.tag.endswith("}cNvPr"):
            e.set("id", str(next(gen)))
        if e.tag in (qn("a:stCxn"), qn("a:endCxn")):
            e.getparent().remove(e)
    return el


def _xfrm(el):
    """도형/그룹의 a:xfrm"""
    for tag in ("p:spPr", "p:grpSpPr"):
        pr = el.find(qn(tag))
        if pr is not None and pr.find(qn("a:xfrm")) is not None:
            return pr.find(qn("a:xfrm"))
    return None


# 도형 위치(x, y)와 크기(cx, cy)를 EMU 단위로 설정. None인 값은 변경하지 않음
def _set_xy(el, x=None, y=None, cx=None, cy=None):
    xf = _xfrm(el)
    off, ext = xf.find(qn("a:off")), xf.find(qn("a:ext"))
    if x is not None:
        off.set("x", str(int(x)))
    if y is not None:
        off.set("y", str(int(y)))
    if cx is not None:
        ext.set("cx", str(int(cx)))
    if cy is not None:
        ext.set("cy", str(int(cy)))


# 도형의 (x, y, cx, cy) 반환 (그룹 안 도형이면 그룹 내부 좌표)
def _get_xy(el):
    xf = _xfrm(el)
    off, ext = xf.find(qn("a:off")), xf.find(qn("a:ext"))
    return int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))


# 도형 안 모든 텍스트를 이어 붙여 반환
def _el_text(el):
    return "".join(t.text or "" for t in el.iter(qn("a:t")))


def _set_fill(sp, rgb):
    """도형 바탕색을 rgb(예: FFFFFF)로 바꾼다 (원래 채우기·테마 채우기를 덮어씀)"""
    sppr = sp.find(qn("p:spPr"))
    if sppr is None:
        return
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:blipFill", "a:pattFill", "a:grpFill"):
        for el in sppr.findall(qn(tag)):
            sppr.remove(el)
    fill = sppr.makeelement(qn("a:solidFill"), {})
    fill.append(fill.makeelement(qn("a:srgbClr"), {"val": rgb}))
    geom = sppr.find(qn("a:prstGeom"))
    if geom is None:
        geom = sppr.find(qn("a:custGeom"))
    if geom is None:
        geom = sppr.find(qn("a:xfrm"))
    if geom is not None:
        geom.addnext(fill)
    else:
        sppr.insert(0, fill)


def _set_sp_text(sp, lines, font_scale=1.0, first_bold=None):
    """도형 텍스트 교체. 각 줄은 원래 같은 순번 문단의 서식을 따름 (없으면 마지막 문단 서식)"""
    body = sp.find(qn("p:txBody"))
    paras = body.findall(qn("a:p"))
    styles = []
    for p in paras:
        ppr = p.find(qn("a:pPr"))
        rpr = p.find(qn("a:r") + "/" + qn("a:rPr"))
        if rpr is None:
            rpr = p.find(qn("a:endParaRPr"))
        styles.append((deepcopy(ppr) if ppr is not None else None, deepcopy(rpr) if rpr is not None else None))
    if not styles:
        styles = [(None, None)]
    for p in paras:
        body.remove(p)
    for i, line in enumerate(lines or [""]):
        ppr, rpr = styles[min(i, len(styles) - 1)]
        if font_scale < 1.0:
            rpr = _scaled(rpr, font_scale)
        p = body.makeelement(qn("a:p"), {})
        if ppr is not None:
            p.append(deepcopy(ppr))
        if line:
            r = p.makeelement(qn("a:r"), {})
            rp = deepcopy(rpr) if rpr is not None else r.makeelement(qn("a:rPr"), {"lang": "ko-KR"})
            rp.tag = qn("a:rPr")
            if first_bold is not None:
                rp.set("b", "1" if (first_bold and i == 0) else "0")
            r.append(rp)
            t = r.makeelement(qn("a:t"), {})
            t.text = line
            r.append(t)
            p.append(r)
        body.append(p)


# H/W 장비 중 서버만 반환
def server_list(sh, cpu_db):
    return [o for o in hw_items(sh, cpu_db) if o.get("kind") == "server"]



def _role_key(host):
    """호스트명에서 역할 이름과 꼬리표(A/S 또는 번호) 분리. 꼬리표가 없으면 None"""
    h = host.strip()
    m = re.match(r"^(.+?)[-_=]\s*([AS])$", h, re.I)
    if m:
        return m.group(1).strip(), "AS", m.group(2).upper(), "-"
    m = re.match(r"^(.*?[^\d\-_])([-_]?)(\d{1,3})$", h)
    if m:
        return m.group(1), "NUM", m.group(3), m.group(2)
    return None


# 중복을 제외하고 순서를 유지해 sep로 연결
def _join_distinct(vals, sep="/"):
    out = []
    for v in vals:
        if v and v not in out:
            out.append(v)
    return sep.join(out)


# _role_key 결과(역할 이름, 꼬리표 종류)가 같은 서버를 한 항목으로 묶음
#   호스트명은 '역할이름-A/S' 또는 '역할이름01/02' 형태, 수량은 합계, 사양 값은 서로 다른 값만 '/'로 연결
#   members: 묶인 원래 호스트명 목록
def group_servers_by_role(servers):
    groups, order = {}, []
    for sv in servers:
        rk = _role_key(sv["host"])
        key = ((rk[0].upper(), rk[1]) if rk else ("#" + sv["host"], "")) + (sv.get("origin", "신규"),)  # 기존·신규는 따로 묶음
        if key not in groups:
            groups[key] = {"rk": rk, "items": []}
            order.append(key)
        groups[key]["items"].append(sv)
    out = []
    for key in order:
        g, items = groups[key], groups[key]["items"]
        if len(items) == 1:
            out.append(dict(items[0], members=[items[0]["host"]]))
            continue
        if g["rk"] is None:
            # 꼬리표(A/S·번호) 없이 같은 이름이 여러 줄 (예: HA-Proxy 1대씩 두 줄) → 이름 그대로 한 항목으로, 수량은 합계
            #   (예전에는 여기서 g["rk"](None)을 풀다가 TypeError가 나 구성도 전체가 빠졌음, 2026-12-08)
            host = items[0]["host"]
        else:
            base, kind, _, sep = g["rk"]
            tags = [_role_key(x["host"])[2] for x in items]
            host = f"{base}{sep}{'/'.join(tags)}"
        merged = dict(items[0], host=host, qty=sum(x["qty"] for x in items), members=[x["host"] for x in items])
        for f in ("manuf", "model", "os", "speed", "core", "cpu_qty", "mem"):
            vals = [x.get(f, "") for x in items if x.get(f, "") not in ("", "-")]
            merged[f] = _join_distinct(vals) or items[0].get(f, "")
        out.append(merged)
    return out


# 반환: (구성도용 서버 목록, 전체 H/W 장비 목록)
#   ARCH_GROUP_BY_ROLE이 True면 서버를 역할별로 묶음
def arch_servers(sh, cpu_db):
    items = hw_items(sh, cpu_db, group=not ARCH_GROUP_BY_ROLE)
    servers = [o for o in items if o.get("kind") == "server"]
    return group_servers_by_role(servers) if ARCH_GROUP_BY_ROLE else servers, items


def fill_sw_architecture(prs, servers, log):
    """'Private Network'이 있는 SW 구성도: TO-BE 박스를 서버 수만큼 다시 그림"""
    # 'Private Network' 문구가 있는 그룹 도형이 없으면, SW Configuration 슬라이드는 템플릿 그대로 두고 로그만 남김
    found = any("Private Network" in _el_text(sh._element) for sl in prs.slides for sh in sl.shapes
                if sh.shape_type == 6)
    if not found:
        for idx, slide in enumerate(prs.slides):
            if any("SW" in _el_text(sh._element) and "Configuration" in _el_text(sh._element)
                   for sh in slide.shapes if sh.has_text_frame):
                log.append(f"[건너뜀] SW 구성도: 템플릿 구성이 달라 자동 작성하지 않음 (슬라이드 {idx + 1}, 템플릿 내용 유지)")
        return
    for idx, slide in enumerate(prs.slides):
        outer = None
        for shp in slide.shapes:
            if shp.shape_type == 6 and "Private Network" in _el_text(shp._element):
                outer = shp._element
                break
        if outer is None:
            continue
        # 그룹 안의 서버 박스(하위 그룹)와 세로 연결선을 견본으로 보관한 뒤 모두 삭제
        boxes = [e for e in outer if e.tag == qn("p:grpSp")]
        if not boxes or not servers:
            continue
        vlines = [e for e in outer if e.tag == qn("p:cxnSp") and _get_xy(e)[2] < _get_xy(e)[3]]
        pos = sorted(_get_xy(b) for b in boxes)
        left, top, bw, bh = pos[0]
        right = max(x + w for x, y, w, h in pos)
        gap0 = (pos[1][0] - (pos[0][0] + bw)) if len(pos) > 1 else bw * 0.15
        tmpl_box = deepcopy(sorted(boxes, key=lambda b: _get_xy(b)[0])[0])
        black = [l for l in vlines if "tx1" in "".join(x.get("val", "") for x in l.iter())]
        tmpl_line = deepcopy(black[0] if black else (vlines[0] if vlines else None))
        line_y, line_h = (_get_xy(tmpl_line)[1], _get_xy(tmpl_line)[3]) if tmpl_line is not None else (0, 0)
        for e in boxes + vlines:
            outer.remove(e)

        n = len(servers)
        area = right - left
        gap = min(gap0, area * 0.25 / max(n - 1, 1))
        w = min(bw, (area - gap * (n - 1)) / n)
        start = left + (area - (w * n + gap * (n - 1))) / 2
        fs = max(0.6, min(1.0, w / bw * 1.15))
        gen = _id_gen(slide)
        for i, sv in enumerate(servers):
            box = _reid(deepcopy(tmpl_box), gen)
            x = start + i * (w + gap)
            _set_xy(box, x=x, cx=w)  # 그룹을 가로로 늘이고 줄이면 안쪽 도형도 같이 맞춰짐
            sps = [e for e in box if e.tag == qn("p:sp")]
            texts = [e for e in sps if _el_text(e).strip()]
            texts.sort(key=lambda e: _get_xy(e)[1])
            if texts:  # 박스 제목 칸을 박스 폭에 맞게 넓힘 (호스트명이 길어도 한 줄)
                cont = max(sps, key=lambda e: _get_xy(e)[2] * _get_xy(e)[3])
                bx, _, bcw, _ = _get_xy(cont)
                _set_xy(texts[0], x=bx + bcw * 0.06, cx=bcw * 0.88)
                _set_sp_text(texts[0], [sv["host"]], fs)
                for k, e in enumerate(texts[1:]):
                    _set_sp_text(e, [sv.get("os", "")] if k == 0 else [""], fs)
            outer.append(box)
            if tmpl_line is not None:
                ln = _reid(deepcopy(tmpl_line), gen)
                _set_xy(ln, x=x + w / 2)
                outer.append(ln)
        log.append(f"[완료] SW 구성도: TO-BE 서버 박스 {n}개 → 슬라이드 {idx + 1}")


def _abs_box(el):
    """그룹 안 도형도 슬라이드 기준 좌표로 (x, y, cx, cy)"""
    x, y, cx, cy = _get_xy(el)
    par = el.getparent()
    while par is not None and par.tag == qn("p:grpSp"):
        xf = _xfrm(par)
        off, ext = xf.find(qn("a:off")), xf.find(qn("a:ext"))
        cho, che = xf.find(qn("a:chOff")), xf.find(qn("a:chExt"))
        sx = int(ext.get("cx")) / max(1, int(che.get("cx")))
        sy = int(ext.get("cy")) / max(1, int(che.get("cy")))
        x = int(off.get("x")) + (x - int(cho.get("x"))) * sx
        y = int(off.get("y")) + (y - int(cho.get("y"))) * sy
        cx, cy = cx * sx, cy * sy
        par = par.getparent()
    return x, y, cx, cy


# 그림 도형이 참조하는 이미지 관계 id (같은 이미지인지 비교용)
def _blip_rid(pic):
    b = pic.find(".//" + qn("a:blip"))
    return b.get("{%s}embed" % NS_R) if b is not None else None


# _SPEC_LABEL: 서버 사양 라벨 판별 문구 / _KEEP_LABEL: 지우지 않고 유지할 라벨 문구 / _HOSTLIKE: 호스트명 형태
_SPEC_LABEL = re.compile(r"(MEM|GHz|Ghz|core|Core)")
_KEEP_LABEL = re.compile(r"(STORAGE|SWITCH|SAN|ACTIVE|STANDBY|MIRERO|SAMSUNG|^VM$|^GUEST$)", re.I)
_HOSTLIKE = re.compile(r"^[A-Za-z0-9]+[-_][A-Za-z0-9\-_/=]+")


# VM 목록을 읽을 시트 이름
RESOURCE_SHEET = "리소스 산정"


# VM 목록에서 제외할 항목 (VM이 아닌 가상화 계층 표시)
VM_EXCLUDE = re.compile(r"^(hypervisor|esxi|vsphere)$", re.I)
# 관리용 VM은 목록 맨 아래에 표시
VM_LAST = re.compile(r"^(vcenter)$", re.I)


def read_vms(wb):
    """리소스 산정 시트: 장비구분(F열)이 VM인 B.M 호스트(D열)별 VM GUEST(E열) 목록 → [(호스트, [VM...]), ...]
    D·F열이 병합돼 있으면 위 값을 이어받음. 'Hypervisor' 행은 제외"""
    if RESOURCE_SHEET not in wb.sheetnames:
        return []
    ws = wb[RESOURCE_SHEET]
    hdr = None
    for r in range(1, min(ws.max_row, 30) + 1):
        v = str(ws.cell(r, 5).value or "").upper()
        if "VM" in v and "GUEST" in v:
            hdr = r
            break
    if hdr is None:
        return []
    out, cur, kind, started = [], "", "", False
    for r in range(hdr + 1, ws.max_row + 1):
        b, c, d, e, f = (str(ws.cell(r, k).value or "").strip() for k in (2, 3, 4, 5, 6))
        if b.startswith("■") or (started and not any((b, c, d, e, f))):
            break
        if not started and not (c or d or e):
            continue  # 헤더 아래 하위 제목 행
        started = True
        if d:
            cur, kind = d, ""
        if f:
            kind = f.upper().replace(" ", "")
        if not e or not cur or kind != "VM":
            continue
        for vm in re.split(r"[\n,]+", e):
            vm = vm.strip()
            if not vm or VM_EXCLUDE.match(vm):
                continue
            if not out or out[-1][0] != cur:
                out.append((cur, []))
            out[-1][1].append(vm)
    return [(h, [v for v in vs if not VM_LAST.match(v)] + [v for v in vs if VM_LAST.match(v)]) for h, vs in out]


# 서버마다 수량만큼(최대 6개) 아이콘을 가로로 배치하고, 아래에 '호스트명 / (제조사/모델 / 클럭, CPU수/코어, 메모리)' 라벨 배치
def fill_hw_architecture(prs, items, log, servers=None, vms=None):
    """'구분/구성' 표가 있는 HW 구성도: TO-BE 서버(아이콘+라벨)를 서버 수만큼 다시 그리고 스토리지·스위치 라벨 갱신"""
    if servers is None:
        servers = [o for o in items if o.get("kind") == "server"]
    for idx, slide in enumerate(prs.slides):
        tbl_shp = next((x for x in slide.shapes if x.has_table and _hdr(x.table) == ["구분", "구성"]), None)
        if tbl_shp is None or not servers:
            continue
        trs = tbl_shp.table._tbl.findall(qn("a:tr"))
        if len(trs) < 2:
            continue
        # TO-BE 영역: '구분/구성' 표의 마지막 행 범위 (세로는 마지막 행 윗변부터, 가로는 2번째 열)
        band_top = tbl_shp.top + sum(int(tr.get("h")) for tr in trs[:-1])  # 마지막 행 = TO-BE
        band_left = tbl_shp.left + tbl_shp.table.columns[0].width
        band_right = tbl_shp.left + tbl_shp.width
        tree = slide.shapes._spTree

        def in_band(e):
            return _abs_box(e)[1] >= band_top - 50000

        # 서버 아이콘 = TO-BE 영역에서 가장 많이 쓰인 그림, 라벨 = 사양(MEM/GHz)이 적힌 상자
        pics = [pc for pc in tree.iter(qn("p:pic")) if in_band(pc)]
        cnt = {}
        for pc in pics:
            cnt[_blip_rid(pc)] = cnt.get(_blip_rid(pc), 0) + 1
        icon_rid = max(cnt, key=cnt.get) if cnt else None
        icons = [pc for pc in pics if _blip_rid(pc) == icon_rid]
        labels = [e for e in tree.iter(qn("p:sp")) if in_band(e) and _SPEC_LABEL.search(_el_text(e))
                  and not _KEEP_LABEL.search(_el_text(e))]
        if not icons or not labels:
            log.append(f"[건너뜀] HW 구성도: 서버 아이콘/라벨 견본을 찾지 못함 (슬라이드 {idx + 1})")
            continue
        ib = [_abs_box(e) for e in icons]
        lb = [_abs_box(e) for e in labels]
        icon_w, icon_h = ib[0][2], ib[0][3]
        icon_y = min(b[1] for b in ib)
        lab_y = min(b[1] for b in lb)
        lab_w0, lab_h = lb[0][2], lb[0][3]
        lab_bottom = lab_y + lab_h + 30000
        server_boxes = ib + lb
        icon_tmpl, label_tmpl = deepcopy(icons[0]), deepcopy(labels[0])

        def over_server(box, pad=30000):
            x, y, cx, cy = box
            return any(x + cx >= sx - pad and x <= sx + scx + pad for sx, sy, scx, scy in server_boxes)

        # TO-BE 영역의 기존 서버 아이콘·라벨·세로선·VM 상자를 삭제 대상으로 수집. 세로선 하나는 견본으로 보관
        dash_tmpl, to_remove = None, []
        for e in list(tree):
            if e.tag not in (qn("p:sp"), qn("p:grpSp"), qn("p:pic"), qn("p:cxnSp")) or e is tbl_shp._element:
                continue
            box = _abs_box(e)
            if e.tag == qn("p:cxnSp"):
                # 서버에서 위/아래 네트워크로 이어지는 세로선 (서버 줄 높이에 걸치는 것)
                if (box[2] < 20000 and over_server(box) and box[1] < lab_bottom + 400000
                        and box[1] + box[3] > band_top):
                    dash_tmpl = dash_tmpl if dash_tmpl is not None else deepcopy(e)
                    to_remove.append(e)
                continue
            if box[1] < band_top - 50000:
                continue
            txt = _el_text(e).strip()
            has_icon = any(_blip_rid(pc) == icon_rid for pc in e.iter(qn("p:pic")))
            if has_icon or any(e is l for l in labels) or any(l in e.iter(qn("p:sp")) for l in labels):
                to_remove.append(e)
                continue
            if e.tag in (qn("p:sp"), qn("p:grpSp")) and txt and not _KEEP_LABEL.search(txt):
                has_pic = any(True for _ in e.iter(qn("p:pic")))
                # 서버 아래 VM/호스트 이름 상자들
                if not has_pic and box[1] >= lab_y - 50000 and (_HOSTLIKE.match(txt) or e.tag == qn("p:grpSp")
                                                                or txt.lower() == "vcenter"):
                    to_remove.append(e)
        # VM 상자 견본: 지울 대상 안의 호스트 이름 상자(큰 것 = 물리 호스트, 작은 것 = VM)
        vm_host_t = vm_guest_t = None
        vm_geo = None
        hosts_b, guests_b = [], []
        for e in to_remove:
            for sp in ([e] if e.tag == qn("p:sp") else list(e.iter(qn("p:sp")))):
                t = _el_text(sp).strip()
                if not t or _SPEC_LABEL.search(t) or _KEEP_LABEL.search(t):
                    continue
                bx = _abs_box(sp)
                (hosts_b if bx[3] > 400000 else guests_b).append((bx, sp))
        if hosts_b and guests_b:
            hosts_b.sort(key=lambda z: (z[0][0], z[0][1]))
            h0, hsp = hosts_b[0]
            inner = sorted([g for g in guests_b if h0[0] <= g[0][0] <= h0[0] + h0[2]
                            and h0[1] <= g[0][1] <= h0[1] + h0[3]], key=lambda z: z[0][1])
            if inner:
                g0 = inner[0][0]
                pitch_y = (inner[1][0][1] - g0[1]) if len(inner) > 1 else g0[3] * 1.2
                pitch_x = (hosts_b[1][0][0] - h0[0]) if len(hosts_b) > 1 else h0[2] * 1.05
                vm_host_t, vm_guest_t = deepcopy(hsp), deepcopy(inner[0][1])
                vm_geo = dict(x=h0[0], y=h0[1], w=h0[2], gx=g0[0] - h0[0], gy=g0[1] - h0[1],
                              gw=g0[2], gh=g0[3], py=pitch_y, px=pitch_x,
                              pad=max(30000, h0[3] - (inner[-1][0][1] - h0[1] + g0[3])))
        for e in to_remove:
            if e.getparent() is not None:
                e.getparent().remove(e)

        # 서버를 놓을 가로 범위: 서버 줄 높이에 걸치는 다른 도형(스위치 등) 왼쪽까지
        x_right = band_right - 80000
        for e in tree:
            if e.tag not in (qn("p:sp"), qn("p:grpSp"), qn("p:pic")) or e is tbl_shp._element:
                continue
            x, y, cx, cy = _abs_box(e)
            if y < lab_bottom and y + cy > icon_y and x > band_left + (band_right - band_left) * 0.35:
                x_right = min(x_right, x - 60000)
        band_left_srv = band_left + 80000

        # 가로로 긴 선(네트워크 선)의 y 좌표 수집 → 서버 위쪽/아래쪽 세로선이 닿을 위치 결정
        hl = []
        for e in list(tree.iter(qn("p:cxnSp"))) + list(tree.iter(qn("p:sp"))):
            if _xfrm(e) is None:
                continue
            x, y, cx, cy = _abs_box(e)
            if cx > 3000000 and cy < 60000 and y >= band_top - 50000:
                hl.append(y)
        up_to = max([h for h in hl if h < icon_y] or [band_top])
        down_to = min([h for h in hl if h > lab_bottom + 30000] or [lab_bottom + 200000])
        band_right_srv = x_right

        n = len(servers)
        slot = (band_right_srv - band_left_srv) / n
        lab_w = min(max(lab_w0, slot * 0.9), slot * 0.94)
        fs = max(0.75, min(1.0, lab_w / lab_w0))
        rp = label_tmpl.find(".//" + qn("a:rPr"))
        lab_pt = int(rp.get("sz")) / 100 if rp is not None and rp.get("sz") else 8
        gen = _id_gen(slide)
        centers = []
        for i, sv in enumerate(servers):
            cx = band_left_srv + slot * (i + 0.5)
            centers.append(([h.upper() for h in sv.get("members", [sv["host"]])], cx))
            k = max(1, min(int(sv["qty"]), 6))
            iw = min(icon_w, lab_w / k)
            ih = icon_h * iw / icon_w
            x0 = cx - iw * k / 2
            for j in range(k):
                ic = _reid(deepcopy(icon_tmpl), gen)
                _set_xy(ic, x=x0 + j * iw, y=icon_y + (icon_h - ih), cx=iw, cy=ih)
                tree.append(ic)
                if dash_tmpl is not None:  # 위쪽 네트워크까지 세로선
                    ln = _reid(deepcopy(dash_tmpl), gen)
                    _set_xy(ln, x=x0 + j * iw + iw / 2, y=up_to, cx=0, cy=max(0, icon_y - up_to))
                    tree.append(ln)
            lab = _reid(deepcopy(label_tmpl), gen)
            spec = []
            if sv.get("speed", "-") != "-" and sv.get("core", "-") != "-":
                spec.append(f"{sv['speed']}GHz, {sv.get('cpu_qty') or 1}P/{sv['core']}C")
            if sv.get("mem"):
                spec.append(f"{sv['mem']} MEM")
            lines = [sv["host"], f"({sv['manuf']}/{sv['model']}" + ("" if spec else ")")]
            if spec:  # 사양은 다음 줄로: (제조사/모델 ↵ 클럭, CPU/코어, 메모리)
                lines.append(", ".join(spec) + ")")
            # 상자 폭 = 글 길이에 맞춤 (서버가 적을 때 칸 폭만큼 늘어나 좌우 여백이 컸던 것, 2026-12-08)
            need = max(_text_em_fine(x) for x in lines) * lab_pt * 12700 * fs + 120000
            w_i = min(max(need, icon_w * 2.2), lab_w)
            _set_xy(lab, x=cx - w_i / 2, y=lab_y, cx=w_i, cy=lab_h)
            _set_sp_text(lab, lines, fs, first_bold=True)
            if sv.get("origin") == "기존":   # 기존 서버는 흰 바탕 (신규는 템플릿 색 그대로)
                _set_fill(lab, "FFFFFF")
            tree.append(lab)
            if dash_tmpl is not None:  # 아래쪽 네트워크까지 세로선
                ln = _reid(deepcopy(dash_tmpl), gen)
                _set_xy(ln, x=cx, y=lab_bottom, cx=0, cy=max(0, down_to - lab_bottom))
                tree.append(ln)

        # VM: 리소스 산정 시트의 호스트별 VM 목록을 호스트 상자 안에 세로로 그림
        if vms:
            if vm_geo is None:
                log.append(f"[건너뜀] HW 구성도: 템플릿에 VM 상자 견본이 없어 VM은 그리지 않음 (슬라이드 {idx + 1})")
            else:
                g = vm_geo
                # 같은 서버 그룹(예: C1R-DM25-SVR-01/02/03)의 호스트들은 그 서버 아래 가운데에 모아서 배치
                cols, by_center, rest = [], {}, []
                for host, guests in vms:
                    c = next((cx for mem, cx in centers if host.upper() in mem), None)
                    (by_center.setdefault(c, []) if c is not None else rest).append((host, guests))
                for c, hs in by_center.items():
                    start = c - (len(hs) * g["px"] - (g["px"] - g["w"])) / 2
                    cols += [(start + i * g["px"], h, gs) for i, (h, gs) in enumerate(hs)]
                nxt = max([x for x, _, _ in cols] or [g["x"] - g["px"]]) + g["px"]
                cols += [(nxt + i * g["px"], h, gs) for i, (h, gs) in enumerate(rest)]
                for hx, host, guests in cols:
                    hh = g["gy"] + g["py"] * (len(guests) - 1) + g["gh"] + g["pad"]
                    hb = _reid(deepcopy(vm_host_t), gen)
                    _set_xy(hb, x=hx, y=g["y"], cx=g["w"], cy=hh)
                    _set_sp_text(hb, [host])
                    tree.append(hb)
                    for j, vm in enumerate(guests):
                        gb = _reid(deepcopy(vm_guest_t), gen)
                        _set_xy(gb, x=hx + g["gx"], y=g["y"] + g["gy"] + j * g["py"], cx=g["gw"], cy=g["gh"])
                        _set_sp_text(gb, [vm])
                        tree.append(gb)
                log.append(f"[완료] HW 구성도: VM {sum(len(v) for _, v in vms)}개 (호스트 {len(vms)}대)")

        # 스토리지 / 스위치 라벨 문구 갱신 (속도가 같은 스위치끼리 먼저 짝짓고, 남은 건 순서대로)
        others = [o for o in items if o.get("kind") != "server"]
        storages = [o for o in others if o.get("kind") == "storage"]
        def is_switch(o):
            t = (o["type"] + " " + o["host"]).upper()
            return "SWITCH" in t or "스위치" in t
        sans = [o for o in others if is_switch(o) and "SAN" in (o["type"] + o["host"]).upper()]
        sws = [o for o in others if is_switch(o) and o not in sans]
        lab_sto, lab_san, lab_sw = [], [], []
        for e in list(tree.iter(qn("p:sp"))):
            t = _el_text(e).strip().upper()
            if not t or _abs_box(e)[1] < band_top:
                continue
            if "STORAGE" in t:
                lab_sto.append(e)
            elif "SWITCH" in t and "SAN" in t:
                lab_san.append(e)
            elif "SWITCH" in t:
                lab_sw.append(e)

        def put(e, lines, widen=False, o=None):
            _set_sp_text(e, lines, first_bold=True)
            if o is not None and o.get("origin") == "기존":   # 기존 장비는 흰 바탕
                _set_fill(e, "FFFFFF")
            # 상자 폭을 글에 맞춤: 모자라면 넓히고(widen), 남으면 줄임 (좌우 여백 최소화, 2026-12-08). 가운데 기준
            rp = e.find(".//" + qn("a:rPr"))
            pt = int(rp.get("sz")) / 100 if rp is not None and rp.get("sz") else 7
            need = max(_text_em_fine(x) for x in lines) * pt * 12700 + 120000
            x, y, cx, cy = _get_xy(e)
            if (widen and need > cx) or need < cx * 0.92:
                _set_xy(e, x=x - (need - cx) / 2, cx=need)

        def speed(t):
            m = re.match(r"\s*(\d+G)", t.upper())
            return m.group(1) if m else ""

        for e, o in zip(lab_sto, storages):
            put(e, [f"{o['host']} Storage", f"{o['manuf']} {o['model']}"]
                + ([f"Usable {o['usable']}"] if o.get("usable") else []), o=o)
        for e, o in zip(lab_san, sans):
            put(e, ["SAN Switch", f"{o['manuf']} {o['model']}"], o=o)
        pairs, rest_l, rest_o = [], [], list(sws)
        for e in lab_sw:
            o = next((o for o in rest_o if speed(o["type"] or o["host"]) and
                      speed(o["type"] or o["host"]) == speed(_el_text(e))), None)
            if o:
                pairs.append((e, o))
                rest_o.remove(o)
            else:
                rest_l.append(e)
        pairs += list(zip(rest_l, rest_o))
        for e, o in pairs:
            put(e, [o["type"] or o["host"], f"{o['manuf']} {o['model']}"], o=o)
        unused = len(lab_sto) - len(storages) + len(lab_san) - len(sans) + len(lab_sw) - len(pairs)
        if unused > 0:
            log.append(f"[확인] HW 구성도: 엑셀에 없는 스토리지/스위치 라벨 {unused}개는 템플릿 내용 그대로 남음")
        log.append(f"[완료] HW 구성도: TO-BE 서버 {n}그룹 → 슬라이드 {idx + 1}")



# ===========================================================================
# 배포용 엑셀 만들기 (매크로 제거 .xlsx) - 엑셀 파일 내부(XML)를 직접 정리해서 서식·도형·드롭다운 유지
# ===========================================================================
_X = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
      "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006"}
_XM = "{%s}" % _X["m"]
_XR = "{%s}" % _X["r"]


# VBA 함수 GetCPUVersion/GetCPUCoreCount를 대신하는 엑셀 수식 문자열 생성
#   col: CPU 호환 모델 시트에서 가져올 열 (B = 클럭, C = 코어 수)
#   CPU 이름이 정확히 일치하는 행을 먼저 찾고, 없으면 이름이 포함된 행을 찾음. 둘 다 없으면 '-'
def _cpu_formula(cell, col):
    # 원본 VBA 함수(GetCPUVersion/GetCPUCoreCount)처럼 결과를 문자로 돌려줌 (&"")
    #   숫자로 돌려주면 셀마다 다른 표시 형식(예: 0.0"GHz")이 적용돼 GHz가 붙었다 안 붙었다 함
    r = f"'{CPU_SHEET}'!${col}:${col}"
    a = f"'{CPU_SHEET}'!$A:$A"
    return (f'IF({cell}="","-",IFERROR(INDEX({r},MATCH({cell},{a},0))&"",'
            f'IFERROR(INDEX({r},MATCH("*"&{cell}&"*",{a},0))&"","-")))')


# 배포용 엑셀에서 표시 형식에 이 단위가 붙어 있으면 숫자만 보이게 '일반' 서식으로 바꿈
#   (원본 '구매 사양' 시트 K3, K6 처럼 일부 칸에만 0.0"GHz" 서식이 걸려 있어 GHz가 섞여 보였음)
DIST_STRIP_UNITS = ("GHz",)


def _strip_unit_formats(sheet_root, files, styles_part):
    """시트에서 DIST_STRIP_UNITS 단위가 들어간 표시 형식을 쓰는 셀을 '일반' 서식으로 교체. 바꾼 셀 수 반환"""
    from lxml import etree
    st = etree.fromstring(files[styles_part])
    fmts = {nf.get("numFmtId"): nf.get("formatCode", "") for nf in st.iter(_XM + "numFmt")}
    xfs_el = st.find("m:cellXfs", _X)
    xfs = list(xfs_el)
    bad = {i for i, xf in enumerate(xfs)
           if any(u.lower() in fmts.get(xf.get("numFmtId"), "").lower() for u in DIST_STRIP_UNITS)}
    if not bad:
        return 0
    clone, n = {}, 0
    for c in sheet_root.iter(_XM + "c"):
        s = int(c.get("s", "0"))
        if s not in bad:
            continue
        if s not in clone:
            x = deepcopy(xfs[s])
            x.set("numFmtId", "0")
            xfs_el.append(x)
            clone[s] = len(xfs_el) - 1
        c.set("s", str(clone[s]))
        n += 1
    if clone:
        xfs_el.set("count", str(len(xfs_el)))
        files[styles_part] = etree.tostring(st, xml_declaration=True, encoding="UTF-8", standalone=True)
    return n


def _hide_cols_from(root, first):
    """시트 XML의 <cols>에서 first열(1부터)부터 끝(16384)까지 숨김. 걸쳐 있는 열 정의는 나눔. 반환: 바뀌었는지"""
    cols = root.find("m:cols", _X)
    if cols is None:
        cols = root.makeelement(_XM + "cols", {})
        sd = root.find("m:sheetData", _X)
        sd.addprevious(cols)
    for c in list(cols):
        lo, hi = int(c.get("min")), int(c.get("max"))
        if hi < first:
            continue
        if lo < first:          # 앞부분은 그대로 두고 first 앞에서 자름
            c.set("max", str(first - 1))
        else:
            cols.remove(c)
    tail = cols.makeelement(_XM + "col", {"min": str(first), "max": "16384", "width": "9", "hidden": "1",
                                          "customWidth": "1"})
    cols.append(tail)
    return True


def make_dist_excel(src, dst):
    """매크로 파일(.xlsm)을 매크로 없는 배포용 .xlsx로 변환. 반환: 변경 내용 요약 문자열 목록"""
    import os
    import posixpath
    import zipfile
    from lxml import etree

    notes = []
    with zipfile.ZipFile(src) as z:
        order = [i.filename for i in z.infolist() if not i.filename.endswith("/")]
        files = {n: z.read(n) for n in order}

    # 압축 안 XML 파일을 읽어 lxml 요소로 반환
    def X(name):
        return etree.fromstring(files[name])

    # 수정한 XML 요소를 다시 바이트로 저장
    def put(name, root):
        files[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # 파일 경로에 대응하는 관계 파일(_rels/*.rels) 경로
    def rels_name(part):
        d, b = posixpath.split(part)
        return posixpath.join(d, "_rels", b + ".rels")

    # 관계 파일의 Target(상대 경로)을 압축 안 전체 경로로 변환
    def target(part, t):
        return t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part), t))

    WB, WBR = "xl/workbook.xml", "xl/_rels/workbook.xml.rels"
    wb, wr = X(WB), X(WBR)
    rels = {r.get("Id"): r for r in wr}
    sheets = wb.find("m:sheets", _X)
    old = list(sheets)
    old_idx = {sh.get("name"): i for i, sh in enumerate(old)}
    # DIST_DROP_SHEET_PREFIX로 시작하는 시트를 목록과 관계에서 제거
    drop = [sh for sh in old if sh.get("name", "").startswith(DIST_DROP_SHEET_PREFIX)]
    for sh in drop:
        rid = sh.get(_XR + "id")
        if rid in rels:
            wr.remove(rels[rid])
        sheets.remove(sh)
    if drop:
        notes.append(f"시트 {len(drop)}개 삭제")
    new_idx = {sh.get("name"): i for i, sh in enumerate(sheets)}
    idx_map = {old_idx[n]: new_idx[n] for n in new_idx}
    dropped = [sh.get("name") for sh in drop]
    # 이름 정의 정리: 매크로용 이름과 삭제한 시트를 가리키는 이름은 제거, 시트 번호(localSheetId)는 새 순서로 변경
    dn = wb.find("m:definedNames", _X)
    if dn is not None:
        for d in list(dn):
            lid = d.get("localSheetId")
            if d.get("xlm") == "1" or any(n in (d.text or "") for n in dropped):
                dn.remove(d)  # 매크로(XLM) 이름, 지운 시트를 가리키는 이름
                continue
            if lid is not None:
                if int(lid) not in idx_map:
                    dn.remove(d)
                    continue
                d.set("localSheetId", str(idx_map[int(lid)]))
    fg = wb.find("m:functionGroups", _X)
    if fg is not None:
        wb.remove(fg)
    for bv in wb.iter(_XM + "workbookView"):
        bv.set("activeTab", "0")
        bv.attrib.pop("firstSheet", None)
    # fullCalcOnLoad: 파일을 열 때 모든 수식을 다시 계산
    cp = wb.find("m:calcPr", _X)
    if cp is not None:
        cp.set("fullCalcOnLoad", "1")
    # 매크로(vbaProject)와 계산 순서(calcChain) 관계 제거
    had_vba = False
    for r in list(wr):
        if r.get("Type").endswith("/vbaProject"):
            had_vba = True
            wr.remove(r)
        elif r.get("Type").endswith("/calcChain"):
            wr.remove(r)
    if had_vba:
        notes.append("매크로 제거")
    put(WB, wb)
    put(WBR, wr)
    rels = {r.get("Id"): r for r in wr}
    sheet_part = {sh.get("name"): target(WB, rels[sh.get(_XR + "id")].get("Target")) for sh in sheets}

    # 시트별: 매크로 버튼 제거, VBA 함수(GetCPU…) 수식 교체, CPU 드롭다운 수식화
    n_btn = n_f = 0
    for name, part in sheet_part.items():
        root = X(part)
        rp = rels_name(part)
        rt = X(rp) if rp in files else None
        rr = {r.get("Id"): r for r in rt} if rt is not None else {}
        ch = ch_r = False  # 바뀐 파일만 다시 저장 (나머지는 원본 그대로)
        # 눈금선 끄기 (배포용은 눈금선 없이)
        for sv in root.iter(_XM + "sheetView"):
            if sv.get("showGridLines") != "0":
                sv.set("showGridLines", "0")
                ch = True
        # 양식 컨트롤(매크로 버튼) 제거
        for ac in root.findall("mc:AlternateContent", _X):
            if ac.find(".//m:controls", _X) is not None:
                root.remove(ac)
                n_btn += 1
                ch = True
        if rt is not None:
            for r in list(rt):
                if r.get("Type").endswith("/ctrlProp"):
                    rt.remove(r)
                    ch_r = True
            # VML 그림 중 메모가 아닌 것(버튼)은 제거
            ld = root.find("m:legacyDrawing", _X)
            if ld is not None and ld.get(_XR + "id") in rr:
                vml = files.get(target(part, rr[ld.get(_XR + "id")].get("Target")), b"")
                if b'ObjectType="Note"' not in vml:  # 메모(주석)가 아니면 버튼용 → 제거
                    rt.remove(rr[ld.get(_XR + "id")])
                    root.remove(ld)
                    ch = ch_r = True
            # 그리기 개체 중 버튼 형태는 제거. 남는 개체가 없으면 그리기 연결 자체를 제거
            dr = root.find("m:drawing", _X)
            if dr is not None and dr.get(_XR + "id") in rr:
                dp = target(part, rr[dr.get(_XR + "id")].get("Target"))
                droot = X(dp)
                ch_d = False
                for ac in droot.findall("mc:AlternateContent", _X):
                    t = etree.tostring(ac)
                    if b"a14:" in t or b"Button" in t:
                        droot.remove(ac)
                        ch_d = True
                if len(droot) == 0:
                    root.remove(dr)
                    rt.remove(rr[dr.get(_XR + "id")])
                    ch = ch_r = True
                elif ch_d:
                    put(dp, droot)
            if ch_r:
                put(rp, rt)
        # GetCPUVersion(J3) 같은 VBA 함수 수식을 _cpu_formula 수식으로 교체 (배열 수식 속성 제거)
        for f in root.iter(_XM + "f"):
            m = re.match(r"^(?:_xludf\.)?GetCPU(Version|CoreCount)\((\$?[A-Z]+\$?\d+)\)$", (f.text or "").strip(), re.I)
            if m:
                f.text = _cpu_formula(m.group(2), "B" if m.group(1).lower() == "version" else "C")
                for a in ("t", "ref"):
                    f.attrib.pop(a, None)
                f.getparent().attrib.pop("cm", None)
                n_f += 1
                ch = True
        if name == SRC_SHEET and _strip_unit_formats(root, files, "xl/styles.xml"):
            notes.append("CPU 속도 칸 GHz 서식 제거")
            ch = True
        if name == SRC_SHEET and DIST_HIDE_FROM_COL and _hide_cols_from(root, DIST_HIDE_FROM_COL):
            notes.append(f"{openpyxl.utils.get_column_letter(DIST_HIDE_FROM_COL)}열부터 숨김")
            ch = True
        if name == SRC_SHEET:
            # J열 CPU 드롭다운(List_서버명 이름 참조)을 하나로 합치고, F열 서버명으로 목록 이름을 만드는 INDIRECT 수식으로 변경
            dvs = root.find("m:dataValidations", _X)
            if dvs is not None:
                js = [dv for dv in dvs if (dv.findtext("m:formula1", "", _X) or "").startswith("List_")
                      and all(rg.startswith("J") for rg in dv.get("sqref", "").split())]
                if js:
                    rows = [int(n) for dv in js for n in re.findall(r"J(\d+)", dv.get("sqref", ""))]
                    lo, hi = min(rows), max(rows)
                    for dv in js[1:]:
                        dvs.remove(dv)
                    js[0].set("sqref", f"J{lo}:J{hi}")
                    js[0].find("m:formula1", _X).text = (
                        f'INDIRECT("List_"&SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM($F{lo})," ","_"),"-","_"),"+","Plus"))')
                    dvs.set("count", str(len(dvs)))
                    notes.append("CPU 드롭다운 수식화")
                    ch = True
        if ch:
            put(part, root)
    if n_f:
        notes.append(f"CPU 수식 {n_f}개 교체")
    if n_btn:
        notes.append(f"매크로 버튼 {n_btn}곳 제거")

    # 연결이 끊긴 파일 정리 + Content_Types
    # 최상위 관계 파일부터 연결된 파일만 남기고 나머지(삭제한 시트, 매크로 등)는 압축에서 제외
    reach, stack, seen = set(), ["_rels/.rels"], set()
    while stack:
        rp = stack.pop()
        if rp in seen or rp not in files:
            continue
        seen.add(rp)
        reach.add(rp)
        base = posixpath.dirname(posixpath.dirname(rp))
        for r in X(rp):
            if r.get("TargetMode") == "External":
                continue
            t = r.get("Target")
            t = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(base, t))
            reach.add(t)
            stack.append(rels_name(t))
    files = {k: v for k, v in files.items() if k == "[Content_Types].xml" or k in reach}
    ct = X("[Content_Types].xml")
    for o in list(ct.findall("ct:Override", _X)):
        pn = o.get("PartName").lstrip("/")
        if pn not in files:
            ct.remove(o)
        elif pn == WB:
            o.set("ContentType", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    put("[Content_Types].xml", ct)
    # 문서 속성(app.xml)의 시트 이름 목록과 시트 개수에서 삭제한 시트 반영
    if "docProps/app.xml" in files and dropped:
        a = files["docProps/app.xml"].decode("utf-8")
        for n in dropped:
            a = a.replace(f"<vt:lpstr>{n}</vt:lpstr>", "", 1)
        a = re.sub(r"(<vt:lpstr>워크시트</vt:lpstr></vt:variant><vt:variant><vt:i4>)(\d+)",
                   lambda m: m.group(1) + str(len(sheet_part)), a)
        m = re.search(r'<TitlesOfParts><vt:vector size="\d+" baseType="lpstr">(.*?)</vt:vector>', a, re.S)
        if m:
            a = re.sub(r'(<TitlesOfParts><vt:vector size=")\d+',
                       lambda k: k.group(1) + str(m.group(1).count("<vt:lpstr>")), a)
        files["docProps/app.xml"] = a.encode("utf-8")

    # XML 선언은 원본(Excel) 형식으로, [Content_Types].xml 맨 앞, 폴더 항목 없이 압축
    decl_old = b"<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
    decl_new = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    names = ["[Content_Types].xml"] + [n for n in order if n in files and n != "[Content_Types].xml"]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            data = files[n]
            if data.startswith(decl_old):
                data = decl_new + data[len(decl_old):].lstrip(b"\r\n")
            z.writestr(n, data)
    return notes


# ===========================================================================
# 랙 실장도 (2026-12-08) — ITAM '구성도 편집'에서 만든 '랙 실장' 시트로 쪽을 그린다
#   시트가 없으면(매크로 엑셀 등) 아무것도 하지 않는다. 템플릿에 '실장도' 쪽이 있으면 제목만 두고 다시 그리고,
#   없으면 HW 구성도 쪽과 같은 레이아웃으로 맨 뒤에 새 쪽을 만든다. 랙이 여러 개면 랙마다 한 쪽.
# ===========================================================================
RACK_SHEET = "랙 실장"
RACK_TITLE = re.compile(r"실장도")
RACK_COLORS = {"server": "6B7080", "ctr": "7A8296", "gpu": "4B5163", "switch": "23262F", "kvm": "3D4250",
               "storage": "2B2E36", "shelf": "3A3E48", "etc": "8A8F9C"}


# 벤더별 장비 앞면 모양 (2026-12-21 요청): 예전 스텐실 그림 대신 도형으로 그리되 벤더를 알아볼 수 있게
#   (몸체 색, 양쪽 귀(손잡이) 색 = 벤더 색, 왼쪽 벤더 이름). 로고 그림은 쓰지 않고 이름 글자만.
#   제조사 칸(maker)을 먼저 보고, 비어 있으면 모델 이름으로 추정. 화면(셋업 문서)·엑셀도 이 표를 같이 씀
VENDORS = {   # 키: (표시 이름, 벤더 색, 몸체 색, 엑셀·화면용 옅은 색)
    "hpe": ("HPE", "01A982", "3A3F47", "DDF5EE"),
    "dell": ("DELL", "0076CE", "2E3440", "DCEBFA"),
    "pure": ("PURE", "FE5000", "26282B", "FFE6D9"),
    "lenovo": ("Lenovo", "E2231A", "2F3237", "FCE0DE"),
    "cisco": ("CISCO", "049FD9", "2B3038", "DAF1FA"),
    "arista": ("ARISTA", "2D6CB5", "25282E", "DFE8F5"),
    "brocade": ("BROCADE", "B52A2A", "2B2D31", "F5DEDE"),
    "netapp": ("NetApp", "0067C5", "2E3440", "DCE9F7"),
    "supermicro": ("SMC", "2E8B57", "33373D", "DFF0E6"),
    "nvidia": ("NVIDIA", "76B900", "26282B", "EAF5D6"),
    "aten": ("ATEN", "3B8FE0", "33373D", "DCE6F3"),
    "": ("", "8A8F9C", "4A4F59", "EEF0F3"),
}
VENDOR_MAKER = [(re.compile(p, re.I), k) for p, k in (
    (r"\bHPE?\b|HEWLETT|ARUBA", "hpe"), (r"\bDELL\b|\bEMC\b", "dell"), (r"PURE", "pure"), (r"LENOVO", "lenovo"),
    (r"CISCO", "cisco"), (r"ARISTA", "arista"), (r"BROCADE|BROADCOM", "brocade"), (r"NETAPP", "netapp"),
    (r"SUPERMICRO|SUPER\s*MICRO", "supermicro"), (r"NVIDIA|MELLANOX", "nvidia"), (r"\bATEN\b", "aten"))]
VENDOR_MODEL = [(re.compile(p, re.I), k) for p, k in (
    (r"\b(DL|ML|SY)\d{2,3}|PROLIANT|APOLLO|SYNERGY|\bMSA\b|ALLETRA|NIMBLE|\bSN\d{4}[A-Z]?\b.*HPE", "hpe"),
    (r"FLASHARRAY|FLASHBLADE|^\s*//?[XC]\d{2}|^\s*[XC]\d{2}R?\d?\b", "pure"),
    (r"\bDCS-?7\d{3}|^\s*7\d{3}[A-Z]", "arista"),
    (r"POWEREDGE|\bR\d{3,4}\b|\bXE\d{4}|UNITY|POWERSTORE|POWERVAULT|\bME[45]\d{3}|POWERSWITCH|\bS\d{4}-?ON|\bN\d{4}", "dell"),
    (r"THINKSYSTEM|\bSR\d{3}\b", "lenovo"), (r"NEXUS|CATALYST|\bN9K|\bUCS", "cisco"),
    (r"\bSN\d{4}B\b|\bG\d{3}\b|\bDS-\d{4}B", "brocade"), (r"\bAFF\b|\bFAS\d", "netapp"),
    (r"\bCL\d{4}\b|\bKN\d{4}|\bCS\d{4}", "aten"))]


def vendor_of(maker="", model=""):
    """제조사·모델 → VENDORS 키 ('' = 모름)"""
    for rx, k in VENDOR_MAKER:
        if maker and rx.search(str(maker)):
            return k
    for rx, k in VENDOR_MODEL:
        if model and rx.search(str(model)):
            return k
    return ""


def read_rack(wb):
    """'랙 실장' 시트 → [{no, u, size_text, pdu_text, devs: [{top, size, product, host, w, lan, pip, vip, priv, kind}]}], 요약표"""
    if RACK_SHEET not in wb.sheetnames:
        return [], []
    ws = wb[RACK_SHEET]
    racks, sums, cur = [], {}, None
    for row in ws.iter_rows(values_only=True):
        tag = str(row[0] or "").strip()
        if tag == "RACK":
            cur = {"no": len(racks) + 1, "u": int(row[2] or 42), "size_text": str(row[4] or ""), "pdu_text": "", "devs": []}
            racks.append(cur)
        elif tag == "SPEC" and cur:
            cur["pdu_text"] = str(row[4] or "")
        elif tag == "DEV" and cur:
            cur["devs"].append({"top": int(row[1]), "size": int(row[2] or 1), "product": str(row[3] or ""),
                                "host": str(row[4] or ""), "w": row[5], "lan": row[6], "pip": row[7], "vip": row[8],
                                "priv": row[9], "kind": str(row[10] or "server"),
                                "model": str(row[11] or "") if len(row) > 11 else "",
                                "vms": [v for v in str(row[12] or "").split("\n") if v.strip()] if len(row) > 12 else [],
                                "ord": int(row[13]) if len(row) > 13 and row[13] is not None else 0,
                                "existing": len(row) > 14 and str(row[14] or "").strip() == "기존",
                                "maker": str(row[15] or "") if len(row) > 15 else ""})
        elif tag in ("SUMROW", "SUMTOTAL"):
            sums.setdefault(str(row[1]), {"rows": [], "total": None, "unit": str(row[6] or "")})
            if tag == "SUMROW":
                sums[str(row[1])]["rows"].append((str(row[2] or ""), row[3], row[4], row[5]))
            else:
                sums[str(row[1])]["total"] = row[5]
    return racks, list(sums.items())


def _rgb(hexstr):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(hexstr)


def _cell(cell, text, size=6, bold=False, fill=None, color="000000"):
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN
    from pptx.enum.text import MSO_ANCHOR
    cell.text = "" if text is None else str(text)
    cell.margin_left = cell.margin_right = cell.margin_top = cell.margin_bottom = 0
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    for p in cell.text_frame.paragraphs:
        p.alignment = PP_ALIGN.CENTER
        p.font.size = Pt(size)          # 빈 칸도 글자 크기를 줄여야 줄 높이가 커지지 않음
        p.space_before = p.space_after = 0
        for r in p.runs:
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = _rgb(color)
    if fill:
        cell.fill.solid()
        cell.fill.fore_color.rgb = _rgb(fill)
    else:
        cell.fill.background()
    _borders(cell)


def _borders(cell, color="A6A6A6", width=6350):
    """칸 테두리를 모두 같은 얇은 선으로 (표 스타일의 굵은 선·없는 선이 섞이지 않게)"""
    from lxml import etree
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        for old in tcPr.findall(qn(tag)):
            tcPr.remove(old)
    for i, tag in enumerate(("a:lnL", "a:lnR", "a:lnT", "a:lnB")):
        ln = etree.SubElement(tcPr, qn(tag), w=str(width), cap="flat", cmpd="sng", algn="ctr")
        fill = etree.SubElement(ln, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:srgbClr"), val=color)
        etree.SubElement(ln, qn("a:prstDash"), val="solid")
        tcPr.remove(ln)
        tcPr.insert(i, ln)   # 테두리는 채우기보다 앞에 와야 함 (스키마 순서)


def _table(slide, rows, cols, x, y, w, h, col_w=None):
    shp = slide.shapes.add_table(rows, cols, x, y, w, h)
    tbl = shp.table
    tbl.first_row = False
    tbl.horz_banding = False
    if col_w:
        tot = sum(col_w)
        for i, cw in enumerate(col_w):
            tbl.columns[i].width = int(w * cw / tot)
    for r in tbl.rows:
        r.height = int(h / rows)
    # 표 스타일 없이 얇은 테두리만: 기본 스타일 대신 'No Style, Table Grid'
    tbl._tbl.tblPr.find(qn("a:tableStyleId")).text = "{5940675A-B579-460E-94D1-54222C63F5DA}"
    return tbl


THIN, THICK = (0.5, "A6A6A6"), (1.5, "404040")   # 표 안쪽 선 / 바깥·머리글 아래 선 (pt, 색)


def _edges(cell, l, r, t, b):
    """칸 테두리를 직접 지정 (None = 선 없음). 표 스타일마다 굵기가 제각각인 것을 막는다"""
    from pptx.oxml.xmlchemy import OxmlElement
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        for old in tcPr.findall(qn(tag)):
            tcPr.remove(old)
    for i, (tag, spec) in enumerate((("a:lnL", l), ("a:lnR", r), ("a:lnT", t), ("a:lnB", b))):
        ln = OxmlElement(tag)
        if spec is None:
            ln.set("w", "0")
            ln.append(OxmlElement("a:noFill"))
        else:
            ln.set("w", str(int(spec[0] * 12700)))
            fill = OxmlElement("a:solidFill")
            clr = OxmlElement("a:srgbClr")
            clr.set("val", spec[1])
            fill.append(clr)
            ln.append(fill)
        tcPr.insert(i, ln)   # 선(lnL~lnB)은 채우기보다 앞에 와야 함


def _grid(tbl, body_last, total_free=False, total_line=False):
    """바깥·머리글 아래는 굵게, 안쪽은 얇게. total_free: 마지막 줄(합계)은 칸 없이 글만,
    total_line: 마지막 줄 위를 굵게 (요약표 '총 합계')"""
    rows, cols = len(tbl.rows), len(tbl.columns)
    for r in range(rows):
        for c in range(cols):
            if total_free and r == rows - 1:
                _edges(tbl.cell(r, c), None, None, THICK, None)
                continue
            cell = tbl.cell(r, c)
            # 병합 칸은 끝 줄·끝 칸 기준으로 (첫 칸 선이 병합 범위 전체에 쓰여 바깥 굵은 선이 끊겨 보이던 것)
            r2 = r + cell.span_height - 1 if cell.is_merge_origin else r
            c2 = c + cell.span_width - 1 if cell.is_merge_origin else c
            _edges(cell, THICK if c == 0 else THIN, THICK if c2 == cols - 1 else THIN,
                   THICK if r == 0 or (total_line and r == rows - 1) else THIN,
                   THICK if r2 in (0, body_last) else THIN)


def _rack_target(prs, no):
    """그릴 쪽: 템플릿의 n번째 '실장도' 쪽(제목만 남기고 비움), 없으면 새 쪽"""
    found = [sl for sl in prs.slides if any(sh.has_text_frame and RACK_TITLE.search(sh.text_frame.text) for sh in sl.shapes)]
    if no <= len(found):
        sl = found[no - 1]
        title = sl.shapes.title
        for sh in list(sl.shapes):
            if title is not None and sh.shape_id == title.shape_id:
                continue
            if sh.has_text_frame and RACK_TITLE.search(sh.text_frame.text) and sh.top < prs.slide_height * 0.2:
                continue   # 제목 글상자
            sh._element.getparent().remove(sh._element)
        return sl, False
    base = next((sl for sl in prs.slides for sh in sl.shapes if sh.has_table and _hdr(sh.table) == ["구분", "구성"]), None)
    layout = base.slide_layout if base is not None else prs.slide_layouts[min(5, len(prs.slide_layouts) - 1)]
    sl = prs.slides.add_slide(layout)
    for ph in list(sl.placeholders):
        if ph.placeholder_format.type not in (1, 3):   # 제목(TITLE·CENTER_TITLE)만 남김
            ph._element.getparent().remove(ph._element)
    return sl, True


QTY_TITLE = re.compile(r"수량\s*산정\s*근거")
QTY_EOS_DUP = re.compile(r"^\s*※[^\n]*EOS\s*,?\s*EOSL[^\n]*미정\s*$")


def _qty_lines(wb, sh, cpu_db, task):
    """수량 산정 근거 글: (머리글, [(이름, 합계, [(역할, 수)])], 모델 목록). 신규 서버만"""
    servers = [o for o in hw_items(sh, cpu_db, group=False) if o.get("kind") == "server" and o.get("origin") != "기존"]
    if not servers:
        return None
    products = {}
    if PROJECT_SHEET in wb.sheetnames:
        ws = wb[PROJECT_SHEET]
        for r in range(3, ws.max_row + 1):
            nm, pd = str(ws.cell(r, 2).value or "").strip(), str(ws.cell(r, 3).value or "").strip()
            if nm:
                products[nm] = pd
    projects = read_projects(wb)
    names = projects[1] if projects else []
    groups, order = {}, []
    for o in servers:
        g = o.get("project") if names and o.get("project") in names else ""
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(o)
    if names:
        order.sort(key=lambda g: names.index(g) if g in names else len(names))
        # 과제 이름의 공통 앞부분(예: 'AMADEUS_')은 빼고 짧게 (AMADEUS_가상화 → 가상화)
        pre = os.path.commonprefix([g for g in order if g])
        pre = pre[:max(pre.rfind("_"), pre.rfind(" "), pre.rfind("-")) + 1] if pre else ""
        short = {g: (g[len(pre):] or g) if g else task for g in order}
        head = "+ ".join((products.get(g) or short[g]).replace("_", " ") for g in order)
    else:
        short = {"": "서버"}
        head = task
    rows = []
    for g in order:
        roles, ro = {}, []
        for o in groups[g]:
            rk = _role_key(o["host"])
            base = rk[0].rstrip("-_ ") if rk else o["host"]
            if base not in roles:
                roles[base] = 0
                ro.append(base)
            roles[base] += int(o["qty"] or 0)
        label = f"{short[g]} 서버" if g else "서버"
        rows.append((label, sum(roles.values()), [(b, roles[b]) for b in ro]))
    models = []
    for o in servers:
        if o["model"] and o["model"] not in models:
            models.append(o["model"])
    return head, rows, models


STO_TITLE = re.compile(r"^■\s*Storage\s*용량\s*산정\s*근거")
STO_COLS = {"필요용량": "need", "여유율": "margin", "SingleDiskSize(GB)": "size", "NumberofDisks": "count",
            "가용율": "ratio", "usableCapacity": "usable", "압축률": "comp"}
_PLUS = re.compile(r"^=\s*\(?\s*([\d.]+(?:\s*\+\s*[\d.]+)*)\s*\)?\s*$")


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def _plus_parts(v):
    """'=695+7692' 같은 더하기 수식 → [695, 7692]. 숫자면 [숫자]. 그 밖은 None"""
    n = _num(v)
    if n is not None:
        return [n]
    m = _PLUS.match(str(v or ""))
    return [float(x) for x in re.split(r"\s*\+\s*", m.group(1))] if m else None


def _storage_disk_types(sh):
    """구매 사양 스토리지 줄 → {장비명: [(디스크 종류, 크기 GB)]} (리소스 산정 표 줄의 'Disk'/'SSD' 이름용)"""
    out, cur, r, last = {}, None, 3, max(sh.last_row(3), sh.last_row(10))   # 추가 디스크 줄은 C열이 빔
    while r <= last:
        t = str(sh.val(r, 2) or "").strip().upper()
        if t:
            cur = sh.s(r, 3) if ("스토리지" in t or "STORAGE" in t) and "SWITCH" not in t and "스위치" not in t else None
        if cur is not None and str(sh.val(r, 10) or "").strip():
            m = re.match(r"\s*([\d.]+)\s*(TB|GB)?", str(sh.val(r, 10)), re.I)
            if m:
                gb = float(m.group(1)) * (1 if (m.group(2) or "").upper() == "GB" else 1000)   # 단위 없으면 머리글 '디스크(TB)'대로 TB
                out.setdefault(cur, []).append((sh.txt(r, 8).upper(), gb))
        r += 1
    return out


def _disk_word(dtype):
    t = (dtype or "").upper()
    if t.startswith("SSD"):
        return "SSD"
    if t.startswith("NVME"):
        return "NVMe"
    if t.startswith(("FLASH", "DFM")):
        return "Flash"
    return "Disk"


def _cap(gb, tb_digits=2, gb_unit=True):
    """GB 값 → '31.75TB' / '695GB'. 1000GB 이상은 TB(1000 단위, 디스크 크기와 같음)"""
    if gb is None:
        return None
    if gb >= 1000 or not gb_unit:
        v = round(gb / 1000, tb_digits)
        return (f"{v:.{tb_digits}f}".rstrip("0").rstrip(".") if tb_digits else str(int(round(gb / 1000)))) + "TB"
    return f"{gb:.0f}GB"


def _sto_lines(wb, fwb, sh):
    """'수량 산정 근거' 스토리지 줄 (2026-12-11): 리소스 산정 시트 'Storage 용량 산정 근거' 표의 디스크 줄마다
      [(스토리지 이름, 사용 가능 TB, 디스크 이름, 크기, 개수, 가용율%, 최종 필요량, [필요량...], 여유율%)]
    값 모드(wb)에서 비면(ITAM이 만든 엑셀은 수식 계산값이 없음) 수식 모드(fwb)를 직접 계산한다.
    필요량·여유율은 사람이 채우는 노란 칸 → 비어 있으면 None (슬라이드에는 oo)"""
    if RESOURCE_SHEET not in wb.sheetnames:
        return []
    wv = wb[RESOURCE_SHEET]
    wf = fwb[RESOURCE_SHEET] if fwb is not None and RESOURCE_SHEET in fwb.sheetnames else None

    def cell(r, c):
        v = wv.cell(r, c).value
        if v is None and wf is not None:
            v = wf.cell(r, c).value
        return v
    start = next((r for r in range(1, wv.max_row + 1) if STO_TITLE.match(str(wv.cell(r, 2).value or "").strip())), None)
    if start is None:
        return []
    types = _storage_disk_types(sh) if sh is not None else {}
    out, cols, name, r = [], None, "", start + 1
    while r <= wv.max_row:
        b = str(wv.cell(r, 2).value or "").strip()
        if b.startswith("■"):
            break
        if b == "구분":
            cols = {}
            for c in range(2, wv.max_column + 1):
                k = re.sub(r"\s", "", str(wv.cell(r + 1, c).value or ""))
                if k in STO_COLS and STO_COLS[k] not in cols:
                    cols[STO_COLS[k]] = c
            r += 2
            continue
        if not cols or "size" not in cols:
            r += 1
            continue
        d = str(wv.cell(r, 4).value or "").strip()
        if d:
            name = d
        size = _num(cell(r, cols["size"]))
        if size is None:   # 합계 줄·빈 줄
            r += 1
            continue
        cnt = _plus_parts(cell(r, cols["count"])) if "count" in cols else None
        count = sum(cnt) if cnt else None
        ratio = _num(cell(r, cols["ratio"])) if "ratio" in cols else None
        usable = _num(cell(r, cols["usable"])) if "usable" in cols else None
        if ratio is not None and ratio > 1.5:
            ratio /= 100
        if usable is None and ratio is not None and count:
            usable = size * (count - 2) * ratio            # 엑셀 수식과 같음: 크기 × (개수 - 2) × 가용율
        if ratio is None and usable is not None and count:
            ratio = usable / (size * count)                # usable을 직접 넣은 줄: 가용율 = usable ÷ Total
        need = _plus_parts(cell(r, cols["need"])) if "need" in cols else None
        margin = _num(cell(r, cols["margin"])) if "margin" in cols else None
        if margin is not None and margin > 1:
            margin /= 100
        final = sum(need) / (1 - (margin or 0)) if need and (margin or 0) < 1 else None
        dtype = next((t for t, gb in types.get(name, []) if abs(gb - size) < 0.5), "")
        # usable 부족 (2026-12-11): 최종 필요량(플래시는 압축률을 넣었으면 × 압축률 = 예상 사용량) > usable → 모자란 GB
        comp = _num(cell(r, cols["comp"])) if "comp" in cols else None
        if comp is not None and comp > 1.5:
            comp /= 100
        used = final * comp if final is not None and comp else final
        short = used - usable if used is not None and usable is not None and used > usable + 1e-6 else None
        out.append((name, usable, _disk_word(dtype), size, count, ratio, final, need, margin, short))
        r += 1
    return out


QTY_SUM_LINE = re.compile(r"(서버\s*:\s*)(\d+)(\s*ea\s*=\s*)(.+)", re.I)


def fix_qty_totals(prs, log):
    """'- 서버 : 5ea = DB 2ea + MST 2ea + LDR 1ea + Control 1ea'처럼 합계가 더한 값과 다르면 합계를 고친다
    (2026-12-17 강재규: 원본(기존 장비만인 심의건) 글의 합계가 6대인데 5대로 남아 있던 것). 글자 모양(색)은 그대로"""
    for sl in prs.slides:
        for sh in sl.shapes:
            if not sh.has_text_frame:
                continue
            for p in sh.text_frame.paragraphs:
                m = QTY_SUM_LINE.search(p.text)
                if not m:
                    continue
                parts = [int(x) for x in re.findall(r"(\d+)\s*ea", m.group(4), re.I)]
                if len(parts) < 2 or sum(parts) == int(m.group(2)):
                    continue
                at, pos = m.start(2), 0   # 합계 숫자가 든 run 찾기
                for r in p.runs:
                    if pos <= at < pos + len(r.text):
                        k = at - pos
                        end = k + len(m.group(2))
                        if end <= len(r.text):
                            log.append(f"[수정] 수량 산정 근거: 서버 합계 {m.group(2)} → {sum(parts)} (더한 값과 맞춤)")
                            r.text = r.text[:k] + str(sum(parts)) + r.text[end:]
                        break
                    pos += len(r.text)


def summary_content(task, kind):
    """과제 상세 '2. 추진 내용' 첫 줄: 추진 배경의 구매 구분과 맞춤 (2026-12-17 강재규: 배경은 'S/W 신규 도입'인데
    내용은 '1Set Setup'으로 맞지 않던 것). HW 신규 = 1Set Setup, HW 증설 = 1Set (증설), S/W만 = S/W 신규 도입"""
    if not task:
        return ""
    k = (kind or "").strip()
    if not k or k == "HW 신규 납품":
        return f"{task} 1Set Setup"
    if k == "HW 증설":
        return f"{task} 1Set (증설)"
    return f"{task} {k}"   # S/W 신규 도입·S/W 업그레이드·변경 사항 없음·사용자가 고친 글


def fill_qty_basis(prs, wb, sh, cpu_db, log, task="", fwb=None):
    """'수량 산정 근거' 쪽 (자원 현황 HW 다음): 서버 역할별 수량 (2026-12-08) + 스토리지 산정 (2026-12-11)
    fwb: 같은 엑셀을 수식 모드로 연 것 (값 모드에서 비는 수식 칸 계산용, 없어도 됨)"""
    from pptx.util import Pt, Emu
    data = _qty_lines(wb, sh, cpu_db, task)
    sto = _sto_lines(wb, fwb, sh)
    if not data and not sto:
        return
    head, rows, models = data if data else (task, [], [])
    W, H = prs.slide_width, prs.slide_height
    slide, tgt, new = None, None, False
    for sl in prs.slides:
        tgt = next((s for s in sl.shapes if s.has_text_frame and QTY_TITLE.search(s.text_frame.text)), None)
        if tgt is not None:
            slide = sl
            break
    if slide is None:   # 새 쪽: 마지막 '자원 현황' 쪽 뒤에, 같은 레이아웃·제목으로
        anchor = None
        for sl in prs.slides:
            t = sl.shapes.title.text_frame.text if sl.shapes.title is not None else ""
            if "자원 현황" in t or "자원현황" in t:
                anchor = sl
        if anchor is None:   # 템플릿에 자원 현황 쪽이 없으면 넣을 자리를 모름
            log.append("[건너뜀] 수량 산정 근거: 템플릿에 '수량 산정 근거'·'자원 현황' 쪽이 없음")
            return
        base = anchor
        layout = base.slide_layout
        slide = prs.slides.add_slide(layout)
        for ph in list(slide.placeholders):
            if ph.placeholder_format.type not in (1, 3):
                ph._element.getparent().remove(ph._element)
        if slide.shapes.title is not None:
            if base is not None and base.shapes.title is not None:
                slide.shapes.title.text_frame.text = base.shapes.title.text_frame.text
            else:
                slide.shapes.title.text_frame.text = "자원 현황 (HW, NW)"
                slide.shapes.title.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
        if base is not None:   # 자원 현황 쪽 바로 뒤로 옮김
            lst = prs.slides._sldIdLst
            el = lst[-1]
            lst.remove(el)
            lst.insert(list(prs.slides).index(base) + 1, el)
        new = True
        tgt = slide.shapes.add_textbox(int(W * 0.05), int(H * 0.16), int(W * 0.9), int(H * 0.5))
    tf = tgt.text_frame
    tf.clear()
    tf.word_wrap = True
    blue = _rgb("0000FF")

    def para(parts, size, bold=False, first=False, indent=0):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        p.space_before = Pt(2)
        for txt, color in parts:
            r = p.add_run()
            r.text = txt
            r.font.size = Pt(size)
            r.font.bold = bold
            if color is not None:
                r.font.color.rgb = color
        if indent:
            p.level = indent
        return p
    para([(f"■ 수량 산정 근거 ({head})", None)], 18, bold=True, first=True)
    for label, total, roles in rows:
        parts = [(f"  - {label} : ", None), (str(total), blue), ("ea", None)]
        if len(roles) > 1:
            parts.append((" = ", None))
            for i, (b, q) in enumerate(roles):
                parts += [((" + " if i else "") + f"{b} ", None), (str(q), blue), ("ea", None)]
        para(parts, 14)
    # 스토리지 (2026-12-11, 분석실 ADMS27 수정본 양식):
    #   - 스토리지 : 53TB = Disk 6TB * 13ea * 가용율 80% > 최종 필요량 39.69TB(필요량 31.75TB * 여유율 20%)
    #   사용 가능 용량은 빨강, 숫자는 파랑. 필요량이 여러 개(=695+7692)면 '695GB + 7692GB'. 빈 노란 칸은 oo
    red = _rgb("FF0000")
    names = list(dict.fromkeys(n for n, *_ in sto))
    pad = "                    "
    shorts = []
    for i, (nm, usable, word, size, count, ratio, final, need, margin, short) in enumerate(sto):
        first = i == 0 or nm != sto[i - 1][0]
        lead = (f"  - 스토리지{f' ({nm})' if len(names) > 1 else ''} : " if first else pad)
        u = _cap(usable, 0 if usable is not None and usable >= 10000 else 1, gb_unit=False) if usable is not None else "ooTB"
        parts = [(lead, None), (u[:-2], red), (u[-2:] + " = " + word + " ", None)]
        sz = _cap(size, 2, gb_unit=size < 100)   # 디스크 크기는 TB로 (800GB → 0.8TB, 수정본 양식)
        parts += [(sz[:-2], blue), (sz[-2:] + " * ", None), (f"{count:g}" if count else "oo", blue), ("ea * 가용율 ", None),
                  (f"{ratio * 100:.0f}" if ratio is not None else "oo", blue), ("% > 최종 필요량 ", None)]
        fin = _cap(final, 2, gb_unit=False) if final is not None else "ooTB"
        parts += [(fin[:-2], blue), (fin[-2:] + "(필요량 ", None)]
        if short is not None:   # usable 부족: 최종 필요량 숫자를 노란 형광으로 (직접 확인할 곳)
            shorts.append((len(parts) - 2, i))
            shorts[-1] = (shorts[-1], f"{nm} {word} {_cap(size, 2, gb_unit=size < 100)}: 최종 필요량 {fin}"
                          f"{' (압축 후 예상 ' + _cap(usable + short, 2, gb_unit=False) + ')' if final and usable + short != final else ''}"
                          f" > usable {u} (부족 {_cap(short, 2, gb_unit=False)})")
        if need:
            caps = [_cap(n) for n in need] if len(need) == 1 else [f"{n:.0f}GB" for n in need]
            for k, cp in enumerate(caps):
                parts += [(" + " if k else "", None), (cp[:-2], blue), (cp[-2:], None)]
        else:
            parts += [("oo", blue), ("TB", None)]
        parts += [(" * 여유율 ", None), (f"{(margin or 0) * 100:.0f}" if need or margin is not None else "oo", blue), ("%)", None)]
        p_ = para(parts, 14)
        for (k, row), _msg in shorts:
            if row == i:
                _highlight(p_.runs[k])
    para([("", None)], 10)
    if models:
        para([(f"      ※ {' / '.join(models)} : EOS, EOSL 미정", None)], 12)   # 설명 줄은 가는 글씨 (2026-12-10)
    # 템플릿에 따로 있던 '※ 서버 EOS, EOSL 미정' 글상자는 위 줄과 같은 내용이라 겹쳐 보였다 → 지움 (2026-12-10)
    #   녹색 검토 메모('EOS, EOSL 계획 표기')처럼 ※로 시작하지 않는 글상자는 그대로
    for sh in list(slide.shapes):
        if sh is tgt or sh.shape_id == tgt.shape_id or not sh.has_text_frame:
            continue
        if QTY_EOS_DUP.match(sh.text_frame.text):
            sh._element.getparent().remove(sh._element)
            log.append("[정리] 수량 산정 근거: 같은 내용의 'EOS, EOSL 미정' 글상자를 지움")
    idx = list(prs.slides).index(slide) + 1
    for _, msg in shorts:
        log.append(f"[확인] 스토리지 usable 부족 → {msg}. 디스크 수량·필요량을 확인해 주세요 (슬라이드 노란 표시)")
    empty = sum(1 for x in sto if not x[7])
    log.append(f"[완료] 수량 산정 근거: 서버 {sum(t for _, t, _ in rows)}대"
               + (f" · 스토리지 {len(sto)}줄" + (f" (필요량 빈 줄 {empty}개는 oo)" if empty else "") if sto else "")
               + f" → 슬라이드 {idx}" + (" (새 쪽)" if new else ""))


LANIP_TITLE = re.compile(r"LAN\s*/\s*IP\s*필요")


def _lanip_target(prs):
    """'LAN/IP 필요 사항' 쪽(제목만 남기고 비움), 없으면 새 쪽 (맨 뒤 = 랙 실장도 다음)"""
    H = prs.slide_height
    for sl in prs.slides:
        if any(sh.has_text_frame and LANIP_TITLE.search(sh.text_frame.text) and sh.top < H * 0.2 for sh in sl.shapes):
            title = sl.shapes.title
            for sh in list(sl.shapes):
                if title is not None and sh.shape_id == title.shape_id:
                    continue
                if sh.has_text_frame and LANIP_TITLE.search(sh.text_frame.text) and sh.top < H * 0.2:
                    continue
                if sh.has_text_frame and sh.text_frame.text.strip().startswith("■") and not sh.has_table:
                    continue   # 템플릿 소제목(예: ■ 삼성 Infra 신청 정보)은 그대로
                sh._element.getparent().remove(sh._element)
            return sl, False
    sl, _ = _rack_target(prs, 10 ** 6)
    return sl, True


def _set_title(slide, title, new, pattern, H):
    """제목 글을 이 심의건 업무명으로 (템플릿 견본 쪽의 'AEGIS' 같은 예시 업무명이 남지 않게, 2026-12-08). 글꼴은 첫 글자 서식 유지"""
    from pptx.util import Pt
    tgt = slide.shapes.title
    if tgt is None:
        tgt = next((sh for sh in slide.shapes if sh.has_text_frame and pattern.search(sh.text_frame.text) and sh.top < H * 0.2), None)
    if tgt is None:
        return
    p = tgt.text_frame.paragraphs[0]
    runs = p.runs
    if runs:
        runs[0].text = title
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
        for extra in tgt.text_frame.paragraphs[1:]:
            extra._p.getparent().remove(extra._p)
    else:
        tgt.text_frame.text = title
    if new:
        tgt.text_frame.paragraphs[0].runs[0].font.size = Pt(20)


# ── DBMS 구성 쪽 (2026-12-15, ITAM 구성도 편집 'DBMS 구성' 탭) ──────────────────────────────
# 'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽: 왼쪽 구성 종류 체크·활용 목적 상세 표, 오른쪽 Architecture 그림·아래 글.
# 템플릿에 그 쪽이 있으면 제목 띠만 남기고 내용을 새로 그림(서버 그림은 템플릿 그림을 다시 씀), 없으면 새 쪽을 '과제 개요' 뒤에.
DBMS_SHEET = "DBMS 구성"
DBMS_MARK = re.compile(r"DBMS\s*구성\s*종류|DBMS\s*Architecture", re.I)
DBMS_KINDS = ("신규", "변경(증설)", "변경(교체)")
DBMS_NOTE = ("※ OLTP : 정확하고 빠른 응답 속도 (< 0.1초) 데이터 처리가 중점  (입력, 수정, 삭제 빈번).  "
             "OLAP : 대용량 데이터 처리 및 추출이 중점 (제한적 입력, 수정)")
DBMS_DONE = re.compile(r"^\[완료\] DBMS 구성: 슬라이드 (\d+)")


def read_dbms(wb):
    """[{title, n, kind, users, rto, ..., arch, async, ...}] 또는 None"""
    if DBMS_SHEET not in wb.sheetnames:
        return None
    try:
        return json.loads(wb[DBMS_SHEET]["A1"].value or "[]") or None
    except (TypeError, ValueError):
        return None


def _dbms_slides(prs):
    return [sl for sl in prs.slides if any(sh.has_text_frame and DBMS_MARK.search(sh.text_frame.text) for sh in sl.shapes)]


def _move_slide(prs, slide, index):
    lst = prs.slides._sldIdLst
    el = next(e for e, sl in zip(list(lst), prs.slides) if sl is slide)
    lst.remove(el)
    lst.insert(index, el)


def _dbms_target(prs, no):
    """(쪽, 내용 시작 높이, 서버 그림 요소 또는 None, 새 쪽인지). no = 0부터"""
    H = prs.slide_height
    found = _dbms_slides(prs)
    if no < len(found):
        sl, new = found[no], False
    elif found:
        sl, new = duplicate_slide(prs, found[-1], list(prs.slides).index(found[-1])), False
    else:
        base = next((x for x in prs.slides if x.shapes.title is not None), None)
        layout = base.slide_layout if base is not None else prs.slide_layouts[min(5, len(prs.slide_layouts) - 1)]
        sl = prs.slides.add_slide(layout)
        for ph in list(sl.placeholders):   # 제목 띠는 직접 그림
            ph._element.getparent().remove(ph._element)
        heads = [i for i, x in enumerate(prs.slides) if x is not sl and any(
            sh.has_text_frame and re.search(r"과제\s*개요", sh.text_frame.text) and (sh.top or 0) < H * 0.2 for sh in x.shapes)]
        _move_slide(prs, sl, heads[-1] + 1 if heads else 0)   # '과제 개요' 쪽 뒤, 없으면 맨 앞
        return sl, int(H * 0.15), None, True
    marks = [sh for sh in sl.shapes if sh.has_text_frame and DBMS_MARK.search(sh.text_frame.text)]
    top = min((sh.top for sh in marks if sh.top is not None), default=int(H * 0.13))
    pic = None
    for sh in list(sl.shapes):
        ph = sh.placeholder_format.type if sh.is_placeholder else None
        if ph in (13, 15, 16):   # 쪽 번호·바닥글·날짜
            continue
        if (sh.top or 0) + (sh.height or 0) <= top + Emu(20000) and (sh.top or 0) < top:
            continue   # 제목 띠
        if pic is None and sh.shape_type == 13 and (sh.left or 0) > prs.slide_width * 0.45:
            pic = deepcopy(sh._element)   # 템플릿의 서버 그림
        sh._element.getparent().remove(sh._element)
    return sl, top, pic, new


def _tbox(slide, x, y, w, h, lines, size=12, bold=False, color="000000", align=None, anchor=None):
    """글상자. lines: 글 또는 [(글, {bold, color, size})...] 문단 목록"""
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    tb = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Emu(36000)
    tf.margin_top = tf.margin_bottom = Emu(18000)
    if anchor:
        tf.vertical_anchor = {"middle": MSO_ANCHOR.MIDDLE, "top": MSO_ANCHOR.TOP}[anchor]
    paras = lines if isinstance(lines, list) else [[(str(lines), {})]]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        if align:
            p.alignment = {"center": PP_ALIGN.CENTER, "left": PP_ALIGN.LEFT}[align]
        for txt, st in (para if isinstance(para, list) else [(para, {})]):
            r = p.add_run()
            r.text = txt
            r.font.size = Pt(st.get("size", size))
            r.font.bold = st.get("bold", bold)
            r.font.color.rgb = _rgb(st.get("color", color))
    return tb


def _box_shape(slide, kind, x, y, w, h, fill=None, line="808080", text="", size=11, color="FFFFFF", bold=True, lw=1.0):
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    sp = slide.shapes.add_shape(kind, int(x), int(y), int(w), int(h))
    if fill:
        sp.fill.solid()
        sp.fill.fore_color.rgb = _rgb(fill)
    else:
        sp.fill.background()
    if line:
        sp.line.color.rgb = _rgb(line)
        sp.line.width = Pt(lw)
    else:
        sp.line.fill.background()
    sp.shadow.inherit = False
    tf = sp.text_frame
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(18000)
    for i, t in enumerate(str(text).split("\n") if text else []):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = t
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = _rgb(color)
    return sp


def _link(slide, x1, y1, x2, y2, color="1F6E8C", w=1.25, arrows=False):
    from pptx.util import Pt
    from pptx.enum.shapes import MSO_CONNECTOR
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, int(x1), int(y1), int(x2), int(y2))
    c.line.color.rgb = _rgb(color)
    c.line.width = Pt(w)
    if arrows:
        from pptx.oxml.xmlchemy import OxmlElement
        ln = c.line._get_or_add_ln()
        for tag in ("a:headEnd", "a:tailEnd"):
            e = OxmlElement(tag)
            e.set("type", "triangle")
            ln.append(e)
    return c


def _dbms_server(slide, pic, cx, top, w, h, label, lw=None, host=""):
    """서버 그림 (템플릿 그림이 있으면 복사, 없으면 서버 모양 상자) + 아래 노란 라벨. 라벨 아래 끝 y
    lw: 라벨 폭 (서버가 많으면 칸에 맞게 줄임, 2026-12-16)"""
    if pic is not None:
        el = deepcopy(pic)
        _reid(el, _id_gen(slide))
        slide.shapes._spTree.append(el)
        _set_xy(el, int(cx - w / 2), int(top), int(w), int(h))
    else:
        _box_shape(slide, 1, cx - w / 2, top, w, h, fill="EDEDED", line="7F7F7F", lw=1)
        for k in range(3):   # 앞면 칸 줄
            y = top + h * (0.14 + 0.1 * k)
            _link(slide, cx - w * 0.32, y, cx + w * 0.32, y, color="8C8C8C", w=1)
        _box_shape(slide, 9, cx - w * 0.07, top + h * 0.5, w * 0.14, w * 0.14, fill="70AD47", line=None)   # 9 = 원 (전원)
    lw, lh = lw or max(w * 3.2, 1100000), max(h * 0.24, 230000)   # 서버가 많아 그림이 작아도 라벨 글이 잘리지 않게
    ly = top + h * 0.7
    _box_shape(slide, 1, cx - lw / 2, ly, lw, lh, fill="FFC000", line="F2B800", text=label, size=10)
    if host:   # 호스트명: 라벨 아래 (2026-12-17 강재규)
        _tbox(slide, cx - lw / 2, ly + lh, lw, lh * 0.9, host, size=9, bold=True, align="center")
        return ly + lh * 1.9
    return ly + lh


def _dbms_storage(slide, cx, top, w, h, label, fill="A6A6A6"):
    _box_shape(slide, 13, cx - w / 2, top, w, h, fill=fill, line="8C8C8C", text=label or "Storage", size=12)   # 13 = 원통


def _dbms_lines(v):
    """오른쪽 아래 글 문단"""
    out = []
    for label, key in (("OS", "os"), ("DBMS", "dbtype"), ("서버", "server"), ("스토리지", "storage"), ("백업", "backup")):
        val = str(v.get(key) or "").strip()
        parts = [x for x in val.split("\n") if x.strip()] or ["-"]
        out.append([(f"–  {label} : {parts[0]}", {})])
        out += [[(f"      {x}", {})] for x in parts[1:]]
    return out


def fill_dbms(prs, pages, log, task=""):
    from pptx.util import Pt
    W, H = prs.slide_width, prs.slide_height
    for no, v in enumerate(pages):
        slide, top, pic, new = _dbms_target(prs, no)
        if new:   # 제목 띠 (템플릿에 쪽이 없을 때)
            _box_shape(slide, 1, 0, 0, W, H * 0.11, fill="1A2B9C", line=None,
                       text="", size=28)
            _tbox(slide, W * 0.03, H * 0.015, W * 0.9, H * 0.09,
                  [[("Ⅰ. 과제 개요 ", {"size": 30}), ("–  3. DBMS 구성", {"size": 22})]], bold=True, color="FFFFFF", anchor="middle")
        B = H * 0.955
        x0, lw = W * 0.025, W * 0.455
        x1, rw = W * 0.495, W * 0.48
        name = v.get("title") or task
        # 왼쪽: 구성 종류
        _tbox(slide, x0, top, lw, H * 0.055, f"■ DBMS 구성 종류{f' ({name})' if name else ''}", size=16, bold=True)
        _box_shape(slide, 1, x0, top + H * 0.058, lw, H * 0.068, fill=None, line="A6A6A6", lw=0.75)
        runs = []
        for k in DBMS_KINDS:
            on = v.get("kind") == k
            runs += [("☑" if on else "☐", {"color": "FF0000" if on else "000000", "size": 17}), (f" {k}       ", {})]
        _tbox(slide, x0 + W * 0.01, top + H * 0.062, lw - W * 0.02, H * 0.06, [runs], size=15, bold=True, anchor="middle")
        # 왼쪽: 활용 목적 상세 표
        ty = top + H * 0.14
        _tbox(slide, x0, ty, lw, H * 0.05, "■ DBMS 활용 목적 상세", size=16, bold=True)
        dr = str(v.get("dr") or "").strip()
        backup = f"{v.get('backup') or '-'} / " + ("DR 구성 없음" if dr in ("", "없음") else f"DR : {dr}")
        rows = [("분류", "상세 작성 항목", "구성 근거"),
                ("DB\nUser\n항목", "-1일 사용자수/동시접속 사용자수", v.get("users")),
                ("", "-시스템 등급/장애허용 시간(RTO)", v.get("rto")),
                ("", "-주 사용 시간대", v.get("hours")),
                ("Data", "- 1일 발생량 / 보관주기", v.get("daily")),
                ("", "- 총 필요 Storage 용량", v.get("total")),
                ("", "-트랜잭션 특성", v.get("trans")),
                ("", "-Source 데이터", v.get("source")),
                ("DBMS\n서버", "-서비스 가동 형태", v.get("mode")),
                ("", "-DB 종류 및 버전", v.get("dbtype")),
                ("", "-DB 백업/DR 구성 여부", backup)]
        th = B - H * 0.04 - (ty + H * 0.055)
        tbl = _table(slide, len(rows), 3, int(x0), int(ty + H * 0.055), int(lw), int(th), col_w=[1.0, 3.2, 3.8])
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                cell = tbl.cell(r, c)
                head = r == 0
                _cell(cell, val or "", size=12 if head else 10.5, bold=head or c == 0,
                      fill="F2F2F2" if head else ("FFFF00" if c == 2 and not str(val or "").strip() else None))
                if c in (1, 2) and not head:
                    from pptx.enum.text import PP_ALIGN
                    for p in cell.text_frame.paragraphs:
                        p.alignment = PP_ALIGN.LEFT
                    cell.margin_left = Emu(72000)
        for a, b in ((1, 3), (4, 7), (8, 10)):
            tbl.cell(a, 0).merge(tbl.cell(b, 0))
        _tbox(slide, x0, B - H * 0.035, W * 0.8, H * 0.03, DBMS_NOTE, size=8)
        # 오른쪽: Architecture
        _tbox(slide, x1, top, rw, H * 0.055, "■ DBMS Architecture", size=16, bold=True)
        fy, fh = top + H * 0.058, B - H * 0.04 - (top + H * 0.058)
        _box_shape(slide, 1, x1, fy, rw, fh, fill=None, line="A6A6A6", lw=0.75)
        _tbox(slide, x1, fy + H * 0.015, rw, H * 0.045, v.get("caption") or "", size=13, align="center")
        text_h = H * 0.22
        ay, ab = fy + H * 0.07, fy + fh - text_h - H * 0.02   # 그림 칸
        cx = x1 + rw / 2
        sw, sh_ = W * 0.045, H * 0.12
        arch, label = v.get("arch") or "das", v.get("server_label") or "DBMS"
        sto = v.get("storage_label") or ""
        sto_w, sto_h = rw * 0.28, (ab - ay) * 0.22
        sto_y = ab - sto_h
        # 서버별 라벨 (2026-12-16 강재규: 서버 4대를 골라도 2대만 그려지던 것 → 고른 대수만큼, 대마다 DB 이름)
        nodes = [str(x) for x in (v.get("nodes") or []) if str(x).strip()] or [label] * (1 if arch == "single" else 2)
        hosts = [str(x) for x in (v.get("hosts") or [])]
        host_of = lambda i: hosts[i] if i < len(hosts) else ""   # noqa: E731
        if arch == "single":
            _dbms_server(slide, pic, cx, ay + (ab - ay) * 0.2, sw * 1.2, sh_ * 1.2, nodes[0], host=host_of(0))
        else:
            k = max(2, min(len(nodes), 8))
            nodes = (nodes + [nodes[-1]] * k)[:k]
            slot = rw * 0.92 / k
            xs = [x1 + rw * 0.04 + slot * (i + 0.5) for i in range(k)]
            swk = sw if k <= 3 else min(sw, slot * 0.55)
            shk = sh_ * swk / sw
            lab_w = min(max(swk * 3.2, 1100000), slot * 0.92)
            bottoms = [_dbms_server(slide, pic, x, ay, swk, shk, nodes[i], lw=lab_w, host=host_of(i)) for i, x in enumerate(xs)]
            lx, rx = xs[0], xs[-1]
            if arch == "san":
                if k == 2:   # 2대면 서버 사이 이중화 화살표
                    _link(slide, lx + swk * 0.6, ay + shk * 0.35, rx - swk * 0.6, ay + shk * 0.35, color="1F3864", w=1.75, arrows=True)
                swy = ay + (ab - ay) * 0.45
                sws = [x1 + rw * 0.33, x1 + rw * 0.62]
                sbw, sbh = rw * 0.13, H * 0.05   # (2026-12-17) SAN 스위치 상자 작게
                for x in sws:
                    _box_shape(slide, 5, x - sbw / 2, swy, sbw, sbh, fill="595959", line="404040", text="SAN Switch", size=9)
                for i, sx in enumerate(xs):   # 서버마다 두 스위치로 교차
                    for x in sws:
                        _link(slide, sx, bottoms[i], x, swy, color="5B9BD5", w=0.75)
                if sto:
                    for x in sws:
                        _link(slide, x, swy + sbh, cx, sto_y + sto_h * 0.15, color="5B9BD5", w=0.75)
            else:
                if k == 2:
                    _box_shape(slide, 37, cx - rw * 0.12, ay + sh_ * 0.05, rw * 0.24, sh_ * 0.42, fill="FFFFFF", line="000000",
                               text="HA", size=12, color="000000", lw=1.5)   # 37 = 좌우 화살표
                if sto:
                    for i, x in enumerate(xs):
                        _link(slide, x, bottoms[i], cx, sto_y + sto_h * 0.15)
            if sto:
                scx = cx - (rw * 0.12 if v.get("async") else 0)
                _dbms_storage(slide, scx, sto_y, sto_w, sto_h, sto)
                if v.get("async"):
                    dx = x1 + rw * 0.84
                    _link(slide, scx + sto_w / 2, sto_y + sto_h / 2, dx - sto_w * 0.4, sto_y + sto_h / 2, color="5B9BD5", w=0.75)
                    mid = (scx + sto_w / 2 + dx - sto_w * 0.4) / 2
                    _tbox(slide, mid - rw * 0.08, sto_y + sto_h / 2 - H * 0.045, rw * 0.16, H * 0.035, "A Sync", size=11, align="center")
                    _dbms_storage(slide, dx, sto_y, sto_w * 0.8, sto_h, v.get("dr_name") or "DR Storage", fill="BFBFBF")
        lines = _dbms_lines(v)
        tb = _tbox(slide, x1 + rw * 0.07, fy + fh - text_h - H * 0.01, rw * 0.86, text_h, lines, size=13)
        if len(lines) > 6:
            for p in tb.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(11)
        log.append(f"[완료] DBMS 구성: 슬라이드 {list(prs.slides).index(slide) + 1}"
                   + (f" ({name})" if len(pages) > 1 else "") + (" (새 쪽)" if new else ""))
    # 남는 템플릿 DBMS 쪽은 지움 (과제가 줄어든 경우)
    for sl in _dbms_slides(prs)[len(pages):]:
        delete_slide(prs, sl)


def fill_lanip(prs, wb, log, task=""):
    """[별첨] LAN/IP 필요 사항: '랙 실장' 시트 값(LAN·P.IP·V.IP·Private)을 제품·호스트·VM별 표로 (2026-12-08)"""
    from pptx.util import Pt
    racks, _ = read_rack(wb)
    # 기존 장비도 포함해 기존 + 신규를 함께 합계 (2026-12-10)
    devs = sorted((d for rk in racks for d in rk["devs"]), key=lambda d: d["ord"])
    if not devs:
        return
    n0 = lambda v: int(v or 0)  # noqa: E731
    servers = [d for d in devs if d["kind"] in ("server", "gpu", "ctr")]
    etc = [d for d in devs if d not in servers and any(n0(d[k]) for k in ("lan", "pip", "vip", "priv"))]
    groups, order = {}, []
    for d in servers:
        # 랙 실장도 Product 칸은 CTR 등에서 비어 있음 → 앞 서버의 제품(없으면 업무명)으로
        p = d["product"] or (order[-1] if order else "") or task or "서버"
        if p not in groups:
            groups[p] = []
            order.append(p)
        groups[p].append(d)
    # 줄 만들기: (종류, 값...) — 종류 host(VM 없음)·vm(호스트의 VM 한 줄)·sub(제품 합계)·etc·etcsub·total
    rows = []
    for p in order:
        start = len(rows)
        for d in groups[p]:
            vms = d["vms"]
            if not vms:
                rows.append(("host", p, d, None, n0(d["vip"])))
                continue
            vip = n0(d["vip"])
            per = [1 if i < vip else 0 for i in range(len(vms))]   # VM마다 1개, 남는 V.IP는 첫 VM에
            if vip > len(vms):
                per[0] += vip - len(vms)
            for i, vm in enumerate(vms):
                rows.append(("vm", p, d, (vm, i, len(vms)), per[i]))
        rows.append(("sub", p, groups[p], start, None))
    if etc:
        start = len(rows)
        for d in etc:
            rows.append(("etc", "ETC", d, None, n0(d["vip"])))
        rows.append(("etcsub", "ETC", etc, start, None))
    rows.append(("total", None, servers + etc, None, None))

    slide, new = _lanip_target(prs)
    W, H = prs.slide_width, prs.slide_height
    title = f"[별첨] {task} LAN/IP 필요 사항".replace("  ", " ")
    _set_title(slide, title, new, LANIP_TITLE, H)
    if not any(sh.has_text_frame and sh.text_frame.text.strip().startswith("■") for sh in slide.shapes):
        # 다른 별첨 쪽 소제목(■ 非표준 장비 사용 사유)과 같은 자리·모양: 왼쪽 정렬, 16pt 굵게 (2026-12-10)
        #   예전에는 크기 자동 맞춤·줄바꿈 없음 글상자라 글자가 넓은 상자 가운데로 몰려 보였다
        from pptx.enum.text import PP_ALIGN, MSO_AUTO_SIZE
        sub = slide.shapes.add_textbox(int(W * 0.048), int(H * 0.1325), int(W * 0.5), int(H * 0.042))
        tf = sub.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.text = "■ Infra 신청 정보"
        tf.paragraphs[0].alignment = PP_ALIGN.LEFT
        tf.paragraphs[0].runs[0].font.size = Pt(16)
        tf.paragraphs[0].runs[0].font.bold = True
    n = len(rows) + 1
    top, avail = int(H * 0.2), int(H * 0.77)
    row_h = min(int(H * 0.034), avail // n)
    size = 9 if row_h >= H * 0.03 else max(6, 9 * row_h / (H * 0.03))
    tbl = _table(slide, n, 7, int(W * 0.06), top, int(W * 0.6), row_h * n, [12, 12, 12, 6, 6, 6, 6])
    for c, h in enumerate(("제품", "HOST NAME", "VM", "PUBLIC LAN", "PUBLIC IP", "Virtual IP", "MIRERO")):
        _cell(tbl.cell(0, c), h, size=size, bold=True, fill="2F5597", color="FFFFFF")
    for r in range(1, n):
        for c in range(7):
            _cell(tbl.cell(r, c), "", size=size)
    dash = lambda v: v if n0(v) else "-"  # noqa: E731
    tot = {k: 0 for k in ("lan", "pip", "vip", "priv")}
    green, yellow = "E2EFDA", "FFFF00"
    i = 0
    while i < len(rows):
        kind, p, d, extra, vip = rows[i]
        r = i + 1
        if kind == "host":
            tbl.cell(r, 1).merge(tbl.cell(r, 2))
            _cell(tbl.cell(r, 1), d["host"], size=size)
            for c, v in ((3, d["lan"]), (4, d["pip"]), (5, vip), (6, d["priv"])):
                _cell(tbl.cell(r, c), dash(v), size=size)
            i += 1
        elif kind == "vm":
            k = extra[2]
            if k > 1:
                for c in (1, 3, 4, 6):
                    tbl.cell(r, c).merge(tbl.cell(r + k - 1, c))
            _cell(tbl.cell(r, 1), d["host"], size=size)
            for c, v in ((3, d["lan"]), (4, d["pip"]), (6, d["priv"])):
                _cell(tbl.cell(r, c), dash(v), size=size)
            for j in range(k):
                _, _, _, (vm, _, _), v = rows[i + j]
                _cell(tbl.cell(r + j, 2), vm, size=size)
                _cell(tbl.cell(r + j, 5), dash(v), size=size)
            i += k
        elif kind == "etc":
            _cell(tbl.cell(r, 1), d["host"], size=size)
            _cell(tbl.cell(r, 2), "-", size=size)
            for c, v in ((3, d["lan"]), (4, d["pip"]), (5, vip), (6, d["priv"])):
                _cell(tbl.cell(r, c), dash(v), size=size)
            i += 1
        elif kind in ("sub", "etcsub"):
            items = d
            s = {k: sum(n0(x[k]) for x in items) for k in tot}
            if kind == "sub":
                for k in tot:
                    tot[k] += s[k]
            else:
                for k in tot:
                    tot[k] += s[k]
            start = extra + 1
            if r - 1 > start:
                tbl.cell(start, 0).merge(tbl.cell(r - 1, 0))
            _cell(tbl.cell(start, 0), p, size=size)
            _cell(tbl.cell(r, 0), "", size=size, fill=green)
            _cell(tbl.cell(r, 1), f"{p} 합계" if kind == "sub" else "기타 합계", size=size, fill=green)
            _cell(tbl.cell(r, 2), "", size=size, fill=green)
            for c, k in zip(range(3, 7), ("lan", "pip", "vip", "priv")):
                _cell(tbl.cell(r, c), s[k], size=size, bold=True, fill=green)
            i += 1
        else:   # total
            tbl.cell(r, 0).merge(tbl.cell(r, 2))
            _cell(tbl.cell(r, 0), "RACK 합계", size=size, fill=yellow)
            for c, k in zip(range(3, 7), ("lan", "pip", "vip", "priv")):
                _cell(tbl.cell(r, c), tot[k], size=size, bold=True, fill=yellow, color="FF0000")
            i += 1
    _grid(tbl, n - 1)
    tb = slide.shapes.add_textbox(int(W * 0.69), int(H * 0.19), int(W * 0.29), int(H * 0.25))
    tf = tb.text_frame
    # Backbone GBIC 줄은 넣지 않음: 필요하면 사용자가 직접 적음 (2026-12-11)
    lines_ = [f"- Public LAN(이중화 포함) : {tot['lan']}EA", f"- Public IP : {tot['pip']}EA", f"- Virtual IP : {tot['vip']} EA"]
    for j, line in enumerate(lines_):
        para = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
        para.text = line
        para.runs[0].font.size = Pt(14)
    idx = list(prs.slides).index(slide) + 1
    log.append(f"[완료] LAN/IP 필요 사항: LAN {tot['lan']} · P.IP {tot['pip']} · V.IP {tot['vip']} · MIRERO {tot['priv']}"
               f" → 슬라이드 {idx}" + (" (새 쪽)" if new else ""))


def _stencil_png(d):
    """유지보수 랙 실장도와 같은 Visio 스텐실 그림 (assets.rack_faces, 서버 데이터 폴더) → PNG 바이트 또는 None.
    MiSM 밖에서 엔진만 돌리면(장고 없음) 그림 없이 도형으로"""
    try:
        from assets import rack_faces
    except Exception:
        return None
    face = rack_faces.for_rack_device(d.get("model"), d.get("maker"), d.get("size"), d.get("kind", "server"))
    return rack_faces.png_bytes(face["file"]) if face else None


def _alpha(shape, pct):
    """도형 채우기 투명도 (pct = 불투명 %)"""
    from lxml import etree
    clr = shape.fill._xPr.find(qn("a:solidFill"))
    if clr is not None and len(clr):
        etree.SubElement(clr[0], qn("a:alpha"), val=str(int(pct * 1000)))


def _rack_face(shapes, d, x, y, w, h):
    """장비 앞면 (2026-12-21)
    1) 스텐실 그림이 있으면 그 그림 + 왼쪽에 HOST 이름표 (유지보수 랙 실장도와 같은 모양)
    2) 없으면 도형: 몸체(벤더 몸체 색) + 양쪽 귀(벤더 색) + 왼쪽 벤더 이름 + 가운데 HOST + 오른쪽 베이·포트 무늬
    도형 하나하나는 그룹 안에 넣어 랙 그림째 옮길 수 있게"""
    import io
    from pptx.util import Pt
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    png = _stencil_png(d)
    if png:
        pic = shapes.add_picture(io.BytesIO(png), int(x), int(y), int(w), int(h))
        pic.name = f"RACK {d.get('host', '')}"
        host = d.get("host", "").replace("P4M-", "") + (" (기존)" if d.get("existing") else "")
        tag_w = min(w * 0.62, w * 0.05 + len(host) * Pt(5.5) * 0.62)
        tag_h = min(h * 0.8, Pt(8))
        tag = shapes.add_shape(1, int(x + w * 0.02), int(y + (h - tag_h) / 2), int(tag_w), int(tag_h))
        tag.fill.solid(); tag.fill.fore_color.rgb = _rgb("000000")
        _alpha(tag, 72)
        tag.line.fill.background()
        _no_style(tag)
        tf = tag.text_frame
        tf.margin_left = tf.margin_right = Pt(1.5)
        tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.word_wrap = False
        tf.text = host
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.runs[0]
        r.font.size = Pt(5); r.font.bold = True; r.font.color.rgb = _rgb("FFFFFF")
        return pic
    label, accent, body, _ = VENDORS.get(vendor_of(d.get("maker"), d.get("model")), VENDORS[""])
    if d.get("existing"):
        body = "6B7080"   # 기존 장비는 옅게 (신규와 구분)

    def rect(rx_, ry, rw_, rh, fill, name=None):
        sh = shapes.add_shape(1, int(rx_), int(ry), max(1, int(rw_)), max(1, int(rh)))
        sh.fill.solid(); sh.fill.fore_color.rgb = _rgb(fill)
        sh.line.fill.background()
        _no_style(sh)
        if name:
            sh.name = name
        return sh

    box = rect(x, y, w, h, body, name=f"RACK {d.get('host', '')}")
    ear = w * 0.035
    rect(x, y, ear, h, accent)
    rect(x + w - ear, y, ear, h, accent)
    # 오른쪽 무늬: 서버·스토리지·선반 = 디스크 베이, 스위치 = 포트 두 줄, KVM = 얇은 판
    kind = d.get("kind", "server")
    px, pw = x + w * 0.70, w * 0.26
    if kind in ("server", "gpu", "ctr", "storage", "shelf"):
        cols = 6 if kind in ("storage", "shelf") else 4
        rows = max(1, min(3, int(d.get("size", 1))))
        gap = pw * 0.04
        bw, bh = (pw - gap * (cols - 1)) / cols, (h * 0.8 - gap * (rows - 1)) / rows
        for r_ in range(rows):
            for c_ in range(cols):
                rect(px + c_ * (bw + gap), y + h * 0.1 + r_ * (bh + gap), bw, bh, "9AA0A8" if kind != "gpu" else "B8BEC6")
        if kind == "storage" and accent != VENDORS[""][1]:
            rect(px - w * 0.03, y + h * 0.15, w * 0.012, h * 0.7, accent)   # 상태 표시 띠
    elif kind == "switch":
        cols, gap = 12, pw * 0.02
        bw = (pw - gap * (cols - 1)) / cols
        for r_ in range(2):
            for c_ in range(cols):
                rect(px + c_ * (bw + gap), y + h * (0.18 + r_ * 0.36), bw, h * 0.28, "C9CDD3")
    elif kind == "kvm":
        rect(px, y + h * 0.35, pw, h * 0.3, "6B7080")
    # 벤더 이름 (왼쪽) + HOST (가운데)
    for tx, tw_, text, color, size, align in (
            (x + ear * 1.4, w * 0.16, label, accent if label else "FFFFFF", 4.5, PP_ALIGN.LEFT),
            (x + w * 0.19, w * 0.50, d.get("host", "").replace("P4M-", ""), "FFFFFF", 5.5, PP_ALIGN.CENTER)):
        if not text:
            continue
        tb = shapes.add_textbox(int(tx), int(y), int(tw_), int(h))
        tf = tb.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.word_wrap = False
        tf.text = text
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.runs[0]
        r.font.size = Pt(size); r.font.bold = True; r.font.color.rgb = _rgb(color)
    return box


def fill_rack(prs, wb, log, task=""):
    from pptx.util import Pt, Emu
    racks, sums = read_rack(wb)
    if not racks:
        return
    W, H = prs.slide_width, prs.slide_height
    for rk in racks:
        slide, new = _rack_target(prs, rk["no"])
        title = f"[별첨] {task} Rack 실장도".replace("  ", " ") + (f" ({rk['no']})" if len(racks) > 1 else "")
        has_title = slide.shapes.title is not None or any(
            sh.has_text_frame and RACK_TITLE.search(sh.text_frame.text) and sh.top < H * 0.2 for sh in slide.shapes)
        if has_title:
            _set_title(slide, title, new, RACK_TITLE, H)
        else:
            tb = slide.shapes.add_textbox(int(W * 0.03), int(H * 0.03), int(W * 0.9), int(H * 0.08))
            tb.text_frame.text = title
            tb.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
            tb.text_frame.paragraphs[0].runs[0].font.bold = True
        top, bottom = int(H * 0.155), int(H * 0.97)
        n = rk["u"]
        row_h = (bottom - top) / (n + 2)              # 머리글 + U n줄 + 합계
        # 1) 랙 그림
        rw, tw, sw0 = int(W * 0.115), int(W * 0.27), int(W * 0.43)
        rx = (W - (rw + tw + sw0 + int(W * 0.027))) // 2   # 그림·표·요약을 한 덩어리로 가운데 정렬
        rack_grp = slide.shapes.add_group_shape()   # 랙 그림은 한 그룹으로 (옮기기 쉽게)
        faced = 0
        frame = rack_grp.shapes.add_shape(1, rx - Emu(30000), int(top + row_h) - Emu(30000), rw + Emu(60000), int(row_h * n) + Emu(60000))
        frame.fill.solid(); frame.fill.fore_color.rgb = _rgb("F4F5F8")
        frame.line.color.rgb = _rgb("3B3F4A"); frame.line.width = Pt(2)
        for d in rk["devs"]:
            y = top + row_h * (1 + n - d["top"])
            sh = _rack_face(rack_grp.shapes, d, rx, int(y) + Emu(6000), rw, int(row_h * d["size"]) - Emu(12000))
            faced += sh.shape_type == 13   # 그림 (스텐실)
        # 2) 실장 표 (No·Product·HOST·전기·LAN·P.IP·V.IP·Private)
        tx = rx + rw + int(W * 0.012)
        tbl = _table(slide, n + 2, 8, tx, top, tw, bottom - top, [3, 6, 9, 5, 4, 4, 4, 5])
        for c, h in enumerate(("No", "Product", "HOST", "전기", "LAN", "P.IP", "V.IP", "Private")):
            _cell(tbl.cell(0, c), h, bold=True, fill="DDEBF7")
        by_top = {d["top"]: d for d in rk["devs"]}
        covered = {u for d in rk["devs"] for u in range(d["top"] - d["size"] + 1, d["top"] + 1)}
        for i in range(n):
            u = n - i
            _cell(tbl.cell(1 + i, 0), u, color="7F7F7F")
            for c in range(1, 8):
                _cell(tbl.cell(1 + i, c), "")
        for u, d in by_top.items():
            r0 = 1 + n - u
            vals = (d["host"], f"{d['w']}W" if d["w"] else "", d["lan"] or "", d["pip"] or "", d["vip"] or "", d["priv"] or "")
            for c, v in enumerate(vals, 2):
                if d["size"] > 1:
                    tbl.cell(r0, c).merge(tbl.cell(r0 + d["size"] - 1, c))
                _cell(tbl.cell(r0, c), v)
        # Product 칸: 같은 글이 이어지는 장비끼리 합침
        u = n
        while u >= 1:
            d = next((x for x in rk["devs"] if x["top"] - x["size"] + 1 <= u <= x["top"]), None)
            if not d or not d["product"]:
                u -= 1
                continue
            end = u
            while end - 1 >= 1:
                nd = next((x for x in rk["devs"] if x["top"] - x["size"] + 1 <= end - 1 <= x["top"]), None)
                if not nd or nd["product"] != d["product"]:
                    break
                end -= 1
            r0, r1 = 1 + n - u, 1 + n - end
            if r1 > r0:
                tbl.cell(r0, 1).merge(tbl.cell(r1, 1))
            _cell(tbl.cell(r0, 1), d["product"], fill="EEF2FF")
            u = end - 1
        tot = {k: sum(int(x[k] or 0) for x in rk["devs"]) for k in ("w", "lan", "pip", "vip", "priv")}
        last = n + 1
        _cell(tbl.cell(last, 2), "합계", bold=True)
        for c, k in zip(range(3, 8), ("w", "lan", "pip", "vip", "priv")):
            _cell(tbl.cell(last, c), f"{tot[k]}W" if k == "w" else tot[k], bold=True)
        for c in (0, 1):
            _cell(tbl.cell(last, c), "")
        _grid(tbl, n, total_free=True)
        # 3) 요약표 + SPEC (랙이 하나일 때는 전체 요약, 여럿이면 첫 쪽에만)
        sx = tx + tw + int(W * 0.015)
        sw = sw0
        y = top
        # 요약표·SPEC 줄 높이: 실장 표 위~아래 높이를 모두 쓰도록 (표 사이 틈 0.6줄, 최대 2.2줄 높이)
        n_rows = (sum(len(t["rows"]) + 2 for _, t in sums) if rk["no"] == 1 else 0) + 2
        n_gaps = len(sums) if rk["no"] == 1 else 0
        s_h = min(row_h * 2.2, (bottom - top) / (n_rows + n_gaps * 0.6))
        fz = max(7.5, min(10.0, s_h / 12700 * 0.55))   # 줄 높이에 맞춘 글자 크기 (pt)
        if rk["no"] == 1:
            for name, t in sums:
                rows = len(t["rows"]) + 2
                h = int(s_h * rows)
                st = _table(slide, rows, 4, sx, y, sw, h, [14, 5, 4, 5])
                for c, v in enumerate((name, t["unit"] == "W" and "전력" or "수량", "서버수", "합계")):
                    _cell(st.cell(0, c), v, size=fz + 0.5, bold=True, fill="1F3F99", color="FFFFFF")
                for i, (label, per, cnt, total) in enumerate(t["rows"], 1):
                    for c, v in enumerate((label, f"{per}{t['unit']}", cnt, f"{total}{t['unit']}")):
                        _cell(st.cell(i, c), v, size=fz)
                st.cell(rows - 1, 0).merge(st.cell(rows - 1, 2))
                _cell(st.cell(rows - 1, 0), "총 합계", size=fz, bold=True, fill="EEF2FF")
                _cell(st.cell(rows - 1, 3), f"{t['total']}{t['unit']}", size=fz, bold=True, fill="EEF2FF")
                _grid(st, rows - 1, total_line=True)
                y += h + int(s_h * 0.6)
        spec = _table(slide, 2, 2, sx, y, sw, int(s_h * 2), [5, 20])   # 요약표 바로 아래 (빈 공간 없이)
        for i, (k, v) in enumerate((("Rack Size", rk["size_text"]), ("PDU", rk["pdu_text"]))):
            _cell(spec.cell(i, 0), k, size=fz, bold=True, fill="1F3F99", color="FFFFFF")
            _cell(spec.cell(i, 1), v, size=fz)
        _grid(spec, 1)
        idx = list(prs.slides).index(slide) + 1
        log.append(f"[완료] 랙 실장도: 랙 {rk['no']} 장비 {len(rk['devs'])}대 → 슬라이드 {idx}" + (" (새 쪽)" if new else "")
                   + f" · 스텐실 그림 {faced}대, 도형 {len(rk['devs']) - faced}대")


# ---------------------------------------------------------------------------
# SW 아키텍처 (ITAM 구성도 편집 'SW 아키텍처' 탭 → 엑셀 'SW 구성' 시트, 2026-12-08)
#   시트가 있으면 템플릿 박스를 늘리는 fill_sw_architecture 대신 이 함수가 그 쪽을 새로 그린다
#   ('Private Network' 그룹 자리에 같은 크기로, 없으면 'SW Configuration' 쪽 본문, 그것도 없으면 새 쪽).
#   결과도 'Private Network' 글이 든 그룹이라 바탕 PPT 합치기(ppt_merge.is_sw_arch)가 다음에도 같은 쪽으로 알아본다.
# ---------------------------------------------------------------------------
SW_SHEET = "SW 구성"
SW_BLUE, SW_RED, SW_NAVY = "1F3FD0", "FF0000", "0000FF"


def _no_style(sh):
    """테마 도형 스타일(그림자·효과)을 떼어 냄 — 선·채우기는 직접 지정한 값만"""
    st = sh._element.find(qn("p:style"))
    if st is not None:
        sh._element.remove(st)


def read_sw_config(wb):
    """{'title', 'boxes': [{title, os, public, private, programs, vms: [{name, programs}]}]} 또는 None"""
    if SW_SHEET not in wb.sheetnames:
        return None
    ws = wb[SW_SHEET]
    out, box, vm = {"title": "", "boxes": [], "frames": []}, None, None
    for row in ws.iter_rows(min_row=1, max_col=7, values_only=True):
        row = list(row) + [None] * (7 - len(row))
        tag, val = str(row[0] or "").strip().upper(), str(row[1] or "").strip()
        if tag == "TITLE":
            out["title"] = val
        elif tag == "FRAME":   # 과제(제품)별 바깥 틀 (2026-12-08)
            out["frames"].append({"title": val, "boxes": []})
        elif tag == "BOX":
            box = {"title": val, "public": str(row[2]) not in ("0", "None", ""),
                   "private": str(row[3]) not in ("0", "None", ""), "os": str(row[4] or "").strip(),
                   "programs": [], "vms": [], "asis": str(row[5] or "").strip().upper() == "AS-IS",
                   "mark": str(row[6] or "").strip()}   # G열: TO-BE 박스 표시 ('추가' = 신규, '증설' = 기존과 합친 박스, 2026-12-10)
            vm = None
            out["boxes"].append(box)
            if not out["frames"]:
                out["frames"].append({"title": out["title"], "boxes": []})
            out["frames"][-1]["boxes"].append(box)
        elif tag == "PRG" and box is not None and val:
            box["programs"].append(val)
            vm = None
        elif tag == "VM" and box is not None and val:
            vm = {"name": val, "programs": []}
            box["vms"].append(vm)
        elif tag == "VPRG" and vm is not None and val:
            vm["programs"].append(val)
        elif tag == "OPT" and val:   # 쪽 나누기 등 설정 (2026-12-09)
            out.setdefault("opts", {})[val] = str(row[2] or "").strip()
    return out   # 박스가 없어도 시트가 있으면 템플릿 견본을 지우고 'N/A' (2026-12-09)


SW_GROUP_ASIS, SW_GROUP_TOBE = "ITAM SW AS-IS", "ITAM SW TO-BE"
AS_IS_LABEL = re.compile(r"^\[?\s*AS\s*-?\s*IS\s*\]?$", re.I)
TO_BE_LABEL = re.compile(r"^\[?\s*TO\s*-?\s*BE\s*\]?$", re.I)


def _sw_asis_area(sl, x, w):
    """SW 구성도 쪽의 AS-IS 칸 (2026-12-09): '[ AS-IS ]'·'[ TO-BE ]' 글 사이의 가로선 위, 큰 테두리 안. 없으면 None"""
    asis = next((sh for sh in sl.shapes if sh.has_text_frame and AS_IS_LABEL.match(sh.text_frame.text.strip())), None)
    tobe = next((sh for sh in sl.shapes if sh.has_text_frame and TO_BE_LABEL.match(sh.text_frame.text.strip())), None)
    if asis is None or tobe is None:
        return None
    a_mid, t_mid = asis.top + asis.height // 2, tobe.top + tobe.height // 2
    seps = [sh for sh in sl.shapes if sh.shape_type == 9 and sh.height < 20000 and sh.width > w * 0.5
            and a_mid < sh.top < t_mid]
    sep = min(seps, key=lambda sh: sh.top).top if seps else (a_mid + t_mid) // 2
    frames = [sh for sh in sl.shapes if sh.shape_type == 1 and not sh.text_frame.text.strip() and sh.width > w * 0.5
              and sh.top < a_mid and sh.top + sh.height > sep]
    top = max((f.top for f in frames), default=asis.top - (sep - a_mid)) + 60000
    return (x, top, w, sep - top - 60000)


def _clear_area(sl, area, keep=()):
    """영역 안에 다 들어오는 도형(견본 'N/A' 등)을 지움"""
    x, y, w, h = area
    for sh in list(sl.shapes):
        if sh in keep or sh.has_table:
            continue
        if sh.left >= x - 50000 and sh.top >= y - 50000 and sh.left + sh.width <= x + w + 50000 and sh.top + sh.height <= y + h + 50000:
            sh._element.getparent().remove(sh._element)


def _sw_target(prs):
    """그릴 쪽과 영역 (쪽, 쪽 번호 0부터, (x, y, w, h), 새 쪽 여부, AS-IS 영역 또는 None)"""
    W, H = prs.slide_width, prs.slide_height
    for idx, sl in enumerate(prs.slides):
        for sh in sl.shapes:
            if sh.shape_type == 6 and sh.name != SW_GROUP_ASIS \
                    and ("Private Network" in _el_text(sh._element) or sh.name == SW_GROUP_TOBE):
                area = (sh.left, sh.top, sh.width, sh.height)
                old_asis = [g for g in sl.shapes if g.shape_type == 6 and g.name == SW_GROUP_ASIS]
                if old_asis and sh.name == SW_GROUP_TOBE and _sw_asis_area(sl, area[0], area[2]) is None:
                    # 예전에 AS-IS 칸 없는 쪽을 위·아래로 나눠 그린 것: 두 그룹 자리를 합쳐 다시 씀
                    g = old_asis[0]
                    top = min(g.top, sh.top)
                    area = (sh.left, top, sh.width, max(g.top + g.height, sh.top + sh.height) - top)
                for g in old_asis:
                    g._element.getparent().remove(g._element)
                sh._element.getparent().remove(sh._element)
                return sl, idx, area, False, _sw_asis_area(sl, area[0], area[2])
    for idx, sl in enumerate(prs.slides):
        if any(sh.has_text_frame and "SW Configuration" in sh.text_frame.text for sh in sl.shapes):
            for sh in list(sl.shapes):   # 제목·안내 글(위쪽)만 남기고 본문 비움
                if sh.top > H * 0.2:
                    sh._element.getparent().remove(sh._element)
            return sl, idx, (int(W * 0.08), int(H * 0.2), int(W * 0.86), int(H * 0.78)), False, None
    sl, _ = _rack_target(prs, 10 ** 6)   # 새 쪽 (제목만)
    return sl, len(prs.slides) - 1, (int(W * 0.05), int(H * 0.16), int(W * 0.9), int(H * 0.8)), True, None


ARCH_GROUP = "architecture"   # HW·SW 구성도를 담는 그룹 이름 (2026-12-17 강재규)
_ARCH_KINDS = ("p:sp", "p:grpSp", "p:pic", "p:cxnSp", "p:graphicFrame")


def _arch_snapshot(slide):
    """그리기 전 쪽의 도형 목록 (그린 뒤 새로 생긴 도형만 'architecture' 그룹으로 묶으려고)"""
    return set(slide.shapes._spTree.iterchildren())


def _arch_wrap(slide, before):
    """(2026-12-17 강재규) 새로 그린 구성도 도형을 쪽 안의 'architecture' 그룹 하나로 묶는다 → PPT에서 한 번에 옮기거나 고침.
    템플릿에 이미 'architecture' 그룹이 있으면 그 안에 남은 것(견본을 지우고 남은 범례 등)도 함께 넣고, 비었으면 지움"""
    tree = slide.shapes._spTree
    tags = {qn(t) for t in _ARCH_KINDS}

    def name_of(e):
        nv = next(iter(e), None)
        c = nv.find(qn("p:cNvPr")) if nv is not None else None
        return (c.get("name") if c is not None else "") or ""

    def is_ph(e):
        return e.find(".//" + qn("p:ph")) is not None
    new = [e for e in tree.iterchildren() if e not in before and e.tag in tags and not is_ph(e)]
    if not new:
        return None
    old = [e for e in tree.iterchildren() if e.tag == qn("p:grpSp") and e not in new and name_of(e).strip().lower() == ARCH_GROUP]
    grp = slide.shapes.add_group_shape()
    grp.name = ARCH_GROUP
    for e in old:
        if not any(ch.tag in tags for ch in e):
            tree.remove(e)
        else:
            grp._element.append(e)
    for e in new:
        grp._element.append(e)
    grp.shapes._recalculate_extents()
    return grp


def fill_sw_config(prs, cfg, log, task=""):
    from pptx.util import Pt, Emu
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    slide, idx, area, new, asis_area = _sw_target(prs)
    snaps = {id(slide): (slide, _arch_snapshot(slide))}
    if new:
        if slide.shapes.title is not None:
            slide.shapes.title.text_frame.text = "Technical Architecture 변화 (SW Configuration)"
            slide.shapes.title.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
    all_frames = [f for f in cfg.get("frames") or [{"title": cfg["title"], "boxes": cfg["boxes"]}] if f["boxes"]]
    part = lambda asis: [dict(f, boxes=[b for b in f["boxes"] if bool(b.get("asis")) == asis]) for f in all_frames]  # noqa: E731
    asis_frames = [f for f in part(True) if f["boxes"]]
    n_a = sum(len(f["boxes"]) for f in asis_frames)
    n_t = sum(len(f["boxes"]) for f in part(False))
    # TO-BE = AS-IS 박스를 그대로 내려 그리고 + 추가(신규) 박스 (2026-12-10). 박스 색은 칠하지 않음
    mark = bool(n_a)
    if (cfg.get("opts") or {}).get("tobe") == "full":   # 시트가 TO-BE 박스를 따로 적음 (같은 용도 합치기, 2026-12-10)
        tobe_frames = [dict(f, boxes=[dict(b, added=b.get("mark") == "추가", grown=b.get("mark") == "증설") for b in f["boxes"]])
                       for f in part(False)]
        n_t = sum(1 for f in tobe_frames for b in f["boxes"] if b["added"] or b["grown"])
    else:
        tobe_frames = [dict(f, boxes=[b for b in f["boxes"] if b.get("asis")]
                            + [dict(b, added=mark) for b in f["boxes"] if not b.get("asis")]) for f in all_frames]
    tobe_frames = [f for f in tobe_frames if f["boxes"]]
    opts = cfg.get("opts") or {}
    nos = [idx + 1]
    if asis_frames and tobe_frames and _split_pages((cfg.get("opts") or {}).get("split"), n_a, n_t, SW_SPLIT_AT):
        # 서버가 많으면 AS-IS·TO-BE를 한 쪽씩 (2026-12-09): 이 쪽 = AS-IS, 바로 뒤 복사한 쪽 = TO-BE
        dup = duplicate_slide(prs, slide, idx)
        snaps[id(dup)] = (dup, _arch_snapshot(dup))
        full = _sw_full_area(slide, area, asis_area)
        _sw_only_row(slide, "asis")
        _sw_only_row(dup, "tobe")
        _clear_area(slide, full)
        _clear_area(dup, full)
        _draw_sw(slide, full, asis_frames, task, SW_GROUP_ASIS, opts)
        _draw_sw(dup, full, tobe_frames, task, SW_GROUP_TOBE, opts)
        nos.append(idx + 2)
    else:
        if asis_frames:   # 기존 서버 → AS-IS 칸 (2026-12-09)
            if asis_area is None:   # AS-IS 칸이 없는 쪽: 영역 위 40%를 AS-IS로
                ax_, ay_, aw_, ah_ = area
                asis_area = (ax_, ay_, aw_, int(ah_ * 0.4))
                area = (ax_, ay_ + int(ah_ * 0.42), aw_, int(ah_ * 0.58))
            else:
                _clear_area(slide, asis_area)
            _draw_sw(slide, asis_area, asis_frames, task, SW_GROUP_ASIS, opts)
        if tobe_frames:
            _draw_sw(slide, area, tobe_frames, task, SW_GROUP_TOBE, opts)
        else:   # 그릴 박스가 없으면 N/A (S/W만 구매하고 박스를 넣지 않은 경우 등, 템플릿 견본이 남던 것)
            _draw_sw(slide, area, [], task, SW_GROUP_TOBE)
    for sl_, before_ in snaps.values():
        _arch_wrap(sl_, before_)
    log.append(f"[완료] SW 구성도: 편집값 서버 박스 {n_t}개" + (f" (AS-IS {n_a}개)" if n_a else "")
               + f" → 슬라이드 {', '.join(map(str, nos))}" + (" (새 쪽)" if new else "")
               + (" (AS-IS·TO-BE 쪽 나눔)" if len(nos) > 1 else ""))


SW_SPLIT_AT, HW_SPLIT_AT = 6, 8   # 자동 쪽 나누기: AS-IS·TO-BE 박스(묶음) 합이 이보다 많으면


def _split_pages(opt, n_a, n_t, limit):
    """AS-IS·TO-BE를 쪽 둘로 나눌지: 'two' = 나눔, 'one' = 한 쪽, 그 밖(자동) = 합이 limit보다 많으면"""
    if opt == "two":
        return True
    if opt == "one":
        return False
    return n_a + n_t > limit


def _sw_full_area(slide, tobe_area, asis_area):
    """AS-IS 칸 위 ~ TO-BE 칸 아래 (쪽 나눌 때 한 구역이 쓰는 자리)"""
    x, y, w, h = tobe_area
    top = asis_area[1] if asis_area else y
    return (x, top, w, y + h - top)


def _sw_only_row(slide, keep):
    """쪽 나눌 때: 다른 구역의 '[ AS-IS ]'/'[ TO-BE ]' 글과 두 구역 사이 가로선을 지움"""
    drop = TO_BE_LABEL if keep == "asis" else AS_IS_LABEL
    lab = [sh for sh in slide.shapes if sh.has_text_frame and drop.match(sh.text_frame.text.strip())]
    keep_lab = [sh for sh in slide.shapes if sh.has_text_frame
                and (AS_IS_LABEL if keep == "asis" else TO_BE_LABEL).match(sh.text_frame.text.strip())]
    W = slide.part.package.presentation_part.presentation.slide_width
    if lab and keep_lab:
        lo, hi = sorted([lab[0].top, keep_lab[0].top])
        for sh in list(slide.shapes):
            if sh.shape_type == 9 and sh.height < 20000 and sh.width > W * 0.5 and lo < sh.top < hi:
                sh._element.getparent().remove(sh._element)
    for sh in lab:
        sh._element.getparent().remove(sh._element)


def _sw_fit(s, width, size, floor=4.5):
    """막대 폭에 한 줄로 들어가는 글자 크기 (pt). 넘치면 줄여서 줄바꿈·겹침을 막음 (2026-12-16, DAMS 글자 깨짐)"""
    em = max(_text_em_fine(s or ""), 1) * 1.08   # 굵은 글씨 여유
    return max(floor, min(size, (width - 60000) / em / 12700))


def _sw_opts(opts):
    """OPT: font = 글자 크기 % (50~150), layout = 'updown'(망 선을 가운데, 박스를 위·아래로)"""
    opts = opts or {}
    try:
        scale = max(0.5, min(1.5, float(str(opts.get("font") or 100).strip().rstrip("%")) / 100))
    except ValueError:
        scale = 1.0
    return scale, str(opts.get("layout") or "").strip().lower() == "updown"


def _draw_sw(slide, area, frames, task, name=SW_GROUP_TOBE, opts=None):
    """SW 구성도 한 칸(AS-IS 또는 TO-BE): 바깥 틀·서버 박스·망 선을 한 그룹으로. 박스가 없으면 'N/A'
    opts (2026-12-16): font(글자 크기 %), layout='updown'(Public·Private 선을 가운데 두고 박스를 위·아래 두 줄로, MiDEWS 방식)"""
    from pptx.util import Pt, Emu
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    ax, ay, aw, ah = area
    grp = slide.shapes.add_group_shape()
    grp.name = name
    S = grp.shapes
    if not frames:
        sh = S.add_textbox(int(ax + aw * 0.4), int(ay + ah * 0.4), int(aw * 0.2), int(ah * 0.1))
        sh.text_frame.text = "N/A"
        sh.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
        sh.text_frame.paragraphs[0].runs[0].font.size = Pt(10)
        return
    scale, updown = _sw_opts(opts)
    boxes = [b for f in frames for b in f["boxes"]]
    updown = updown and len(boxes) >= 2

    def rect(x, y, w, h, line="000000", lw=1.0, fill=None):
        sh = S.add_shape(1, int(x), int(y), max(1, int(w)), max(1, int(h)))
        if fill:
            sh.fill.solid()
            sh.fill.fore_color.rgb = _rgb(fill)
        else:
            sh.fill.background()
        if line:
            sh.line.color.rgb = _rgb(line)
            sh.line.width = Pt(lw)
        else:
            sh.line.fill.background()
        _no_style(sh)
        return sh

    def write(sh, s, size, color="000000", bold=False, align="c"):
        tf = sh.text_frame
        tf.margin_left = tf.margin_right = Emu(20000)
        tf.margin_top = tf.margin_bottom = 0
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.text = s
        p = tf.paragraphs[0]
        p.alignment = {"c": PP_ALIGN.CENTER, "l": PP_ALIGN.LEFT, "r": PP_ALIGN.RIGHT}[align]
        for r in p.runs:
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = _rgb(color)
        return sh

    def line(x1, y1, x2, y2, color, lw):
        c = S.add_connector(1, int(x1), int(y1), int(x2), int(y2))
        c.line.color.rgb = _rgb(color)
        c.line.width = Pt(lw)
        _no_style(c)
        return c

    def title_on_line(cx, y, s, size, color, maxw):
        # 테두리 위에 흰 바탕 글 (한 줄). 자리가 모자라면 글자를 줄임 (최소 5pt)
        em = max(_text_em_fine(s), 1)   # 글자 폭(한글 1, 영문 약 0.6)
        size = max(5.0, min(size, (maxw - 60000) / em / 12700))
        w = min(maxw, em * size * 12700 + 120000)
        sh = write(rect(cx - w / 2, y - Pt(size) * 0.75, w, Pt(size) * 1.5, line=None, fill="FFFFFF"), s, size, color)
        sh.text_frame.word_wrap = False

    def stack(x, y_bottom, w, progs, bh, gap, size):
        """프로그램 막대를 아래에서 위로 쌓음 (목록은 위→아래 순서). 맨 위 막대의 위쪽 y를 돌려줌
        글자는 막대 폭·높이에 맞춰 줄임 (한 줄)"""
        y = y_bottom
        hmax = bh / 12700 * 0.68   # 줄 간격까지 막대 높이 안에
        for p in reversed(progs):
            y -= bh
            sh = write(rect(x, y, w, bh, fill="FFFFFF"), p, min(_sw_fit(p, w, size), hmax), bold=True)
            sh.text_frame.word_wrap = False
            y -= gap
        return y

    def draw_row(frames_, fx0, fy, fw_all, fh, n_all, pub_y, priv_y, up=False):
        """한 줄의 바깥 틀·박스. up=True면 망 선이 박스 위쪽 (위·아래 배치의 아랫줄)"""
        fs = (1.0 if n_all <= 4 else max(0.6, 4.5 / n_all)) * scale
        bx_all = [b for f in frames_ for b in f["boxes"]]
        n = len(bx_all)
        fwts = [sum(max(1, len(b["vms"])) for b in f["boxes"]) + 0.3 for f in frames_]
        fgap = fw_all * 0.015
        fx = fx0
        spans = []
        for f, wt in zip(frames_, fwts):
            fw = (fw_all - fgap * (len(frames_) - 1)) * wt / sum(fwts)
            rect(fx, fy, fw, fh, lw=1.25)
            title_on_line(fx + fw / 2, fy, f["title"] or task, (14 if len(frames_) == 1 else 12) * scale, SW_BLUE, fw * 0.9)
            spans.append((fx, fw, f["boxes"]))
            fx += fw + fgap
        # 서버 박스 (폭은 VM 수에 비례). 모든 틀이 같은 단위 폭을 쓰도록 계산
        top, bottom = fy + fh * 0.15, fy + fh * 0.96
        gap = min(fw_all * 0.02, fw_all * 0.2 / max(n - 1, 1))
        unit = min((fw - fw * 0.05 - gap * (len(bx) - 1)) / max(sum(max(1, len(b["vms"])) for b in bx), 1)
                   for fx_, fw, bx in spans)
        unit = min(unit, fw_all * 0.18)   # 박스가 적어도 너무 넓어지지 않게
        rows = max([len(b["programs"]) + (1 if b["os"] else 0)
                    + ((max(len(v["programs"]) for v in b["vms"]) + 2) if b["vms"] else 0) for b in bx_all] + [1])
        bh = min(ah * 0.045, (bottom - top) * 0.8 / rows)
        pg = bh * 0.25
        psize = max(5.0, 9 * fs)
        order = []
        for fx_, fw_, bx in spans:   # 틀 안에서 가운데 정렬
            tw_ = sum(unit * max(1, len(b["vms"])) for b in bx) + gap * (len(bx) - 1)
            x0 = fx_ + (fw_ - tw_) / 2
            for b in bx:
                order.append((b, x0))
                x0 += unit * max(1, len(b["vms"])) + gap
        for b, x in order:
            wt = max(1, len(b["vms"]))
            w = unit * wt
            rect(x, top, w, bottom - top, lw=1.25, fill=None)   # SW는 HW 상태 색을 쓰지 않음 (2026-12-10)
            tsize = max(6.0, 12 * fs)
            title_on_line(x + w / 2, top, b["title"], tsize, SW_BLUE, w + gap * 0.8)   # 이름은 박스 사이 틈까지 써도 됨
            pad = min(w * 0.05, unit * 0.05)
            progs = b["programs"] + ([b["os"]] if b["os"] else [])
            y = stack(x + pad, bottom - pad, w - pad * 2, progs, bh, pg, psize)
            if b["vms"]:
                k = len(b["vms"])
                vw = (w - pad * 2 - pad * (k - 1)) / k
                # VM 틀은 호스트 이름 아래에서 시작 (VM 이름이 호스트 이름을 가리던 것, 2026-12-16)
                vtop, vbot = top + max((bottom - top) * 0.08, Pt(tsize) * 0.8 + Pt(max(5.0, 8 * fs)) * 0.9), y - pg
                for j, vm in enumerate(b["vms"]):
                    vx = x + pad + j * (vw + pad)
                    rect(vx, vtop, vw, vbot - vtop, lw=1.0)
                    title_on_line(vx + vw / 2, vtop, vm["name"], max(5.0, 8 * fs), "000000", vw * 0.95)
                    stack(vx + vw * 0.08, vbot - vw * 0.06, vw * 0.84, vm["programs"], bh * 0.85, pg, psize * 0.9)
            cx = x + w / 2
            if up:   # 아랫줄: 박스 이름 위 → 위쪽 망 선 (이름 글자를 지나가지 않게 이름 위에서 멈춤)
                ty = top - Pt(tsize) * 0.75
                if b["public"]:
                    line(cx - w * 0.06, ty, cx - w * 0.06, pub_y, SW_RED, 2.5)
                if b["private"]:
                    line(cx + w * 0.06, ty, cx + w * 0.06, priv_y, SW_NAVY, 2.5)
            else:
                if b["public"]:
                    line(cx - w * 0.06, bottom, cx - w * 0.06, pub_y, SW_RED, 2.5)
                if b["private"]:
                    line(cx + w * 0.06, bottom, cx + w * 0.06, priv_y, SW_NAVY, 2.5)

    def sub(frames_, keys):
        return [dict(f, boxes=[b for b in f["boxes"] if id(b) in keys]) for f in frames_ if any(id(b) in keys for b in f["boxes"])]

    fx0, fw_all = ax + aw * 0.025, aw * 0.95
    if updown:
        # 망 선을 가운데, 박스를 위·아래 두 줄로 (공간이 모자랄 때, 2026-12-16)
        half = (len(boxes) + 1) // 2
        top_keys, bot_keys = {id(b) for b in boxes[:half]}, {id(b) for b in boxes[half:]}
        pub_y, priv_y = ay + ah * 0.485, ay + ah * 0.515
        line(ax + aw * 0.01, pub_y, ax + aw * 0.99, pub_y, SW_RED, 2.5)
        line(ax + aw * 0.01, priv_y, ax + aw * 0.99, priv_y, SW_NAVY, 2.5)
        write(rect(ax + aw * 0.01, pub_y - ah * 0.045, aw * 0.12, ah * 0.04, line=None), "Public", 11 * scale, SW_RED, align="l")
        write(rect(ax + aw * 0.01, priv_y + ah * 0.005, aw * 0.12, ah * 0.04, line=None), "Private", 11 * scale, SW_NAVY, align="l")
        n_row = max(half, len(boxes) - half)
        draw_row(sub(frames, top_keys), fx0, ay + ah * 0.03, fw_all, ah * 0.41, n_row, pub_y, priv_y)
        draw_row(sub(frames, bot_keys), fx0, ay + ah * 0.575, fw_all, ah * 0.41, n_row, pub_y, priv_y, up=True)
        return
    # 망 선(아래), 바깥 틀 (과제·제품마다 하나, 폭은 박스 무게에 비례)
    pub_y, priv_y = ay + ah * 0.885, ay + ah * 0.915
    line(ax + aw * 0.01, pub_y, ax + aw * 0.99, pub_y, SW_RED, 2.5)
    line(ax + aw * 0.01, priv_y, ax + aw * 0.99, priv_y, SW_NAVY, 2.5)
    lsize = min(11.0, ah * 0.04 / 12700 * 0.7)   # 칸이 낮으면 글자도 작게 (선에 겹치던 것)
    write(rect(ax + aw * 0.01, pub_y - ah * 0.045, aw * 0.12, ah * 0.04, line=None), "Public", lsize, SW_RED, align="l")
    write(rect(ax + aw * 0.75, priv_y + ah * 0.005, aw * 0.24, ah * 0.04, line=None), "Private Network", lsize, SW_NAVY, align="r")
    draw_row(frames, fx0, ay + ah * 0.05, fw_all, ah * 0.79, len(boxes), pub_y, priv_y)


# ---------------------------------------------------------------------------
# HW 아키텍처 (ITAM 구성도 편집 'HW 아키텍처' 탭 → 엑셀 'HW 구성' 시트, 2026-12-08)
#   시트가 있으면 fill_hw_architecture 대신 '구분/구성' 표 쪽의 TO-BE 줄을 편집값으로 다시 그린다
#   (서버 아이콘은 템플릿 그림을 그대로 씀). 표 쪽이 없으면 새 쪽에 범례와 함께 그림.
# ---------------------------------------------------------------------------
HW_SHEET = "HW 구성"
HW_NETS = ["act", "stb", "mgmt", "san", "mir"]
HW_NET_STYLE = {"act": ("FF0000", None, "서비스 Active NW"), "stb": ("FF0000", "dash", "서비스 Standby NW"),
                "mgmt": ("595959", "dash", "관리용 NW"), "san": ("ED7D31", None, "스토리지 SAN"),
                "mir": ("000000", None, "미래로 NW")}
HW_STATUS_FILL = {"신규": "CFEEFD", "증설": "D9F2D0", "해지": "D9D9D9", "투자없음": "FFFFFF"}


def read_hw_config(wb):
    """{'servers': [{title, lines, qty, status, nets, vmhosts: [(host, [vm])], asis}], 'devices': [...]} 또는 None
    시트가 있으면 장비가 없어도 돌려준다 (템플릿 견본 장비를 지우고 'N/A'로, 2026-12-09)"""
    if HW_SHEET not in wb.sheetnames:
        return None
    ws = wb[HW_SHEET]
    out, cur, vmh = {"servers": [], "devices": []}, None, None
    for row in ws.iter_rows(min_row=2, max_col=13, values_only=True):
        row = list(row) + [None] * (13 - len(row))
        tag = str(row[0] or "").strip().upper()
        name = str(row[1] or "").strip()
        if tag in ("SRV", "DEV"):
            ent = {"title": name, "lines": [str(x).strip() for x in row[2:4] if x not in (None, "")],
                   "qty": int(row[4] or 1), "status": str(row[5] or "신규").strip(),
                   "nets": {k: str(row[6 + i]) not in ("0", "None", "") for i, k in enumerate(HW_NETS)},
                   "kind": str(row[11] or "").strip(), "vmhosts": [],
                   "asis": str(row[12] or "").strip().upper() == "AS-IS"}
            (out["servers"] if tag == "SRV" else out["devices"]).append(ent)
            cur, vmh = (ent if tag == "SRV" else None), None
        elif tag == "VMH" and cur is not None and name:
            vmh = (name, [])
            cur["vmhosts"].append(vmh)
        elif tag == "VM" and vmh is not None and name:
            vmh[1].append(name)
        elif tag == "OPT" and name:   # 쪽 나누기 등 설정 (2026-12-09)
            out.setdefault("opts", {})[name] = str(row[2] or "").strip()
    return out


def _hw_target(prs):
    """(쪽, 쪽 번호 0부터, {'tobe': 영역, 'asis': 영역 또는 None}, 서버 아이콘 견본 또는 None, 새 쪽 여부, 표 줄 {구역: a:tc})
    '구분/구성' 표가 있으면 'AS-IS'·'TO-BE' 줄의 2번째 칸 범위를 씀 (줄 이름이 없으면 마지막 줄 = TO-BE, 그 앞 줄 = AS-IS)
    TO-BE 칸 안 도형은 지우고, AS-IS 칸은 기존 장비를 그릴 때만 지움 (fill_hw_config)"""
    W, H = prs.slide_width, prs.slide_height
    kinds = (qn("p:sp"), qn("p:grpSp"), qn("p:pic"), qn("p:cxnSp"))
    for idx, slide in enumerate(prs.slides):
        tbl_shp = next((x for x in slide.shapes if x.has_table and _hdr(x.table) == ["구분", "구성"]), None)
        if tbl_shp is None:
            continue
        trs = tbl_shp.table._tbl.findall(qn("a:tr"))
        if len(trs) < 2:
            continue
        names = ["".join(t.text or "" for t in tr.findall(qn("a:tc"))[0].iter(qn("a:t"))).strip().upper().replace(" ", "")
                 for tr in trs]
        i_tobe = next((i for i, n in enumerate(names) if n == "TO-BE"), len(trs) - 1)
        i_asis = next((i for i, n in enumerate(names) if n == "AS-IS"), i_tobe - 1 if i_tobe >= 2 else None)
        left = tbl_shp.left + tbl_shp.table.columns[0].width
        right = tbl_shp.left + tbl_shp.width
        tree = slide.shapes._spTree

        def row_box(i):
            top = tbl_shp.top + sum(int(tr.get("h")) for tr in trs[:i])
            return top, top + int(trs[i].get("h"))

        def inside_of(top, bottom):
            out = []

            def collect(container):
                # 칸 안에 들어오는 도형. 칸을 넘는 그룹(템플릿 견본이 그룹으로 묶인 경우)은 안을 다시 봄 (2026-12-08)
                for e in list(container):
                    if e.tag not in kinds or e is tbl_shp._element:
                        continue
                    x, y, w, h = _abs_box(e)
                    if y >= top - 50000 and y + h <= bottom + 50000 and x >= left - 50000 and x + w <= right + 50000:
                        out.append(e)
                    elif e.tag == qn("p:grpSp") and y + h > top and y < bottom:
                        collect(e)
                    elif e.tag != qn("p:grpSp") and y < bottom and y + h > top and x < right and x + w > left:
                        # 칸 경계에 걸친 견본 도형: 절반 넘게 칸 안이면 이 칸 것으로 봄 (남던 견본 스토리지, 2026-12-09)
                        ov = min(y + h, bottom) - max(y, top)
                        if h and ov / h > 0.5:
                            out.append(e)
            collect(tree)
            return out
        t_top, t_bot = row_box(i_tobe)
        inside = inside_of(t_top, t_bot)
        cnt = {}
        pics = [pc for e in inside for pc in ([e] if e.tag == qn("p:pic") else list(e.iter(qn("p:pic"))))]
        a_inside = inside_of(*row_box(i_asis)) if i_asis is not None else []
        pics += [pc for e in a_inside for pc in ([e] if e.tag == qn("p:pic") else list(e.iter(qn("p:pic"))))]
        for pc in pics:
            cnt[_blip_rid(pc)] = cnt.get(_blip_rid(pc), 0) + 1
        icon = None
        if cnt:
            rid = max(cnt, key=cnt.get)
            icon = deepcopy(next(pc for pc in pics if _blip_rid(pc) == rid))
        for e in inside:
            if e.getparent() is not None:
                e.getparent().remove(e)
        areas = {"tobe": (left + 60000, t_top + 40000, right - left - 120000, t_bot - t_top - 80000), "asis": None}
        cells = {"tobe": trs[i_tobe].findall(qn("a:tc"))[1] if len(trs[i_tobe].findall(qn("a:tc"))) > 1 else None}
        if i_asis is not None:
            a_top, a_bot = row_box(i_asis)
            areas["asis"] = (left + 60000, a_top + 40000, right - left - 120000, a_bot - a_top - 80000)
            tcs = trs[i_asis].findall(qn("a:tc"))
            cells["asis"] = tcs[1] if len(tcs) > 1 else None
            areas["asis_shapes"] = a_inside
        return slide, idx, areas, icon, False, cells
    sl, _ = _rack_target(prs, 10 ** 6)
    return sl, len(prs.slides) - 1, {"tobe": (int(W * 0.04), int(H * 0.2), int(W * 0.92), int(H * 0.77)), "asis": None}, None, True, {}


def _tc_clear(tc):
    """표 칸 글자를 비움 (서식은 첫 문단 그대로)"""
    if tc is None:
        return
    txb = tc.find(qn("a:txBody"))
    if txb is None:
        return
    ps = txb.findall(qn("a:p"))
    for p_ in ps[1:]:
        txb.remove(p_)
    if ps:
        for r in ps[0].findall(qn("a:r")) + ps[0].findall(qn("a:br")):
            ps[0].remove(r)


def fill_hw_config(prs, cfg, log):
    slide, idx, areas, icon, new, cells = _hw_target(prs)
    snaps = {id(slide): (slide, _arch_snapshot(slide))}
    servers, devices = cfg["servers"], cfg["devices"]
    a_srv, a_dev = [x for x in servers if x.get("asis")], [x for x in devices if x.get("asis")]
    t_srv, t_dev = [x for x in servers if not x.get("asis")], [x for x in devices if not x.get("asis")]
    n_new = len(t_srv)
    # TO-BE = AS-IS 장비를 그대로 내려 그리고 + 추가(신규) 장비 (2026-12-10). 상태 색(증설·해지 등)은 TO-BE에서만,
    # AS-IS 줄은 지금 모습이라 모두 '투자없음'(흰색)으로. 시트가 TO-BE 줄을 따로 적었으면(OPT tobe=full) 그대로 씀
    if (cfg.get("opts") or {}).get("tobe") == "full":
        n_new = max(0, len(t_srv) - len(a_srv))
    else:
        t_srv, t_dev = a_srv + t_srv, a_dev + t_dev
    a_srv = [dict(x, status="투자없음") for x in a_srv]
    a_dev = [dict(x, status="투자없음") for x in a_dev]
    gen = _id_gen(slide)
    nos = [idx + 1]
    split = (a_srv or a_dev) and (t_srv or t_dev) and not new and areas.get("asis") is not None \
        and _split_pages((cfg.get("opts") or {}).get("split"), len(a_srv), n_new, HW_SPLIT_AT)
    if split:   # 서버가 많으면 AS-IS·TO-BE를 한 쪽씩 (2026-12-09): 이 쪽 = AS-IS, 바로 뒤 복사한 쪽 = TO-BE
        for e in areas.get("asis_shapes") or []:
            if e.getparent() is not None:
                e.getparent().remove(e)
        _tc_clear(cells.get("asis"))
        dup = duplicate_slide(prs, slide, idx)
        snaps[id(dup)] = (dup, _arch_snapshot(dup))
        _draw_hw(slide, _hw_one_row(slide, "asis"), a_srv, a_dev, icon, gen)
        _draw_hw(dup, _hw_one_row(dup, "tobe"), t_srv, t_dev, icon, _id_gen(dup))
        nos.append(idx + 2)
    elif a_srv or a_dev:   # 기존 장비 → AS-IS 줄 (2026-12-09). 그 칸의 견본 'N/A'·도형은 지움
        if areas.get("asis") is None:   # AS-IS 칸이 없는 쪽: 영역 위 40%를 AS-IS로
            ax, ay, aw, ah = areas["tobe"]
            areas["asis"] = (ax, ay, aw, int(ah * 0.4))
            areas["tobe"] = (ax, ay + int(ah * 0.42), aw, int(ah * 0.58))
        else:
            for e in areas.get("asis_shapes") or []:
                if e.getparent() is not None:
                    e.getparent().remove(e)
            _tc_clear(cells.get("asis"))
        _draw_hw(slide, areas["asis"], a_srv, a_dev, icon, gen)
    if not split:
        _draw_hw(slide, areas["tobe"], t_srv, t_dev, icon, gen)
    if new:   # 새 쪽: 제목과 범례
        from pptx.util import Pt
        if slide.shapes.title is not None:
            slide.shapes.title.text_frame.text = "Technical Architecture 변화 (HW Configuration)"
            slide.shapes.title.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
        W, H = prs.slide_width, prs.slide_height
        S = slide.shapes
        lx, ly = W * 0.6, H * 0.12
        for i, k in enumerate(HW_NETS):
            y = ly + i * H * 0.014
            _hw_line(S, lx, y, lx + W * 0.05, y, k)
            _hw_write(_hw_box(S, lx + W * 0.055, y - H * 0.007, W * 0.12, H * 0.014, line=None), [HW_NET_STYLE[k][2]], 6,
                      bold_first=False, color=HW_NET_STYLE[k][0])
        for i, (st, fill) in enumerate(HW_STATUS_FILL.items()):
            _hw_write(_hw_box(S, W * 0.78 + i * W * 0.052, ly, W * 0.048, H * 0.03, fill=fill, line="7F7F7F"), [st], 7, bold_first=False)
    sts = [sv["status"] for sv in servers + devices]
    buy = any(x in ("신규", "증설") for x in sts)
    summary = ("증설" if any(x in ("투자없음", "증설", "해지") for x in sts) else "신규 구축") if buy else "변경사항 없음"
    top = areas["asis"][1] if areas.get("asis") else areas["tobe"][1]
    for sl in ([slide, prs.slides[idx + 1]] if split else [slide]) if not new else []:
        # 소제목 '■ 업무명 : …'을 구매 내용에 맞게 (신규만 = 신규 구축, 기존과 함께 = 증설, 구매 없음 = 변경사항 없음)
        for sh in sl.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip().startswith("■") and sh.top < top:
                para = sh.text_frame.paragraphs[0]
                txt = para.text
                head = txt.split(":")[0].rstrip() if ":" in txt else txt.rstrip()
                if para.runs:
                    para.runs[0].text = f"{head} : {summary}"
                    for r in para.runs[1:]:
                        r._r.getparent().remove(r._r)
                break
    for sl_, before_ in snaps.values():
        _arch_wrap(sl_, before_)
    vm_n = sum(len(v) for s_ in servers for _, v in s_["vmhosts"])
    log.append(f"[완료] HW 구성도: TO-BE 편집값 서버 {len(t_srv)}묶음·장비 {len(t_dev)}개·VM {vm_n}개"
               + (f" (AS-IS 서버 {len(a_srv)}묶음·장비 {len(a_dev)}개)" if a_srv or a_dev else "")
               + f" → 슬라이드 {', '.join(map(str, nos))}" + (" (새 쪽)" if new else "")
               + (" (AS-IS·TO-BE 쪽 나눔)" if split else ""))


def _hw_one_row(slide, keep):
    """쪽 나눌 때: '구분/구성' 표에서 다른 구역 줄을 지우고 남는 줄을 두 줄 높이로. 그릴 영역을 돌려줌"""
    shp = next(x for x in slide.shapes if x.has_table and _hdr(x.table) == ["구분", "구성"])
    tbl = shp.table._tbl
    trs = tbl.findall(qn("a:tr"))
    name = lambda tr: "".join(t.text or "" for t in tr.findall(qn("a:tc"))[0].iter(qn("a:t"))).strip().upper().replace(" ", "")  # noqa: E731
    want, other = ("AS-IS", "TO-BE") if keep == "asis" else ("TO-BE", "AS-IS")
    k = next((tr for tr in trs if name(tr) == want), trs[-1] if keep == "tobe" else trs[-2])
    o = next((tr for tr in trs if name(tr) == other), trs[-2] if keep == "tobe" else trs[-1])
    k.set("h", str(int(k.get("h")) + int(o.get("h"))))
    tbl.remove(o)
    trs = tbl.findall(qn("a:tr"))
    top = shp.top + sum(int(tr.get("h")) for tr in trs[:trs.index(k)])
    left = shp.left + shp.table.columns[0].width
    right = shp.left + shp.width
    # 다른 구역 칸 자리에 있던 도형(없앤 줄의 견본)은 지움 — 표 높이는 그대로라 남는 줄이 그 자리를 씀
    return (left + 60000, top + 40000, right - left - 120000, int(k.get("h")) - 80000)


def _hw_box(S, x, y, w, h, fill=None, line="7F7F7F", lw=0.75, shape=1):
    from pptx.util import Pt
    sh = S.add_shape(shape, int(x), int(y), max(1, int(w)), max(1, int(h)))
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = _rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = _rgb(line)
        sh.line.width = Pt(lw)
    else:
        sh.line.fill.background()
    _no_style(sh)
    return sh


def _hw_write(sh, lines, size, bold_first=True, color="000000", sub=0.85):
    """sub (2026-12-16 강재규): 첫 줄(호스트·장비명) 아래 줄은 일반체 · 크기 × sub"""
    from pptx.util import Pt, Emu
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    tf = sh.text_frame
    tf.margin_left = tf.margin_right = Emu(15000)
    tf.margin_top = tf.margin_bottom = 0
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i, s_ in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = s_
        r.font.size = Pt(size if i == 0 else round(size * sub * 2) / 2)
        r.font.bold = bold_first and i == 0
        r.font.color.rgb = _rgb(color)
        _hw_font(r)
    return sh


HW_FONT = "맑은 고딕"   # (2026-12-17 강재규) 템플릿 기본(굵고 넓은 HY 계열)보다 좁고 가벼워 작은 칸에 잘 들어감


def _hw_font(run):
    """글꼴 이름을 영문·한글 모두 HW_FONT로 (python-pptx font.name은 영문만 바꿈)"""
    from pptx.oxml.ns import qn
    run.font.name = HW_FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", HW_FONT)


HW_LW = 0.75   # 망 선 두께 하나로 (2026-12-17 강재규: 스토리지↔SAN 등 선 두께가 제각각이던 것)


def _hw_line(S, x1, y1, x2, y2, net, lw=None, ends=False):
    """망 선 (모두 HW_LW). ends: 가로 망 선 양쪽 끝 마름모 꼬리표"""
    lw = HW_LW
    from pptx.util import Pt
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    color, dash, _ = HW_NET_STYLE[net]
    c = S.add_connector(1, int(x1), int(y1), int(x2), int(y2))
    c.line.color.rgb = _rgb(color)
    c.line.width = Pt(lw)
    if dash:
        c.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if ends:
        from pptx.oxml.xmlchemy import OxmlElement
        ln = c.line._get_or_add_ln()
        for tag in ("a:headEnd", "a:tailEnd"):
            end = OxmlElement(tag)
            end.set("type", "diamond")
            end.set("w", "med")
            end.set("len", "med")
            ln.append(end)
    _no_style(c)
    return c


def _hw_device_icon(S, kind, cx, bottom, w):
    """스토리지·스위치 그림 (템플릿에 견본 그림이 없어 도형으로, 2026-12-09). 아래쪽 y를 bottom에 맞춤"""
    from pptx.enum.shapes import MSO_SHAPE
    if kind == "storage":
        iw, ih = w * 0.32, w * 0.26
        _hw_box(S, cx - iw / 2, bottom - ih, iw, ih, fill="BFBFBF", line="595959", shape=MSO_SHAPE.CAN)
        return ih
    if kind == "san":   # SAN(FC) 스위치 (2026-12-17 강재규): 남색 상자 + 주황(SAN 선 색) 테두리·포트 2줄 — 일반 스위치와 구분
        iw, ih = w * 0.6, w * 0.15
        _hw_box(S, cx - iw / 2, bottom - ih, iw, ih, fill="1F3864", line="ED7D31")
        k = 8
        pw = iw * 0.7 / (k * 1.5)
        for row in (0.22, 0.58):
            for j in range(k):
                _hw_box(S, cx - iw * 0.35 + j * pw * 1.5 + pw * 0.25, bottom - ih * (1 - row), pw, ih * 0.22, fill="F4B183", line=None)
        return ih
    iw, ih = w * 0.6, w * 0.11            # 일반 스위치: 회색 납작한 상자 + 하늘색 포트 1줄
    _hw_box(S, cx - iw / 2, bottom - ih, iw, ih, fill="404040", line="262626")
    k = 8
    pw = iw * 0.7 / (k * 1.5)
    for j in range(k):
        _hw_box(S, cx - iw * 0.35 + j * pw * 1.5 + pw * 0.25, bottom - ih * 0.7, pw, ih * 0.4, fill="9DC3E6", line=None)
    return ih


def _draw_hw(slide, area, servers, devices, icon, gen):
    """HW 구성도 한 칸(AS-IS 또는 TO-BE)을 그린다. 서버 묶음·장비는 (그림·라벨·세로 망 선·VM)을 한 그룹으로 묶어
    PowerPoint에서 옮겨도 선이 같이 움직임 (2026-12-09). 가로 망 선은 칸 전체 너비라 따로 둠"""
    from pptx.util import Pt, Emu
    from pptx.enum.text import MSO_ANCHOR
    ax, ay, aw, ah = area
    S = slide.shapes
    tree = S._spTree
    n = len(servers)
    if not servers and not devices:   # 비어 있으면 N/A
        _hw_write(_hw_box(S, ax + aw * 0.4, ay + ah * 0.4, aw * 0.2, ah * 0.2, line=None), ["N/A"], 10, bold_first=False)
        return
    fs = (1.0 if n <= 6 else max(0.75, 7 / n)) * 0.9   # (2026-12-17) 글자가 커 보여 한 단계 작게
    used = {k for s_ in servers + devices for k, v in s_["nets"].items() if v}
    # 글자 크기는 고정(8pt, 서버가 많으면 조금 작게) → 라벨 높이 = 줄 수에 맞춤 (칸 높이에 따라 글이 넘치던 것)
    lab_pt = 8 * fs
    max_lines = max([1 + len(sv["lines"]) for sv in servers] + [1])
    lab_h = Pt(lab_pt) * 1.3 * max_lines + Emu(70000)
    # 서버 그림: 템플릿 그림 크기 그대로(칸이 좁으면 줄임), 라벨 뒤로 조금 가려짐
    if icon is not None:
        ext = _xfrm(icon).find(qn("a:ext"))
        ic_w0, ic_h0 = int(ext.get("cx")), int(ext.get("cy"))
    else:
        ic_w0 = ic_h0 = int(Pt(28))
    # 위쪽 = 서비스 Active·Standby, 아래쪽 = SAN·관리용·미래로 (2026-12-16: 관리용은 원본 PPT처럼 아래쪽)
    ys = {"act": ay + ah * 0.04, "stb": ay + ah * 0.075}
    icon_bot = ys["stb"] + ah * 0.06 + ic_h0
    lab_y = icon_bot - ic_h0 * 0.12
    # (2026-12-17 강재규 메모) 아래쪽 선 순서 = 미래로 · 관리용 · SAN (SAN이 장비 줄에 가장 가까워 SAN 스위치까지 곧은 선)
    ys["mir"] = lab_y + lab_h + ah * 0.05
    ys["mgmt"] = ys["mir"] + ah * 0.035
    ys["san"] = ys["mgmt"] + ah * 0.035
    if not servers:   # 장비만: 망 선을 칸 가운데쯤에
        ys["mir"], ys["mgmt"], ys["san"] = ay + ah * 0.3, ay + ah * 0.335, ay + ah * 0.37
    low_y = max(ys["mir"], ys["mgmt"], ys["san"])
    x_l, x_r = ax + aw * 0.01, ax + aw * 0.99
    for k in HW_NETS:
        if k in used:
            _hw_line(S, x_l, ys[k], x_r, ys[k], k, ends=True)
    # 서버 칸 폭 (2026-12-16): 같은 폭으로 나누면 VM이 많은 묶음은 VM 글이 넘치고, VM 없는 칸 아래는 비어 있었음.
    #   칸마다 필요한 폭 = max(라벨 글 폭, VM 칸 수 × VM 이름 폭, 서버 그림 폭) 비율로 나눔 (실제 심의 문서 배치와 같게)
    vm_pt = 6.5 * fs

    def _need(sv):
        lab = max(_text_em_fine(x) for x in [sv["title"]] + sv["lines"]) * lab_pt * 12700 * 1.08 + 220000
        vms = [v for _, vs in sv["vmhosts"] for v in vs] + [h for h, _ in sv["vmhosts"]]
        vm = (max(_text_em_fine(v) for v in vms) * vm_pt * 12700 / 0.84 + 60000) * len(sv["vmhosts"]) if vms else 0
        return max(lab, vm, ic_w0 * min(max(sv["qty"], 1), 6) * 1.1)
    needs = [_need(sv) for sv in servers]
    # (2026-12-17 강재규) 서버·VM 칸을 필요한 폭보다 넓히지 않음(여백 최소). 남는 폭은 장비(스토리지·SAN 스위치) 자리로
    #   가운데 서버 사이에 한 덩어리로 비워 두고, 나머지는 서버 사이에 고르게
    low_devs = [d for d in devices if (d.get("kind") or "") in ("storage", "san")]
    dev_need = 0
    if low_devs:
        stos_ = [d for d in low_devs if d.get("kind") == "storage"] or low_devs
        dn = max(_text_em_fine(t) for d in stos_ for t in [d["title"]] + d["lines"]) * 8 * fs * 12700 + 200000
        dev_need = min(max(dn, aw * 0.07), aw * 0.16) * len(stos_) + aw * 0.02
        for d in low_devs:   # 이중화 SAN 스위치 라벨(스토리지 오른쪽) 자리
            if d.get("kind") == "san" and d["qty"] > 1 and stos_ is not low_devs:
                dev_need += max(_text_em_fine(t) for t in [d["title"]] + d["lines"]) * 8 * fs * 12700 + 120000 + aw * 0.01
    # 오른쪽 끝 일반 스위치 자리도 비워 둠 (서버 칸과 겹치지 않게)
    on_sw = [d for d in devices if (d.get("kind") or "switch") == "switch" and not d["nets"].get("act")
             and not d["nets"].get("stb") and (d["nets"].get("mir") or d["nets"].get("mgmt"))]
    sw_res = sum(max(_text_em_fine(t) for t in [d["title"]] + d["lines"]) * 6.5 * fs * 12700 + 140000 + aw * 0.04
                 for d in on_sw)
    room_w = aw * 0.98 - sw_res
    scale_ = min(1.0, room_w / max(sum(needs) + dev_need, 1))
    slots = [w * scale_ for w in needs]
    spare = max(room_w - sum(slots), 0)
    mid_i = n // 2 if low_devs and n > 1 else None
    hole = min(spare, dev_need * scale_) if mid_i is not None else 0
    pad = (spare - hole) / (n + 1) if n else 0
    starts = []
    x_ = ax + aw * 0.01 + pad
    hole_c = None   # 비워 둔 장비 자리 가운데 x
    for i in range(n):
        if i == mid_i:
            hole_c = x_ + hole / 2
            x_ += hole
        starts.append(x_)
        x_ += slots[i] + pad
    vm_top = low_y + ah * 0.04
    vm_spans = []   # VM 칸이 차지한 가로 범위 (아래 장비를 그 사이 빈 곳에 두려고, 2026-12-16)
    # VM 글자 크기는 모든 서버가 같게 (2026-12-17 강재규: 좌우 VM 박스 글자 크기가 달라 보이던 것) — 가장 좁은 칸에 맞춘 크기
    host_pt, vm_name_pt = vm_pt, vm_pt * 0.9
    for i, sv in enumerate(servers):
        if not sv["vmhosts"]:
            continue
        lw0 = slots[i] * 0.92
        hw0 = min(lw0 / len(sv["vmhosts"]), lw0 * 0.75)
        for host, vms in sv["vmhosts"]:
            hn = host.replace("P4M-", "")
            host_pt = min(host_pt, _sw_fit(hn, hw0 * 0.94, vm_pt, 4.0))
            vm_name_pt = min([vm_name_pt] + [_sw_fit(v, hw0 * 0.84, vm_pt * 0.9, 4.0) for v in vms])
    for i, sv in enumerate(servers):
        G = S.add_group_shape()
        G.name = f"HW {sv['title']}"
        GS = G.shapes
        slot = slots[i]
        lw_ = slot * 0.92
        cx = starts[i] + slot / 2
        k = max(1, min(sv["qty"], 6))
        sc = min(1.0, lw_ / k / ic_w0)
        iw, ih = ic_w0 * sc, ic_h0 * sc
        x0 = cx - iw * k / 2
        for j in range(k):
            ix = x0 + j * iw
            if icon is not None:
                pic = _reid(deepcopy(icon), gen)
                _set_xy(pic, x=ix, y=icon_bot - ih, cx=iw, cy=ih)
                G._element.append(pic)
            else:
                _hw_box(GS, ix + iw * 0.1, icon_bot - ih, iw * 0.8, ih, fill="D9D9D9", line="595959")
                for z in range(3):
                    _hw_box(GS, ix + iw * 0.2, icon_bot - ih * (0.8 - z * 0.2), iw * 0.6, 0, line="595959", lw=0.5)
            # 위쪽 망: 아이콘마다 Active·Standby 세로선
            for off, net in ((-0.15, "act"), (0.15, "stb")):
                if sv["nets"].get(net):
                    lx = ix + iw * (0.5 + off)
                    _hw_line(GS, lx, ys[net], lx, icon_bot - ih * 0.95, net)
        need = max(_text_em_fine(x) for x in [sv["title"]] + sv["lines"]) * lab_pt * 12700 * 1.08 + 220000
        wl = min(max(need, iw * k + iw * 0.3), slot)   # 글 길이에 맞춤 (좌우 여백 줄임)
        lab = _hw_box(GS, cx - wl / 2, lab_y, wl, lab_h, fill=HW_STATUS_FILL.get(sv["status"], "CFEEFD"), line="7F7F7F")
        _hw_write(lab, [sv["title"]] + sv["lines"], lab_pt)
        for off, net in ((-0.15, "san"), (0.0, "mgmt"), (0.15, "mir")):
            if sv["nets"].get(net):
                lx = cx + wl * off
                _hw_line(GS, lx, lab_y + lab_h, lx, ys[net], net)
        # VM: 호스트(연한 주황) 안에 VM(진한 주황)
        hosts = sv["vmhosts"]
        if hosts:
            hw = min(lw_ / len(hosts), lw_ * 0.75)
            hx0 = cx - hw * len(hosts) / 2
            for h_i, (host, vms) in enumerate(hosts):
                gh = ah * 0.04
                hh = gh * (len(vms) + 1) + ah * 0.012
                hx = hx0 + h_i * hw
                hb = _hw_box(GS, hx + hw * 0.03, vm_top, hw * 0.94, hh, fill="FDE3D3", line=None)
                hname = host.replace("P4M-", "")
                _hw_write(hb, [hname], host_pt, bold_first=True)   # 호스트명 굵게 (모든 서버 같은 크기)
                hb.text_frame.vertical_anchor = MSO_ANCHOR.TOP
                hb.text_frame.word_wrap = False
                # VM 이름은 칸 폭에 맞춰 한 줄 (2026-12-16: 'DM25-INFRA-01'이 두 줄로 꺾여 칸을 넘던 것)
                vsize = vm_name_pt   # VM 이름은 일반체·작게 (모든 서버 같은 크기)
                for v_i, vm in enumerate(vms):
                    gb = _hw_box(GS, hx + hw * 0.08, vm_top + gh * (v_i + 1), hw * 0.84, gh * 0.85, fill="F7C4A6", line=None)
                    _hw_write(gb, [vm], vsize, bold_first=False)
                    gb.text_frame.word_wrap = False
                vm_spans.append((hx + hw * 0.03, hx + hw * 0.97, vm_top + hh))
        GS._recalculate_extents()
    # 일반 스위치 (2026-12-17 강재규 메모): 서비스(Active·Standby) 망이 없는 스위치(1G private 등)는 장비 줄이 아니라
    #   망 선 오른쪽 끝에, 연결된 선(미래로·관리용 — 망 연결 칸에서 고른 것)을 덮는 회색 상자로. 선이 이 스위치에서 끝남
    online = [d for d in devices if (d.get("kind") or "switch") == "switch" and not d["nets"].get("act")
              and not d["nets"].get("stb") and (d["nets"].get("mir") or d["nets"].get("mgmt"))]
    devices = [d for d in devices if d not in online]
    for j, d in enumerate(online):
        G = S.add_group_shape()
        G.name = f"HW {d['title']}"
        GS = G.shapes
        nets_ = [k for k in ("mir", "mgmt") if d["nets"].get(k)]
        txt = [d["title"]] + d["lines"] + ([f"x {d['qty']}"] if d["qty"] > 1 else [])
        pt_ = 7 * fs
        # (2026-12-17 강재규: 선 위에 떠 있는 것처럼 보이던 것) 망 선 아래 오른쪽에 스위치 그림 + 라벨,
        #   연결한 망 선(미래로·관리용)에서 다른 장비처럼 세로선으로 내려 연결이 보이게
        bh = Pt(pt_) * 1.25 * len(txt) + Emu(40000)
        bw = max(_text_em_fine(t) for t in txt) * pt_ * 12700 + 140000
        bx = ax + aw * 0.985 - bw - j * (bw + aw * 0.03)
        iw_ = min(bw * 0.8, aw * 0.07)
        ih_ = iw_ * 0.11 / 0.6
        top_ = low_y + ah * 0.035   # 그림 위 끝
        _hw_device_icon(GS, "switch", bx + bw / 2, top_ + ih_, iw_ / 0.6)
        b_ = _hw_box(GS, bx, top_ + ih_ + Emu(15000), bw, bh, fill="D9D9D9", line="7F7F7F")
        _hw_write(b_, txt, pt_)
        for k_i, net in enumerate(nets_):
            lx = bx + bw / 2 + (k_i - (len(nets_) - 1) / 2) * iw_ * 0.3
            _hw_line(GS, lx, ys[net], lx, top_, net)
        vm_spans.append((bx, bx + bw, top_ + ih_ + bh))   # 아래 장비 줄 선이 피해 가게
        GS._recalculate_extents()
    # 아래 줄 장비 (스토리지·SAN 스위치·스위치): 그림 + 라벨 + 망 선을 한 그룹으로
    if devices:
        # SAN 스위치 이중화 (2026-12-16): 수량 2 이상 SAN 스위치는 스토리지 위에 스위치 그림을 수량만큼 두고
        # 스위치마다 모든 스토리지로 교차 연결 (원본 PPT·DBMS 쪽과 같은 모양). 스토리지가 없으면 줄에 그대로
        has_sto = any((d.get("kind") or "") == "storage" for d in devices)
        dh = Pt(8 * fs) * 1.3 * 3 + Emu(70000)
        dy = ay + ah - dh - ah * 0.01
        lo, hi = ax + aw * 0.01, ax + aw * 0.99
        gaps, cur_ = [], lo
        for a_, b_, _ in sorted(vm_spans):
            if a_ > cur_:
                gaps.append((cur_, a_))
            cur_ = max(cur_, b_)
        if cur_ < hi:
            gaps.append((cur_, hi))
        vm_bot = max([y_ for _, _, y_ in vm_spans] + [0])

        def place(pairs):
            """장비 줄 자리 (2026-12-16, 실제 심의 문서처럼): 스토리지(+ 이중화 SAN 스위치) 덩어리를 VM 칸 사이 가장 넓은 빈 곳 가운데에,
            나머지 장비는 가까운 다른 빈 곳. 그래도 VM 칸을 지나가는 세로선은 route가 VM 칸 아래에서 꺾어 빈 곳으로 올림
            → (줄 장비, 장비 칸 폭, {id: x}, 덩어리 가로 범위)"""
            row = [d for d in devices if d not in pairs]
            # 장비 칸 폭 = 가장 긴 라벨 글 + 여백 (자리가 넉넉해도 0.16 넘지 않음)
            dneed = max(_text_em_fine(t) for d in row for t in [d["title"]] + d["lines"]) * 8 * fs * 12700 + 200000 if row else 0
            dw = min(aw * 0.16, aw * 0.9 / max(len(row), 1), max(dneed, aw * 0.07))   # 가운데 비워 둔 자리와 같은 셈
            xs_of = {}
            stos = [d for d in row if (d.get("kind") or "") == "storage"]
            oths = [d for d in row if d not in stos]
            cw = dw * len(stos)
            ext = max((max(_text_em_fine(t) for t in [p_["title"]] + p_["lines"]) * 8 * fs * 12700 + 120000 + aw * 0.01
                       for p_ in pairs), default=0)   # 스토리지 오른쪽 SAN 스위치 라벨 폭
            if vm_spans and row:
                # 비워 둔 가운데 자리가 있으면 그 빈 곳 (2026-12-17: 오른쪽 끝 빈 곳이 더 넓어 장비가 그리로 가고 가운데만 벌어져 보이던 것)
                hit_ = [g for g in gaps if hole_c is not None and g[0] <= hole_c <= g[1]]
                g = hit_[0] if hit_ else max(gaps, key=lambda g: g[1] - g[0]) if gaps else (lo, hi)
                c0 = min(max((g[0] + g[1]) / 2 - (cw + ext) / 2, lo), hi - cw - ext)
                for j, d in enumerate(stos):
                    xs_of[id(d)] = c0 + dw * j
                used_ = (c0, c0 + cw + ext)   # 덩어리 + 오른쪽 SAN 스위치 라벨 자리
                rest = [(max(g0, used_[1]) if g0 < used_[1] < g1 else g0, min(g1, used_[0]) if g0 < used_[0] < g1 else g1)
                        for g0, g1 in gaps if not (used_[0] <= g0 and g1 <= used_[1])]
                ow = dw * len(oths)
                fit = [g_ for g_ in rest if g_[1] - g_[0] >= ow]
                if fit:
                    g2 = min(fit, key=lambda g_: abs((g_[0] + g_[1]) / 2 - (c0 + cw / 2)))
                    right = (g2[0] + g2[1]) / 2 - ow / 2
                else:
                    right = used_[1]
                    if right + ow > hi:
                        right = used_[0] - ow
                for j, d in enumerate(oths):
                    xs_of[id(d)] = right + dw * j
                span = used_
            else:
                d0_ = ax + aw / 2 - dw * len(row) / 2
                span = (d0_, d0_ + dw * len(row))
            return row, dw, xs_of, span

        # 스토리지 위에 스위치를 올릴 자리가 있는지: 덩어리가 놓일 자리 위 VM 칸 아래 ~ 스토리지 그림 위.
        # 없으면 이중화 스위치를 장비 줄 안에서 위아래로 겹쳐 그림
        pairs = [d for d in devices if has_sto and d.get("kind") == "san" and d["qty"] > 1]
        if pairs:
            row, dw, xs_of, span = place(pairs)
            floor_ = max([y_ for a_, b_, y_ in vm_spans if a_ < span[1] and b_ > span[0]] + [low_y])
            # (2026-12-16) 자리가 좁아도 스위치를 겹쳐 쌓지 않음: 스토리지 위 간격만 줄여 나란히 + 교차선
        if not pairs:
            row, dw, xs_of, span = place([])

        def route(GS_, x_, y_from, net):
            """장비에서 망 선까지 세로선. VM 칸을 지나가면 VM 칸 아래에서 가까운 빈 곳으로 꺾어 올림"""
            hit = vm_bot and y_from > vm_bot and any(a_ - 30000 <= x_ <= b_ + 30000 for a_, b_, _ in vm_spans)
            if not hit:
                _hw_line(GS_, x_, ys[net], x_, y_from, net)
                return
            gx = min((min(max(x_, g0 + 60000), g1 - 60000) for g0, g1 in gaps if g1 - g0 > 120000),
                     key=lambda v: abs(v - x_), default=x_)
            jy = vm_bot + (y_from - vm_bot) * (0.35 if net == "san" else 0.55 if net == "mgmt" else 0.75)
            _hw_line(GS_, x_, jy, x_, y_from, net)
            _hw_line(GS_, gx, jy, x_, jy, net)
            _hw_line(GS_, gx, ys[net], gx, jy, net)
        d0 = ax + aw / 2 - dw * len(row) / 2
        sto_tops = []
        sto_right = 0
        for i, d in enumerate(row):
            G = S.add_group_shape()
            G.name = f"HW {d['title']}"
            GS = G.shapes
            kind = d.get("kind") or "switch"
            stack_ = kind == "san" and d["qty"] > 1   # 자리가 좁을 때 이중화: 스위치 그림을 위아래로 수량만큼
            txt = [d["title"]] + d["lines"] + ([f"x {d['qty']}"] if d["qty"] > 1 and kind != "storage" and not stack_ else [])
            need = max(_text_em_fine(t) for t in txt) * 8 * fs * 12700 + 120000
            w = min(dw * 0.84, need)   # 글 길이에 맞춤 (좌우 여백 최소화)
            x = xs_of.get(id(d), d0 + i * dw) + (dw - w) / 2
            if stack_:
                one = 0
                for j in range(min(d["qty"], 3)):
                    one = _hw_device_icon(GS, kind, x + w / 2, dy - Emu(15000) - j * (one * 1.35), dw * 0.84)
                ih = one * (1 + 1.35 * (min(d["qty"], 3) - 1))
            else:
                ih = _hw_device_icon(GS, kind, x + w / 2, dy - Emu(15000), dw * 0.84)
            if kind == "storage":
                sto_tops.append((x + w / 2, dy - Emu(15000) - ih))
                sto_right = max(sto_right, x + w)
            b = _hw_box(GS, x, dy, w, dh, fill=HW_STATUS_FILL.get(d["status"], "CFEEFD"), line="7F7F7F")
            _hw_write(b, txt, 8 * fs)
            via_sw = kind == "storage" and bool(pairs)   # 이중화 SAN 스위치가 있으면 스토리지 SAN은 스위치를 거침 (직접 선 없음)
            for off, net in ((-0.1, "san"), (0.0, "mgmt"), (0.1, "mir")):
                if d["nets"].get(net) and not (via_sw and net == "san"):
                    lx = x + w * (0.5 + off)
                    route(GS, lx, dy - ih - Emu(15000), net)
            GS._recalculate_extents()
        for d in pairs:
            G = S.add_group_shape()
            G.name = f"HW {d['title']}"
            GS = G.shapes
            k = min(d["qty"], 4)
            iw = min(dw * 0.5, aw * 0.07)
            mid = sum(c for c, _ in sto_tops) / len(sto_tops)
            top_s = min(t for _, t in sto_tops)
            ih0 = iw / 0.6 * 0.15
            room_ = top_s - (floor_ + ih0 + ah * 0.015)          # 스토리지 위 ~ 그 자리 VM 칸 아래
            bot = top_s - max(min(dh * 0.9, room_), dh * 0.35)
            xs = [mid + (j - (k - 1) / 2) * iw * 1.3 for j in range(k)]
            ih = 0
            for cx_ in xs:
                ih = _hw_device_icon(GS, "san", cx_, bot, iw / 0.6)
                if d["nets"].get("san"):
                    route(GS, cx_ - iw * 0.12, bot - ih, "san")
                if d["nets"].get("mgmt"):   # 관리 포트 (2026-12-17 메모 그림)
                    route(GS, cx_ + iw * 0.12, bot - ih, "mgmt")
                for scx, stop in sto_tops:
                    _hw_line(GS, cx_, bot, scx, stop, "san")
            txt = [d["title"]] + d["lines"]
            w = max(_text_em_fine(t) for t in txt) * 8 * fs * 12700 + 120000
            # 라벨: 스토리지 상자 오른쪽, 스위치 그림 아래 높이 (서버 칸·망 선과 겹치지 않게)
            lb = _hw_box(GS, max(sto_right, xs[-1] + iw * 0.75) + aw * 0.008, bot + ah * 0.01, w, dh * 0.75 if len(txt) < 3 else dh,
                         fill=HW_STATUS_FILL.get(d["status"], "CFEEFD"), line="7F7F7F")
            _hw_write(lb, txt, 8 * fs)
            GS._recalculate_extents()


# ===========================================================================
# 사람이 직접 고칠 곳 노란색 표시 (2026-12-09)
#   ITAM이 값을 모르는 칸: 비용 내역 단가·금액·CIS('확인필요'·빈칸)·표준 여부·예가확인 방식, SW 자원 현황 빈 구매·최종 수량(자사SW),
#   HW 자원 현황 빈 용도 → 칸 바탕 노란색 / 과제 상세 '- 추진 사유'처럼 내용 없이 제목만 있는 줄 → 글자 노란 형광
# ===========================================================================
TODO_YELLOW = "FFFF00"
TODO_EMPTY = {"", "확인필요", "-확인필요"}
TODO_COLS = {"비용": ("단가", "금액", "CISCODE", "장비표준", "예가확인"), "SW": ("구매수량", "최종수량"), "HW": ("용도",)}
TODO_KEY_COL = {"비용": "제품명", "SW": "제품명", "HW": "제품명"}
TODO_LINE = re.compile(r"^\s*-\s*추진\s*사유\s*:?\s*$")


def _head_cols(tbl, hr):
    """열마다 머리글 글자를 이어 붙인 것 (공백 없이)"""
    return [_norm("".join(tbl.cell(r, c).text for r in range(hr))) for c in range(len(tbl.columns))]


def _highlight(run):
    from pptx.oxml.xmlchemy import OxmlElement
    rpr = run._r.get_or_add_rPr()
    old = rpr.find(qn("a:highlight"))
    if old is not None:
        rpr.remove(old)
    hl = OxmlElement("a:highlight")
    clr = OxmlElement("a:srgbClr")
    clr.set("val", TODO_YELLOW)
    hl.append(clr)
    after = [qn(t) for t in ("a:uLnTx", "a:uLn", "a:uFillTx", "a:uFill", "a:latin", "a:ea", "a:cs", "a:sym",
                             "a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst")]
    nxt = next((ch for ch in rpr if ch.tag in after), None)
    if nxt is not None:
        nxt.addprevious(hl)
    else:
        rpr.append(hl)


def mark_todo(prs, log, sigs=None):
    from pptx.dml.color import RGBColor
    sigs = sigs or {k: SIGNATURES[k] for k in TODO_COLS}
    cells = lines = 0
    for slide in prs.slides:
        for shp in slide.shapes:
            if shp.has_table:
                kind = next((k for k, f in sigs.items() if k in TODO_COLS and f(_hdr(shp.table))), None)
                if not kind:
                    continue
                tbl = shp.table
                hr = header_row_count(tbl)
                heads = _head_cols(tbl, hr)
                key = next((i for i, h in enumerate(heads) if h.startswith(TODO_KEY_COL[kind])), None)
                cols = [i for i, h in enumerate(heads) if any(h.startswith(w) or w in h for w in TODO_COLS[kind])]
                if key is None or not cols:
                    continue
                for r in range(hr, len(tbl.rows)):
                    if not _norm(tbl.cell(r, key).text) or tbl.cell(r, key).is_spanned:
                        continue   # 소계·합계 등 제목 줄
                    for c in cols:
                        cell = tbl.cell(r, c)
                        if cell.is_spanned or _norm(cell.text) not in TODO_EMPTY:
                            continue
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = RGBColor.from_string(TODO_YELLOW)
                        cells += 1
        for shp in _iter_text_shapes(slide.shapes):
            for para in shp.text_frame.paragraphs:
                if para.runs and TODO_LINE.match("".join(r.text for r in para.runs)):
                    for run in para.runs:
                        if run.text.strip():
                            _highlight(run)
                    lines += 1
    log.append(f"[표시] 직접 고칠 곳 노란색: 표 칸 {cells}개, 글 {lines}줄")
    return cells + lines


# ===========================================================================
# 실행
# ===========================================================================
# 전체 실행 순서:
#   1) 엑셀을 값 모드(data_only)로 읽음 → 2) 템플릿 PPT 열기 → 3) 제목 업무명 교체
#   4) 표 5종 작성 → 5) 구성도 작성 → 6) PPT 저장 → 7) 배포용 엑셀 저장 (MAKE_DIST_EXCEL)
#   반환: (저장한 PPT 경로, 처리 로그 목록)
def run(excel_path, template_path, out_path=None, mark=True):
    # mark: 직접 고칠 곳 노란색 표시. 바탕 PPT에 바꿔 끼울 때는 바꿔 끼운 뒤(원본 값을 살린 뒤) ppt_merge에서 표시
    excel_path, template_path = Path(excel_path), Path(template_path)
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    if SRC_SHEET not in wb.sheetnames:
        raise SystemExit(f"'{SRC_SHEET}' 시트가 없습니다: {excel_path.name}")
    sh = Sheet(wb[SRC_SHEET])
    cpu_db = CpuDB(wb)

    prs = Presentation(str(template_path))
    where = "exe 옆 make_ppt.py" if __import__("os").environ.get("INVESTPPT_EXTERNAL") else ("exe 내장" if getattr(sys, "frozen", False) else "make_ppt.py")
    log = [f"[버전] {SCRIPT_VERSION} / {where}"]
    if sh.off:
        log.append(f"[알림] '{SRC_SHEET}' 시트 앞쪽 빈 열 {sh.off}칸을 건너뛰고 읽음")
    # 과제 여러 개를 묶은 심의: 제목은 업무명('과제' 시트), 추진 내용 표는 과제마다 한 쪽
    projects = read_projects(wb)
    if projects:
        log.append(f"[과제] {len(projects[1])}개: {', '.join(projects[1])}")
    #   과제 쪽 제목을 먼저 과제명으로 바꾸고(템플릿 제목 모양 그대로일 때 바꿔야 규칙에 맞음), 나머지 쪽은 업무명으로
    project_slides = []
    if projects:
        try:
            per = [(p, build_추진내용(sh, project=p)) for p in projects[1]]
            project_slides = place_projects(prs, "추진내용", [(p, b) for p, (b, _) in per], per[0][1][1], log)
        except Exception as e:
            log.append(f"[오류] 추진내용: {e!r}")
    task = (projects[0] if projects else "") or task_name(sh) or str(wb.properties.title or "").strip()
    replace_titles(prs, task, log,
                   slides=[sl for sl in prs.slides if sl.slide_id not in {x.slide_id for x in project_slides}] if projects else None)
    if not projects:   # 과제가 여럿이면 과제 쪽마다 과제명 (place_projects)
        retitle_head(prs, str(wb.properties.subject or "").strip(), task, log)
        kind = str(wb.properties.description or "").strip()
        if kind:   # ITAM이 만든 엑셀만 (구매 구분이 있을 때)
            line_ = str(wb.properties.category or "").strip()
            # 증설 심의는 '1Set (증설)' (분석실 ADMS27 v0.3 직접 수정본, 2026-12-11)
            fill_summary(prs, " ".join(x for x in (line_, task, kind) if x), summary_content(task, kind), log)
    fix_nowrap(prs)
    # (표 이름, 표 데이터를 만드는 함수). 표 이름은 SIGNATURES·설정 값의 키와 같음
    builders = [] if projects else [("추진내용", lambda: build_추진내용(sh))]
    builders += [
        ("변경내용", lambda: build_변경내용(sh)),
        ("HW", lambda: build_HW(sh, cpu_db)),
        ("SW", lambda: build_SW(sh)),
        ("비용", lambda: build_비용(sh, cpu_db)),
    ]
    for key, fn in builders:
        try:
            blocks, opts = fn()
            place(prs, key, blocks, opts, log)
        except Exception as e:  # 한 표가 실패해도 나머지는 계속
            log.append(f"[오류] {key}: {e!r}")

    try:
        try:   # 수식 칸(사용 가능 용량·개수 '=5+15'·필요량 '=695+7692') 계산용
            fwb = openpyxl.load_workbook(excel_path)
        except Exception:
            fwb = None
        fill_qty_basis(prs, wb, sh, cpu_db, log, task, fwb)
    except Exception as e:
        log.append(f"[오류] 수량 산정 근거: {e!r}")
    try:
        fix_qty_totals(prs, log)
    except Exception as e:
        log.append(f"[오류] 수량 합계 확인: {e!r}")
    if out_path is None:
        stamp = _now_kst().strftime("%Y%m%d_%H%M")
        out_path = excel_path.with_name(f"{excel_path.stem}_투자심의_{stamp}.pptx")
    try:
        servers, items = arch_servers(sh, cpu_db)
        sw_cfg = read_sw_config(wb)
        if sw_cfg is not None:   # ITAM 구성도 편집 'SW 아키텍처' 값이 있으면 그 값으로 다시 그림
            fill_sw_config(prs, sw_cfg, log, task)
        else:
            fill_sw_architecture(prs, servers, log)
        hw_cfg = read_hw_config(wb)
        if hw_cfg is not None:   # ITAM 구성도 편집 'HW 아키텍처' 값이 있으면 TO-BE 줄을 그 값으로 다시 그림
            fill_hw_config(prs, hw_cfg, log)
        else:
            fill_hw_architecture(prs, items, log, servers, read_vms(wb))
    except Exception as e:
        log.append(f"[오류] 구성도: {e!r}")
    try:
        fill_rack(prs, wb, log, task)
    except Exception as e:
        log.append(f"[오류] 랙 실장도: {e!r}")
    try:
        fill_lanip(prs, wb, log, task)
    except Exception as e:
        log.append(f"[오류] LAN/IP 필요 사항: {e!r}")
    try:
        dbms_pages = read_dbms(wb)
        if dbms_pages:
            fill_dbms(prs, dbms_pages, log, task)
    except Exception as e:
        log.append(f"[오류] DBMS 구성: {e!r}")
    try:
        bold_subheads(prs, log)
    except Exception as e:
        log.append(f"[오류] 소제목 굵게: {e!r}")
    try:
        if mark:
            mark_todo(prs, log)
    except Exception as e:
        log.append(f"[오류] 노란색 표시: {e!r}")
    # 슬라이드 복제·삭제 후 내부 파일 이름(slideN.xml)을 현재 순서대로 다시 매김
    prs.part.rename_slide_parts([sid.rId for sid in prs.slides._sldIdLst])
    fix_row_ids(prs)
    prs.save(str(out_path))
    log.append(f"저장: {out_path}")
    if MAKE_DIST_EXCEL:
        stamp = _now_kst().strftime("%Y%m%d_%H%M")
        dist = Path(out_path).with_name(f"{excel_path.stem}_배포용_{stamp}.xlsx")
        if dist.resolve() == excel_path.resolve():
            dist = dist.with_name(dist.stem + "_new.xlsx")
        try:
            notes = make_dist_excel(str(excel_path), str(dist))
            log.append(f"저장: {dist}" + (f" ({', '.join(notes)})" if notes else ""))
        except Exception as e:
            log.append(f"[오류] 배포용 엑셀: {e!r}")
    return str(out_path), log


# 명령줄 인수가 2개 이상이면 (엑셀, 템플릿[, 출력]) 경로로 바로 실행하고 로그를 출력
# 인수가 없으면 파일 선택 창으로 엑셀과 템플릿을 고른 뒤 실행하고 결과를 메시지 창으로 표시
def app_dir():
    """exe로 실행하면 exe가 있는 폴더, 파이썬으로 실행하면 make_ppt.py가 있는 폴더"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def find_template():
    """TEMPLATE_NAME 파일 경로 반환. 우선순위: 실행 폴더의 파일 → exe 안에 포함된 파일. 없으면 None"""
    local = app_dir() / TEMPLATE_NAME
    if local.is_file():
        return local
    bundled = Path(getattr(sys, "_MEIPASS", app_dir())) / TEMPLATE_NAME  # PyInstaller가 압축을 푼 임시 폴더
    if bundled.is_file():
        return bundled
    return None


# 실행 방법
#   명령줄: make_ppt.exe 엑셀 [템플릿 [출력.pptx]]  (템플릿을 생략하면 find_template 결과 사용)
#   더블클릭: 엑셀 선택 창만 표시. 템플릿을 찾지 못한 경우에만 템플릿 선택 창 추가 표시
def main():
    if len(sys.argv) >= 2:
        tp = sys.argv[2] if len(sys.argv) > 2 else find_template()
        if tp is None:
            raise SystemExit(f"템플릿을 찾을 수 없습니다: {TEMPLATE_NAME}")
        out, log = run(sys.argv[1], tp, sys.argv[3] if len(sys.argv) > 3 else None)
        print("\n".join(log))
        return
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # 선택 창·메시지 창이 다른 창 뒤에 가려지지 않도록 맨 앞에 표시
    root.update()  # 숨긴 기본 창을 먼저 화면 처리해야 Windows에서 선택 창이 바로 나타남
    root.lift()
    root.focus_force()
    xl = filedialog.askopenfilename(parent=root, title="구매 사양 엑셀 선택",
                                    filetypes=[("Excel", "*.xlsx *.xlsm"), ("All", "*.*")])
    if not xl:
        return
    tp = find_template()
    if tp is None:
        tp = filedialog.askopenfilename(parent=root, title="PPT 템플릿 선택", filetypes=[("PowerPoint", "*.pptx")])
        if not tp:
            return
    try:
        out, log = run(xl, tp)
        messagebox.showinfo("투자심의 PPT 생성 완료", "\n".join(log), parent=root)
    except BaseException as e:  # SystemExit(시트 없음 등)도 메시지로 표시
        messagebox.showerror("오류", str(e) or repr(e), parent=root)


def _report_crash():
    """main() 밖으로 나온 오류를 실행 폴더의 make_ppt_오류.txt 에 기록하고 메시지 창으로 표시
    (exe는 콘솔 창 없이 실행되므로, 이 처리가 없으면 오류가 나도 화면에 아무것도 나타나지 않음)"""
    import traceback
    msg = traceback.format_exc()
    log_path = app_dir() / "make_ppt_오류.txt"
    try:
        log_path.write_text(msg, encoding="utf-8")
    except OSError:
        log_path = None
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        r.attributes("-topmost", True)
        messagebox.showerror("make_ppt 오류", msg[-1500:] + (f"\n\n기록 파일: {log_path}" if log_path else ""), parent=r)
    except Exception:
        print(msg, file=sys.stderr)


def _external_script():
    """exe 옆에 make_ppt.py 가 있으면 그 경로를 반환 (스크립트만 고쳤을 때 다시 빌드하지 않아도 되도록)
    exe 안에 들어 있는 라이브러리(python-pptx, openpyxl, lxml, tkinter)만 쓸 수 있음"""
    import os
    if not getattr(sys, "frozen", False) or os.environ.get("INVESTPPT_EXTERNAL"):
        return None
    p = app_dir() / "make_ppt.py"
    return p if p.is_file() else None


if __name__ == "__main__":
    try:
        ext = _external_script()
        if ext:
            import os
            import runpy
            os.environ["INVESTPPT_EXTERNAL"] = "1"  # 바깥 스크립트가 또 자기 자신을 찾지 않도록 표시
            runpy.run_path(str(ext), run_name="__main__")
        else:
            main()
    except SystemExit as e:
        if e.code not in (None, 0):
            _report_crash()
    except BaseException:
        _report_crash()
