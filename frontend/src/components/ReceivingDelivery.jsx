import { useRef, useState } from 'react';
import { Upload, ClipboardPaste, Loader2, Save, X, ChevronDown, ChevronRight, Paperclip, GitCompare, Trash2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input, BLOCKS, SPEC_FIELDS } from './receivingUi';

/*
 * ② 납품확인서: PDF·엑셀 올리기 또는 붙여넣기 → 읽은 결과를 표로 확인·수정 → 저장 → (심의 자료가 있으면) 바로 비교
 *   읽는 양식(2026-12-09): 투비던아이티형 인수 확인서 PDF, Dell 장비 납품 및 설치 확인서(엑셀·PDF), 견적서 엑셀(P/N·내역·수량),
 *   머리줄에 품명·수량이 있는 일반 엑셀 표. 서버가 알아본 양식 이름(format)을 결과 위에 보여 준다.
 * 읽기만 하는 API(…/delivery/parse/)는 저장하지 않는다. 저장은 사람이 확인한 뒤에만.
 */

const MAX_MB = 10;

function SpecCells({ row, onChange }) {
  const fields = row.block === 'server' ? SPEC_FIELDS : row.block === 'storage' ? ['디스크'] : [];
  if (!fields.length) return <span className="text-slate-400">—</span>;
  return (
    <div className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-1 items-center min-w-[260px]">
      {fields.map((f) => (
        <label key={f} className="contents">
          <span className="text-xs text-slate-500">{f}</span>
          <input className={`${input} py-0.5 text-xs`} value={row.specs?.[f] || ''} placeholder="—"
            onChange={(e) => onChange({ ...row.specs, [f]: e.target.value })} />
        </label>
      ))}
    </div>
  );
}

