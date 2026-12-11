# H/W SPEC 산정 › 견적서 메뉴 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 'H/W SPEC 산정' 메뉴 그룹 › '견적서' 화면(목록·신규 등록·상세: 요청 사양 탭 + 견적 탭, IMPORT/EXPORT/DOWNLOAD)을 만든다.

**Architecture:** 견적 건 = ReviewCase. PJT 코드는 새 표 `ReviewCasePjt`. API는 `reviews/quote_views.py`에 목록·등록·EXPORT 추가, 첫 IMPORT 때 회차 자동 생성은 `quote_service.ensure_round`. 화면은 `QuoteList.jsx`(목록·등록·상세), 기존 `SpecEditor`·`QuoteEditor`(embedded 모드) 재사용.

**Tech Stack:** Django, openpyxl, React+Vite+Tailwind.

**Spec:** `docs/superpowers/specs/2026-12-11-quote-menu-design.md`

## Global Constraints
- 표 추가만 (기존 표 칸 변경 없음). 마이그레이션 reviews `0023_reviewcasepjt`.
- PJT 코드는 `PjtCode.main_codes()`에 있는 코드만 (없으면 400 `'monday PJT 코드 목록에 없는 코드입니다: {code}'`), 한 건에 여러 개, 같은 코드 중복 없음.
- 요청 사양(구매 사양 줄)이 없으면 IMPORT 400 `'요청 사양(구매 사양)을 먼저 입력해 주세요.'`
- 화면 글 한국어 존댓말. 테스트: `python3 manage.py test reviews` 통과, eslint·빌드.

## Review Focus
1. 견적 건이 아닌 기존 심의건(PJT·회차 없음)이 목록에 섞이지 않아야 함 → Task 1 `test_list_only_quote_cases`.
2. 같은 PJT 코드를 두 번 고름 → 한 번만 저장 → Task 1 `test_create_dedup_codes`.
3. 사양 없이 IMPORT → 400, 사양 넣은 뒤 첫 IMPORT → 1차 회차 자동 → Task 2 `test_import_auto_round`.
4. 견적서가 없는 회차 EXPORT → 빈 비교 시트지만 오류 없음 → Task 2 `test_export_empty_round`.
5. 상세에서 구매 사양 저장 안 한 채 견적 탭 → 저장 먼저(QuoteEditor beforeLoad) → Task 3 화면 확인.

---

### Task 1: PJT 표 + 목록·등록 API
**Files:** Modify `reviews/models.py`, `reviews/admin.py`, `reviews/quote_views.py`, `reviews/urls.py`; Create migration; Test `reviews/test_quote_menu.py`
**Produces:**
- `ReviewCasePjt(case FK related_name='pjts', order, code Char(60), pjt FK core.PjtCode null SET_NULL)`, UK(case, code)
- `GET /api/reviews/quote-cases/?q=` → `{'items': [{id,title,line,product,year,pjts:[code],round:{no,stage_label}|None,quotes:[vendor],adopted:{vendor,total}|None,item_count,updated_at}]}` (PJT 있거나 회차 있는 건, 최근 수정순, q는 업무명·PJT·제품·라인)
- `POST /api/reviews/quote-cases/` `{title, line, product, year, pjts:[code]}` → 201 case_dict + pjts
- `PUT /api/reviews/<case_id>/pjts/` `{pjts:[code]}`
- [ ] 테스트: `test_create_with_pjts`(PjtCode 2개 만들고 등록 → pjts 순서대로), `test_create_dedup_codes`, `test_unknown_pjt_400`, `test_list_only_quote_cases`(PJT 없는 심의건 제외, 회차만 있는 건 포함), `test_list_adopted`(채택 업체·합계)
- [ ] FAIL → 구현 → PASS → 커밋

### Task 2: 자동 회차 IMPORT + EXPORT
**Files:** Modify `reviews/quote_service.py`, `reviews/quote_views.py`, `reviews/urls.py`; Test `reviews/test_quote_menu.py`
**Produces:**
- `ensure_round(case, user) -> QuoteRound` (사양 없으면 ValidationError 위 문구, 회차 없으면 1차 SPEC 생성, 있으면 마지막)
- `POST /api/reviews/<case_id>/quotes/import/` (multipart file, sheet, vendor, round 선택) → round_summary
- `export_round(rnd) -> openpyxl.Workbook`: '비교' 시트(머리글 `요청 장비, 모델, 수량, 항목, <업체·시트>…, 차액`, 행 = summary rows, 합계 행 '합계 (공급가, VAT 별도)', 조건 4행), 견적서마다 시트 `줄-<업체>`(행, 묶음, A열·P/N, 내역, 수량, 공급 금액, 대당, 분류, 짝) — 시트 이름 31자·금지 문자 정리·중복 번호
- `GET /api/reviews/quote-rounds/<id>/export/` → xlsx `견적비교_<업무명>_<n>차.xlsx`
- [ ] 테스트: `test_import_requires_spec`, `test_import_auto_round`(회차 1 생성, 두 번째 IMPORT는 같은 회차), `test_export_sheets`(TNI·투비던 두 견적 → 시트 3개, '비교' 합계 행 값 = summary total), `test_export_empty_round`
- [ ] FAIL → 구현 → PASS → 커밋

### Task 3: 메뉴·목록·등록·상세 화면
**Files:** Create `frontend/src/components/QuoteList.jsx`; Modify `SidebarMenu.jsx`(그룹·메뉴 `quotes` 라벨 '견적서', 아이콘 Receipt), `App.jsx`(SCREEN_VIEWS·view 렌더), `QuoteEditor.jsx`(prop `embedded`: 포털·닫기 없이 화면 안, IMPORT/EXPORT/DOWNLOAD 이름, IMPORT는 `/quotes/import/`로 회차 자동)
- 목록: 검색, '신규 등록', 표(PJT·업무명·라인·제품·회차·견적서·채택·수정일), 줄 누르면 상세
- 등록 창: PJT 검색(여러 개 칩) → 라인·제품·연도 자동(첫 코드), 업무명 → 만들기 → 상세
- 상세: 머리(업무명·PJT 칩·편집), 탭 '요청 사양'(SpecEditor) / '견적'(QuoteEditor embedded, beforeLoad=사양 저장)
- [ ] eslint·빌드 → Playwright(등록 → 사양 입력 → IMPORT 2건 → EXPORT 내려받기) 스크린숏 → 커밋

### Task 4: 확인·미리 보기
- [ ] 전체 테스트, makemigrations --check, 미리 보기 아티팩트, 승인 후 PR·병합·보드 기록
