# 입고 1-2: 발주·납품 비교 화면 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 1-1 API 위에 「입고·셋업 › 발주·납품 비교」 화면을 붙인다: 프로젝트 → 발주서 → 납품확인서(읽기·확인·저장) → 비교표(사유·같음 확인) → 확정.

**Architecture:** React 컴포넌트 4개(`Receiving.jsx` 틀·프로젝트, `ReceivingDelivery.jsx` 올리기·미리보기, `ReceivingCompare.jsx` 비교표, `receivingUi.js` 표시 상수)와 사이드바 메뉴 키 `receiving`. 백엔드는 비교 줄 응답에 제품 이름만 더한다.

**Tech Stack:** React 19 + Tailwind 3 (기존), lucide-react, `apiJson`/`apiFetch` (`frontend/src/api/client.js`)

**Spec:** `docs/superpowers/specs/2026-12-08-receiving-delivery-compare-design.md` (5-6 화면, 5-5 결과) · 시안 `design_recv/project/Main.dc.html`

## Global Constraints
- 메뉴 이름·위치는 시안대로: 그룹 「입고·셋업」, 메뉴 「발주·납품 비교」 (스펙의 「입고」보다 시안이 나중 결정)
- 기존 화면 방식 그대로: Tailwind 클래스, `showToast(msg, type)`, 오류는 서버 문구 표시
- 결과 표시 이름·색: 일치(초록) · 변경/다른 제품/수량 차이/누락(빨강) · 추가/확인 필요(주황)
- 저장 전 읽은 결과를 반드시 보여 주고 고칠 수 있게 (스펙 2 실패 조건)
- 프런트 단위 테스트 틀이 없으므로 검증은 `npm run lint` + `npm run build` + 로컬 Django·Vite를 띄운 브라우저 확인(Playwright 스크린숏)

## Review Focus
1. 심의건이 없는 프로젝트, 발주서 없이 납품확인서부터 올리기 → 안내 문구, 비교 버튼 비활성
2. 발주서 뒤 심의가 바뀜(stale) → 노란 띠, 확정 버튼은 서버 오류 문구를 그대로 보여 줌
3. 스캔본 PDF → "붙여넣기로 넣어 주세요" 문구와 붙여넣기 탭으로 바로 이동
4. 사유 입력 중 다른 줄 클릭·새로고침 → 저장한 사유만 남고 남은 사유 개수가 맞음
5. 확정된 비교에서 사유 칸·같음 확인 버튼은 잠김

---

### Task 1: 비교 줄 응답에 제품 이름 (백엔드)
**Files:** Modify `receiving/views.py` (`line_dict`), Test `receiving/tests.py` (`DeliveryApiTest`)
**Produces:** `line_dict` 에 `name`(기준 또는 비교 줄의 장비명), `base_model`, `target_model`, `block`
- [ ] 실패 테스트: 저장·비교 후 `rnd['lines'][0]['name'] == 'DB 서버'`, `block == 'server'`
- [ ] 구현 (select_related로 줄마다 쿼리 안 늘게)
- [ ] `python manage.py test receiving` 통과 → 커밋

### Task 2: 화면 뼈대 + 프로젝트
**Files:** Create `frontend/src/components/Receiving.jsx`, `frontend/src/components/receivingUi.js`; Modify `SidebarMenu.jsx`(MENU `receiving`, 기본 그룹 「입고·셋업」), `Sidebar.jsx`(onOpen 연결), `App.jsx`(view `receiving`, 머리 경로)
**Produces:** `<Receiving showToast askDelete />`; 프로젝트 목록(왼쪽) · 새 프로젝트(코드·심의건 고르기 `/api/reviews/` · 과제·이름·고객사) · 머리(코드, 심의건, 고객사)
- [ ] 구현 → `npm run lint && npm run build` 통과 → 커밋

### Task 3: 발주서 카드 + 납품확인서 올리기·미리보기
**Files:** Create `frontend/src/components/ReceivingDelivery.jsx`; Modify `Receiving.jsx`
**Produces:** 발주서 카드(만들기/다시 만들기, stale 띠와 바뀐 내용 목록), 납품확인서 카드: 탭 [PDF 올리기 | 붙여넣기] → `…/delivery/parse/` → 미리보기 표(장비명·구역·모델·대수·사양 칸·S/N 편집, 줄 빼기) → 저장(`…/docs/` → 원본 있으면 `…/docs/<id>/file/`) → 발주서가 있으면 바로 비교(`…/compare/`)
- [ ] 구현 → lint·build → 커밋

### Task 4: 비교표 + 사유·확정
**Files:** Create `frontend/src/components/ReceivingCompare.jsx`; Modify `Receiving.jsx`
**Produces:** 결과별 개수 칩(누르면 그 결과만), 「다른 줄만 보기」, 제품 줄(펼치면 항목 줄), 사유 칸(엔터·포커스 아웃 시 `PUT …/lines/<id>/`), 「같음 확인」(사유 `같음 확인`), 아래 띠 「남은 사유 n개 · 확정」/「확정 풀기」, 확정 시 입고 장비 대수 안내
- [ ] 구현 → lint·build → 커밋

### Task 5: 브라우저 확인
- [ ] 로컬 Django(견본 심의 + 실제 샘플 납품확인서) + Vite dev로 Playwright: 프로젝트 만들기 → 발주서 → PDF 올리기 → 미리보기 → 저장 → 비교표 → 사유 → 확정, 단계마다 스크린숏
- [ ] Review Focus 1~5 화면 확인, 문제는 고치고 다시 확인
- [ ] 전체 테스트 SQLite·PostgreSQL, Python 3.9 컴파일
