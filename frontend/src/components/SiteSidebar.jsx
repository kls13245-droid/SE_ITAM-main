import { useEffect, useRef, useState } from 'react';
import { Plus, Pencil, Trash2, RefreshCw, CheckCircle, X, ChevronRight, AlertTriangle, Check } from 'lucide-react';
import { REGIONS, REGION_COLOR, kindTag, classify, buildingName } from './siteStandard';
import { rackPlace, rackPlaceShort } from './rackShared';

/*
 * 사이트 현황 왼쪽 사이드바 (2026-12-16 강민수 요청 — 위쪽 사이트 칩 줄 대신)
 *  사이트(국내·미국·중국, 기준표 순서) ▸ 누르면 펼침 → 기준 건물별로 등록된 건물(라인·D/C) ▸ 건물을 누르면 그 건물의 랙 목록
 *  랙은 체크한 것만 오른쪽 현황판에 보인다 — 건물과 상관없이 체크한 랙을 모두 (이 브라우저에 기억). 건물마다 전체·해제, 맨 위 모두 해제.
 *  기준표에 없는 건물(예: 평택 V2 D/C)도 그 사이트 건물로 그대로 보인다 — 기준 건물 다음에 이름순 (2026-12-16, '기타' 구분 없앰).
 *  기준표에 없는 캠퍼스는 추가할 때 고른 지역(국내·미국·중국) 아래 사이트로 (2026-12-17). 지역이 없는 예전 캠퍼스만 맨 아래 '미분류'(「지역 정하기」).
 *  캠퍼스·건물 추가/이름 수정/삭제는 줄에 마우스를 올리면 나오는 버튼 (예전 칩 줄과 같은 처리 함수).
 */
const iconBtn = 'p-1 rounded text-slate-400 hover:text-slate-700 hover:bg-slate-100';

function InlineAdd({ value, setValue, placeholder, onSave, onCancel }) {
  return (
    <span className="flex items-center gap-1 bg-white border border-blue-300 rounded-lg pl-2 pr-1 py-0.5 my-1">
      <input autoFocus value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        onKeyDown={(e) => { if (e.key === 'Enter') onSave(); if (e.key === 'Escape') onCancel(); }}
        className="flex-1 min-w-0 text-[13px] outline-none bg-transparent py-0.5" />
      <button onClick={onSave} className="text-emerald-600 p-0.5" aria-label="저장"><CheckCircle size={15} /></button>
      <button onClick={onCancel} className="text-slate-400 p-0.5" aria-label="취소"><X size={15} /></button>
    </span>
  );
}

function CodeBadge({ code, region, dim }) {
  return (
    <span aria-hidden="true" className={`w-5 h-5 rounded-md flex items-center justify-center text-[11px] font-bold shrink-0 text-white ${dim ? 'opacity-35' : ''}`}
      style={{ background: REGION_COLOR[region] || '#475569' }}>{code}</span>
  );
}

// 건물 추가 칸: 이름 + 라인 / 데이터센터(D/C) 고르기 → 표 규칙대로 이름을 만들어 App 의 새 건물 이름에 넣는다
function BuildingAdd({ setValue, onSave, onCancel }) {
  const [base, setBase] = useState('');
  const [kind, setKind] = useState('line');
  const full = buildingName(base, kind);
  const update = (b, k) => { setBase(b); setKind(k); setValue(buildingName(b, k)); };
  return (
    <div className="my-1 p-2 bg-white border border-blue-300 rounded-lg" role="group" aria-label="건물 추가">
      <div role="radiogroup" aria-label="건물 구분" className="flex p-0.5 bg-slate-100 rounded-md mb-1.5">
        {[['line', '라인'], ['dc', '데이터센터 (D/C)']].map(([k, label]) => (
          <button key={k} type="button" role="radio" aria-checked={kind === k} onClick={() => update(base, k)}
            className={`flex-1 py-1 rounded text-[12px] ${kind === k ? 'bg-white shadow-sm font-semibold text-slate-900' : 'text-slate-500'}`}>{label}</button>
        ))}
      </div>
      <div className="flex items-center gap-1">
        <input autoFocus value={base} onChange={(e) => update(e.target.value, kind)} placeholder="건물 (예: P1, 16, V2)" aria-label="건물 이름"
          onKeyDown={(e) => { if (e.key === 'Enter') onSave(); if (e.key === 'Escape') onCancel(); }}
          className="flex-1 min-w-0 text-[13px] outline-none bg-transparent py-0.5" />
        <button onClick={onSave} className="text-emerald-600 p-0.5" aria-label="저장"><CheckCircle size={15} /></button>
        <button onClick={onCancel} className="text-slate-400 p-0.5" aria-label="취소"><X size={15} /></button>
      </div>
      {full && <div className="mt-1 text-[11px] text-slate-500">저장 이름: <b className="text-slate-800">{full}</b></div>}
    </div>
  );
}

