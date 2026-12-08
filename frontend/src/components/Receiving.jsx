import { useCallback, useEffect, useState } from 'react';
import { PackageCheck, Plus, Loader2, X, FileText, AlertTriangle, RefreshCw, ChevronRight } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import ReceivingDelivery from './ReceivingDelivery';
import ReceivingCompare from './ReceivingCompare';
import { btnGhost, btnPrimary, input, fmtDate, BLOCK_LABEL } from './receivingUi';

/*
 * 입고·셋업 › 발주·납품 비교 (입고 1-2)
 *  프로젝트 → 발주서(ADB 심의 최종본을 그 시각 그대로 고정) → 납품확인서(PDF 읽기·확인·저장)
 *  → 비교표(사유·같음 확인) → 확정 (대수만큼 입고 장비가 생겨 사내 셋업으로 넘어감)
 *  발주서 = 심의 최종본 = 최종 견적서 (이름은 '발주서'로 통일)
 */

function NewProject({ onClose, onCreated, showToast }) {
  const [cases, setCases] = useState([]);
  const [form, setForm] = useState({ project_code: '', case_id: '', review_project_id: '', name: '', customer: '' });
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    apiJson('/api/reviews/').then((r) => setCases(r.items || [])).catch((e) => showToast(e.message, 'error'));
  }, [showToast]);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const kase = cases.find((c) => String(c.id) === String(form.case_id));
  const save = () => {
    setSaving(true);
    apiJson('/api/receiving/projects/', jsonBody('POST', {
      ...form, case_id: form.case_id || null, review_project_id: form.review_project_id || null,
    }))
      .then((p) => { showToast(`프로젝트 ${p.project_code}를 만들었습니다.`); onCreated(p.project_code); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setSaving(false));
  };
  return (
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b">
          <h3 className="font-bold text-slate-800">새 프로젝트</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="p-5 space-y-3 text-sm">
          <label className="block">
            <span className="text-slate-600">프로젝트 코드 <b className="text-red-500">*</b></span>
            <input className={`${input} w-full mt-1`} value={form.project_code} onChange={(e) => set('project_code', e.target.value)} placeholder="예: P-2026-0412" autoFocus />
          </label>
          <label className="block">
            <span className="text-slate-600">심의건 (ADB 심의)</span>
            <select className={`${input} w-full mt-1`} value={form.case_id} onChange={(e) => { set('case_id', e.target.value); set('review_project_id', ''); }}>
              <option value="">— 고르세요 —</option>
              {cases.map((c) => <option key={c.id} value={c.id}>#{c.id} {c.title}</option>)}
            </select>
            <span className="text-xs text-slate-500">발주서는 이 심의건의 최신 구매 사양으로 만듭니다.</span>
          </label>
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
          <button className={btnPrimary} onClick={save} disabled={saving || !form.project_code.trim()}>
            {saving ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 만들기
          </button>
        </div>
      </div>
    </div>
  );
}

function PoCard({ project, po, onChanged, showToast }) {
  const [busy, setBusy] = useState(false);
  const make = () => {
    setBusy(true);
    apiJson(`/api/receiving/projects/${encodeURIComponent(project.project_code)}/po/`, jsonBody('POST', {}))
      .then(() => { showToast('ADB 심의 최신 구매 사양으로 발주서를 만들었습니다.'); onChanged(); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setBusy(false));
  };
  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-semibold text-slate-500">① 기준</div>
          <h3 className="font-bold text-slate-800">발주서 <span className="font-normal text-slate-500 text-sm">(= ADB 심의 최종본)</span></h3>
          {po ? (
            <p className="text-sm text-slate-600 mt-1">심의 사양 기준 {fmtDate(po.review_snapshot_at)} · {po.items.length}줄</p>
          ) : (
            <p className="text-sm text-slate-500 mt-1">{project.case_id ? '아직 없습니다. 심의 최신 구매 사양으로 만듭니다.' : '심의건이 연결되지 않아 만들 수 없습니다.'}</p>
          )}
        </div>
        <button className={po ? btnGhost : btnPrimary} onClick={make} disabled={busy || !project.case_id}>
          {busy ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} {po ? '최신 심의로 다시 만들기' : '발주서 만들기'}
        </button>
      </div>
      {po?.stale && (
        <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800">
          <div className="font-semibold flex items-center gap-1.5"><AlertTriangle size={15} /> 발주서를 만든 뒤 ADB 심의가 수정되었습니다</div>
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

export default function Receiving({ showToast }) {
  const [projects, setProjects] = useState([]);
  const [code, setCode] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [adding, setAdding] = useState(false);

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
  const open = (c) => { setCode(c); loadDetail(c); };

  const docs = detail?.docs || [];
  const po = docs.filter((d) => d.kind === 'PO').sort((a, b) => b.id - a.id)[0] || null;
  const deliveries = docs.filter((d) => d.kind === 'DELIVERY').sort((a, b) => b.id - a.id);
  const rounds = [...(detail?.rounds || [])].sort((a, b) => b.id - a.id);
  const refresh = () => { loadDetail(code); loadList(); };

  return (
    <div className="flex-1 flex gap-5 min-w-0 animate-in fade-in duration-300">
      <aside className="w-64 shrink-0">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-bold text-slate-800 flex items-center gap-2"><PackageCheck className="text-emerald-600" size={20} /> 발주·납품 비교</h2>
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
              <h2 className="text-xl font-bold text-slate-800 mt-1">{detail.project_code} {detail.name && <span className="font-normal text-slate-600">· {detail.name}</span>}</h2>
              <div className="text-sm text-slate-600 mt-1 flex flex-wrap gap-x-4 gap-y-1">
                <span><FileText size={13} className="inline mr-1" />심의건 {detail.case_id ? `#${detail.case_id} ${detail.case_title}` : '연결 안 됨'}</span>
                {detail.customer && <span>고객사 {detail.customer}</span>}
              </div>
              <p className="text-xs text-slate-500 mt-2">심의 최종본 = 최종 견적서 = 발주서는 같은 문서로 보고 <b>발주서</b>로 부릅니다. 납품확인서를 발주서와 맞춰 봅니다.</p>
            </header>
            <PoCard project={detail} po={po} onChanged={refresh} showToast={showToast} />
            <ReceivingDelivery project={detail} po={po} deliveries={deliveries} onSaved={refresh} showToast={showToast} />
            {rounds.length > 0 && (
              <ReceivingCompare key={rounds[0].id} roundId={rounds[0].id} po={po} onChanged={refresh} showToast={showToast} />
            )}
          </>
        )}
      </div>
      {adding && <NewProject onClose={() => setAdding(false)} showToast={showToast}
        onCreated={(c) => { setAdding(false); loadList(); open(c); }} />}
    </div>
  );
}
