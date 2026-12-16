import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Plus, Pencil, Trash2, RefreshCw, CheckCircle, X, ChevronRight, ChevronDown, Building, AlertTriangle } from 'lucide-react';
import { SITE_STANDARD, REGIONS, REGION_COLOR, KIND_LABEL, KIND_ORDER, matchSite, matchBuilding } from './siteStandard';

/*
 * 사이트 현황 화면의 캠퍼스 칩 줄 + 건물 탭 줄 (2026-12-09, 사이드바 Site Topology 대신 — 시안 C)
 * 캠퍼스·건물 추가/이름 수정/삭제: 고른 칩·탭 옆의 흐린 버튼(마우스를 올리면 진해짐) (예전 사이드바와 같은 처리 함수)
 * (2026-12-16) 건물 줄은 늘 보이지 않고, 캠퍼스 칩을 눌러야 그 아래로 건물 목록 패널이 펼쳐진다 (상단 메뉴와 같은 모양).
 *   건물을 고르거나 바깥을 누르거나 Esc 면 닫힘. 지금 보는 건물은 캠퍼스 칩 안에 '캠퍼스 › 건물'로 보인다.
 *   건물 이름 수정·삭제는 패널의 건물 줄에 마우스를 올리면 나온다. 건물이 많으면 7개까지 보이고 나머지는 스크롤.
 * (2026-12-16 리뉴얼) 캠퍼스 칩 대신 기준표(siteStandard.js)의 사이트 8곳을 지역별(국내·미국·중국)로, 코드 배지와 함께 늘 같은 순서로.
 *   사이트를 누르면 기준표 건물이 칸으로 펼쳐지고, 칸 안에 등록된 건물을 라인(…L)·D/C 로 나눠 보여 준다.
 *   기준표와 맞지 않는 캠퍼스는 '미분류', 맞는 캠퍼스 안의 맞지 않는 건물은 '기타' 칸 (데이터는 바꾸지 않음, 이름을 맞추면 자동 분류).
 */
const chip = 'rounded-full px-3 py-1 text-[13px] border whitespace-nowrap';
const iconBtn = 'p-1 rounded text-slate-400 hover:text-slate-700 hover:bg-slate-100';

function InlineAdd({ value, setValue, placeholder, onSave, onCancel }) {
  return (
    <span className="inline-flex items-center gap-1 bg-white border border-blue-300 rounded-full pl-3 pr-1 py-0.5">
      <input autoFocus value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        onKeyDown={(e) => { if (e.key === 'Enter') onSave(); if (e.key === 'Escape') onCancel(); }}
        className="w-32 text-[13px] outline-none bg-transparent" />
      <button onClick={onSave} className="text-emerald-600 p-0.5" aria-label="저장"><CheckCircle size={16} /></button>
      <button onClick={onCancel} className="text-slate-400 p-0.5" aria-label="취소"><X size={16} /></button>
    </span>
  );
}

// 캠퍼스·건물을 기준표에 맞춰 묶는다
function classify(siteData) {
  const sites = SITE_STANDARD.map(std => ({ std, campuses: [], slots: Object.fromEntries(std.buildings.map(b => [b, []])), others: [] }));
  const unsorted = [];
  for (const c of siteData) {
    const std = matchSite(c.name);
    if (!std) { unsorted.push(c); continue; }
    const site = sites.find(x => x.std.code === std.code);
    site.campuses.push(c);
    for (const b of c.buildings || []) {
      const hit = matchBuilding(std, b.name);
      if (hit) site.slots[hit.code].push({ b, c, kind: hit.kind });
      else site.others.push({ b, c });
    }
  }
  for (const site of sites) for (const k of Object.keys(site.slots)) site.slots[k].sort((x, y) => KIND_ORDER[x.kind] - KIND_ORDER[y.kind] || x.b.name.localeCompare(y.b.name));
  return { sites, unsorted };
}
const rackCount = (b) => (b.racks || []).length;

function CodeBadge({ code, region, on, size = 20 }) {
  const color = REGION_COLOR[region] || '#475569';
  return (
    <span aria-hidden="true" className="rounded-md flex items-center justify-center font-bold shrink-0"
      style={{ width: size, height: size, fontSize: size * 0.55, background: on ? '#fff' : color, color: on ? color : '#fff' }}>{code}</span>
  );
}

