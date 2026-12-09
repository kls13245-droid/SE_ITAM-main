import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, Loader2, RefreshCw, ExternalLink, FileSpreadsheet, Presentation, AlertTriangle, EyeOff, Undo2 } from 'lucide-react';
import { apiFetch, apiJson, jsonBody } from '../api/client';

/**
 * ADB 심의 미리 보기 (전체 화면 창)
 *  - 지금 입력값으로 PPT를 만들어 보여 주되 '만든 자료'에는 남기지 않는다
 *  - 슬라이드: PPT를 PDF로 바꿔 구성도까지 그대로 (서버에 LibreOffice가 있을 때)
 *              LibreOffice가 없으면 PPT 안의 표를 슬라이드별로 대신 보여 준다
 *  - 엑셀: 내려받는 구매 사양 엑셀(구매 사양·SW-수량산정 시트)을 병합·색까지 그대로 (2026-12-08)
 *  - 바탕 PPT 심의건: 왼쪽 쪽 목록에서 원본 쪽을 '빼기'로 고르면 PPT 만들기 때 그 쪽을 지운다 (2026-12-09)
 */
export default function ReviewPreview({ c, beforeLoad, onClose }) {
  const [tab, setTab] = useState('slides');
  const [excel, setExcel] = useState({ loading: false, error: '', data: null });
  const [sheet, setSheet] = useState(0);
  const [data, setData] = useState(null);      // { slides, log, pdf }
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [pdfUrl, setPdfUrl] = useState('');
  const [pdfState, setPdfState] = useState({ loading: false, error: '' });
  const [active, setActive] = useState(null);  // 표 탭에서 보고 있는 슬라이드 번호
  const pdfRef = useRef('');
  const bodyRef = useRef(null);

  const dropPdf = () => {
    if (pdfRef.current) URL.revokeObjectURL(pdfRef.current);
    pdfRef.current = '';
    setPdfUrl('');
  };

  const loadTables = useCallback(async () => {
    setLoading(true); setError('');
    try {
      if (beforeLoad) await beforeLoad();     // 저장하지 않은 입력은 먼저 저장
      const d = await apiJson(`/api/reviews/${c.id}/preview/`, { method: 'POST' });
      setData(d);
      setActive(d.slides[0]?.no ?? null);
      return d;
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [c.id, beforeLoad]);

  const loadPdf = useCallback(async () => {
    setPdfState({ loading: true, error: '' });
    try {
      if (beforeLoad) await beforeLoad();
      const res = await apiFetch(`/api/reviews/${c.id}/preview/pdf/`, { method: 'POST' });
      if (!res.ok) {
        let msg = `서버 오류 (${res.status})`;
        try { msg = (await res.json()).error || msg; } catch { /* 본문 없음 */ }
        throw new Error(msg);
      }
      const url = URL.createObjectURL(await res.blob());
      if (pdfRef.current) URL.revokeObjectURL(pdfRef.current);
      pdfRef.current = url;
      setPdfUrl(url);
      setPdfState({ loading: false, error: '' });
    } catch (err) {
      setPdfState({ loading: false, error: err.message });
    }
  }, [c.id, beforeLoad]);

  const loadExcel = useCallback(async () => {
    setExcel(s => ({ ...s, loading: true, error: '' }));
    try {
      if (beforeLoad) await beforeLoad();
      const d = await apiJson(`/api/reviews/${c.id}/preview/excel/`, { method: 'POST' });
      setExcel({ loading: false, error: '', data: d });
      setSheet(i => (i < d.sheets.length ? i : 0));
    } catch (err) {
      setExcel({ loading: false, error: err.message, data: null });
    }
  }, [c.id, beforeLoad]);

  // 처음 열 때 PPT를 만들어 보고, 서버에 LibreOffice가 있으면 슬라이드(PDF)까지. 닫을 때 PDF 임시 주소를 지운다
  useEffect(() => {
    (async () => {
      const d = await loadTables();
      if (d?.pdf) loadPdf();
    })();
    return () => { if (pdfRef.current) URL.revokeObjectURL(pdfRef.current); };
  }, [loadTables, loadPdf]);

  // Esc로 닫기, 창이 열린 동안 뒤 화면 스크롤 막기
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [onClose]);

  const openExcel = () => {
    setTab('excel');
    if (!excel.data && !excel.loading) loadExcel();
  };
  const refresh = async () => {
    dropPdf();
    setExcel(s => ({ ...s, data: null }));
    if (tab === 'excel') loadExcel();
    const d = await loadTables();
    if (d?.pdf) loadPdf();
  };
  const busy = loading || pdfState.loading || excel.loading;
  const goSlide = (no) => {
    setActive(no);
    bodyRef.current?.querySelector(`[data-slide="${no}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const [page, setPage] = useState(1);
  const [skipBusy, setSkipBusy] = useState(false);
  const setSkip = async (id, on) => {   // 원본 쪽 빼기·되살리기 → 저장 후 다시 만들기
    const cur = new Set((data?.pages || []).filter(p => p.skipped).map(p => p.id));
    if (on) cur.add(id); else cur.delete(id);
    setSkipBusy(true);
    try {
      await apiJson(`/api/reviews/${c.id}/source-skip/`, jsonBody('PUT', { ids: [...cur] }));
      await refresh();
    } catch (err) { setError(err.message); } finally { setSkipBusy(false); }
  };

  const tabCls = (key) => `inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-bold ${tab === key ? 'bg-white text-violet-700 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`;

  // 페이지 애니메이션(transform) 안에 갇히지 않게 body에 바로 띄운다 (헤더 위로 덮음)
  return createPortal(
    <div className="fixed inset-0 z-[100] bg-slate-900/40 flex" role="dialog" aria-modal="true" aria-label="미리 보기">
      <div className="m-3 flex-1 bg-white rounded-2xl shadow-2xl flex flex-col min-w-0 overflow-hidden">
        {/* 머리 */}
        <div className="flex flex-wrap items-center gap-3 px-5 py-3 border-b border-slate-200">
          <div className="min-w-0 mr-auto">
            <div className="text-base font-bold text-slate-800 truncate">미리 보기 · {c.title}</div>
            <div className="text-xs text-slate-500">지금 입력한 구매 사양으로 만든 결과입니다. '만든 자료'에는 남지 않습니다.</div>
          </div>
          <div className="flex bg-slate-100 rounded-lg p-1">
            <button onClick={() => setTab('slides')} className={tabCls('slides')}><Presentation size={15} /> 슬라이드</button>
            <button onClick={openExcel} className={tabCls('excel')}><FileSpreadsheet size={15} /> 엑셀</button>
          </div>
          {tab === 'slides' && pdfUrl && (
            <a href={pdfUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50">
              <ExternalLink size={14} /> 새 창에서 열기</a>
          )}
          <button onClick={refresh} disabled={busy} title="입력을 바꾼 뒤 다시 보기"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-50">
            <RefreshCw size={14} className={busy ? 'animate-spin' : ''} /> 다시 만들기</button>
          <button onClick={onClose} title="닫기 (Esc)" className="p-2 rounded-lg text-slate-500 hover:bg-slate-100"><X size={18} /></button>
        </div>

        {/* 본문 */}
        {tab === 'excel' ? (
          excel.loading ? <Center><Loader2 className="animate-spin text-violet-500" /> 엑셀을 만드는 중입니다…</Center>
            : excel.error ? <Center><Warn>{excel.error}</Warn></Center>
              : excel.data ? <ExcelView sheets={excel.data.sheets} sheet={sheet} setSheet={setSheet} />
                : null
        ) : pdfUrl ? (
          <div className="flex-1 flex min-h-0">
            {data?.pages && <PageList pages={data.pages} page={page} setPage={setPage} onSkip={setSkip} busy={skipBusy || busy} />}
            <iframe key={page} title="슬라이드 미리 보기" src={`${pdfUrl}#page=${page}`} className="flex-1 w-full border-0 bg-slate-100" />
          </div>
        ) : (loading || pdfState.loading) ? (
          <Center><Loader2 className="animate-spin text-violet-500" /> {loading ? '미리 보기를 만드는 중입니다…' : '슬라이드를 PDF로 바꾸는 중입니다… (몇 초 걸립니다)'}</Center>
        ) : error ? (
          <Center><Warn>{error}</Warn></Center>
        ) : data && !data.pdf ? (
          // 서버에 LibreOffice가 없을 때: 슬라이드 대신 PPT 안의 표
          <div className="flex-1 flex flex-col min-h-0">
            <div className="px-5 py-2 text-xs text-amber-800 bg-amber-50 border-b border-amber-200">
              서버에 LibreOffice가 없어 슬라이드 그림 대신 PPT 안의 표만 보여 드립니다. (관리자, RHEL 서버: sudo dnf install libreoffice-impress google-noto-sans-cjk-ttc-fonts 뒤 systemctl restart itam)</div>
            {data.slides.length === 0 ? <Center>PPT에 표가 없습니다. 템플릿에 표가 있는지 확인해 주세요.</Center>
              : (
                <div className="flex-1 flex min-h-0">
                  <nav className="w-56 shrink-0 border-r border-slate-200 overflow-y-auto py-2">
                    {data.slides.map(s => (
                      <button key={s.no} onClick={() => goSlide(s.no)}
                        className={`w-full text-left px-4 py-2 text-sm hover:bg-violet-50 ${active === s.no ? 'bg-violet-50 text-violet-700 font-bold' : 'text-slate-600'}`}>
                        <span className="text-xs text-slate-400 mr-1.5">{s.no}</span>{s.title}
                      </button>
                    ))}
                  </nav>
                  <div ref={bodyRef} className="flex-1 overflow-auto p-6 space-y-8 bg-slate-50">
                    {data.slides.map(s => (
                      <section key={s.no} data-slide={s.no} className="bg-white rounded-xl border border-slate-200 p-5 scroll-mt-4">
                        <h3 className="text-sm font-bold text-slate-700 mb-3"><span className="text-slate-400 mr-2">슬라이드 {s.no}</span>{s.title}</h3>
                        <div className="space-y-4">
                          {s.tables.map((rows, ti) => <PreviewTable key={ti} rows={rows} />)}
                        </div>
                      </section>
                    ))}
                  </div>
                </div>
              )}
          </div>
        ) : pdfState.error ? (
          <Center><Warn>{pdfState.error}</Warn></Center>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}

// 엑셀 미리 보기: 시트 탭 + 칸 (병합·굵게·바탕색·글자색은 엑셀 그대로)
function ExcelView({ sheets, sheet, setSheet }) {
  const cur = sheets[sheet] || sheets[0];
  const drag = useRef(null);
  // 마우스로 끌어서 좌우·위아래로 넘기기 (스크롤 막대 화살표만 되던 것, 2026-12-08)
  const onDown = (e) => {
    if (e.button !== 0) return;
    const el = e.currentTarget;
    drag.current = { x: e.clientX, y: e.clientY, l: el.scrollLeft, t: el.scrollTop, moved: false };
    el.setPointerCapture(e.pointerId);
  };
  const onMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    d.moved = true;
    e.currentTarget.scrollLeft = d.l - dx;
    e.currentTarget.scrollTop = d.t - dy;
  };
  const onUp = (e) => { drag.current = null; e.currentTarget.releasePointerCapture?.(e.pointerId); };
  if (!cur) return <Center>보여 드릴 시트가 없습니다.</Center>;
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="flex-1 overflow-auto bg-slate-50 p-4 cursor-grab active:cursor-grabbing select-none"
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
        <table className="text-[11px] border-collapse bg-white">
          {cur.widths && <colgroup>{cur.widths.map((w, i) => <col key={i} style={{ minWidth: w, width: w }} />)}</colgroup>}
          <tbody>
            {cur.rows.map((cells, ri) => (
              <tr key={ri}>
                {cells.map((cell, ci) => (
                  <td key={ci} colSpan={cell.cs || 1} rowSpan={cell.rs || 1}
                    style={{ background: cell.bg, color: cell.fg }}
                    className={`border border-slate-300 px-1.5 py-0.5 whitespace-pre-line align-middle text-center ${cell.b ? 'font-bold' : ''}`}>{cell.t}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {cur.cut && <p className="text-xs text-slate-500 mt-2">행이 많아 앞부분만 보여 드립니다. 전체는 엑셀을 내려받아 확인해 주세요.</p>}
      </div>
      <div className="flex gap-1 px-3 border-t border-slate-200 bg-slate-100">
        {sheets.map((sh, i) => (
          <button key={sh.name} onClick={() => setSheet(i)}
            className={`px-4 py-1.5 text-xs font-medium border-x border-b rounded-b-md -mt-px ${i === sheet ? 'bg-white text-emerald-700 border-slate-300' : 'text-slate-500 border-transparent hover:text-slate-700'}`}>
            {sh.name}</button>
        ))}
      </div>
    </div>
  );
}

// 바탕 PPT 쪽 목록: 원본 쪽은 '빼기'(PPT 만들기 때 지움), 뺀 쪽은 아래에 '되살리기'
function PageList({ pages, page, setPage, onSkip, busy }) {
  const live = pages.filter(p => !p.skipped);
  const gone = pages.filter(p => p.skipped);
  return (
    <nav className="w-72 shrink-0 border-r border-slate-200 overflow-y-auto text-xs">
      <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 text-slate-600">
        <b className="text-slate-700">쪽 목록</b> · 바탕으로 쓴 원본 PPT에서 필요 없는 쪽(예: 이전 제품 쪽)은 <b>빼기</b>를 누르세요. 저장되고 PPT 만들기에 반영됩니다.</div>
      {live.map(p => (
        <div key={`${p.no}-${p.id}`} className={`flex items-center gap-2 px-3 py-1.5 border-b border-slate-100 ${page === p.no ? 'bg-violet-50' : 'hover:bg-slate-50'}`}>
          <button onClick={() => setPage(p.no)} className="flex-1 min-w-0 text-left">
            <div className="truncate" title={p.title}><span className="font-bold text-slate-700 mr-1">{p.no}</span>
              <span className="text-slate-600">{p.title}</span></div>
            <div className="text-[10px] text-slate-400">{p.id ? `원본 ${p.src_no}쪽` : 'ITAMS가 만든 쪽'}</div>
          </button>
          {p.id && <button disabled={busy} onClick={() => onSkip(p.id, true)} title="이 쪽 빼기"
            className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 text-slate-500 hover:text-red-600 hover:border-red-200 disabled:opacity-40"><EyeOff size={12} /> 빼기</button>}
        </div>
      ))}
      {gone.length > 0 && <div className="px-3 pt-3 pb-1 font-bold text-slate-500">뺀 쪽 {gone.length}개</div>}
      {gone.map(p => (
        <div key={`g${p.id}`} className="flex items-center gap-2 px-3 py-1.5 border-b border-slate-100 text-slate-400">
          <div className="flex-1 min-w-0 line-through truncate">원본 {p.src_no}쪽 · {p.title}</div>
          <button disabled={busy} onClick={() => onSkip(p.id, false)} title="되살리기"
            className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 text-slate-500 hover:text-violet-700 disabled:opacity-40"><Undo2 size={12} /> 되살리기</button>
        </div>
      ))}
    </nav>
  );
}

function PreviewTable({ rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="text-xs border-collapse">
        <tbody>
          {rows.map((cells, ri) => (
            <tr key={ri} className={ri === 0 ? 'bg-slate-100 font-bold text-slate-700' : 'text-slate-700'}>
              {cells.map((cell, ci) => (
                <td key={ci} colSpan={cell.cs || 1} rowSpan={cell.rs || 1}
                  className="border border-slate-300 px-2 py-1 whitespace-pre-line align-middle">{cell.t}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Center({ children }) {
  return <div className="flex-1 flex items-center justify-center gap-2 p-10 text-sm text-slate-500 text-center">{children}</div>;
}

function Warn({ children }) {
  return (
    <span className="inline-flex items-start gap-2 max-w-xl text-left bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-4 py-3">
      <AlertTriangle size={16} className="shrink-0 mt-0.5" /><span className="whitespace-pre-line">{children}</span>
    </span>
  );
}