const rackCount = (b) => (b.racks || []).length;

export default function SiteSidebar({
  siteData, loading, selectedBuilding, shownIds, onToggleRack, onShowRacks, openRackId,
  isAddingCampus, newCampusName, setNewCampusName, newCampusRegion = '국내', setNewCampusRegion, onSetCampusRegion,
  isAddingBuilding, setNewBuildingName, targetCampusId,
  onRefresh, onStartAddCampus, onSaveCampus, onCancelCampus,
  onStartAddBuilding, onSaveBuilding, onCancelBuilding, onBuildingClick,
  onRenameCampus, onDeleteCampus, onRenameBuilding, onDeleteBuilding,
}) {
  const { sites, custom, unsorted } = classify(siteData);
  const curCampus = siteData.find((c) => (c.buildings || []).some((b) => b.id === selectedBuilding?.id)) || null;
  const curSiteKey = curCampus ? (sites.find(s => s.campuses.includes(curCampus))?.std.code
    || (custom.some(x => x.campus === curCampus) ? `c${curCampus.id}` : '?')) : null;

  // 펼친 사이트 (코드, '?' = 미분류). 지금 건물의 사이트는 열어 둔다
  // 누른 사이트만 기억하고, 누른 적 없으면 지금 건물의 사이트만 펼침
  const [toggled, setToggled] = useState({});
  const isOpen = (k) => toggled[k] ?? (k === curSiteKey);
  const toggle = (k) => setToggled(t => ({ ...t, [k]: !isOpen(k) }));
  const open = { has: isOpen };

  // 지금 건물 줄이 보이게
  const curRef = useRef(null);
  useEffect(() => { curRef.current?.scrollIntoView?.({ block: 'nearest' }); }, [selectedBuilding?.id]);

  const shown = new Set(shownIds || []);
  // 랙 목록을 펼친 건물 (누른 것만 기억, 누른 적 없으면 지금 건물만)
  const [bToggled, setBToggled] = useState({});
  const bOpen = (b) => bToggled[b.id] ?? (b.id === selectedBuilding?.id);
  const clickBuilding = (b, c) => {
    if (selectedBuilding?.id === b.id) setBToggled(t => ({ ...t, [b.id]: !bOpen(b) }));
    else { setBToggled(t => ({ ...t, [b.id]: true })); onBuildingClick(b, c); }
  };

  // 건물 한 줄 (+ 펼친 건물이면 아래에 랙 체크 목록)
  const BuildingRow = ({ b, c, kind }) => {
    const cur = selectedBuilding?.id === b.id;
    const expanded = bOpen(b);
    const racks = b.racks || [];
    const nShown = racks.filter(r => shown.has(r.id)).length;
    return (
      <li>
        <div ref={cur ? curRef : undefined} className={`group/b flex items-center rounded-md ${cur ? 'bg-blue-50' : 'hover:bg-slate-50'}`}>
          <button onClick={() => clickBuilding(b, c)} aria-current={cur ? 'page' : undefined} aria-expanded={expanded}
            className="flex-1 min-w-0 flex items-center gap-1.5 pl-1.5 pr-1 py-1.5 text-left">
            <ChevronRight size={13} className={`shrink-0 text-slate-400 transition-transform ${expanded ? 'rotate-90' : ''} ${cur ? 'text-blue-500' : ''}`} />
            <span className={`text-[13px] truncate ${cur ? 'font-bold text-blue-700' : 'text-slate-800 font-medium'}`}>{b.name}</span>
            {kindTag(b.name, kind) && <span className="text-[10px] text-slate-400 shrink-0">{kindTag(b.name, kind)}</span>}
            <span className={`ml-auto text-[11px] shrink-0 ${nShown ? 'text-blue-600 font-semibold' : cur ? 'text-blue-500' : 'text-slate-400'}`} title={`랙 ${rackCount(b)}개 중 ${nShown}개 보는 중`}>{nShown ? `${nShown}/` : ''}{rackCount(b)}</span>
          </button>
          <span className="hidden group-hover/b:inline-flex pr-0.5">
            <button onClick={() => onRenameBuilding(b)} className={iconBtn} title="건물 이름 수정" aria-label={`${b.name} 수정`}><Pencil size={11} /></button>
            <button onClick={() => onDeleteBuilding(b)} className={`${iconBtn} hover:text-red-600`} title="건물 삭제" aria-label={`${b.name} 삭제`}><Trash2 size={11} /></button>
          </span>
        </div>
        {expanded && (
          <div className="ml-4 pl-2 border-l border-blue-100 mb-1">
            {racks.length === 0 ? <p className="text-[11px] text-slate-400 py-1 pl-1">랙 없음</p> : (
              <>
                <div className="flex items-center gap-1 text-[11px] text-slate-500 py-1 pl-1">
                  <span>랙 {nShown}/{racks.length} 보기</span>
                  <button onClick={() => onShowRacks(racks.map(r => r.id), true)} className="ml-auto px-1.5 rounded hover:bg-slate-100 hover:text-slate-800" aria-label={`${b.name} 랙 전체 보기`}>전체</button>
                  <button onClick={() => onShowRacks(racks.map(r => r.id), false)} className="px-1.5 rounded hover:bg-slate-100 hover:text-slate-800" aria-label={`${b.name} 랙 해제`}>해제</button>
                </div>
                <ul aria-label={`${b.name} 랙`}>
                  {racks.map(r => {
                    const on = shown.has(r.id);
                    const open = openRackId === r.id;   // 지금 크게 보는 랙
                    return (
                      <li key={r.id}>
                        <button role="checkbox" aria-checked={on} aria-current={open || undefined} onClick={() => onToggleRack(r.id)} title={rackPlace(r) ? `${r.name} · ${rackPlace(r)}` : r.name}
                          className={`w-full flex items-center gap-2 pl-1 pr-1.5 py-1 rounded-md text-left ${open ? 'bg-blue-50 ring-1 ring-blue-200 text-slate-900' : on ? 'text-slate-900' : 'text-slate-500 hover:bg-slate-50'}`}>
                          <span className={`w-3.5 h-3.5 rounded-[4px] border flex items-center justify-center shrink-0 ${on ? 'bg-blue-600 border-blue-600 text-white' : 'border-slate-300 bg-white'}`}>
                            {on && <Check size={11} strokeWidth={3} />}
                          </span>
                          <span className={`text-[12.5px] truncate ${on ? 'font-semibold' : ''}`}>{r.name}</span>
                          {rackPlaceShort(r) && <span className="text-[10.5px] text-rose-500/80 font-mono shrink-0">{rackPlaceShort(r)}</span>}
                          <span className="ml-auto text-[11px] text-slate-400 shrink-0">{(r.servers || []).length}대</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </div>
        )}
      </li>
    );
  };

  const addBuilding = (campus) => (
    isAddingBuilding && targetCampusId === campus.id
      ? <BuildingAdd setValue={setNewBuildingName} onSave={onSaveBuilding} onCancel={onCancelBuilding} />
      : <button onClick={() => onStartAddBuilding(campus.id)} className="flex items-center gap-1 pl-1.5 py-1 text-[12px] text-slate-400 hover:text-slate-700"><Plus size={12} /> 건물 추가</button>
  );

  const siteBlock = (site) => {
    const { std, campuses, slots, others } = site;
    const isOpen = open.has(std.code);
    const empty = campuses.length === 0;
    const total = Object.values(slots).reduce((t, a) => t + a.length, 0) + others.length;
    return (
      <li key={std.code}>
        <div className={`group/s flex items-center rounded-lg ${curSiteKey === std.code && !isOpen ? 'bg-blue-50' : 'hover:bg-slate-50'}`}>
          <button onClick={() => toggle(std.code)} aria-expanded={isOpen} className="flex-1 min-w-0 flex items-center gap-2 px-1.5 py-1.5 text-left">
            <ChevronRight size={14} className={`shrink-0 text-slate-400 transition-transform ${isOpen ? 'rotate-90' : ''}`} />
            <CodeBadge code={std.code} region={std.region} dim={empty} />
            <span className={`text-sm ${empty ? 'text-slate-400' : 'font-semibold text-slate-900'}`}>{std.name}</span>
            <span className="ml-auto text-[11px] text-slate-400">{empty ? '' : total}</span>
          </button>
          {campuses[0] && (
            <span className="hidden group-hover/s:inline-flex pr-0.5">
              <button onClick={() => onRenameCampus(campuses[0])} className={iconBtn} title="캠퍼스 이름 수정" aria-label={`${std.name} 캠퍼스 이름 수정`}><Pencil size={11} /></button>
              <button onClick={() => onDeleteCampus(campuses[0])} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label={`${std.name} 캠퍼스 삭제`}><Trash2 size={11} /></button>
            </span>
          )}
        </div>
        {isOpen && (
          <div className="ml-[18px] pl-2 border-l border-slate-200 mb-1.5">
            {empty ? (
              <div className="py-1.5 pl-1 text-[12px] text-slate-400">
                등록된 캠퍼스 없음
                <button onClick={() => { setNewCampusName(std.name); setNewCampusRegion?.(std.region); onStartAddCampus(); }} className="block mt-1 text-blue-600 hover:underline">+ {std.name} 만들기</button>
              </div>
            ) : (
              <ul>
                {std.buildings.map(code => {
                  const items = slots[code];
                  if (!items.length) return <li key={code} className="pl-6 py-0.5 text-[11px] text-slate-300">{code} · 등록 없음</li>;
                  return items.map(({ b, c, kind }) => <BuildingRow key={b.id} b={b} c={c} kind={kind} />);
                })}
                {[...others].sort((x, y) => x.b.name.localeCompare(y.b.name, 'ko', { numeric: true })).map(({ b, c }) => <BuildingRow key={b.id} b={b} c={c} />)}
                <li>{addBuilding(campuses[0])}</li>
              </ul>
            )}
          </div>
        )}
      </li>
    );
  };

  // 기준표에 없지만 지역을 골라 추가한 캠퍼스 (2026-12-17) — 그 지역 아래 일반 사이트처럼, 건물은 이름순
  const customBlock = ({ campus: c, region }) => {
    const k = `c${c.id}`;
    const isOpen = open.has(k);
    const bs = [...(c.buildings || [])].sort((x, y) => x.name.localeCompare(y.name, 'ko', { numeric: true }));
    return (
      <li key={k}>
        <div className={`group/s flex items-center rounded-lg ${curSiteKey === k && !isOpen ? 'bg-blue-50' : 'hover:bg-slate-50'}`}>
          <button onClick={() => toggle(k)} aria-expanded={isOpen} className="flex-1 min-w-0 flex items-center gap-2 px-1.5 py-1.5 text-left">
            <ChevronRight size={14} className={`shrink-0 text-slate-400 transition-transform ${isOpen ? 'rotate-90' : ''}`} />
            <span aria-hidden="true" className="w-5 h-5 rounded-md flex items-center justify-center text-[10px] font-bold shrink-0 border"
              style={{ color: REGION_COLOR[region], borderColor: REGION_COLOR[region] }}>{[...c.name][0]}</span>
            <span className="text-sm font-semibold text-slate-900 truncate">{c.name}</span>
            <span className="ml-auto text-[11px] text-slate-400">{bs.length}</span>
          </button>
          <span className="hidden group-hover/s:inline-flex pr-0.5">
            <button onClick={() => onRenameCampus(c)} className={iconBtn} title="캠퍼스 이름 수정" aria-label={`${c.name} 이름 수정`}><Pencil size={11} /></button>
            <button onClick={() => onDeleteCampus(c)} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label={`${c.name} 삭제`}><Trash2 size={11} /></button>
          </span>
        </div>
        {isOpen && (
          <div className="ml-[18px] pl-2 border-l border-slate-200 mb-1.5">
            <ul>
              {bs.map(b => <BuildingRow key={b.id} b={b} c={c} />)}
              {!bs.length && <li className="pl-6 py-0.5 text-[11px] text-slate-300">건물 없음</li>}
              <li>{addBuilding(c)}</li>
            </ul>
          </div>
        )}
      </li>
    );
  };

  return (
    <aside aria-label="사이트" className="w-[256px] shrink-0 bg-white border-r border-slate-200 flex flex-col min-h-0">
      <div className="flex items-center px-4 pt-4 pb-2">
        <h2 className="text-[13px] font-bold text-slate-900">사이트</h2>
        {loading && <span className="ml-2 text-[11px] text-slate-400">불러오는 중…</span>}
        <button onClick={onRefresh} className={`${iconBtn} ml-auto`} title="새로고침" aria-label="새로고침"><RefreshCw size={13} className={loading ? 'animate-spin' : ''} /></button>
      </div>
      <div className="mx-4 mb-1 flex items-center text-[11px] text-slate-500">
        <span>보는 랙 <b className="text-slate-800">{shown.size}</b>개</span>
        {shown.size > 0 && <button onClick={() => onShowRacks([...shown], false)} className="ml-auto px-1.5 rounded hover:bg-slate-100 hover:text-slate-800">모두 해제</button>}
      </div>
      <nav className="flex-1 min-h-0 overflow-y-auto px-2 pb-4">
        {REGIONS.map(region => (
          <div key={region} className="mb-1.5">
            <div className="px-2 pt-2 pb-1 text-[11px] font-semibold text-slate-400">{region}</div>
            <ul>
              {sites.filter(s => s.std.region === region).map(siteBlock)}
              {custom.filter(x => x.region === region).map(customBlock)}
            </ul>
          </div>
        ))}
        {unsorted.length > 0 && (
          <div className="mt-2 pt-2 border-t border-slate-100">
            <button onClick={() => toggle('?')} aria-expanded={open.has('?')} className="w-full flex items-center gap-2 px-1.5 py-1.5 rounded-lg hover:bg-amber-50 text-left"
              title="지역이 정해지지 않은 캠퍼스 — 「지역 정하기」로 국내·미국·중국을 고르면 그 아래로 갑니다">
              <ChevronRight size={14} className={`shrink-0 text-amber-500 transition-transform ${open.has('?') ? 'rotate-90' : ''}`} />
              <AlertTriangle size={14} className="text-amber-600" />
              <span className="text-sm font-semibold text-amber-800">미분류</span>
              <span className="ml-auto text-[11px] text-amber-600">{unsorted.length}</span>
            </button>
            {open.has('?') && (
              <div className="ml-[18px] pl-2 border-l border-amber-200">
                {unsorted.map(c => (
                  <div key={c.id} className="mb-1">
                    <div className="group/c flex items-center gap-1 pl-1.5 pt-1 text-[12px] font-semibold text-slate-600">
                      <span className="truncate">{c.name}</span>
                      <select aria-label={`${c.name} 지역 정하기`} value="" onChange={(e) => e.target.value && onSetCampusRegion?.(c, e.target.value)}
                        className="ml-1 text-[11px] font-normal border border-amber-300 rounded px-1 py-0 bg-white text-amber-800" title="지역을 정하면 그 지역 아래 사이트로 옮겨 보입니다">
                        <option value="">지역 정하기</option>
                        {REGIONS.map(r => <option key={r} value={r}>{r}</option>)}
                      </select>
                      <span className="hidden group-hover/c:inline-flex ml-auto">
                        <button onClick={() => onRenameCampus(c)} className={iconBtn} title="캠퍼스 이름 수정" aria-label={`${c.name} 이름 수정`}><Pencil size={11} /></button>
                        <button onClick={() => onDeleteCampus(c)} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label={`${c.name} 삭제`}><Trash2 size={11} /></button>
                      </span>
                    </div>
                    <ul>{(c.buildings || []).map(b => <BuildingRow key={b.id} b={b} c={c} />)}<li>{addBuilding(c)}</li></ul>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="mt-2 px-1">
          {isAddingCampus
            ? (
              <div className="p-2 bg-white border border-blue-300 rounded-lg" role="group" aria-label="캠퍼스 추가">
                <div role="radiogroup" aria-label="지역" className="flex p-0.5 bg-slate-100 rounded-md mb-1.5">
                  {REGIONS.map(r => (
                    <button key={r} type="button" role="radio" aria-checked={newCampusRegion === r} onClick={() => setNewCampusRegion?.(r)}
                      className={`flex-1 py-1 rounded text-[12px] ${newCampusRegion === r ? 'bg-white shadow-sm font-semibold text-slate-900' : 'text-slate-500'}`}>{r}</button>
                  ))}
                </div>
                <InlineAdd value={newCampusName} setValue={setNewCampusName} placeholder="캠퍼스 이름" onSave={onSaveCampus} onCancel={onCancelCampus} />
                <p className="text-[11px] text-slate-400 mt-0.5">{newCampusRegion} 아래에 사이트로 보입니다</p>
              </div>
            )
            : <button onClick={onStartAddCampus} className="flex items-center gap-1 px-1 py-1 text-[12px] text-slate-400 hover:text-slate-700"><Plus size={12} /> 캠퍼스 추가</button>}
        </div>
      </nav>
    </aside>
  );
}