export default function SiteTabs({
  siteData, loading, campusId, selectedBuilding, selectedRack,
  isAddingCampus, newCampusName, setNewCampusName, isAddingBuilding, newBuildingName, setNewBuildingName, targetCampusId,
  onRefresh, onStartAddCampus, onSaveCampus, onCancelCampus,
  onStartAddBuilding, onSaveBuilding, onCancelBuilding, onBuildingClick,
  onRenameCampus, onDeleteCampus, onRenameBuilding, onDeleteBuilding, onRackCrumb,
}) {
  const { sites, unsorted } = classify(siteData);
  // 지금 보는 건물이 속한 사이트 코드 (미분류면 '?')
  const curCampus = siteData.find((c) => (c.buildings || []).some((b) => b.id === selectedBuilding?.id))
    || siteData.find((c) => c.id === campusId) || null;
  const curKey = curCampus ? (matchSite(curCampus.name)?.code || '?') : null;
  const curLabel = selectedBuilding && curCampus ? selectedBuilding.name : '';

  const [openKey, setOpenKey] = useState(null);   // 펼친 사이트 코드 ('?' = 미분류)
  const addingCampusOf = isAddingBuilding && targetCampusId ? siteData.find(c => c.id === targetCampusId) : null;
  const shownKey = addingCampusOf ? (matchSite(addingCampusOf.name)?.code || '?') : openKey;
  const rowRef = useRef(null);
  useEffect(() => {
    if (shownKey == null) return undefined;
    const close = () => { setOpenKey(null); if (isAddingBuilding) onCancelBuilding(); };
    const onDown = (e) => { if (rowRef.current && !rowRef.current.contains(e.target)) close(); };
    const onEsc = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('pointerdown', onDown);
    window.addEventListener('keydown', onEsc);
    return () => { document.removeEventListener('pointerdown', onDown); window.removeEventListener('keydown', onEsc); };
  }, [shownKey, isAddingBuilding, onCancelBuilding]);
  // 패널이 화면 오른쪽 밖으로 나가면 왼쪽으로 당김
  const panelRef = useRef(null);
  useLayoutEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    el.style.marginLeft = '0px';
    const over = el.getBoundingClientRect().right - (window.innerWidth - 12);
    if (over > 0) el.style.marginLeft = `${-over}px`;
  }, [shownKey]);

  const pick = (b, c) => { setOpenKey(null); onBuildingClick(b, c); };
  const startNewSite = (std) => { setOpenKey(null); setNewCampusName(std.name); onStartAddCampus(); };

  // 등록된 건물 한 줄 (이름 수정·삭제는 마우스를 올리면)
  const BRow = ({ b, c, label, sub }) => {
    const cur = selectedBuilding?.id === b.id;
    return (
      <div className={`group/b flex items-center rounded-lg ${cur ? 'bg-blue-600 text-white' : 'bg-white hover:bg-blue-50 border border-slate-200'}`}>
        <button role="menuitem" onClick={() => pick(b, c)} aria-current={cur ? 'page' : undefined} className="flex-1 min-w-0 flex items-center gap-1.5 px-2 py-1.5 text-left">
          <span className={`text-sm font-bold whitespace-nowrap ${cur ? '' : 'text-slate-900'}`}>{label}</span>
          {sub && <span className={`text-[11px] whitespace-nowrap ${cur ? 'text-blue-100' : 'text-slate-500'}`}>{sub}</span>}
          <span className={`ml-auto text-[11px] whitespace-nowrap ${cur ? 'text-blue-100' : 'text-slate-400'}`}>랙 {rackCount(b)}</span>
        </button>
        <span className="hidden group-hover/b:inline-flex pr-1">
          <button onClick={() => { setOpenKey(null); onRenameBuilding(b); }} className={`p-1 rounded ${cur ? 'text-blue-100 hover:bg-blue-500' : 'text-slate-400 hover:text-slate-700'}`} title="건물 이름 수정" aria-label={`${b.name} 수정`}><Pencil size={11} /></button>
          <button onClick={() => { setOpenKey(null); onDeleteBuilding(b); }} className={`p-1 rounded ${cur ? 'text-blue-100 hover:bg-blue-500' : 'text-slate-400 hover:text-red-600'}`} title="건물 삭제" aria-label={`${b.name} 삭제`}><Trash2 size={11} /></button>
        </span>
      </div>
    );
  };

  const addBox = (campus, hint) => (
    <div className="border-t border-slate-100 mt-2 pt-2 flex items-center gap-2">
      {isAddingBuilding && targetCampusId === campus.id ? (
        <InlineAdd value={newBuildingName} setValue={setNewBuildingName} placeholder="건물 이름" onSave={onSaveBuilding} onCancel={onCancelBuilding} />
      ) : (
        <button onClick={() => onStartAddBuilding(campus.id)} className="px-1.5 py-1 text-sm text-slate-500 hover:text-slate-800 inline-flex items-center gap-1"><Plus size={13} /> 건물 추가</button>
      )}
      <span className="text-[11px] text-slate-400">{hint}</span>
    </div>
  );

  const sitePanel = (site) => {
    const { std, campuses, slots, others } = site;
    const total = Object.values(slots).reduce((t, a) => t + a.length, 0) + others.length;
    return (
      <div ref={panelRef} role="menu" aria-label={`${std.name} 건물`} className="absolute left-0 top-full z-40 pt-1.5 animate-[menuIn_.14s_ease-out]">
        <div className="bg-white rounded-2xl border border-slate-200 shadow-[0_18px_40px_-12px_rgba(15,23,42,0.25)] p-3 w-max max-w-[calc(100vw-24px)]">
          <div className="flex items-center gap-2 px-1 pb-2">
            <CodeBadge code={std.code} region={std.region} size={22} />
            <b className="text-slate-900">{std.name}</b>
            <span className="text-xs text-slate-500">{std.region} · 기준 건물 {std.buildings.length} · 등록 {total}</span>
            {campuses.length > 0 && (
              <span className="ml-auto inline-flex">
                <button onClick={() => { setOpenKey(null); onRenameCampus(campuses[0]); }} className={iconBtn} title="캠퍼스 이름 수정" aria-label="캠퍼스 이름 수정"><Pencil size={12} /></button>
                <button onClick={() => { setOpenKey(null); onDeleteCampus(campuses[0]); }} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label="캠퍼스 삭제"><Trash2 size={12} /></button>
              </span>
            )}
          </div>
          {campuses.length === 0 ? (
            <div className="px-1 py-3 text-sm text-slate-500 flex items-center gap-3">
              아직 등록된 {std.name} 캠퍼스가 없습니다.
              <button onClick={() => startNewSite(std)} className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold inline-flex items-center gap-1"><Plus size={12} /> {std.name} 만들기</button>
            </div>
          ) : (
            <>
              <div className="flex gap-2">
                {std.buildings.map(code => {
                  const items = slots[code];
                  return (
                    <div key={code} className={`w-[150px] shrink-0 rounded-xl p-2 ${items.length ? 'bg-slate-50 border border-slate-200' : 'border border-dashed border-slate-200'}`}>
                      <div className="flex items-center gap-1.5 px-0.5 pb-1.5">
                        <Building size={15} className={items.length ? 'text-slate-600' : 'text-slate-300'} />
                        <span className={`text-base font-extrabold ${items.length ? 'text-slate-900' : 'text-slate-300'}`}>{code}</span>
                      </div>
                      <div className="space-y-1">
                        {items.length === 0 && <div className="text-[11px] text-slate-400 px-0.5 py-1">등록 없음</div>}
                        {items.map(({ b, c, kind }) => <BRow key={b.id} b={b} c={c} label={b.name} sub={KIND_LABEL[kind]} />)}
                      </div>
                    </div>
                  );
                })}
                {others.length > 0 && (
                  <div className="w-[170px] shrink-0 rounded-xl p-2 bg-amber-50 border border-amber-200">
                    <div className="flex items-center gap-1.5 px-0.5 pb-1.5 text-amber-800" title="기준표 건물과 이름이 맞지 않는 건물 — 이름을 '16L'·'16'처럼 바꾸면 해당 칸으로 갑니다">
                      <AlertTriangle size={14} /><span className="text-sm font-bold">기타 {others.length}</span>
                    </div>
                    <div className="space-y-1 max-h-[220px] overflow-y-auto">
                      {others.map(({ b, c }) => <BRow key={b.id} b={b} c={c} label={b.name} />)}
                    </div>
                  </div>
                )}
              </div>
              {addBox(campuses[0], `예: ${std.buildings[0]}L (라인) · ${std.buildings[0]} (D/C)`)}
            </>
          )}
        </div>
      </div>
    );
  };

  const unsortedPanel = () => (
    <div ref={panelRef} role="menu" aria-label="미분류 캠퍼스" className="absolute left-0 top-full z-40 pt-1.5 animate-[menuIn_.14s_ease-out]">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-[0_18px_40px_-12px_rgba(15,23,42,0.25)] p-3 w-max max-w-[calc(100vw-24px)]">
        <div className="px-1 pb-2 text-xs text-amber-800 flex items-center gap-1.5"><AlertTriangle size={13} /> 기준표 사이트와 이름이 맞지 않는 캠퍼스입니다. 캠퍼스 이름을 '화성'·'평택'처럼 바꾸면 그 사이트로 갑니다.</div>
        <div className="flex gap-2 items-start">
          {unsorted.map(c => (
            <div key={c.id} className="w-[200px] shrink-0 rounded-xl p-2 bg-slate-50 border border-slate-200">
              <div className="flex items-center gap-1 px-0.5 pb-1.5">
                <b className="text-sm text-slate-900 truncate">{c.name}</b>
                <span className="text-[11px] text-slate-400">· 건물 {(c.buildings || []).length}</span>
                <button onClick={() => { setOpenKey(null); onRenameCampus(c); }} className={`${iconBtn} ml-auto`} title="캠퍼스 이름 수정" aria-label={`${c.name} 이름 수정`}><Pencil size={11} /></button>
              </div>
              <div className="space-y-1 max-h-[240px] overflow-y-auto">
                {(c.buildings || []).map(b => <BRow key={b.id} b={b} c={c} label={b.name} />)}
                {!(c.buildings || []).length && <div className="text-[11px] text-slate-400 px-0.5">건물 없음</div>}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );

  const siteChip = (site) => {
    const { std, campuses } = site;
    const on = curKey === std.code;
    const open = shownKey === std.code;
    const empty = campuses.length === 0;
    return (
      <span key={std.code} className="relative inline-flex">
        <button onClick={() => setOpenKey(open ? null : std.code)} aria-haspopup="menu" aria-expanded={open} aria-current={on ? 'location' : undefined}
          title={empty ? `${std.name}: 등록된 캠퍼스 없음` : undefined}
          className={`${chip} inline-flex items-center gap-1.5 pl-1 ${on ? 'bg-slate-900 text-white border-slate-900'
            : open ? 'bg-slate-100 text-slate-900 border-slate-400'
              : empty ? 'bg-white text-slate-400 border-dashed border-slate-200 hover:border-slate-400'
                : 'bg-white text-slate-700 border-slate-200 hover:border-slate-400'}`}>
          <span className={empty && !on ? 'opacity-40' : ''}><CodeBadge code={std.code} region={std.region} on={on} /></span>
          {std.name}
          {on && curLabel && <><ChevronRight size={12} className="text-slate-400" /><span className="font-bold">{curLabel}</span></>}
          <ChevronDown size={13} className={`text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
        {open && sitePanel(site)}
      </span>
    );
  };

  return (
    <div className="bg-white border-b border-slate-200 px-4 lg:px-6 py-2 shrink-0 z-30">
      <div ref={rowRef} aria-label="사이트" className="flex flex-wrap items-center gap-1.5">
        {siteData.length === 0 && !isAddingCampus && loading && <span className="text-sm text-slate-500 mr-1">불러오는 중…</span>}
        {REGIONS.map((region, i) => (
          <span key={region} className="inline-flex items-center gap-1.5">
            {i > 0 && <span aria-hidden="true" className="w-px h-5 bg-slate-200 mx-1" />}
            <span className="text-[11px] font-semibold text-slate-400 mr-0.5">{region}</span>
            {sites.filter(s => s.std.region === region).map(siteChip)}
          </span>
        ))}
        {unsorted.length > 0 && (
          <span className="relative inline-flex ml-1">
            <button onClick={() => setOpenKey(shownKey === '?' ? null : '?')} aria-haspopup="menu" aria-expanded={shownKey === '?'} aria-current={curKey === '?' ? 'location' : undefined}
              className={`${chip} inline-flex items-center gap-1 ${curKey === '?' ? 'bg-amber-600 text-white border-amber-600' : 'bg-amber-50 text-amber-800 border-amber-200 hover:border-amber-400'}`}>
              <AlertTriangle size={13} /> 미분류 {unsorted.length}
              {curKey === '?' && selectedBuilding && <><ChevronRight size={12} /><span className="font-bold">{curCampus?.name} {selectedBuilding.name}</span></>}
              <ChevronDown size={13} className={`transition-transform ${shownKey === '?' ? 'rotate-180' : ''}`} />
            </button>
            {shownKey === '?' && unsortedPanel()}
          </span>
        )}
        {isAddingCampus ? (
          <InlineAdd value={newCampusName} setValue={setNewCampusName} placeholder="캠퍼스 이름" onSave={onSaveCampus} onCancel={onCancelCampus} />
        ) : (
          <button onClick={onStartAddCampus} className={`${chip} border-dashed border-slate-300 text-slate-500 hover:text-slate-800 inline-flex items-center gap-1`} title="새 캠퍼스"><Plus size={13} /> 캠퍼스</button>
        )}
        <span className="ml-auto flex items-center gap-2">
          {selectedBuilding && selectedRack && (
            <span className="flex items-center text-sm text-slate-500">
              {curLabel || selectedBuilding.name}<ChevronRight size={14} className="mx-1" />
              <button onClick={onRackCrumb} className="font-bold text-slate-800 hover:text-blue-600 hover:underline" title="랙 전체 보기">{selectedRack.name}</button>
            </span>
          )}
          <button onClick={onRefresh} className={iconBtn} title="새로고침" aria-label="새로고침"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} /></button>
        </span>
      </div>
    </div>
  );
}
