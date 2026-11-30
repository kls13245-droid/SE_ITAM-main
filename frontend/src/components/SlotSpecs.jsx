import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Clock, Cpu, Download, ExternalLink, Loader2, Pencil, Plus, Save, Search, Trash2, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import MasterHistory from './MasterHistory';
import { btnGhost, btnPrimary, input } from './masterUi';

/*
 * 서버 모델별 PCIe 슬롯
 *  - 구매 사양에서 NIC·HBA·GPU를 넣을 때 이 정보로 장착 가능 여부를 검사한다.
 *  - 처음 값은 제조사 공개 사양서(Dell 기술 가이드, HPE QuickSpecs)로 채운 초안. '확인 필요'는 사양서를 못 읽었거나 표가 서로 다른 모델.
 *  - 슬롯 적는 법: 'x16 FH', 'x8 LP', 'x16'(높이 모름). 뒤에 C2를 붙이면 두 번째 CPU가 있어야 쓰는 슬롯.
 */
const STATUS = { DRAFT: ['사양서 초안', 'bg-blue-50 text-blue-700'], CHECK: ['확인 필요', 'bg-amber-100 text-amber-800'], OK: ['확인 완료', 'bg-emerald-100 text-emerald-700'] };

const slotText = (s) => [s.lanes, s.height, s.cpu2 ? 'C2' : ''].filter(Boolean).join(' ');
const nicText = (list) => (list || []).map(n => `${n.kind}${n.cpu2 ? ' C2' : ''}`).join(', ');
const configText = (c) => `${c.name} | ${c.slots.map(slotText).join(', ')}${c.nic_slots ? ` | NIC: ${nicText(c.nic_slots) || '없음'}` : ''}`;

function parseSlot(t) {
  const w = t.trim().split(/\s+/).filter(Boolean);
  if (!w.length) return null;
  return { lanes: w[0].toLowerCase(), height: (w.find(x => /^(FH|LP)$/i.test(x)) || '').toUpperCase(), cpu2: w.some(x => /^C2$/i.test(x)) };
}
function parseNics(t) {
  if (/^\s*(없음|-)?\s*$/.test(t)) return [];
  return t.split(',').map(x => x.trim()).filter(Boolean).map(x => ({ kind: x.replace(/\s+C2$/i, '').trim(), cpu2: /\sC2$/i.test(x) }));
}
function parseConfigs(text) {
  return text.split('\n').map(l => l.trim()).filter(Boolean).map((line, i) => {
    const [name, slots = '', nic] = line.split('|').map(x => x.trim());
    const c = { name: name || `구성 ${i + 1}`, slots: slots.split(',').map(parseSlot).filter(Boolean) };
    if (nic !== undefined) c.nic_slots = parseNics(nic.replace(/^NIC\s*:/i, ''));
    return c;
  });
}

const toForm = (s) => ({
  id: s.id, model: s.model, maker: s.maker, sockets: s.sockets, status: s.status, note: s.note, source: s.source, gpu_note: s.gpu_note,
  configs: (s.configs || []).map(configText).join('\n'), nic_slots: nicText(s.nic_slots),
});

