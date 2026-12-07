import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Clock, Copy, Download, ExternalLink, GitMerge, Link2, Loader2, Pencil, Plus, Save, Search, Trash2, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import MasterHistory from './MasterHistory';
import { btnGhost, btnPrimary, input } from './masterUi';

/*
 * NW·ETC 모델별 Spec
 *  - 선택 목록은 제조사 단위(모델_스위치_DELL, Spec_스위치_DELL)라 어느 모델이 어느 Spec인지 모른다. 그 짝을 여기에 둔다.
 *  - 구매 사양에서 모델을 고르면 Spec이 비었거나 이전 모델의 기준 값 그대로일 때 자동으로 채운다. 직접 고른 Spec은 덮어쓰지 않는다.
 *  - 처음 값은 제조사 공식 사양 페이지로 채운 '초안'. 담당자가 확인한 뒤 '확인'으로 바꾼다.
 *  - 같은 포트 구성인데 글자만 다른 Spec 값(중복 후보)은 하나로 합친다. 합친 표기는 별칭으로 남는다.
 */
const STATUS = { DRAFT: ['초안', 'bg-blue-50 text-blue-700'], OK: ['확인', 'bg-emerald-100 text-emerald-700'] };
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' });

export default function ModelSpecs({ showToast, askDelete }) {
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const [only, setOnly] = useState('');
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState(null);
  const [keepOf, setKeepOf] = useState({}); // 중복 묶음별 남길 값

  const load = () => apiJson('/api/reviews/model-specs/').then(d => { setData(d); setKeepOf({}); }).catch(err => showToast(err.message, 'error'));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => (data?.items || []).filter(s => (!q || `${s.group} ${s.maker} ${s.model} ${s.spec}`.toLowerCase().includes(q.toLowerCase()))
    && (!only || s.status === only)), [data, q, only]);

  const loadDefaults = () => {
    setBusy(true);
    apiJson('/api/reviews/model-specs/load/', jsonBody('POST', {}))
      .then(r => {
        const done = [r.added.length && `새 모델 ${r.added.length}개`, r.updated.length && `새 초안으로 바꾼 모델 ${r.updated.length}개`,
          r.spec_added.length && `Spec 목록에 더한 값 ${r.spec_added.length}개`].filter(Boolean);
        showToast(done.length ? `${done.join(', ')}를 반영했습니다.${r.kept.length ? ` 화면에서 고친 ${r.kept.length}개는 그대로 뒀습니다.` : ''}`
          : '바꿀 내용이 없습니다. (화면에서 고친 모델과 지운 모델은 건너뜀)');
        load();
      })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  const save = () => {
    const { id, ...payload } = edit;
    setBusy(true);
    (id ? apiJson(`/api/reviews/model-specs/${id}/`, jsonBody('PUT', payload)) : apiJson('/api/reviews/model-specs/', jsonBody('POST', payload)))
      .then(() => { setEdit(null); showToast('모델 Spec을 저장했습니다.'); load(); })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };
  const setStatus = (s, status) => apiJson(`/api/reviews/model-specs/${s.id}/`, jsonBody('PUT', { ...s, status, checked_on: status === 'OK' ? today() : s.checked_on }))
    .then(() => { showToast(status === 'OK' ? `${s.model}: 확인으로 바꿨습니다.` : `${s.model}: 초안으로 돌렸습니다.`); load(); })
    .catch(err => showToast(err.message, 'error'));

  const del = (s) => askDelete({
    title: '모델 Spec 삭제', target: `${s.maker} ${s.model}`, url: `/api/reviews/model-specs/${s.id}/`,
    warnings: ['구매 사양에서 이 모델을 골라도 Spec이 자동으로 채워지지 않습니다.', '선택 목록의 모델·Spec 값은 지우지 않습니다.', '공식 사양 초안 넣기를 눌러도 다시 들어오지 않습니다.'],
    onDone: () => { showToast('삭제했습니다.'); load(); },
  });

  const merge = (g) => {
    const keep = keepOf[g.list_name + g.values[0].value] || g.keep;
    const drop = g.values.map(v => v.value).filter(v => v !== keep);
    const used = g.values.filter(v => v.value !== keep).reduce((n, v) => n + v.used, 0);
    if (!window.confirm(`'${keep}' 하나로 합칠까요?\n\n없앨 값: ${drop.join(' / ')}\n\n- 없앤 값은 별칭으로 남아 PPT 가져오기 때 같은 값으로 인식합니다.\n- 진행 중인 심의건의 구매 사양 줄(${used}줄 중 완료 건 제외)도 바꿉니다.`)) return;
    setBusy(true);
    apiJson('/api/reviews/model-specs/merge/', jsonBody('POST', { list_name: g.list_name, keep, drop }))
      .then(r => {
        showToast(`합쳤습니다. 구매 사양 ${r.items_changed}줄을 바꿨습니다.${r.items_skipped_done ? ` 완료된 심의건 ${r.items_skipped_done}줄은 그대로 뒀습니다.` : ''}`);
        load();
      })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  if (!data) return <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;
  const count = (st) => data.items.filter(s => s.status === st).length;
  const blank = (m = {}) => ({ group: m.group || '스위치', maker: m.maker || '', model: m.model || '', spec: '', status: 'DRAFT', source: '', checked_on: today(), note: '' });

  return (
    <div className="space-y-4">
      {history && <MasterHistory kind="modelspecs" id={history.id} title={history.title} onClose={() => setHistory(null)} showToast={showToast} />}
      <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Link2 size={18} className="text-teal-500" />
          <div className="font-bold text-slate-700">NW·ETC 모델별 Spec</div>
          <span className="text-xs text-slate-500">{data.items.length}개 모델 · 초안 {count('DRAFT')} · 확인 {count('OK')}</span>
          <div className="ml-auto flex flex-wrap gap-2">
            <button onClick={() => setHistory({ title: '모델 Spec 전체' })} className={btnGhost}><Clock size={14} /> 변경 이력</button>
            <button onClick={loadDefaults} disabled={busy} className={btnGhost} title="제조사 공식 사양으로 만든 초안을 넣습니다. 화면에서 고친 모델과 지운 모델은 건드리지 않습니다">
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />} 공식 사양 초안 넣기</button>
            <button onClick={() => setEdit(blank())} className={btnPrimary}><Plus size={14} /> 모델 추가</button>
          </div>
        </div>
        <p className="text-xs text-slate-500 leading-relaxed">
          구매 사양의 ETC·NW 줄에서 모델을 고르면 여기 연결된 Spec을 자동으로 채웁니다. Spec이 비어 있거나 이전 모델의 기준 값 그대로일 때만 바꾸고,
          직접 고른 Spec은 덮어쓰지 않습니다. Spec 목록에서는 모델 기준 값이 맨 위(★)에 보입니다.
          '초안'은 제조사 공식 사양 페이지로 채운 값이라, 출처를 보고 맞으면 '확인'을 눌러 주세요.
        </p>
        {data.missing.length > 0 && (
          <div className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-2 flex items-start gap-1">
            <AlertTriangle size={13} className="mt-0.5 shrink-0" />
            <div>기준정보 모델 중 Spec이 연결되지 않은 모델 {data.missing.length}개 (누르면 추가):{' '}
              {data.missing.map((m, i) => (
                <button key={i} onClick={() => setEdit(blank(m))} className="underline hover:text-amber-950 mr-2">{m.maker} {m.model}</button>
              ))}
            </div>
          </div>
        )}
        <div className="flex gap-2">
          <div className="relative flex-1 max-w-xs">
            <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
            <input className={`${input} pl-8 py-1.5`} placeholder="모델·Spec 검색" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          <select className="border border-slate-200 rounded-lg px-2 text-sm" value={only} onChange={e => setOnly(e.target.value)}>
            <option value="">전체 상태</option>
            {Object.entries(STATUS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </div>
      </div>

      {data.duplicates.length > 0 && (
        <div className="bg-white border border-amber-200 rounded-xl p-4 space-y-3">
          <div className="flex items-center gap-2">
            <Copy size={16} className="text-amber-500" />
            <div className="font-bold text-slate-700">중복 Spec 후보 {data.duplicates.length}건</div>
            <span className="text-xs text-slate-500">포트 종류·최고 속도·개수가 같은데 글자만 다른 값입니다. 남길 값을 고르고 합쳐 주세요.</span>
          </div>
          {data.duplicates.map(g => {
            const gk = g.list_name + g.values[0].value;
            const keep = keepOf[gk] || g.keep;
            return (
              <div key={gk} className="border border-slate-100 rounded-lg p-3 text-sm flex flex-wrap items-start gap-3">
                <div className="w-40 shrink-0 text-xs text-slate-500">{g.group} 사양 · {g.maker}</div>
                <div className="flex-1 space-y-1 min-w-[260px]">
                  {g.values.map(v => (
                    <label key={v.value} className="flex items-center gap-2 cursor-pointer">
                      <input type="radio" name={gk} checked={keep === v.value} onChange={() => setKeepOf(s => ({ ...s, [gk]: v.value }))} />
                      <span className={keep === v.value ? 'font-medium text-slate-800' : 'text-slate-500 line-through decoration-slate-300'}>{v.value}</span>
                      <span className="text-[11px] text-slate-400">구매 사양 {v.used}줄{v.linked ? ' · 모델 Spec 연결' : ''}</span>
                    </label>
                  ))}
                </div>
                <button onClick={() => merge(g)} disabled={busy} className={btnGhost}><GitMerge size={14} /> 남길 값으로 합치기</button>
              </div>
            );
          })}
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500"><tr>
            {['구분', '제조사', '모델', 'Spec', '상태', '확인일', '출처·메모', ''].map(h => <th key={h} className="px-3 py-2 text-left whitespace-nowrap">{h}</th>)}
          </tr></thead>
          <tbody>
            {shown.map(s => (
              <tr key={s.id} className="border-t border-slate-100 align-top">
                <td className="px-3 py-2 text-slate-500 whitespace-nowrap">{s.group}</td>
                <td className="px-3 py-2 text-slate-500">{s.maker}</td>
                <td className="px-3 py-2 font-medium whitespace-nowrap">{s.model}{!s.listed && <div className="text-[11px] text-slate-400" title="기준정보 모델 목록에 없어 구매 사양에서 고를 수 없음">모델 목록에 없음</div>}</td>
                <td className="px-3 py-2 text-xs">{s.spec}</td>
                <td className="px-3 py-2 whitespace-nowrap">
                  <span className={`px-2 py-0.5 rounded text-xs font-medium ${STATUS[s.status][1]}`}>{STATUS[s.status][0]}</span>
                  {s.status === 'DRAFT'
                    ? <button onClick={() => setStatus(s, 'OK')} className="ml-1 text-[11px] text-emerald-700 hover:underline">확인</button>
                    : <button onClick={() => setStatus(s, 'DRAFT')} className="ml-1 text-[11px] text-slate-400 hover:underline">초안으로</button>}
                </td>
                <td className="px-3 py-2 text-xs text-slate-500 whitespace-nowrap">{s.checked_on || '-'}</td>
                <td className="px-3 py-2 text-xs text-slate-500 max-w-xs">
                  {s.source && <a href={s.source} target="_blank" rel="noreferrer" className="inline-flex items-center text-blue-600 hover:underline mr-1">공식 사양 <ExternalLink size={11} /></a>}
                  {s.note}</td>
                <td className="px-3 py-2 whitespace-nowrap">
                  <button onClick={() => setEdit({ ...s })} className="p-1 text-slate-400 hover:text-blue-600" title="고치기"><Pencil size={14} /></button>
                  <button onClick={() => setHistory({ id: s.id, title: `${s.maker} ${s.model}` })} className="p-1 text-slate-400 hover:text-blue-600" title="변경 이력"><Clock size={14} /></button>
                  <button onClick={() => del(s)} className="p-1 text-slate-400 hover:text-red-600" title="삭제"><Trash2 size={14} /></button>
                </td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={8} className="px-3 py-6 text-center text-slate-400 text-sm">
              {data.items.length ? '조건에 맞는 모델이 없습니다.' : "연결된 모델이 없습니다. '공식 사양 초안 넣기'를 눌러 주세요."}</td></tr>}
          </tbody>
        </table>
      </div>

      {edit && (
        <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-[60] p-4" onMouseDown={() => setEdit(null)}>
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-xl max-h-[90vh] overflow-y-auto" onMouseDown={e => e.stopPropagation()}>
            <div className="p-5 border-b border-slate-100 flex justify-between items-center">
              <div className="font-bold text-slate-800">{edit.id ? `${edit.maker} ${edit.model} Spec 고치기` : '모델 Spec 추가'}</div>
              <button onClick={() => setEdit(null)} className="text-slate-400 hover:text-slate-600"><X size={18} /></button>
            </div>
            <div className="p-5 space-y-3 text-sm">
              <div className="grid grid-cols-3 gap-2">
                <label>구분<select className={input} value={edit.group} onChange={e => setEdit(s => ({ ...s, group: e.target.value }))}>
                  {data.groups.map(g => <option key={g} value={g}>{g}</option>)}</select></label>
                <label>제조사<input className={input} value={edit.maker} placeholder="DELL" onChange={e => setEdit(s => ({ ...s, maker: e.target.value }))} /></label>
                <label>모델<input className={input} value={edit.model} placeholder="S5248F-ON" onChange={e => setEdit(s => ({ ...s, model: e.target.value }))} /></label>
              </div>
              <label className="block">Spec (선택 목록 표기대로. 목록에 없으면 저장할 때 목록에도 더함)
                <input className={input} value={edit.spec} placeholder="SFP(1/10/25G)*48 & QSFP(100G)*4" onChange={e => setEdit(s => ({ ...s, spec: e.target.value }))} /></label>
              <div className="grid grid-cols-2 gap-2">
                <label>확인 상태<select className={input} value={edit.status} onChange={e => setEdit(s => ({ ...s, status: e.target.value }))}>
                  {Object.entries(STATUS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}</select></label>
                <label>확인일<input type="date" className={input} value={edit.checked_on || ''} onChange={e => setEdit(s => ({ ...s, checked_on: e.target.value }))} /></label>
              </div>
              <label className="block">출처 (제조사 공식 사양 주소)<input className={input} value={edit.source} onChange={e => setEdit(s => ({ ...s, source: e.target.value }))} /></label>
              <label className="block">메모<textarea rows={2} className={input} value={edit.note} onChange={e => setEdit(s => ({ ...s, note: e.target.value }))} /></label>
              <p className="text-xs text-slate-500">모델·Spec이 기준정보 목록에 없으면 저장할 때 '모델_{edit.group}_{edit.maker || '제조사'}', 'Spec_{edit.group}_{edit.maker || '제조사'}' 목록에 더합니다.</p>
            </div>
            <div className="p-5 border-t border-slate-100 flex justify-end gap-2">
              <button onClick={() => setEdit(null)} className={btnGhost}>취소</button>
              <button onClick={save} disabled={busy} className={btnPrimary}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 저장</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
