# ADB 심의 문서 + ITAM 합치기 — 인수인계 노트

> 작성일: 2026-12-04 (main 기준 커밋 `885be87`, PR #59까지 반영)
> 1~9장은 ADB 심의 작업, 10장은 그 전에 만들어진 ITAMS 본체(다른 작업자 작업) 정리입니다.
> 용도: 새 계정의 Claude에게 이 파일을 그대로 붙여 넣거나, 저장소의 `docs/HANDOFF.md`를 먼저 읽게 하세요.
> 이전 계정의 프로젝트 기억·스레드·claude.ai 아티팩트는 새 계정에서 **열리지 않습니다.** 이 문서와 저장소 코드가 기준입니다.

---

## 0. 새 프로젝트방 시작하기 (복사해서 쓰기)

**① 새 프로젝트의 '프로젝트 지침(Project instructions)'에 붙여 넣을 글**

```
- 답변은 존댓말(해요체)로.
- 목표: 투자심의(ADB) 자료 자동화를 ITAMS(Django+DRF, React+Vite, SQLite3)에 통합.
- 저장소: kls13245-droid/se_itam-main. 시작하면 docs/HANDOFF.md(인수인계 노트)를 먼저 읽을 것.
- main 직접 수정 금지, 최신 main에서 새 브랜치를 만들어 PR로만 반영.
- PR은 테스트(python3 manage.py test)를 통과하면 따로 묻지 않고 바로 main에 병합하고, 서버 반영 순서만 알려 줄 것.
- 흐름: 심의 → 구매 → ITAMS 등록(입고 대기). 기존 assets 표는 건드리지 않고 reviews 앱으로 분리.
- 기획안: monday "27년도 심의 자동화" 문서가 기준.
- DB 구조 재설계 중이라 큰 새 기능은 사용자가 요청할 때만 시작.
```

**② 새 프로젝트에 저장소 연결**: 프로젝트 설정에서 GitHub 저장소 `kls13245-droid/se_itam-main`을 추가하세요. 새 계정의 GitHub 연결과 Claude GitHub App 설치(저장소 주인 승인)가 필요할 수 있습니다.

**③ 첫 메시지 예시**

```
저장소 docs/HANDOFF.md를 읽고 지금 상태를 요약해 줘. 그다음 8장 미결 사항 중 먼저 확인할 것을 알려 줘.
```

**왜 노트가 필요한가**: 코드는 저장소에 다 있지만, 사용자 결정 사항(6장)·미결 사항과 답 대기(8장)·운영 서버 접속과 반영 절차(5장)·작업 규칙(1장)은 코드에 없고 이전 계정의 프로젝트 기억에만 있었습니다. 이 노트가 그것을 옮겨 둔 것입니다.

---

## 1. 목표와 작업 규칙

**목표**: 투자심의(ADB) 자료 자동화를 ITAMS(Django + DRF, React + Vite, SQLite3)에 통합한다.
기획안 기준 문서: monday "27년도 심의 자동화"
`https://mirero-company.monday.com/boards/5347459757/pulses/13540855766?doc_id=18439781898` (회사 내부, 로그인 필요)

**작업 규칙 (사용자가 정한 규칙)**

1. 답변은 존댓말(해요체)로.
2. main 직접 수정 금지. 항상 브랜치 → PR로만 반영.
   - 규칙상 작업 브랜치는 `ADB-Doc`이지만, 실제로는 PR #10부터 작업마다 새 브랜치(`claude/project-thread-*`)를 만들어 main으로 PR 했습니다. `ADB-Doc` 브랜치는 PR #9 이후 갱신되지 않아 main보다 100커밋 이상 뒤처져 있습니다. 새로 시작할 때는 **최신 main에서 새 브랜치**를 만드세요 (ADB-Doc을 다시 쓰려면 먼저 main으로 맞춰야 함).
3. PR은 테스트를 통과하면 **사용자에게 따로 묻지 않고 바로 main에 병합**하고, 병합 후 **서버 반영 순서만** 알려 준다 (2026-11-17 사용자 동의).
4. 흐름: **심의 → 구매 → ITAMS 등록(입고 대기)**. 기존 `assets` 앱의 표는 건드리지 않고 `reviews` 앱으로 분리한다.
5. 비밀번호·토큰 같은 비밀값은 코드·문서·커밋에 넣지 않는다.

**중요한 상태**: 2026-11-19에 사용자가 "DB 구조(설계)부터 다시 하기로" 해서 **새 기능 작업은 중단** 상태입니다. 그 뒤로는 사용자가 직접 요청한 건(PPT 가져오기, PCIe 슬롯 검증, CIS 코드, 기존/신규 구분, PPT·엑셀 모양 수정 등)만 진행했습니다. 사용자가 재개하라고 하기 전에는 2단계(입고 대기·ITAMS 등록) 같은 큰 새 작업을 먼저 시작하지 마세요. 새 표를 만들 때는 재설계 때 옮기기 쉽게 **추가형**(기존 표 변경 최소, JSON 칸 활용)으로 두었습니다.

---

## 2. 업무 흐름

```
[심의건 만들기]                      [구매 사양 입력]                    [결과물]
 ├ 새 심의건(화면 입력)        →     5구역: 서버/스토리지/ETC/NW/License  →  PPT (.pptx)
 ├ 매크로 엑셀(.xlsm) 올리기   →     (기준정보 드롭다운에서만 선택,       →  배포용 엑셀 (.xlsx)
 └ 완성된 심의 PPT 올리기      →      기존/신규 장비 구분, 자동 저장)      →  구매 사양 엑셀 (엔진 입력용)
        ↓
 상태: 작성중(DRAFT) → 심의중(REVIEW) → 승인(APPROVED) → 구매중(PURCHASE) → 입고완료(RECEIVED)
                         ↘ 반려(REJECTED) → 다시 작성중
        ↓
 [2단계, 미구현] 입고 대기: reviews 앱 '입고 장비' 표(ReceivingUnit)에서 관리 → 랙 배치 시 assets.ServerAsset 생성
```

- 현황판 3구분: 대기 = 작성중·반려 / 진행 = 심의중·승인·구매중 / 완료 = 입고완료 (`ReviewCase.STATUS_STAGE`).
- 구매 사양은 **C안**(화면 입력 → DB → 엑셀·PPT). 서버가 DB 값으로 매크로 엑셀(V3)과 같은 칸 배치의 '구매 사양'·'SW-수량산정' 시트를 만들고, 기존 PPT 엔진(`reviews/engine/make_ppt.py`)이 그것을 읽어 PPT·배포용 엑셀을 만듭니다.
- PPT로 만든 심의건은 **원본 PPT를 보관**하고, PPT 만들기 때 원본에 ITAMS가 만드는 표 5종(추진 내용·변경 내용·HW 자원 현황·SW 자원 현황·비용 내역)과 다시 그린 구성도만 바꿔 끼웁니다(다른 파트가 고친 쪽 보존). '템플릿으로 만들기'로 원본을 뺄 수 있습니다.

---

## 3. 코드 구조 (reviews 앱)

| 파일 | 역할 |
|---|---|
| `reviews/models.py` | 표 정의 (아래 표) |
| `reviews/views.py`, `reviews/urls.py` | API (`/api/reviews/...`) |
| `reviews/services.py` | 기준정보 가져오기, PPT·배포용 엑셀 만들기, 템플릿 선택(`active_template`: 화면에서 올린 템플릿 → 설정 `REVIEW_PPT_TEMPLATE`) |
| `reviews/spec.py` | 구매 사양 계산(장비 구분·Total·Guest·SW-수량산정·라이선스 수량·CIS), 엑셀 생성(`build_workbook`), 매크로 엑셀 읽기(`read_items`) |
| `reviews/engine/make_ppt.py` | PPT·배포용 엑셀 엔진 (원래 매크로의 PPT 보내기를 옮긴 것). `fix_row_ids`(표 줄 id 재부여), `mem_gb` 등 |
| `reviews/ppt_read.py` | 완성된 심의 PPT → 심의건·구매 사양 줄 (표는 위치가 아니라 머리글 모양으로 찾음) |
| `reviews/ppt_merge.py` | 원본 PPT에 ITAMS 표·구성도만 바꿔 끼우기 |
| `reviews/cis_sync.py` | CIS 코드: monday 보드(엑셀 내보내기 또는 API)·심의 PPT와 비교, 고른 줄만 반영 |
| `reviews/master_check.py` | 기준정보 검증 (fix/ask/info) |
| `reviews/master_edit.py` | CIS 코드 관리·Part 등록 화면 편집 + 변경 이력 |
| `reviews/master_fixes.py` | 2026-11-17 기준정보 1차 정리 수정안 |
| `reviews/slots.py`, `reviews/slot_data.py` | 서버 모델별 PCIe 슬롯 검사 / 초안 데이터 |
| `reviews/model_specs.py`, `reviews/model_spec_data.py` | NW·ETC 모델 ↔ 기준 Spec 연결, 중복 Spec 찾기·합치기 / 공식 사양 초안 데이터 |
| `reviews/tests.py` | 테스트 |
| `frontend/src/components/ReviewDocs.jsx` | 'ADB 심의' 메뉴 본체 (심의건) |
| `frontend/src/components/MasterData.jsx` | '기준정보' 메뉴 (탭: CIS 코드 관리 / Part 등록 / PCIe 슬롯 / 선택 목록·CPU) |
| `frontend/src/components/SpecEditor.jsx` | 구매 사양 입력 화면 |
| `CisCodeAdmin.jsx`, `CisCompare.jsx`, `PartRegister.jsx`, `SlotSpecs.jsx`, `MasterHistory.jsx` | 각 탭 |

### 표 (models.py)

모든 주요 표에 `django-simple-history`(`history = HistoricalRecords()`) 변경 이력이 붙어 있습니다.

| 표 | 내용 |
|---|---|
| `PartCode` | 품목별 CIS 코드 (이름 관리자 `code_*`). `vendor`(비우면 공통, `(name, vendor)` unique), 분류(monday 보드 그룹과 같게), 출처(monday/심의 PPT/화면 입력/매크로 엑셀), 기준일, monday 품목 번호·상태 |
| `ValueAlias` | 선택 목록 값의 다른 표기 (PPT 글자 → 기준정보 값) |
| `MasterList` | 선택 목록 (이름 관리자 목록, `values` JSON) |
| `CpuSpec` | CPU 클럭·코어 |
| `ReviewCase` | 심의건 (업무명·라인·제품·연도·상태 6단계·입력 방식 FORM/EXCEL·올린 엑셀·올린 원본 PPT) |
| `SpecItem` | 구매 사양 한 줄. `block`(server/storage/etc/nw/license), 공통 칸 + `data` JSON, `origin`(new/existing/auto), `from_source`(원본 줄/화면에서 추가) |
| `ReviewOutput` | 만든 PPT·배포용 엑셀·실행 기록 |
| `PptTemplate` | PPT 템플릿 파일 |
| `ServerSlotSpec` | 서버 모델별 PCIe 슬롯 (`configs`·`nic_slots` JSON, 상태 DRAFT/CHECK) |
| `ModelSpecLink` | NW·ETC 모델별 기준 Spec (구분·제조사·모델·Spec·출처·확인일·상태 DRAFT/OK). 구매 사양에서 모델을 고르면 Spec 자동 채움 |
| `ClockFix` | 시각 정정 기록 (fix_clock_skew) |

### 마이그레이션

| 번호 | 내용 |
|---|---|
| 0001 | 처음 표 (PR #9) |
| 0002 | 선택 목록·CPU 변경 이력 |
| 0003 | 상태 6단계 영문 코드 (기존 '완료' → APPROVED) |
| 0004 | SpecItem, ReviewCase.input_mode (PR #10) |
| 0005 | ServerSlotSpec + 이력 (PR #34) |
| 0006 | ReviewCase.source_ppt (PR #37) |
| 0007 | ValueAlias (PR #39) |
| 0008 | SpecItem.origin (PR #40, 기본 신규) |
| 0009 | origin 'auto' 추가 (PR #42) |
| 0010 | SpecItem.from_source (PR #42) |
| 0011 | PartCode 분류·출처·기준일·monday 칸, ClockFix (PR #48) |
| 0012 | PartCode.vendor (PR #51) |
| 0013 | 상태 '완료'(DONE) |
| 0014 | 심의 과제(ReviewProject) |
| 0015 | ModelSpecLink + 이력 (모델 Spec) |

### 주요 API (`reviews/urls.py`)

- 심의건: `GET/POST /api/reviews/`, `/api/reviews/<id>/`, `/upload/`(엑셀·PPT 올리기), `/source/`, `/source-ppt/`(올린 원본 받기)
- 구매 사양: `/api/reviews/<id>/items/`, `/items/calc/`, `/items/import/`, `/items/excel/`
- 만들기: `/api/reviews/<id>/generate/`, 결과 파일 `/api/reviews/outputs/<id>/<kind>/`
- 템플릿: `/api/reviews/template/`, `/template/file/`
- 기준정보: `/api/reviews/master/`(`?missing=1` = CIS 품목 없음), `/master/lists/`, `/master/lists/add/`, `/master/lists/add-many/`, `/master/aliases/`, `/master/cpus/`, `/master/check/`, `/master/check/fix/`, `/master/import/`, `/master/history/`
- CIS 코드: `/api/reviews/master/codes/`, `/codes/excel/`, `/codes/monday/`, `/codes/ppt/`, `/codes/apply/`, `/codes/fill-category/`, `/codes/<id>/`
- PCIe 슬롯: `/api/reviews/slots/`, `/slots/load/`, `/slots/<id>/`
- 모델 Spec: `/api/reviews/model-specs/`(목록·연결 없는 모델·중복 후보), `/model-specs/load/`, `/model-specs/merge/`, `/model-specs/<id>/`. 기준정보 응답(`/api/reviews/master/`)의 `model_specs`로 구매 사양 화면이 자동 채움

### 관리 명령 (`python3 manage.py ...`)

| 명령 | 용도 |
|---|---|
| `import_review_master <xlsm> [--dry-run]` | 매크로 엑셀 이름 관리자 → 기준정보. **DB가 기준**: 없는 값만 추가, 빈칸만 채움, 이력상 지우거나 바꾼 값은 다시 안 넣음 |
| `check_master [--fix] [--csv 경로]` | 기준정보 검증, `--fix`는 공백·빈 값·중복만 정리 |
| `apply_master_fixes [--dry-run]` | 2026-11-17 수정안 1~9 반영 (여러 번 실행해도 같음) |
| `load_model_specs [--overwrite]` | NW·ETC 모델 Spec 공식 사양 초안 넣기 (화면 '모델 Spec' 탭 버튼과 같음). 목록에 있는 모델만 목록 값에 맞춤, 고친·지운 모델은 건드리지 않음 |
| `load_slot_specs [--overwrite]` | PCIe 슬롯 초안 넣기. 화면에서 고친 모델은 건드리지 않음 (화면 'PCIe 슬롯' 탭 버튼과 같음) |
| `fix_clock_skew --start --end --shift [-]hh:mm [--apps reviews,assets] [--only] [--ids] [--reason] [--operator] [--apply]` | 서버 시계 오류로 틀린 이력 시각 정정. 기본은 미리 보기, `--apply`로 반영, ClockFix에 기록 |

---

## 4. 개발·테스트

```bash
pip install -r requirements.txt
python3 manage.py test            # 전체 176개, 약 1분 (2026-12-04 main에서 모두 통과)
python3 manage.py test reviews    # reviews 앱만
cd frontend && npm install && npm run build   # 화면 빌드 확인
```

- 환경 변수·실행법은 `README.md` 참고. 시간대 `Asia/Seoul`, `USE_TZ=True` (화면·파일명은 KST 고정, PR #46).
- 데이터 폴더: `ITAM_DATA_DIR` → `/etc/itam/data_dir` 파일 첫 줄 → 코드 폴더 순 (`config/settings.py`, `move-data.sh`).
- monday API로 CIS 보드를 바로 읽으려면 서버 환경 변수 `MONDAY_API_TOKEN` 필요 (없으면 보드를 엑셀로 내보내 올림). 값은 문서에 적지 말 것.
- 실제 PPT 템플릿은 저장소에 없습니다. 화면(템플릿 올리기)이나 설정 `REVIEW_PPT_TEMPLATE`으로 지정합니다.

---

## 5. 운영 서버 반영 절차

- 서버: **SE-MS-TEST (192.168.70.250)**, systemd 서비스 `itam` (gunicorn, `deploy/itam.service`, nginx 설정 `deploy/nginx.conf`)
- 코드 경로: `/root/SE_ITAM-main`
- 접속: `mirero` 계정으로 SSH → `sudo -i` → root. 파이썬은 `python3`. 서버는 외부 인터넷 접속 가능.
- Claude는 이 서버에 직접 접속하지 못합니다. 아래 순서를 사용자에게 안내합니다.

```bash
cd /root/SE_ITAM-main
./backup-db.sh                    # DB 백업 (DB 바뀌는 PR이면 꼭. 기본 14개 유지)
git pull origin main
python3 manage.py migrate         # 마이그레이션 있는 PR일 때
./build-frontend.sh               # 화면 바뀐 PR일 때
systemctl restart itam
```

필요할 때만 추가:
- 기준정보 1차 정리 미반영이면 `python3 manage.py apply_master_fixes`
- PCIe 슬롯 표가 비어 있으면 `python3 manage.py load_slot_specs` (또는 화면 버튼)
- 서버 시계 오류(2026-12-03, 약 8시간 빨랐다가 NTP로 정상화) 때 남은 이력 시각 정정: `fix_clock_skew`로 미리 보기 → `--apply`

**주의**: PR #33 이후 반영 PR들이 운영 서버에 실제로 반영됐는지(특히 마이그레이션 0004~0012), `fix_clock_skew` 실행 여부는 **확인되지 않았습니다.** 처음에 사용자에게 `python3 manage.py showmigrations reviews` 결과를 받아 확인하세요.

---

## 6. 지금까지의 결정 사항

**구조·범위**
- 기존 `assets` 표는 건드리지 않고 `reviews` 앱으로 분리. reviews 표는 assets와 FK 없음.
- 입고 대기는 reviews 앱의 '입고 장비' 표(ReceivingUnit, 1대 = 1줄)에서 관리하고, 랙 배치 때 ServerAsset 생성 (B안, 2026-11-13). 이유: ServerAsset은 랙·시작 U가 사실상 필수라 랙 없는 입고 대기 장비가 화면에 안 보이고 수정 오류.
- 상태 6단계 영문 코드: DRAFT/REVIEW/APPROVED/PURCHASE/RECEIVED/REJECTED.
- 메뉴명 'ADB 심의'(심의건만). 기준정보(CIS 코드·Part 등록·PCIe 슬롯·선택 목록·CPU·검증)는 별도 '기준정보' 메뉴(PR #66, 화면만 분리, API·DB는 reviews 그대로).
- 기준정보 코드·표를 reviews에서 새 앱(예: catalog)으로 옮기는 2단계는 DB 재설계 때 같이 함 (입고·셋업도 같이 씀).

**기준정보**
- 기준정보 원본은 **ITAMS DB**. 원본 매크로 엑셀은 고치지 않음. 엑셀 재가져오기로 DB를 덮어쓰지 않음(없는 값만 추가).
- 구형 세대(Gen10, DDR4 등)도 업그레이드 심의·기존 장비 입력용으로 목록에 남김. 지우지 말 것.
- CIS 코드는 고객사 제공. Claude가 추측해서 채우지 않음.
- 기준정보 목록 이름은 엑셀 이름 그대로 저장, 화면엔 읽기 쉬운 label 표시. DISK·메모리는 화면에 단위 표시(이름 관리자 이름은 그대로).

**구매 사양**
- C안 확정(화면 입력 → DB → 엑셀·PPT). 신규 CPU·서버 자동 검색은 **나중에**.
- 칸은 기준정보 드롭다운에서만 선택, '＋ 목록에 추가' 가능. 자동 저장(1.5초).
- Windows 라이선스: **해외 = DSP(16Core당), 국내 = Core/Volume(2Core당)**. 사용자가 License 줄 '수량 기준'에서 직접 고름, 자동 결정 금지. Volume과 DSP는 별도 제품이며, CIS가 같으면 PPT 제품명대로 고름(PR #52). SW-수량산정은 License 줄에서 고른 쪽(Volume 또는 DSP)만 세고, 안 고른 열은 0·숨김, 머리글은 License 버전으로(예: 'Microsoft Windows Server 2022 VL'). License에 Windows 줄이 없으면 둘 다 계산(PR #64).
- 기존/신규 장비: 기존 = 이미 보유·구매 안 함 → 비용·추진 내용 제외, HW 표 AS-IS 보유 수량. License는 자동(서버 따라)/신규(모두 구매)/기존(모두 보유). '기존' License + 수량 기준이면 신규 서버분은 TO-BE 구매(변경(증설)).
- '원본/추가' 표시(`from_source`)는 기존/신규와 별개.

**2026-12-09 버그 수정 (강재규 님 메모 7건)**
- License 유형 '자사SW'(미래로 제품): 기준정보 '제조사_자사SW'(미래로시스템)·'SW_미래로시스템'(빈 목록, 화면에서 추가). SW 자원 현황·비용·추진 내용에 들어감.
- 서버 없는 심의건(S/W만): 엑셀 문서 속성 제목으로 업무명, HW 구성도는 'N/A', SW 구성도는 'SW 박스 추가'로 직접 넣은 박스(data.extra, 키 'm:n').
- 구성도: 기존 장비 = AS-IS 줄(HW '구분/구성' 표, SW '[ AS-IS ]' 칸), 신규 = TO-BE. 편집 화면에서 끌어 놓기로 순서·구역 변경. 'AS-IS·TO-BE' 자동(합이 HW 8·SW 6 넘으면)/한 쪽/두 쪽.
- HW 구성도 서버 묶음·장비는 그림·라벨·세로 망 선을 한 그룹으로 (PowerPoint에서 옮기면 선도 같이). 스위치·스토리지 그림은 도형으로 그림. HW·SW 구성 시트는 늘 만들어 템플릿 견본이 남지 않음.
- 바탕 PPT: 미리 보기 왼쪽 '쪽 목록'에서 원본 쪽 빼기(ReviewCase.source_skip, 0021), 원본 쪽 제목의 이전 업무명을 새 업무명으로. 원본 쪽은 p:cSld name 'itam-src-<id>'로 표시.
- (2026-12-09) PPT 안 숨긴 구매 사양(reviews/ppt_embed.py, /customXml/itemN.xml, urn:mirero:itam:spec): PPT를 다시 올리면 표에 없는 NIC·HBA를 채우고 기존 장비는 숨긴 줄로 살림. 비용 표 NIC·HBA 줄은 make_ppt.COST_NIC_HBA(기본 끔)로 켤 수 있음.
- (2026-12-09) 심의건 복사 POST /api/reviews/<id>/copy/ {title, as_existing}: 구매 사양·과제·구성도 편집값(줄 id 바꿔 옮김), 기본으로 모두 '기존'.

**PPT·엑셀 결과물**
- 원본 PPT 바탕 만들기 때 비용 표의 단가·금액·CIS·표준 여부·예가 확인·내역은 원본 같은 줄 값 유지, 수량이 바뀌면 금액·소계 재계산(PR #41).
- SW 표는 같은 제품 한 줄. HW 구성도 기존 장비 흰 바탕·신규 하늘색. HW 표 제품명·Host명 가운데 정렬.
- 배포용 엑셀 License 줄은 모두 적음: 기존 보유만 = 회색 음영, 기존+신규 = 수량 칸 합계 흰 바탕 빨간 글씨·비고 '기존 n개 + 신규 n개'. 엔진 입력 엑셀 수량은 구매 수량 그대로.
- 배포용 엑셀 '구매 사양' 시트는 비고(AE) 오른쪽(AF~끝, CIS 코드·기존/신규·보유 수량)을 숨김. 엔진 입력용 엑셀은 그대로(PR #63).
- HW 자원 현황 '용도 및 사용 범위' 칸 = 구매 사양 줄의 **'PPT 용도'**(data.ppt_use, 엑셀 AR열). 비고(AE)는 엑셀 메모용이라 PPT에 넣지 않음. PPT 가져오기 때 HW 표 용도 → PPT 용도 (PR #68, #67의 '비고 → 용도'를 대신함).
- HW 자원 현황 사양은 한 줄: NIC는 빼고(구성도엔 그대로), 사양 열을 넓히고 그래도 넘치면 사양 열 글자만 같은 크기로 줄임(최소 75%, PR #63).
- 모든 엑셀 시트 눈금선 끔. PPT 비용 표·HW 자원 현황 메모리 사양에 GB 붙임(기준정보 이름은 그대로).
- PR #57 이전에 만든 PPT는 표 줄 id 중복으로 PowerPoint에서 아래 줄 편집이 윗줄로 가는 문제가 있어 **다시 만들어야** 함.

**CIS 코드**
- monday CIS 보드는 **읽기만**: `https://mirero-company.monday.com/boards/9134237526` (회사 내부)
- PPT로 심의건 만들 때 비용 표 CIS로 CIS 코드 관리 자동 채움: 없는 품목 추가·빈 코드만, 이름이 똑같은 줄만, 기존 코드는 안 바꿈.
- 벤더별 CIS: 서버·스토리지 제조사 벤더 줄 먼저 → 공통.
- monday CIS 형식이 아닌 코드(SSD 480GB DELL `Q730-105157`, 불확실)는 확정 전까지 제외.

---

## 7. PR 이력 요약 (#9~#59, 모두 main 병합)

| PR | 날짜 | 내용 |
|---|---|---|
| #9 | 11-16 | 1단계: 투자심의 메뉴, 기준정보 DB 이전, 서버에서 PPT 만들기, 변경 이력, 상태 6단계 |
| #10 | 11-17 | 구매 사양 화면 입력 → PPT·엑셀 (SW-수량산정 포함) |
| #11~#14 | 11-17 | 기준정보 드롭다운만 선택, 자동 저장, Disk·HBA·NIC·GPU 목록, 목록 이름 표시 |
| #15 / #16 / #17 | 11-17 | 기준정보 검증 탭·`check_master` / `apply_master_fixes` / 엑셀은 없는 값만 추가 |
| #18 | 11-17 | 배포용 엑셀 정리, 서버 OS 기준 라이선스 제안 |
| #19~#29, #31, #32 | 11-17~19 | (ADB 외) 장애·유지보수 보고, 서버 현황, 사이드바 편집, 탭 아이콘, 관리자 페이지, 데이터 폴더(`move-data.sh`) |
| #30 | 11-19 | 메뉴명 'ADB 심의', 심의 현황판, CIS 코드 관리·Part 등록 탭 |
| #33 | 11-30 | 완성된 심의 PPT → 심의건·구매 사양 자동 채움 (`ppt_read.py`) |
| #34 / #35 | 11-30 | PCIe 슬롯 검증(ServerSlotSpec, 0005) / Dell·HPE 슬롯 데이터 |
| #36 | 12-02 | 'CIS 확인' 품목을 CIS 코드 관리 '품목 없음'으로 표시 |
| #37 | 12-02 | 원본 PPT 보관(0006), 원본에 ITAMS 표·구성도만 바꿔 끼우기 (`ppt_merge.py`) |
| #38 / #39 | 12-02 | '목록에 없음' 값 기준정보에 추가 / 글자만 다른 같은 품목 맞추기(ValueAlias, 0007) |
| #40 | 12-03 | 기존/신규 장비 구분 (0008) |
| #41 | 12-03 | 바탕 PPT 비용 표 원본 값 유지 |
| #42 / #43 | 12-03 | License 기존/신규 선택(0009), 원본/추가 표시(0010) / License 수량 칸 나눔 |
| #44 / #45 | 12-03 | 기존 SW 증설분, SW 표 한 줄, 구성도 색 / 배포용 엑셀 기존 회색 |
| #46 | 12-03 | 시각 KST 고정 |
| #47 | 12-03 | 바탕 PPT 줄 버튼 정리 |
| #48 | 12-03 | CIS 분류·출처, monday/PPT 비교 반영, 엑셀 내려받기, `fix_clock_skew` (0011) |
| #49 / #50 | 12-03 | CIS 품목 없음 한 번에 채우기 / PPT 비용 표 CIS 자동 채움 |
| #51 | 12-03 | CIS 벤더별 코드(0012), 단위 표시, monday 비교 결과 엑셀 |
| #52 | 12-03 | Windows DSP·Volume 제품명대로, 형식 아닌 CIS 제외 |
| #53 | 12-03 | 구매 사양 불러오기 실패 시 오류 표시 |
| #54 | 12-04 | PPT 서버 변경 표: 기존 서버는 기준서버 HOST 칸에 |
| #55 | 12-04 | 기존 License + 수량 기준이면 신규 서버분 구매 |
| #56 | 12-04 | 배포용 엑셀 License 기존 보유분 표시 |
| #57 | 12-04 | PPT 표 줄 id 중복 수정 |
| #58 | 12-04 | 엑셀 눈금선 끔 |
| #59 | 12-04 | PPT 메모리 사양 GB |
| #60~#62 | 12-04 | 인수인계 노트 |
| #63 | 12-04 | HW 자원 현황 사양 한 줄·NIC 제외, 배포용 엑셀 AF열부터 숨김 |
| #64 | 12-04 | SW-수량산정 Windows는 고른 License(VL/DSP)만, 머리글 버전 |
| #65 | 12-04 | 구매 사양 시트 빈 부품 칸(Disk2·HBA·NIC·GPU) 숨김 |
| #66 | 12-04 | '기준정보' 메뉴 분리 (화면만) |
| #67 | 12-04 | HW 자원 현황 '용도 및 사용 범위' = 구매 사양 비고 | (#68에서 대체)
| #68 | 12-04 | 구매 사양 'PPT 용도' 칸 추가 → HW 자원 현황 용도 (비고와 분리) |

전체 목록: `gh api "repos/kls13245-droid/se_itam-main/pulls?state=all&per_page=100"`

---

## 8. 미결 사항·사용자 답 대기

**사용자 결정 대기**
1. 2단계 설계 결정 4가지: 등록 장비 범위, 랙 구매분 처리, 교체 시 기존 서버 처리, 호스트명 규칙. (DB 재설계와 함께 정할 예정)
2. PPT 가져오기 업무명 규칙: 지금은 1쪽 '추진 내용' 표 S/W 첫 값(예: AEGIS-ARGUS). 바꿀지 답 대기.
3. 화면 입력 License 줄의 비용 표 '사양' 칸에 버전 대신 유형(OS)이 들어감. 고칠지 답 대기.
4. SW 구성도 모양: 사용자 검토 중(보류).
5. 엑셀에도 메모리 GB를 붙일지 미정 (PPT만 붙임).

**확인 필요 (데이터)**
6. PCIe 슬롯 데이터: R6715(슬롯 규격 미공개), DL20·DL365·DL385 Gen12(공개 QuickSpecs 없음, Gen11 값 임시), R760 슬롯별 CPU 연결 추정(라이저 1·2 = CPU1, 3·4 = CPU2).
7. 받은 심의 PPT 5개 중 Photo·Etch·DAMS·AMADEUS는 비용·자원 현황 표가 AEGIS와 똑같음(1쪽 요약과 불일치). 원본 PPT 문제로 보임.
8. monday CIS 보드 점검: SSD 480GB DELL 코드 `Q730-105157` 형식 오류(제외 중), Win2022 DSP·Volume 같은 코드, 코드 없는 줄 3개.
9. 기존 AEGIS-ARGUS 심의건 Windows 줄이 DSP로 잘못 들어가 있을 수 있음(PR #52 이전 버그). 12-04 사용자 답: DSP/VL을 구분할 방법이 없음. 화면 캡처상 지금 값은 'Windows Server Volume'·'Win VL 합계(2Core당)'.
10. 실제 PPT 템플릿(`라인명_제품_투자심의_미래로시스템_Ver0.1.pptx`)으로 전체 검증.

**미지원**
11. 기존 장비에 부품 증설(구매)하는 경우.
12. 신규 CPU·서버 모델 자동 검색 (나중에 하기로 함).

**운영**
13. 운영 서버: 12-04 확인 — 마이그레이션 0012까지 [X], 코드 PR #63(`201fd3a`)까지 반영. `fix_clock_skew` 실행 여부는 아직 미확인.

---

## 9. 새 Claude가 처음 할 일

0. claude.ai 'SE' 프로젝트 문서도 확인: `claude/DB_재설계_공유노트.md`(팀원과 공용 노트), `claude/se_itam_db_개선안.html`(DB 개선 예상안 v2), `se_itam_current_db_erd.html`, 기획 PPT.

1. 이 문서와 `README.md`를 읽고, 저장소 `kls13245-droid/se_itam-main`의 최신 main을 받는다.
2. `pip install -r requirements.txt && python3 manage.py test`로 테스트가 모두 통과하는지 확인한다.
3. 사용자에게 운영 서버 상태를 확인받는다: `python3 manage.py showmigrations reviews` (0012까지 [X]인지), 화면에서 최근 기능(PPT 메모리 GB 등)이 보이는지.
4. 8장의 '사용자 결정 대기' 항목 중 지금 정할 것이 있는지 묻는다. **DB 재설계 중이라 새 기능은 사용자가 요청할 때만** 시작한다.
5. 새 계정의 프로젝트 메모리(있다면)에 1장 규칙과 5장 서버 반영 절차를 저장한다.
6. 작업할 때: 최신 main에서 새 브랜치 → 수정 → `python3 manage.py test` (화면 수정 시 `npm run build`도) → PR → 통과하면 바로 main 병합 → 사용자에게 서버 반영 순서(5장) 안내. 마이그레이션이 있으면 백업·migrate 단계를 꼭 포함한다.

### 참고 링크

- 기획안 (monday, 회사 내부): `https://mirero-company.monday.com/boards/5347459757/pulses/13540855766?doc_id=18439781898`
- monday CIS 코드 보드 (회사 내부, 읽기만): `https://mirero-company.monday.com/boards/9134237526`
- 아래는 이전 계정의 claude.ai 아티팩트라 **새 계정에서는 열리지 않습니다** (기록용):
  - 2단계 설계안: `https://claude.ai/artifact/XkMwkprBebu4yu81pjuHB8`
  - DB 구조 검토 문서: `https://claude.ai/artifact/T4H2BSt7d8rjXvvUQ8Losg` (요지는 6장 '구조·범위'에 옮겨 둠)
  - 기준정보 1차 검증 결과: `https://claude.ai/artifact/UqU3LfnJ4YQ9Ewk83deC6P` (확인 필요 101건·참고 6건, 수정안 1~9는 `reviews/master_fixes.py`에 반영)

---

## 10. 기존 작업 (ADB 이전 · ITAMS 본체)

**근거로 삼은 자료**
- 저장소의 모든 브랜치(36개)에서 `.md` 파일을 찾아봤는데, 실제 설명 문서는 **`README.md` 하나**뿐입니다 (브랜치마다 시점만 다른 같은 파일).
  - `frontend/README.md`는 Vite 기본 템플릿 안내문이라 내용이 없습니다.
  - `CLAUDE.md`, `docs/` 아래 다른 문서는 어느 브랜치에도 없습니다.
- 그래서 아래는 `README.md`(main), 커밋 이력(`git log`), PR #1~#8·#19~#32 제목, `assets/`·`incidents/` 코드를 근거로 정리했습니다. 기능별 자세한 사용법은 `README.md`의 해당 장을 보세요.

**작업자와 시기 (main 커밋 기준)**
| 시기 | 작업자(커밋 이름) | 내용 |
|---|---|---|
| 2026-10-28 | `kls13245-droid` (저장소 주인) | 처음 만든 ITAMS: 캠퍼스·건물·랙·서버 실장도(RackDiagram), 세션 로그인 API, 서버 입력 폼·상태 필터, 엑셀 내보내기(색·랙 상세 포함), 토폴로지 수정·삭제, CSV 가져오기, 모델명으로 랙 U 크기 자동 채움, 배포 파일(gunicorn·Nginx·systemd·`start-*.sh`·`build-frontend.sh`·`backup-db.sh`) |
| 2026-11-02 | Claude (`optimize/backend-queries` 브랜치) | site-data 쿼리 최적화·선택 버그 수정. **main에 병합 안 됨** |
| 2026-11-09 | Claude, PR #1~#8 (`kls13245-droid` 계정) | 데이터 검증·CSV 가져오기 개편·CSRF 보호, 현장 장비(PM) 화면(monday 'SE파트 - PM 현황' CSV 가져오기), 장비 추가·수정·PM 점검 기록, 전체 검색에 현장 장비 포함, 현장 장비를 랙에 임시 자동 배치, 삭제 시 관리자 아이디·비밀번호 확인 |
| 2026-11-13~ | `kcrownclown84-ai`(지금 사용자) + Claude | ADB 심의(PR #9~) |
| 2026-11-17~19 | Claude, PR #19~#32 | ADB 외 기능: 장애·유지보수 보고, 서버 현황 이름 변경·여러 대 한꺼번에 바꾸기, 사이드바 메뉴 편집, 탭 아이콘, 관리자 페이지 수정, 데이터 폴더 옮기기 |

**ITAMS 본체 구성**
| 앱 | 표 | 기능 (README 장) |
|---|---|---|
| `assets` | `Campus` → `Building` → `Rack` → `ServerAsset` (상태 WAIT 입고 대기/SETUP/OPER/MAINT/IDLE), `FieldAsset`·`PMRecord`(현장 장비·PM 점검), `UserSetting`(사이드바 배치) | 랙 실장도·토폴로지, CSV 가져오기('CSV 가져오기'), 서버 현황(PM)('서버 현황 (PM)'), 현장 장비 랙 임시 배치('현장 장비를 랙에 임시 배치'), 사이드바 편집. 마이그레이션 0001~0007 |
| `incidents` | `Incident`, `IncidentLog`, `ReportBaseline` | 장애·유지보수 보고, 건수 표 직접 수정, 주간보고 글 만들기('장애·유지보수 보고'). `migrate` 때 2026년 기존 건 자동 입력(`seed_2026.py`). 마이그레이션 0001~0003 |
| `config` | — | 설정, 데이터 폴더 규칙(`ITAM_DATA_DIR` → `/etc/itam/data_dir`), 관리자 static |

관리 명령: `import_field_assets <csv> [--dry-run]`(monday PM 현황 CSV), `place_field_assets [--dry-run]`(현장 장비 랙 배치). 기타 스크립트: `move-data.sh`(데이터 폴더를 별도 볼륨으로), `scripts/seed_incidents_2026.py`.

**기존 작업에서 알아 둘 점**
- 삭제는 관리자(staff) 아이디·비밀번호 확인이 필요하고, 5번 틀리면 5분 막힘. 랙·건물·캠퍼스를 지우면 안의 장비도 같이 지워짐.
- 화면을 여는 주소가 `CSRF_TRUSTED_ORIGINS`에 없으면 저장·삭제가 403으로 막힘.
- ITAM에서 고친 현장 장비는 `ITAM` 표시가 붙고 monday CSV를 다시 가져와도 덮어쓰지 않음. monday 자동 연동은 아직 없음.
- `ServerAsset`은 랙·시작 U가 사실상 필수라, 랙 없는 '입고 대기' 장비는 화면에 안 보임 → ADB 2단계에서 reviews 앱 '입고 장비' 표로 따로 관리하기로 한 이유 (6장).
- 백업할 때 `db.sqlite3`와 함께 `media/` 폴더(올린·만든 파일)도 챙길 것. 볼륨이 마운트되지 않으면(`.itam-data` 표시 파일 없음) ITAM이 빈 DB를 만들지 않고 시작을 멈춤.
- PC용 `InvestPPT.exe`(make_ppt.py)를 고치면 `reviews/engine/make_ppt.py`도 같게 맞춰야 한다고 README에 적혀 있음 (PC용 파일은 저장소에 없어 비교하지 못함. PR #10 이후 서버 엔진에 기능이 많이 더해졌으니 PC용과 다를 가능성이 큼).
- 병합 안 된 브랜치: `optimize/backend-queries`(2026-11-02 쿼리 최적화), `design/favicon-rack`(PR #28 닫힘, #29로 대체). 나머지 브랜치는 모두 main에 들어가 있음.