export default function SlotSpecs({ showToast, askDelete }) {
  const [data, setData] = useState(null);
  const [q, setQ] = useState('');
  const [only, setOnly] = useState('');
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState(null);

  const load = () => apiJson('/api/reviews/slots/').then(setData).catch(err => showToast(err.message, 'error'));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => (data?.items || []).filter(s => (!q || `${s.maker} ${s.model}`.toLowerCase().includes(q.toLowerCase()))
    && (!only || s.status === only)), [data, q, only]);

  const loadDefaults = () => {
    setBusy(true);
    apiJson('/api/reviews/slots/load/', jsonBody('POST', {}))
      .then(r => {
        const done = [r.added.length && `새 모델 ${r.added.length}개`, r.updated.length && `새 초안으로 바꾼 모델 ${r.updated.length}개`].filter(Boolean);
        showToast(done.length ? `${done.join(', ')}를 반영했습니다.${r.kept.length ? ` 화면에서 고친 ${r.kept.length}개는 그대로 뒀습니다.` : ''}`
          : '바꿀 내용이 없습니다. (화면에서 고친 모델과 지운 모델은 건너뜀)');
        load();
      })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  const save = () => {
    const { id, configs, nic_slots, ...rest } = edit;
    const payload = { ...rest, configs: parseConfigs(configs), nic_slots: parseNics(nic_slots) };
    setBusy(true);
    (id ? apiJson(`/api/reviews/slots/${id}/`, jsonBody('PUT', payload)) : apiJson('/api/reviews/slots/', jsonBody('POST', payload)))
      .then(() => { setEdit(null); showToast('슬롯 정보를 저장했습니다.'); load(); })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };

  const del = (s) => askDelete({
    title: 'PCIe 슬롯 정보 삭제', target: s.model, url: `/api/reviews/slots/${s.id}/`,
    warnings: ['이 모델은 구매 사양에서 슬롯 검사를 하지 않습니다 (정보 없음으로 표시).', '사양서 초안 넣기를 눌러도 다시 들어오지 않습니다.'],
    onDone: () => { showToast('삭제했습니다.'); load(); },
  });

  if (!data) return <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;
  const count = (st) => data.items.filter(s => s.status === st).length;

  return (
    <div className="space-y-4">
      {history && <MasterHistory kind="slots" id={history.id} title={history.title} onClose={() => setHistory(null)} showToast={showToast} />}
      <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Cpu size={18} className="text-violet-500" />
          <div className="font-bold text-slate-700">서버 모델별 PCIe 슬롯</div>
          <span className="text-xs text-slate-500">{data.items.length}개 모델 · 확인 필요 {count('CHECK')} · 확인 완료 {count('OK')}</span>
          <div className="ml-auto flex flex-wrap gap-2">
            <button onClick={() => setHistory({ title: 'PCIe 슬롯 전체' })} className={btnGhost}><Clock size={14} /> 변경 이력</button>
            <button onClick={loadDefaults} disabled={busy} className={btnGhost} title="제조사 사양서 초안을 넣습니다. 화면에서 고친 모델과 지운 모델은 건드리지 않습니다">
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />} 사양서 초안 넣기</button>
            <button onClick={() => setEdit({ model: '', maker: '', sockets: 2, status: 'CHECK', note: '', source: '', gpu_note: '', configs: '기본 | x16 FH, x16 LP', nic_slots: 'OCP 3.0' })}
              className={btnPrimary}><Plus size={14} /> 모델 추가</button>
          </div>
        </div>
        <p className="text-xs text-slate-500 leading-relaxed">
          구매 사양의 서버 줄마다 NIC·HBA·GPU가 이 슬롯에 들어가는지 검사합니다. NIC는 OCP·rNDC·FlexibleLOM 같은 전용 NIC 슬롯부터 채우고,
          GPU는 x16 전체 높이(FH) 슬롯에만 넣어 셉니다. CPU가 1개면 C2(두 번째 CPU) 슬롯은 뺍니다. 라이저 구성은 위에서부터 맞춰 봅니다.
          슬롯이 모자라면 PPT 만들기가 막히고, 슬롯 정보가 '확인 필요'인 모델은 경고만 합니다.
        </p>
        {data.missing.length > 0 && (
          <div className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-2 flex items-start gap-1">
            <AlertTriangle size={13} className="mt-0.5 shrink-0" />
            <span>기준정보 서버 모델 중 슬롯 정보가 없는 모델: {data.missing.map(m => `${m.model}`).join(', ')}</span>
          </div>
        )}
        <div className="flex gap-2">
          <div className="relative flex-1 max-w-xs">
            <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
            <input className={`${input} pl-8 py-1.5`} placeholder="모델 검색" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          <select className="border border-slate-200 rounded-lg px-2 text-sm" value={only} onChange={e => setOnly(e.target.value)}>
            <option value="">전체 상태</option>
            {Object.entries(STATUS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500"><tr>
            {['제조사', '모델', '상태', 'PCIe 최대', '라이저 구성 (C2 = CPU2 필요)', '전용 NIC 슬롯', 'GPU', '확인할 점', ''].map(h =>
              <th key={h} className="px-3 py-2 text-left whitespace-nowrap">{h}</th>)}
          </tr></thead>
          <tbody>
            {shown.map(s => (
              <tr key={s.id} className="border-t border-slate-100 align-top">
                <td className="px-3 py-2 text-slate-500">{s.maker}</td>
                <td className="px-3 py-2 font-medium whitespace-nowrap">{s.model}{!s.listed && <div className="text-[11px] text-slate-400">목록에 없음</div>}</td>
                <td className="px-3 py-2"><span className={`px-2 py-0.5 rounded text-xs font-medium whitespace-nowrap ${STATUS[s.status][1]}`}>{STATUS[s.status][0]}</span></td>
                <td className="px-3 py-2 text-center">{s.pcie_max}</td>
                <td className="px-3 py-2 text-xs space-y-0.5">{s.configs.map((c, i) => (
                  <div key={i}><span className="text-slate-500">{c.name}:</span> {c.slots.map(slotText).join(', ') || '없음'}
                    {c.nic_slots && <span className="text-slate-400"> (전용 NIC: {nicText(c.nic_slots) || '없음'})</span>}</div>))}</td>
                <td className="px-3 py-2 text-xs whitespace-nowrap">{nicText(s.nic_slots) || '-'}</td>
                <td className="px-3 py-2 text-xs text-slate-500 max-w-[12rem]">{s.gpu_note || '-'}</td>
                <td className="px-3 py-2 text-xs text-slate-500 max-w-xs">{s.note}
                  {s.source && <a href={s.source} target="_blank" rel="noreferrer" className="ml-1 inline-flex items-center text-blue-600 hover:underline">사양서 <ExternalLink size={11} /></a>}</td>
                <td className="px-3 py-2 whitespace-nowrap">
                  <button onClick={() => setEdit(toForm(s))} className="p-1 text-slate-400 hover:text-blue-600" title="고치기"><Pencil size={14} /></button>
                  <button onClick={() => setHistory({ id: s.id, title: s.model })} className="p-1 text-slate-400 hover:text-blue-600" title="변경 이력"><Clock size={14} /></button>
                  <button onClick={() => del(s)} className="p-1 text-slate-400 hover:text-red-600" title="삭제"><Trash2 size={14} /></button>
                </td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={9} className="px-3 py-6 text-center text-slate-400 text-sm">
              {data.items.length ? '조건에 맞는 모델이 없습니다.' : "슬롯 정보가 없습니다. '사양서 초안 넣기'를 눌러 주세요."}</td></tr>}
          </tbody>
        </table>
      </div>

      {edit && (
        <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-[60] p-4" onMouseDown={() => setEdit(null)}>
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto" onMouseDown={e => e.stopPropagation()}>
            <div className="p-5 border-b border-slate-100 flex justify-between items-center">
              <div className="font-bold text-slate-800">{edit.id ? `${edit.model} 슬롯 정보 고치기` : '모델 추가'}</div>
              <button onClick={() => setEdit(null)} className="text-slate-400 hover:text-slate-600"><X size={18} /></button>
            </div>
            <div className="p-5 space-y-3 text-sm">
              <div className="grid grid-cols-4 gap-2">
                <label className="col-span-2">모델 (선택 목록 값과 같게)<input className={input} value={edit.model} onChange={e => setEdit(s => ({ ...s, model: e.target.value }))} /></label>
                <label>제조사<input className={input} value={edit.maker} onChange={e => setEdit(s => ({ ...s, maker: e.target.value }))} /></label>
                <label>CPU 소켓<select className={input} value={edit.sockets} onChange={e => setEdit(s => ({ ...s, sockets: Number(e.target.value) }))}>
                  <option value={1}>1개</option><option value={2}>2개</option></select></label>
              </div>
              <label className="block">라이저 구성 (한 줄에 하나: <code className="text-xs">이름 | x16 FH, x8 LP, x16 FH C2</code>. 이 구성만 전용 NIC 슬롯이 다르면 끝에 <code className="text-xs">| NIC: FlexibleLOM</code>)
                <textarea rows={5} className={`${input} font-mono text-xs`} value={edit.configs} onChange={e => setEdit(s => ({ ...s, configs: e.target.value }))} /></label>
              <label className="block">전용 NIC 슬롯 (쉼표로: {data.nic_kinds.join(' / ')}. CPU2 필요하면 뒤에 C2, 없으면 비움)
                <input className={input} value={edit.nic_slots} onChange={e => setEdit(s => ({ ...s, nic_slots: e.target.value }))} placeholder="OCP 3.0, OCP 3.0 C2" /></label>
              <div className="grid grid-cols-3 gap-2">
                <label>확인 상태<select className={input} value={edit.status} onChange={e => setEdit(s => ({ ...s, status: e.target.value }))}>
                  {Object.entries(STATUS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}</select></label>
                <label className="col-span-2">GPU 메모<input className={input} value={edit.gpu_note} onChange={e => setEdit(s => ({ ...s, gpu_note: e.target.value }))} /></label>
              </div>
              <label className="block">확인할 점·메모<textarea rows={2} className={input} value={edit.note} onChange={e => setEdit(s => ({ ...s, note: e.target.value }))} /></label>
              <label className="block">근거 (사양서 주소)<input className={input} value={edit.source} onChange={e => setEdit(s => ({ ...s, source: e.target.value }))} /></label>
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
