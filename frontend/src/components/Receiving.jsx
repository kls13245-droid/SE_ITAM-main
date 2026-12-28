import { useCallback, useEffect, useState } from 'react';
import { Plus, Loader2, X, FileText, AlertTriangle, RefreshCw, ChevronRight, Trash2, Search, CheckCircle2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import ReceivingDelivery from './ReceivingDelivery';
import ReceivingCompare from './ReceivingCompare';
import ReceivingPlace from './ReceivingPlace';
import { btnGhost, btnPrimary, input, fmtDate, BLOCK_LABEL } from './receivingUi';
import MenuIcon from './MenuIcon';

/*
 * 입고·셋업 › 발주·납품 비교 (입고 1-2)
 *  프로젝트 → 심의 자료(ADB 심의 최종본을 그 시각 그대로 고정) → 납품확인서(PDF 읽기·확인·저장)
 *  → 비교표(사유·같음 확인) → 확정 (대수만큼 입고 장비가 생겨 사내 셋업으로 넘어감)
 *  → ④ 확정된 입고 장비를 사이트 현황 랙에 바로 배치 (ReceivingPlace, 2026-12-28)
 *  ADB 심의 최종본(= 최종 견적서)을 '심의 자료'로 부른다 (2026-12-09 '발주서'에서 이름 바꿈)
 *  지우기 (2026-12-09): 프로젝트·심의 자료·납품확인서·비교표. 먼저 delete-check 로 막는 이유와 함께 지워질 것을 보고,
 *  막히면 이유를 보여 주고, 아니면 관리자 확인 삭제 창(askDelete)으로 지운다.
 */

function Blocked({ info, onClose }) {
  return (
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b">
          <h3 className="font-bold text-slate-800 flex items-center gap-2"><AlertTriangle size={17} className="text-amber-500" /> {info.target}을(를) 지울 수 없습니다</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <ul className="p-5 space-y-2 text-sm text-slate-700 list-disc pl-9">
          {info.blockers.map((b, i) => <li key={i}>{b}</li>)}
        </ul>
        <div className="px-5 pb-4 flex justify-end"><button className={btnPrimary} onClick={onClose}>확인</button></div>
      </div>
    </div>
  );
}

// 프로젝트 코드 = 기준정보 PJT 코드 중 끝이 01 인 것 (2026-12-09). 두 글자쯤 치면 맞는 코드를 보여 주고, 골라야 만들 수 있다.
export function PjtPicker({ value, onPick }) {
  const [q, setQ] = useState(value?.code || '');
  const [prevCode, setPrevCode] = useState(value?.code);
  // 밖에서 코드를 정하면(예: 심의건에 등록된 코드 누름) 검색 칸에도 보이게 (2026-12-16 셋업 문서: 고른 코드가 안 보이던 것)
  if ((value?.code || undefined) !== (prevCode || undefined)) { setPrevCode(value?.code); if (value?.code) setQ(value.code); }
  const [list, setList] = useState([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [at, setAt] = useState(0);
  useEffect(() => {
    const word = q.trim();
    if (!word || value?.code === word) return undefined;
    const t = setTimeout(() => {
      setBusy(true);
      apiJson(`/api/core/pjt-codes/search/?q=${encodeURIComponent(word)}`)
        .then((r) => { setList(r.codes || []); setAt(0); setOpen(true); })
        .catch(() => setList([]))
        .finally(() => setBusy(false));
    }, 200);
    return () => clearTimeout(t);
  }, [q, value]);
  const pick = (p) => { setQ(p.code); setOpen(false); onPick(p); };
  const key = (e) => {
    if (!open || !list.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setAt((i) => Math.min(i + 1, list.length - 1)); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(i - 1, 0)); }
    if (e.key === 'Enter') { e.preventDefault(); pick(list[at]); }
    if (e.key === 'Escape') setOpen(false);
  };
  return (
    <div className="relative mt-1">
      <div className="relative">
        <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
        <input className={`${input} w-full pl-8 pr-8 font-mono`} value={q} autoFocus placeholder="PJT 코드 검색 (예: SEC15L, IRS, H26)"
          onChange={(e) => { setQ(e.target.value); if (value) onPick(null); }} onKeyDown={key}
          onFocus={() => list.length && !value && setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)} />
        {busy && <Loader2 size={14} className="absolute right-2.5 top-1/2 -translate-y-1/2 animate-spin text-slate-400" />}
        {value && !busy && <CheckCircle2 size={15} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-emerald-600" />}
      </div>
      {open && q.trim() && !value && (
        <ul className="absolute z-10 mt-1 w-full max-h-72 overflow-auto bg-white border border-slate-200 rounded-lg shadow-lg text-sm">
          {list.length === 0 && <li className="px-3 py-2 text-slate-500">맞는 PJT 코드가 없습니다. 기준정보 › PJT 코드에서 monday 자료를 먼저 가져와 주세요.</li>}
          {list.map((p, i) => (
            <li key={p.code} onMouseDown={(e) => { e.preventDefault(); pick(p); }} onMouseEnter={() => setAt(i)}
              className={`px-3 py-1.5 cursor-pointer flex items-center gap-2 ${i === at ? 'bg-emerald-50' : ''}`}>
              <span className="font-mono font-semibold text-slate-800">{p.code}</span>
              <span className="text-xs text-slate-500 truncate">{[p.site && `사이트 ${p.site}`, p.monday_status, p.monday_group].filter(Boolean).join(' · ')}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// 새 프로젝트 (2026-12-18 강민수): PJT 코드는 심의에서 정하고 최종 심의 자료가 발주로 넘어가므로,
// PJT 검색 대신 '심의가 완료된 심의건 중 PJT 코드가 정해진 것'만 보여 주고 고른다 (GET /api/receiving/pjt-choices/).
// 고르면 심의건·이름(업무명)·고객사가 함께 채워진다. 이미 프로젝트로 만든 PJT 는 고를 수 없음.
function NewProject({ onClose, onCreated, showToast }) {
  const [choices, setChoices] = useState(null);
  const [q, setQ] = useState('');
  const [form, setForm] = useState({ project_code: '', case_id: '', review_project_id: '', name: '', customer: '' });
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    apiJson('/api/receiving/pjt-choices/').then((r) => setChoices(r.items || [])).catch((e) => showToast(e.message, 'error'));
  }, [showToast]);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const picked = (choices || []).find((c) => c.code === form.project_code && String(c.case_id) === String(form.case_id));
  const kase = picked && { projects: picked.review_projects };
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (choices || []).filter((c) => words.every((w) => [c.code, c.case_title, c.customer, c.line, c.product, c.site].join(' ').toLowerCase().includes(w)));
  const pick = (c) => setForm((f) => ({
    ...f, project_code: c.code, case_id: c.case_id, review_project_id: '',
    name: c.case_title, customer: [c.customer, c.site].filter(Boolean).join(' '),
  }));
  const save = () => {
    setSaving(true);
    apiJson('/api/receiving/projects/', jsonBody('POST', {
      ...form, case_id: form.case_id || null, review_project_id: form.review_project_id || null,
    }))
      .then((p) => { showToast(`프로젝트 ${p.project_code}를 만들었습니다.`); onCreated(p.project_code); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };
  const caseCount = new Set((choices || []).map((c) => c.case_id)).size;
  return (
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl" onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="새 프로젝트">
        <div className="flex items-center justify-between px-5 py-3 border-b">
          <h3 className="font-bold text-slate-800">새 프로젝트</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="p-5 space-y-3 text-sm">
          <div>
            <div className="flex items-end justify-between gap-2">
              <span className="text-slate-600">PJT 코드 <b className="text-red-500">*</b> <span className="text-xs text-slate-400">심의가 완료된 심의건에 정해 둔 PJT 코드에서 고릅니다</span></span>
              {choices && <span className="text-xs text-slate-400 shrink-0">심의건 {caseCount}건 · PJT {choices.length}개</span>}
            </div>
            <input className={`${input} w-full mt-1`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="PJT 코드·심의 업무명·고객사로 좁히기" aria-label="PJT 좁히기" />
            <div className="mt-1.5 max-h-64 overflow-auto border border-slate-200 rounded-lg divide-y divide-slate-100" role="listbox" aria-label="심의건 PJT">
              {!choices ? <div className="p-4 text-center text-slate-400"><Loader2 size={16} className="animate-spin inline" /></div>
                : choices.length === 0 ? <div className="p-4 text-slate-500 text-xs leading-relaxed">심의가 완료된 심의건 중 PJT 코드가 정해진 건이 없습니다.<br />심의건을 「완료」로 바꾸고, ADB 심의 › H/W SPEC 산정 › 견적서에서 PJT 코드를 넣어 주세요.</div>
                : shown.length === 0 ? <div className="p-4 text-center text-slate-400 text-xs">맞는 PJT 가 없습니다.</div>
                : shown.map((c) => {
                  const on = picked === c;
                  return (
                    <button key={`${c.case_id}-${c.code}`} role="option" aria-selected={on} disabled={c.used} onClick={() => pick(c)}
                      className={`w-full text-left px-3 py-2 flex items-start gap-3 ${on ? 'bg-blue-50 ring-2 ring-inset ring-blue-500' : c.used ? 'opacity-45 cursor-not-allowed' : 'hover:bg-slate-50'}`}>
                      <div className="min-w-0 flex-1">
                        <div className="font-mono font-bold text-slate-800">{c.code}</div>
                        <div className="text-xs text-slate-500 truncate">
                          <FileText size={11} className="inline mr-1 -mt-0.5" />심의건 #{c.case_id} {c.case_title}
                        </div>
                        <div className="text-[11px] text-slate-400">{[c.sales_year && `${c.sales_year}년`, c.customer && `고객사 ${c.customer}`, c.line && `라인 ${c.line}`, c.product && `제품 ${c.product}`, c.site && `사이트 ${c.site}`].filter(Boolean).join(' · ')}</div>
                      </div>
                      <span className={`shrink-0 text-[11px] font-bold px-1.5 py-0.5 rounded border ${c.used ? 'bg-slate-100 text-slate-500 border-slate-200' : 'bg-emerald-50 text-emerald-700 border-emerald-200'}`}>{c.used ? '이미 프로젝트 있음' : c.case_status_label}</span>
                    </button>
                  );
                })}
            </div>
          </div>
          {kase?.projects?.length > 0 && (
            <label className="block">
              <span className="text-slate-600">심의 과제 (심의 하나에 프로젝트가 여럿일 때)</span>
              <select className={`${input} w-full mt-1`} value={form.review_project_id} onChange={(e) => set('review_project_id', e.target.value)}>
                <option value="">— 전체 —</option>
                {kase.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
          )}
          <div className="grid grid-cols-2 gap-3">
            <label className="block"><span className="text-slate-600">이름</span>
              <input className={`${input} w-full mt-1`} value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="예: 평택 P2 MMS 서버 교체" /></label>
            <label className="block"><span className="text-slate-600">고객사</span>
              <input className={`${input} w-full mt-1`} value={form.customer} onChange={(e) => set('customer', e.target.value)} /></label>
          </div>
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t bg-slate-50 rounded-b-xl">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnPrimary} onClick={save} disabled={saving || !picked}>
            {saving ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 만들기
          </button>
        </div>
      </div>
    </div>
  );
}

function PoCard({ project, po, onChanged, showToast, onDelete }) {
  const [busy, setBusy] = useState(false);
  const make = () => {
    setBusy(true);
    apiJson(`/api/receiving/projects/${encodeURIComponent(project.project_code)}/po/`, jsonBody('POST', {}))
      .then(() => { showToast('ADB 심의 최신 구매 사양으로 심의 자료를 만들었습니다.'); onChanged(); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setBusy(false));
  };
  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold text-slate-500">① 기준</div>
          <h3 className="font-bold text-slate-800">심의 자료 <span className="font-normal text-slate-500 text-sm">(= ADB 심의 최종본)</span></h3>
          {po ? (
            <>
              <p className="text-sm text-slate-600 mt-1">심의 사양 기준 {fmtDate(po.review_snapshot_at)} · {po.items.length}줄</p>
              {po.note && <p className="text-xs text-slate-500 mt-0.5">{po.note}</p>}
            </>
          ) : (
            <p className="text-sm text-slate-500 mt-1">{project.case_id ? '아직 없습니다. 심의 최신 구매 사양으로 만듭니다.' : '심의건이 연결되지 않아 만들 수 없습니다.'}</p>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button className={po ? btnGhost : btnPrimary} onClick={make} disabled={busy || !project.case_id}>
            {busy ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} {po ? '최신 심의로 다시 만들기' : '심의 자료 만들기'}
          </button>
          {po && <button className="p-2 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50" title="심의 자료 삭제" onClick={() => onDelete('doc', po.id, '심의 자료')}><Trash2 size={15} /></button>}
        </div>
      </div>
      {po?.stale && (
        <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800">
          <div className="font-semibold flex items-center gap-1.5"><AlertTriangle size={15} /> 심의 자료를 만든 뒤 ADB 심의가 수정되었습니다</div>
          <ul className="mt-1 list-disc pl-5 text-amber-900/90">
            {po.review_changes.slice(0, 5).map((c, i) => <li key={i}>{fmtDate(c.at)} {c.by} · {c.what}</li>)}
          </ul>
          <p className="mt-1">이 수정을 넣으려면 「최신 심의로 다시 만들기」 후 납품확인서와 다시 비교해야 합니다. 그대로 두면 확정할 수 없습니다.</p>
        </div>
      )}
      {po && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {po.items.map((it) => (
            <span key={it.id} className="text-xs bg-slate-100 text-slate-700 rounded px-2 py-0.5">
              {BLOCK_LABEL[it.block] || it.block} · {it.name ? `${it.name} · ` : ''}{it.model} × {it.qty ?? '-'}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}

export default function Receiving({ showToast, askDelete, focusCode = null }) {
  const [projects, setProjects] = useState([]);
  const [code, setCode] = useState(focusCode); // 전체 검색에서 고른 프로젝트면 바로 연다
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [adding, setAdding] = useState(false);
  const [blocked, setBlocked] = useState(null); // 지울 수 없을 때 {target, blockers}

  const loadList = useCallback(() => apiJson('/api/receiving/projects/')
    .then((r) => setProjects(r.projects || []))
    .catch((e) => showToast(e.message, 'error')), [showToast]);

  const loadDetail = useCallback((c) => {
    setLoading(true);
    return apiJson(`/api/receiving/projects/${encodeURIComponent(c)}/`)
      .then(setDetail)
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setLoading(false));
  }, [showToast]);

  useEffect(() => { loadList(); }, [loadList]);
  useEffect(() => {
    if (!focusCode) return;
    apiJson(`/api/receiving/projects/${encodeURIComponent(focusCode)}/`).then(setDetail).catch((e) => showToast(e.message, 'error'));
  }, [focusCode, showToast]);
  const open = (c) => { setCode(c); loadDetail(c); };

  const docs = detail?.docs || [];
  const po = docs.filter((d) => d.kind === 'PO').sort((a, b) => b.id - a.id)[0] || null;
  const deliveries = docs.filter((d) => d.kind === 'DELIVERY').sort((a, b) => b.id - a.id);
  const rounds = [...(detail?.rounds || [])].sort((a, b) => b.id - a.id);
  const refresh = () => { loadDetail(code); loadList(); };
  // 지우기: kind = 'project' | 'doc' | 'round'
  const startDelete = (kind, key, what) => {
    apiJson(`/api/receiving/delete-check/${kind}/${encodeURIComponent(key)}/`)
      .then((plan) => {
        if (plan.blockers.length) { setBlocked(plan); return; }
        const url = kind === 'project' ? `/api/receiving/projects/${encodeURIComponent(key)}/`
          : kind === 'doc' ? `/api/receiving/docs/${key}/` : `/api/receiving/rounds/${key}/`;
        askDelete({
          title: `${what} 삭제`, target: plan.target,
          warnings: plan.along.length ? [`함께 지워지는 것: ${plan.along.join(', ')}`] : [],
          url,
          onDone: (r) => {
            showToast(r.message);
            if (kind === 'project') { setCode(null); setDetail(null); loadList(); } else refresh();
          },
        });
      })
      .catch((e) => showToast(e.message, 'error'));
  };

  return (
    <div className="flex-1 flex gap-5 min-w-0 animate-in fade-in duration-300">
      <aside className="w-64 shrink-0">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="receiving" size={20} /> 발주·납품 비교</h2>
          <button className={btnGhost} onClick={() => setAdding(true)} title="새 프로젝트"><Plus size={14} /></button>
        </div>
        <div className="space-y-1">
          {projects.length === 0 && <p className="text-sm text-slate-500 p-2">프로젝트가 없습니다. ＋로 만드세요.</p>}
          {projects.map((p) => (
            <button key={p.project_code} onClick={() => open(p.project_code)}
              className={`w-full text-left rounded-lg px-3 py-2 border ${code === p.project_code ? 'bg-emerald-50 border-emerald-300' : 'bg-white border-slate-200 hover:bg-slate-50'}`}>
              <div className="text-sm font-semibold text-slate-800">{p.project_code}</div>
              <div className="text-xs text-slate-500 truncate">{p.name || p.case_title || '—'}</div>
            </button>
          ))}
        </div>
      </aside>

      <div className="flex-1 min-w-0 space-y-4">
        {!detail ? (
          <div className="h-full flex items-center justify-center text-slate-400 text-sm">
            {loading ? <Loader2 className="animate-spin" /> : '왼쪽에서 프로젝트를 고르세요.'}
          </div>
        ) : (
          <>
            <header className="bg-white border border-slate-200 rounded-xl p-4">
              <div className="text-xs text-slate-500 flex items-center">입고·셋업 <ChevronRight size={12} className="mx-1" /> 발주·납품 비교</div>
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-xl font-bold text-slate-800 mt-1">{detail.project_code} {detail.name && <span className="font-normal text-slate-600">· {detail.name}</span>}</h2>
                <button className="mt-1 text-xs text-slate-400 hover:text-red-600 inline-flex items-center gap-1 shrink-0" onClick={() => startDelete('project', detail.project_code, '프로젝트')}>
                  <Trash2 size={13} /> 프로젝트 삭제
                </button>
              </div>
              <div className="text-sm text-slate-600 mt-1 flex flex-wrap gap-x-4 gap-y-1">
                <span><FileText size={13} className="inline mr-1" />심의건 {detail.case_id ? `#${detail.case_id} ${detail.case_title}` : '연결 안 됨'}</span>
                {detail.customer && <span>고객사 {detail.customer}</span>}
              </div>
              <p className="text-xs text-slate-500 mt-2">ADB 심의 최종본을 <b>심의 자료</b>로 부릅니다. 납품확인서(PDF·엑셀)를 심의 자료와 맞춰 봅니다.</p>
            </header>
            <PoCard project={detail} po={po} onChanged={refresh} showToast={showToast} onDelete={startDelete} />
            <ReceivingDelivery project={detail} po={po} deliveries={deliveries} onSaved={refresh} showToast={showToast} onDelete={startDelete} />
            {rounds.length > 0 && (
              <ReceivingCompare key={rounds[0].id} roundId={rounds[0].id} po={po} onChanged={refresh} showToast={showToast} onDelete={startDelete} />
            )}
            <ReceivingPlace project={detail} onPlaced={refresh} showToast={showToast} />
          </>
        )}
      </div>
      {adding && <NewProject onClose={() => setAdding(false)} showToast={showToast}
        onCreated={(c) => { setAdding(false); loadList(); open(c); }} />}
      {blocked && <Blocked info={blocked} onClose={() => setBlocked(null)} />}
    </div>
  );
}
