import { Plus, Pencil, Trash2, RefreshCw, CheckCircle, X, ChevronRight, Building } from 'lucide-react';

/*
 * 사이트 현황 화면의 캠퍼스 칩 줄 + 건물 탭 줄 (2026-12-09, 사이드바 Site Topology 대신 — 시안 C)
 * 캠퍼스·건물 추가/이름 수정/삭제: 고른 칩·탭 옆의 흐린 버튼(마우스를 올리면 진해짐) (예전 사이드바와 같은 처리 함수)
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

export default function SiteTabs({
  siteData, loading, campusId, selectedBuilding, selectedRack,
  isAddingCampus, newCampusName, setNewCampusName, isAddingBuilding, newBuildingName, setNewBuildingName, targetCampusId,
  onRefresh, onSelectCampus, onStartAddCampus, onSaveCampus, onCancelCampus,
  onStartAddBuilding, onSaveBuilding, onCancelBuilding, onBuildingClick,
  onRenameCampus, onDeleteCampus, onRenameBuilding, onDeleteBuilding, onRackCrumb,
}) {
  const activeId = campusId ?? siteData.find((c) => (c.buildings || []).some((b) => b.id === selectedBuilding?.id))?.id ?? null;
  const campus = siteData.find((c) => c.id === activeId) || null;
  const buildings = campus?.buildings || [];

  return (
    <div className="bg-white border-b border-slate-200 px-4 lg:px-6 py-2 shrink-0 space-y-1.5 z-30">
      <div role="tablist" aria-label="캠퍼스" className="flex flex-wrap items-center gap-1.5">
        {siteData.length === 0 && !isAddingCampus && <span className="text-sm text-slate-500 mr-1">{loading ? '불러오는 중…' : '등록된 캠퍼스가 없습니다.'}</span>}
        {siteData.map((c) => {
          const on = c.id === activeId;
          return (
            <span key={c.id} className="group/c inline-flex items-center">
              <button role="tab" aria-selected={on} onClick={() => onSelectCampus(c.id)}
                className={`${chip} ${on ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-700 border-slate-200 hover:border-slate-400'}`}>
                {c.name} <span className={on ? 'text-slate-400' : 'text-slate-400'}>· {(c.buildings || []).length}</span>
              </button>
              {on && (
                <span className="inline-flex opacity-40 group-hover/c:opacity-100 focus-within:opacity-100 ml-0.5">
                  <button onClick={() => onRenameCampus(c)} className={iconBtn} title="캠퍼스 이름 수정" aria-label="캠퍼스 이름 수정"><Pencil size={12} /></button>
                  <button onClick={() => onDeleteCampus(c)} className={`${iconBtn} hover:text-red-600`} title="캠퍼스 삭제" aria-label="캠퍼스 삭제"><Trash2 size={12} /></button>
                </span>
              )}
            </span>
          );
        })}
        {isAddingCampus ? (
          <InlineAdd value={newCampusName} setValue={setNewCampusName} placeholder="캠퍼스 이름" onSave={onSaveCampus} onCancel={onCancelCampus} />
        ) : (
          <button onClick={onStartAddCampus} className={`${chip} border-dashed border-slate-300 text-slate-500 hover:text-slate-800 inline-flex items-center gap-1`} title="새 캠퍼스"><Plus size={13} /> 캠퍼스</button>
        )}
        <button onClick={onRefresh} className={`${iconBtn} ml-auto`} title="새로고침" aria-label="새로고침"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} /></button>
      </div>

      <div role="tablist" aria-label="건물" className="flex flex-wrap items-center gap-0.5 border-t border-slate-100 pt-1.5 min-h-[36px]">
        {!campus ? (
          <span className="text-sm text-slate-500 px-1">캠퍼스를 고르면 건물이 나옵니다.</span>
        ) : (
          <>
            {buildings.length === 0 && !isAddingBuilding && <span className="text-sm text-slate-500 px-1">건물이 없습니다.</span>}
            {buildings.map((b) => {
              const on = selectedBuilding?.id === b.id;
              return (
                <span key={b.id} className="group/b inline-flex items-center">
                  <button role="tab" aria-selected={on} onClick={() => onBuildingClick(b, campus)}
                    className={`flex items-center gap-1.5 px-3 py-1.5 text-sm border-b-2 whitespace-nowrap ${on ? 'border-blue-600 text-blue-700 font-bold' : 'border-transparent text-slate-600 hover:text-slate-900'}`}>
                    <Building size={14} className="opacity-70" />{b.name}
                  </button>
                  {on && (
                    <span className="inline-flex opacity-40 group-hover/b:opacity-100 focus-within:opacity-100">
                      <button onClick={() => onRenameBuilding(b)} className={iconBtn} title="건물 수정" aria-label="건물 수정"><Pencil size={12} /></button>
                      <button onClick={() => onDeleteBuilding(b)} className={`${iconBtn} hover:text-red-600`} title="건물 삭제" aria-label="건물 삭제"><Trash2 size={12} /></button>
                    </span>
                  )}
                </span>
              );
            })}
            {isAddingBuilding && targetCampusId === campus.id ? (
              <InlineAdd value={newBuildingName} setValue={setNewBuildingName} placeholder="건물 이름" onSave={onSaveBuilding} onCancel={onCancelBuilding} />
            ) : (
              <button onClick={() => onStartAddBuilding(campus.id)} className="px-2 py-1.5 text-sm text-slate-500 hover:text-slate-800 inline-flex items-center gap-1" title="건물 추가"><Plus size={13} /> 건물</button>
            )}
            {selectedBuilding && selectedRack && (
              <span className="ml-auto flex items-center text-sm text-slate-500">
                {selectedBuilding.name}<ChevronRight size={14} className="mx-1" />
                <button onClick={onRackCrumb} className="font-bold text-slate-800 hover:text-blue-600 hover:underline" title="랙 전체 보기">{selectedRack.name}</button>
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}