function Preview({ parsed, setParsed }) {
  const [open, setOpen] = useState({});
  const setRow = (i, patch) => setParsed((p) => ({ ...p, items: p.items.map((r, n) => (n === i ? { ...r, ...patch } : r)) }));
  const drop = (i) => setParsed((p) => ({ ...p, items: p.items.filter((_, n) => n !== i) }));
  return (
    <div className="overflow-x-auto border border-slate-200 rounded-lg">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-slate-600 text-left">
          <tr><th className="px-2 py-2">장비명</th><th className="px-2 py-2">구역</th><th className="px-2 py-2">모델</th>
            <th className="px-2 py-2">대수</th><th className="px-2 py-2">사양 (부품에서 뽑음)</th><th className="px-2 py-2">S/N</th><th className="px-2 py-2" /></tr>
        </thead>
        <tbody>
          {parsed.items.map((r, i) => (
            <tr key={i} className="border-t border-slate-100 align-top">
              <td className="px-2 py-1.5">
                <input className={`${input} w-32`} value={r.name} onChange={(e) => setRow(i, { name: e.target.value })} />
                {r.parts?.length > 0 && (
                  <button className="mt-1 flex items-center text-xs text-slate-500 hover:text-slate-800" onClick={() => setOpen((o) => ({ ...o, [i]: !o[i] }))}>
                    {open[i] ? <ChevronDown size={12} /> : <ChevronRight size={12} />} 부품 {r.parts.length}줄
                  </button>
                )}
                {open[i] && (
                  <ul className="mt-1 text-xs text-slate-600 max-w-md space-y-0.5">
                    {r.parts.map((p, n) => <li key={n}><span className="text-slate-400">{p.part_no}</span> {p.name} {p.qty ? `× ${p.qty}` : ''}</li>)}
                  </ul>
                )}
              </td>
              <td className="px-2 py-1.5">
                <select className={input} value={r.block} onChange={(e) => setRow(i, { block: e.target.value })}>
                  {BLOCKS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              </td>
              <td className="px-2 py-1.5"><input className={`${input} w-56`} value={r.model} onChange={(e) => setRow(i, { model: e.target.value })} /></td>
              <td className="px-2 py-1.5"><input type="number" min="0" className={`${input} w-16`} value={r.qty ?? ''} onChange={(e) => setRow(i, { qty: e.target.value === '' ? '' : Number(e.target.value) })} /></td>
              <td className="px-2 py-1.5"><SpecCells row={r} onChange={(specs) => setRow(i, { specs })} /></td>
              <td className="px-2 py-1.5"><input className={`${input} w-44`} value={r.serial_number || ''} placeholder="여러 개는 쉼표" onChange={(e) => setRow(i, { serial_number: e.target.value })} /></td>
              <td className="px-2 py-1.5"><button className="p-1 text-slate-400 hover:text-red-500" title="이 줄 빼기" onClick={() => drop(i)}><X size={15} /></button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ReceivingDelivery({ project, po, deliveries, onSaved, showToast, onDelete }) {
  const [tab, setTab] = useState('pdf');
  const [file, setFile] = useState(null);          // 읽을 PDF (원본으로도 첨부)
  const [scan, setScan] = useState(null);          // 붙여넣기일 때 같이 남길 원본(스캔본)
  const [text, setText] = useState('');
  const [parsed, setParsed] = useState(null);      // {meta, items}
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const fileRef = useRef(null);
  const base = `/api/receiving/projects/${encodeURIComponent(project.project_code)}`;

  const read = () => {
    setErr('');
    const fd = new FormData();
    if (tab === 'pdf') {
      if (!file) return;
      if (file.size > MAX_MB * 1024 * 1024) { setErr(`파일이 너무 큽니다. (최대 ${MAX_MB}MB)`); return; }
      fd.append('file', file);
    } else {
      fd.append('text', text);
    }
    setBusy('read');
    apiJson(`${base}/delivery/parse/`, { method: 'POST', body: fd })
      .then((r) => setParsed(r))
      .catch((e) => {
        setErr(e.message);
        if (tab === 'pdf' && e.message.includes('붙여넣기')) { setTab('paste'); setScan(file); }
      })
      .finally(() => setBusy(''));
  };

  const save = async () => {
    setBusy('save');
    setErr('');
    try {
      const items = parsed.items.map((r) => ({ ...r, qty: r.qty === '' ? null : r.qty }));
      const doc = await apiJson(`${base}/docs/`, jsonBody('POST', {
        kind: 'DELIVERY', items, vendor: parsed.meta?.vendor || '', received_on: parsed.meta?.received_on || '',
        note: parsed.meta?.title || '',
      }));
      const original = tab === 'pdf' ? file : scan;
      if (original) {
        const fd = new FormData();
        fd.append('file', original);
        await apiJson(`/api/receiving/docs/${doc.id}/file/`, { method: 'POST', body: fd });
      }
      if (po) {
        await apiJson(`${base}/compare/`, jsonBody('POST', { base_doc_id: po.id, target_doc_id: doc.id }));
        showToast('납품확인서를 저장하고 심의 자료와 비교했습니다.');
      } else {
        showToast('납품확인서를 저장했습니다. 심의 자료를 만든 뒤 비교할 수 있습니다.');
      }
      setParsed(null); setFile(null); setScan(null); setText('');
      if (fileRef.current) fileRef.current.value = '';
      onSaved();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy('');
    }
  };

  const compareAgain = (d) => apiJson(`${base}/compare/`, jsonBody('POST', { base_doc_id: po.id, target_doc_id: d.id }))
    .then(() => { showToast('최신 심의 자료와 다시 비교했습니다.'); onSaved(); })
    .catch((e) => showToast(e.message, 'error'));

  const tabBtn = (k, Icon, label) => (
    <button onClick={() => { setTab(k); setErr(''); }}
      className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md ${tab === k ? 'bg-white shadow text-slate-800 font-semibold' : 'text-slate-500'}`}>
      <Icon size={14} /> {label}
    </button>
  );

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4">
      <div className="text-xs font-semibold text-slate-500">② 비교 자료</div>
      <h3 className="font-bold text-slate-800">납품확인서</h3>
      {deliveries.length > 0 && (
        <ul className="mt-2 text-sm text-slate-600 space-y-1">
          {deliveries.slice(0, 3).map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-2">
              <span>{d.received_on || '날짜 없음'} · {d.vendor || '공급사 미상'} · {d.items.length}줄</span>
              {d.file_name && <span className="text-xs text-slate-500 inline-flex items-center"><Paperclip size={12} className="mr-0.5" />{d.file_name}</span>}
              {po && <button className="text-xs text-emerald-700 hover:underline inline-flex items-center" onClick={() => compareAgain(d)}><GitCompare size={12} className="mr-0.5" />최신 심의 자료와 다시 비교</button>}
              <button className="text-xs text-slate-400 hover:text-red-600 inline-flex items-center" onClick={() => onDelete('doc', d.id, '납품확인서')} title="이 납품확인서 삭제"><Trash2 size={12} className="mr-0.5" />삭제</button>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 inline-flex bg-slate-100 rounded-lg p-1">
        {tabBtn('pdf', Upload, 'PDF·엑셀 올리기')}
        {tabBtn('paste', ClipboardPaste, '붙여넣기')}
      </div>
      <div className="mt-3 flex flex-wrap items-start gap-3">
        {tab === 'pdf' ? (
          <input ref={fileRef} type="file" accept="application/pdf,.pdf,.xlsx,.xlsm,.xls" className="text-sm"
            onChange={(e) => { setFile(e.target.files?.[0] || null); setParsed(null); setErr(''); }} />
        ) : (
          <div className="flex-1 min-w-[320px]">
            <textarea className={`${input} w-full h-32 font-mono text-xs`} value={text} onChange={(e) => setText(e.target.value)}
              placeholder="납품확인서 PDF를 열어 표 전체를 복사해 붙여넣으세요 (PRODUCT ID · MODEL NAME · Q'TY 머리 포함)" />
            <div className="mt-1 text-xs text-slate-500 flex flex-wrap items-center gap-2">
              {scan ? (
                <span className="inline-flex items-center text-slate-700"><Paperclip size={12} className="mr-0.5" />원본으로 같이 남김: {scan.name}
                  <button className="ml-1 text-slate-400 hover:text-red-500" onClick={() => setScan(null)} title="빼기"><X size={12} /></button></span>
              ) : (
                <label className="flex items-center gap-2">원본(스캔본) 같이 남기기
                  <input type="file" className="text-xs" onChange={(e) => setScan(e.target.files?.[0] || null)} /></label>
              )}
            </div>
          </div>
        )}
        <button className={btnGhost} onClick={read} disabled={busy !== '' || (tab === 'pdf' ? !file : !text.trim())}>
          {busy === 'read' ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} 읽기
        </button>
      </div>
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}

      {parsed && (
        <div className="mt-4 space-y-3">
          <div className="text-sm text-slate-600">
            {parsed.format && <span className="mr-2 inline-block rounded bg-emerald-100 text-emerald-800 text-xs font-semibold px-2 py-0.5">{parsed.format}</span>}
            읽은 결과 · 공급사 <b>{parsed.meta?.vendor || '—'}</b> · 납품일 <b>{parsed.meta?.received_on || '—'}</b> · 건명 {parsed.meta?.title || '—'}
            <span className="block text-xs text-amber-700 mt-0.5">저장 전에 확인하세요. 칸을 고치거나 줄을 뺄 수 있습니다. 서버 S/N은 스캔본을 보고 2단계에서 넣어도 됩니다.</span>
          </div>
          {parsed.warnings?.length > 0 && (
            <ul className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 space-y-0.5">
              {parsed.warnings.map((w) => <li key={w}>⚠ {w}</li>)}
            </ul>
          )}
          <Preview parsed={parsed} setParsed={setParsed} />
          <div className="flex justify-end gap-2">
            <button className={btnGhost} onClick={() => setParsed(null)}>취소</button>
            <button className={btnPrimary} onClick={save} disabled={busy !== '' || !parsed.items.length}>
              {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {po ? '저장하고 심의 자료와 비교' : '저장'}
            </button>
          </div>
        </div>
      )}
      {!po && <p className="mt-3 text-xs text-slate-500">심의 자료가 없으면 저장만 되고, 비교는 심의 자료를 만든 뒤 「최신 심의 자료와 다시 비교」로 합니다.</p>}
    </section>
  );
}
