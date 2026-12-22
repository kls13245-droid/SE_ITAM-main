import { Fragment, useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Download, FileSpreadsheet, Loader2, Pencil, Search, Trash2, Upload } from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input, upload } from './reviewUi';
import FileButton from './FileButton';
import MenuIcon from './MenuIcon';
import PriceChart from './PriceChart';
import { addVendors } from './priceSeries';

/*
 * 설계 › H/W Spec 산정 › 파츠 단가 (2026-12-22 강재규)
 *  - 올린 모든 견적서의 부품 단가를 파츠별로 묶어 최신 단가를 보여 준다. 견적서를 올리면 바로 반영 (따로 입력하는 값 없음)
 *  - '최신' = MiSM 등록일이 아니라 단가 기준일: 파일 이름의 날짜 → 파일이 만들어진 날짜. 틀리면 이력에서 고친다
 *  - 심의·유지보수 건이 없는 견적서는 여기서 바로 올린다(단가용). 견적서 목록에는 나오지 않고 단가에만 쓴다
 *  - 파츠를 누르면 쌓인 단가의 추이 차트(공급사별 선)와 이력 표를 보여 준다
 *  - 증감은 같은 공급사의 바로 앞 단가와 비교
 */
const won = (v) => (v == null ? '-' : Math.round(v).toLocaleString('ko-KR'));
const days = (a, b) => Math.abs(new Date(a) - new Date(b)) / 86400000;
const differs = (h) => h.date && h.quote_date && days(h.date, h.quote_date) > 31;   // 견적서에 적힌 날짜와 한 달 넘게 다름

function Diff({ p }) {
  if (p.diff == null) return <span className="text-slate-400">-</span>;
  if (!p.diff) return <span className="text-slate-500">변동 없음</span>;
  const pct = Math.abs(p.diff / p.prev.price * 100).toFixed(1);
  return <span className={p.diff > 0 ? 'text-red-600' : 'text-blue-600'} title={`${p.prev.date} ${won(p.prev.price)}원`}>{p.diff > 0 ? '▲' : '▼'} {won(Math.abs(p.diff))} ({pct}%)</span>;
}

