import { useState } from 'react';
import { createPortal } from 'react-dom';
import { Tags, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary } from './masterUi';

/*
 * 벤더 정리: PURE·PURESTORAGE·퓨어처럼 갈라진 벤더 표기를 하나로 합친다.
 *  - 위: 같은 벤더로 보이는 표기를 자동으로 찾은 것. 버튼 한 번으로 합친다.
 *  - 아래: 자동으로 못 찾은 표기는 직접 골라 합친다. 합친 표기는 서버가 기억해 다음 입력부터 자동으로 맞춘다.
 */
export default function VendorUnify({ groups, vendors, codes, showToast, onClose, onDone }) {
  const [busy, setBusy] = useState(false);
  const [from, setFrom] = useState([]);
  const [to, setTo] = useState('');
  const used = Object.entries(codes.reduce((m, p) => (p.vendor ? { ...m, [p.vendor]: (m[p.vendor] || 0) + 1 } : m), {})).sort((a, b) => a[0].localeCompare(b[0]));

  const run = (target, sources) => {
    setBusy(true);
    apiJson('/api/reviews/master/codes/vendors/', jsonBody('POST', { to: target, from: sources })).then(d => {
      showToast(`${d.changed}개 품목의 벤더를 '${target}'(으)로 맞췄습니다.${d.skipped.length ? ` 같은 품목이 이미 있어 그대로 둔 것: ${d.skipped.join(', ')}` : ''}`, d.skipped.length ? 'error' : undefined);
      setFrom([]); setTo('');
      onDone(d);
    }).catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  return createPortal(
    <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-[70] p-4" onMouseDown={onClose}>
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col" onMouseDown={e => e.stopPropagation()}>
        <div className="p-5 border-b border-slate-100 flex justify-between items-start gap-4">
          <div>
            <h3 className="text-lg font-bold text-slate-800 flex items-center gap-2"><Tags size={18} className="text-violet-500" /> 벤더 정리</h3>
            <p className="text-sm text-slate-500 mt-1">CIS 품목의 벤더 표기를 하나로 맞춥니다. CIS 코드는 바뀌지 않고, 변경 이력에 남습니다.</p>
          </div>
          <button onClick={onClose} aria-label="닫기" className="text-slate-400 hover:text-slate-600 hover:bg-slate-100 p-2 rounded-full"><X size={20} /></button>
        </div>
        <div className="p-5 overflow-y-auto space-y-6 text-sm">
          <section>
            <h4 className="font-bold text-slate-700 mb-2">같은 벤더로 보이는 표기</h4>
            {groups.length === 0 && <p className="text-slate-400">갈라진 표기가 없습니다.</p>}
            {groups.map(g => (
              <div key={g.to} className="flex flex-wrap items-center gap-2 py-2 border-t border-slate-100">
                {g.variants.map(v => <span key={v.name} className={`px-2 py-0.5 rounded ${v.name === g.to ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800'}`}>{v.name} {v.count}</span>)}
                <button disabled={busy} onClick={() => run(g.to, g.variants.map(v => v.name))} className={`${btnPrimary} ml-auto`}>{g.to}(으)로 통일</button>
              </div>))}
          </section>
          <section>
            <h4 className="font-bold text-slate-700 mb-2">직접 골라 합치기</h4>
            <div className="flex flex-wrap gap-1.5 mb-3">
              {used.length === 0 && <span className="text-slate-400">벤더가 들어간 품목이 없습니다.</span>}
              {used.map(([v, n]) => (
                <label key={v} className={`px-2 py-1 rounded border cursor-pointer flex items-center gap-1.5 ${from.includes(v) ? 'bg-violet-50 border-violet-300' : 'border-slate-200'}`}>
                  <input type="checkbox" checked={from.includes(v)} onChange={() => setFrom(f => (f.includes(v) ? f.filter(x => x !== v) : [...f, v]))} />{v} <span className="text-slate-400">{n}</span></label>))}
            </div>
            <div className="flex items-center gap-2">
              <span className="text-slate-500">고른 표기를</span>
              <select aria-label="남길 벤더" value={to} onChange={e => setTo(e.target.value)} className="border border-slate-200 rounded-lg px-2 py-1.5">
                <option value="">남길 벤더 고르기</option>{vendors.map(v => <option key={v}>{v}</option>)}</select>
              <button disabled={busy || !to || !from.some(v => v !== to)} onClick={() => run(to, from)} className={btnPrimary}>합치기</button>
            </div>
          </section>
        </div>
        <div className="p-4 border-t border-slate-100 text-right"><button onClick={onClose} className={btnGhost}>닫기</button></div>
      </div>
    </div>,
    document.body,
  );
}