export default function PartPrices({ showToast }) {
  const [d, setD] = useState(null);
  const [q, setQ] = useState('');
  const [cat, setCat] = useState('');
  const [open, setOpen] = useState(null);
  const [vendorOrder, setVendorOrder] = useState([]);   // 차트의 공급사 색 순서 (검색해도 안 바뀜)
  const query = new URLSearchParams({ q, category: cat }).toString();
  const load = useCallback(() => apiJson(`/api/reviews/part-prices/?${query}`).then(r => { setD(r); setVendorOrder(o => addVendors(o, r.items)); }).catch(err => showToast(err.message, 'error')), [query, showToast]);
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [load]);
  const items = d?.items;
  const [mine, setMine] = useState([]);        // 단가용 견적서
  const [listOpen, setListOpen] = useState(false);
  const [busy, setBusy] = useState('');
  const loadMine = useCallback(() => apiJson('/api/reviews/price-quotes/').then(r => setMine(r.items)).catch(err => showToast(err.message, 'error')), [showToast]);
  useEffect(() => { loadMine(); }, [loadMine]);
  const refresh = () => Promise.all([load(), loadMine()]);
  const [failed, setFailed] = useState([]);    // [{name, error}] 못 올린 파일
  const add = async (files) => {
    const bad = []; let n = 0, parts = 0;
    for (const [i, f] of files.entries()) {
      setBusy(files.length > 1 ? `올리는 중 ${i + 1}/${files.length}` : '올리는 중');
      try {
        const r = await upload('/api/reviews/price-quotes/', f);
        n += r.added.length; parts += r.added.reduce((s, x) => s + x.parts, 0);
      } catch (err) { bad.push({ name: f.name, error: err.message }); }
    }
    await refresh(); setBusy(''); setFailed(bad);
    if (n) { setListOpen(true); showToast(`단가용 견적 ${n}건에서 파츠 ${parts}개의 단가를 넣었습니다.`); }
  };
  const remove = async (x) => {
    if (!window.confirm(`'${x.file_name}' (${x.sheet}) 견적서를 지울까요? 이 견적서의 단가도 이력에서 빠집니다.`)) return;
    try { await apiJson(`/api/reviews/quotes/${x.id}/`, { method: 'DELETE' }); await refresh(); showToast('지웠습니다.'); }
    catch (err) { showToast(err.message, 'error'); }
  };

  return (
    <div className="flex-1 min-w-0 space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex-1 min-w-[320px]">
          <div className="text-xs text-slate-500">H/W SPEC 산정</div>
          <h1 className="text-2xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="partprices" size={22} /> 파츠 단가</h1>
          <p className="text-sm text-slate-600 mt-1">올린 견적서에서 파츠별 최신 공급 단가(VAT 별도)를 모읍니다. 최신은 파일 이름의 날짜, 없으면 파일이 만들어진 날짜 기준입니다.</p>
        </div>
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <input className={`${input} pl-8 w-64`} value={q} onChange={e => setQ(e.target.value)} placeholder="부품·P/N·공급사 검색" aria-label="파츠 검색" />
        </div>
        <a className={btnGhost} href={`${API_BASE_URL}/api/reviews/quote-prices/excel/?view=latest&${query}`} download><FileSpreadsheet size={14} /> 엑셀 내려받기</a>
        <FileButton accept=".xlsx,.xlsm" multiple onPick={add} disabled={!!busy} className={btnPrimary}>
          {busy ? <><Loader2 size={14} className="animate-spin" /> {busy}</> : <><Upload size={14} /> 단가 견적서 올리기</>}
        </FileButton>
      </div>
      {failed.length > 0 && (
        <div role="alert" className="bg-red-50 border border-red-200 text-red-800 text-sm rounded-xl px-4 py-3">
          <div className="flex justify-between font-bold">올리지 못한 파일 {failed.length}개<button onClick={() => setFailed([])} className="font-normal underline">닫기</button></div>
          {failed.map((x, i) => <div key={i} className="mt-1">{x.name}: {x.error}</div>)}
        </div>
      )}
      {mine.length > 0 && <PriceQuotes rows={mine} open={listOpen} onToggle={() => setListOpen(o => !o)} onRemove={remove} />}
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="분류">
        {[['', '전체'], ...(d?.categories || [])].map(([k, label]) => (
          <button key={k} onClick={() => setCat(k)} aria-pressed={cat === k}
            className={`px-3 py-1 rounded-full text-sm border ${cat === k ? 'bg-blue-600 border-blue-600 text-white font-bold' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{label}</button>
        ))}
      </div>
      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto" style={{ containerType: 'inline-size' }}>
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-600 text-xs">
            <tr>
              <th className="w-8" /><th className="text-left px-2 py-2.5">분류</th><th className="text-left px-3">파츠</th><th className="text-right px-3">최신 단가 (원, VAT 별도)</th>
              <th className="text-left px-3">단가 기준일</th><th className="text-left px-3">공급사</th><th className="text-right px-3">이전 대비 (같은 공급사)</th><th className="text-left px-3">공급사별 최신</th>
            </tr>
          </thead>
          <tbody>
            {!items ? <tr><td colSpan={8} className="p-8 text-center"><Loader2 className="animate-spin inline text-blue-500" /></td></tr>
              : !items.length ? <tr><td colSpan={8} className="p-8 text-center text-slate-500">{d.quote_count ? '찾는 파츠가 없습니다.' : '아직 올린 견적서가 없습니다. 위의 단가 견적서 올리기를 누르거나 견적서 탭에서 IMPORT하면 여기에 단가가 모입니다.'}</td></tr>
                : items.map(p => {
                  const on = open === p.key;
                  const h = p.latest;
                  return (
                    <Fragment key={p.key}>
                      <tr onClick={() => setOpen(on ? null : p.key)} className={`border-t border-slate-100 cursor-pointer hover:bg-blue-50/40 ${on ? 'bg-blue-50/60' : ''}`}>
                        <td className="pl-3"><button aria-expanded={on} aria-label="단가 이력" className="text-slate-500">{on ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button></td>
                        <td className="px-2 py-2.5 whitespace-nowrap text-slate-600">{p.category_label}</td>
                        <td className="px-3 max-w-[420px]"><div className="truncate font-medium text-slate-800" title={h.desc}>{h.desc}</div>
                          {h.part_no && h.part_no !== p.category_label && <div className="text-xs text-slate-500 font-mono">{h.part_no}</div>}</td>
                        <td className="px-3 text-right font-bold tabular-nums whitespace-nowrap">{won(h.price)}</td>
                        <td className="px-3 whitespace-nowrap">{h.date} <span className="text-xs text-slate-500">{h.date_src}</span>
                          {differs(h) && <div className="text-xs text-amber-700">견적서 날짜 {h.quote_date} · 확인 필요</div>}</td>
                        <td className="px-3 whitespace-nowrap">{h.vendor}</td>
                        <td className="px-3 text-right whitespace-nowrap tabular-nums"><Diff p={p} /></td>
                        <td className="px-3 text-xs text-slate-600 whitespace-nowrap">{p.vendors.map(v => <div key={v.vendor}>{v.vendor} <b className="tabular-nums">{won(v.price)}</b> <span className="text-slate-500">{v.date}</span></div>)}</td>
                      </tr>
                      {on && <tr className="bg-slate-50"><td /><td colSpan={7} className="px-3 py-3"><PriceChart history={p.history} vendorOrder={vendorOrder} /><History rows={p.history} showToast={showToast} onSaved={load} /></td></tr>}
                    </Fragment>
                  );
                })}
          </tbody>
        </table>
      </div>
      {items?.length > 0 && <p className="text-xs text-slate-500">파츠 {items.length}종. 줄을 누르면 단가 추이 차트와 이력을 보고 기준일을 고칠 수 있습니다. 같은 날 단가가 여럿이면 낮은 값을 최신으로 봅니다.</p>}
    </div>
  );
}

// 단가용으로 올린 견적서 목록 (잘못 올린 것을 지울 수 있게)
function PriceQuotes({ rows, open, onToggle, onRemove }) {
  return (
    <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto">
      <button onClick={onToggle} aria-expanded={open} className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-left">
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}<b>단가용 견적서 {rows.length}건</b>
        <span className="text-xs text-slate-500">심의·유지보수 건 없이 단가만 모으는 견적서입니다. 견적서 목록에는 나오지 않습니다.</span>
      </button>
      {open && <div className="max-h-72 overflow-y-auto border-t border-slate-100"><table className="w-full text-sm">
        <thead className="bg-slate-50 text-slate-600 text-xs"><tr>
          <th className="text-left px-4 py-2">견적서 파일</th><th className="text-left px-3">시트</th><th className="text-left px-3">공급사</th><th className="text-left px-3">단가 기준일</th>
          <th className="text-right px-3">파츠</th><th className="text-left px-3">올린 사람</th><th className="w-10" /></tr></thead>
        <tbody>{rows.map(x => (
          <tr key={x.id} className="border-t border-slate-100">
            <td className="px-4 py-1.5 max-w-[360px]"><a href={`${API_BASE_URL}/api/reviews/quotes/${x.id}/file/`} download title={x.file_name}
              className="flex items-center gap-1 text-blue-700 hover:underline"><Download size={12} className="shrink-0" /><span className="truncate">{x.file_name}</span></a></td>
            <td className="px-3 whitespace-nowrap">{x.sheet}</td><td className="px-3 whitespace-nowrap">{x.vendor || '-'}</td>
            <td className="px-3 whitespace-nowrap">{x.date} <span className="text-xs text-slate-500">{x.date_src}</span></td>
            <td className="px-3 text-right tabular-nums">{x.parts}</td>
            <td className="px-3 whitespace-nowrap text-slate-600">{x.uploaded_by} <span className="text-xs text-slate-500">{x.uploaded_on}</span></td>
            <td className="pr-3"><button onClick={() => onRemove(x)} aria-label={`${x.file_name} 삭제`} title="삭제" className="p-1.5 text-slate-500 hover:text-red-600"><Trash2 size={14} /></button></td>
          </tr>))}</tbody>
      </table></div>}
    </div>
  );
}

function History({ rows, showToast, onSaved }) {
  const [edit, setEdit] = useState(null);   // {i, date}
  const save = async (h, date) => {
    try {
      await apiJson(`/api/reviews/quotes/${h.quote}/price-date/`, jsonBody('PUT', { date }));
      setEdit(null); await onSaved(); showToast(date ? '단가 기준일을 고쳤습니다. 이 견적서의 모든 파츠에 적용됩니다.' : '파일 이름·파일 날짜로 되돌렸습니다.');
    } catch (err) { showToast(err.message, 'error'); }
  };
  return (
    <table className="w-full text-sm bg-white border border-slate-200 rounded-lg">
      <thead className="text-xs text-slate-600"><tr>
        <th className="text-left px-3 py-2">단가 기준일</th><th className="text-right px-3">단가 (원, VAT 별도)</th><th className="text-left px-3">공급사</th>
        <th className="text-left px-3">내역</th><th className="text-left px-3">심의건 · 회차</th><th className="text-left px-3">견적서 파일</th>
      </tr></thead>
      <tbody>{rows.map((h, i) => (
        <tr key={`${h.quote}-${h.price}-${i}`} className="border-t border-slate-100">
          <td className="px-3 py-1.5 whitespace-nowrap">
            {edit?.i === i ? (
              <span className="inline-flex items-center gap-1">
                <input type="date" value={edit.date} onChange={e => setEdit({ i, date: e.target.value })} className="border border-slate-300 rounded px-1.5 py-0.5" aria-label="단가 기준일" />
                <button onClick={() => save(h, edit.date)} disabled={!edit.date} className="px-2 py-0.5 rounded bg-blue-600 text-white text-xs font-bold disabled:opacity-40">저장</button>
                {h.date_src === '직접 입력' && <button onClick={() => save(h, '')} className="px-2 py-0.5 rounded border border-slate-300 text-xs">자동으로</button>}
                <button onClick={() => setEdit(null)} className="px-2 py-0.5 text-xs text-slate-600">취소</button>
              </span>
            ) : <>{h.date} <span className="text-xs text-slate-500">{h.date_src}</span>
              <button onClick={() => setEdit({ i, date: h.date })} className="ml-1 p-1 text-slate-500 hover:text-blue-600" title="기준일 고치기" aria-label="기준일 고치기"><Pencil size={12} /></button></>}
            {differs(h) && <div className="text-xs text-amber-700">견적서 날짜 {h.quote_date}</div>}
          </td>
          <td className="px-3 text-right tabular-nums font-medium whitespace-nowrap">{won(h.price)}</td>
          <td className="px-3 whitespace-nowrap">{h.vendor}</td>
          <td className="px-3 max-w-[280px] truncate" title={h.desc}>{h.desc}</td>
          <td className="px-3 whitespace-nowrap">{h.case_id ? `${h.case} · ${h.round}차` : <span className="text-slate-500">단가용</span>}{h.adopted && <span className="ml-1 text-xs text-emerald-700 font-bold">채택</span>}</td>
          <td className="px-3 max-w-[240px]"><a href={`${API_BASE_URL}/api/reviews/quotes/${h.quote}/file/`} download title={h.file_name}
            className="flex items-center gap-1 text-blue-700 hover:underline"><Download size={12} className="shrink-0" /><span className="truncate">{h.file_name}</span></a></td>
        </tr>
      ))}</tbody>
    </table>
  );
}
