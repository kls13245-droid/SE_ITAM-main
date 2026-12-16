import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, RefreshCw, ExternalLink, FileSpreadsheet, Presentation, AlertTriangle, EyeOff, Undo2, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { fetchPdf } from './previewApi';

/**
 * 심의 미리 보기 칸 (구성도 편집 창 오른쪽, 2026-12-15 한 창으로 합침)
 *  - 지금 입력값으로 PPT를 만들어 보여 주되 '만든 자료'에는 남기지 않는다
 *  - drafts: 왼쪽 편집 탭에서 고치고 아직 저장하지 않은 값 {res|rack|hw|sw|ppt: data} → 그 값으로 만든다
 *  - auto: drafts가 바뀌면 잠시 뒤 지금 보는 쪽(슬라이드/엑셀)을 다시 만든다 (다른 쪽은 볼 때 다시 만듦)
 *  - 슬라이드: PPT를 PDF로 바꿔 구성도까지 그대로 (서버에 LibreOffice가 있을 때). 없으면 PPT 안의 표
 *  - 엑셀: 배포용 엑셀 그대로. '리소스 산정' 시트의 노란 칸은 바로 입력 → 리소스 산정 탭 값이 되고 계산값이 다시 나옴
 *  - focus {match|page|sheet, seq}: 왼쪽 탭을 바꾸면 그 탭이 그리는 쪽·시트로 이동
 *  - 바탕 PPT 심의건: 쪽 목록에서 원본 쪽을 '빼기'로 고르면 PPT 만들기 때 그 쪽을 지운다 (2026-12-09)
 */
const AUTO_DELAY = 1500;

export default function PreviewPanel({ c, drafts, sig, auto = true, view, setView, focus, onExcelEdit, onStatus }) {
  const [excel, setExcel] = useState({ loading: false, error: '', data: null, stale: true });
  const [sheet, setSheet] = useState(0);
  const [data, setData] = useState(null);      // { slides, log, pdf, titles, pages }
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [pdfUrl, setPdfUrl] = useState('');
  const [pdfState, setPdfState] = useState({ loading: false, error: '' });
  const [slidesStale, setSlidesStale] = useState(true);
  const [active, setActive] = useState(null);  // 표 보기에서 보고 있는 슬라이드 번호
  const [page, setPage] = useState(1);
  const [list, setList] = useState(null);   // 쪽 목록 펼침 (처음: 바탕 PPT 심의건만 — PDF 화면에도 쪽 그림이 있으므로)
  const [skipBusy, setSkipBusy] = useState(false);
  const pdfRef = useRef('');
  const bodyRef = useRef(null);
  const reqRef = useRef({ t: 0, p: 0, x: 0 });
  // 요청 취소: 새 요청이 나가거나 화면을 닫으면 앞 요청을 끊는다 (서버가 쓸모없는 변환을 계속하지 않게, 2026-12-16)
  const ctrl = useRef({});
  const signal = (k) => { ctrl.current[k]?.abort(); ctrl.current[k] = new AbortController(); return ctrl.current[k].signal; };
  useEffect(() => () => Object.values(ctrl.current).forEach(a => a.abort()), []);
  const draftRef = useRef(drafts);
  useEffect(() => { draftRef.current = drafts; }, [drafts]);
  const body = () => jsonBody('POST', { drafts: draftRef.current || {} });

  const loadTables = useCallback(async () => {
    const id = ++reqRef.current.t;
    setLoading(true); setError('');
    try {
      const d = await apiJson(`/api/reviews/${c.id}/preview/`, { ...body(), signal: signal('t') });
      if (id !== reqRef.current.t) return null;
      setData(d);
      setActive(a => a ?? d.slides[0]?.no ?? null);
      return d;
    } catch (err) {
      if (id === reqRef.current.t) setError(err.message);
      return null;
    } finally {
      if (id === reqRef.current.t) setLoading(false);
    }
  }, [c.id]);

  const loadPdf = useCallback(async () => {
    const id = ++reqRef.current.p;
    setPdfState({ loading: true, error: '', elapsed: 0 });
    try {
      const sig = signal('p');
      const res = await fetchPdf(c.id, { drafts: draftRef.current || {} }, sig,
        (sec) => { if (id === reqRef.current.p) setPdfState(st => ({ ...st, elapsed: sec })); });
      if (!res || id !== reqRef.current.p) return true;
      const blob = await res.blob();
      if (id !== reqRef.current.p) return true;
      try {   // 쪽 제목·바탕 PPT 쪽 목록 (표 API를 다시 부르지 않음, 2026-12-15)
        const meta = JSON.parse(decodeURIComponent(res.headers.get('X-Preview-Meta') || '') || '{}');
        if (meta.titles) setData(d => ({ ...(d || { slides: [], pdf: true }), titles: meta.titles, ...(meta.pages ? { pages: meta.pages } : {}) }));
      } catch { /* 머리글 없음 */ }
      const url = URL.createObjectURL(blob);
      if (pdfRef.current) URL.revokeObjectURL(pdfRef.current);
      pdfRef.current = url;
      setPdfUrl(url);
      setPdfState({ loading: false, error: '' });
      return true;
    } catch (err) {
      if (id === reqRef.current.p) setPdfState({ loading: false, error: err.message });
      return false;
    }
  }, [c.id]);

  const loadExcel = useCallback(async () => {
    const id = ++reqRef.current.x;
    setExcel(s => ({ ...s, loading: true, error: '' }));
    try {
      const d = await apiJson(`/api/reviews/${c.id}/preview/excel/`, { ...body(), signal: signal('x') });
      if (id !== reqRef.current.x) return;
      setExcel({ loading: false, error: '', data: d, stale: false });
      setSheet(i => (i < d.sheets.length ? i : 0));
    } catch (err) {
      if (id === reqRef.current.x) setExcel(s => ({ ...s, loading: false, error: err.message }));
    }
  }, [c.id]);

  // 슬라이드는 PDF 하나만 만든다 (쪽 제목은 응답 머리글로). PDF를 못 만들면(LibreOffice 없음) 표 보기로 — PPT를 두 번 만들던 것 (2026-12-15)
  const loadSlides = useCallback(async () => {
    setSlidesStale(false);
    const ok = await loadPdf();
    if (!ok) loadTables();
  }, [loadTables, loadPdf]);

  // 지금 보는 쪽만 다시 만들고, 다른 쪽은 '오래됨'으로 두었다가 볼 때 만든다
  //  자동 갱신을 끈 뒤 '일괄 갱신'은 슬라이드·엑셀을 함께 다시 만든다 (쭉 고친 뒤 한 번에, 2026-12-15)
  const refresh = useCallback((which) => {
    if (which === 'all') { loadExcel(); loadSlides(); return; }
    const v = which || view;
    if (v === 'excel') { setSlidesStale(true); loadExcel(); } else { setExcel(s => ({ ...s, stale: true })); loadSlides(); }
  }, [view, loadExcel, loadSlides]);

  useEffect(() => {   // 처음: 지금 보는 쪽
    refresh();
    return () => { if (pdfRef.current) URL.revokeObjectURL(pdfRef.current); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  // 편집값이 바뀌면 잠시 뒤 자동으로 다시 만들기
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return undefined; }
    setSlidesStale(true); setExcel(s => ({ ...s, stale: true }));
    if (!auto) return undefined;
    const t = setTimeout(() => refresh(), AUTO_DELAY);
    return () => clearTimeout(t);
  }, [sig, auto]);   // eslint-disable-line react-hooks/exhaustive-deps

  // 보기를 바꿨는데 그쪽이 오래됐으면 만든다 (처음 열 때는 위에서 만듦)
  const firstView = useRef(true);
  useEffect(() => {
    if (firstView.current) { firstView.current = false; return; }
    if (view === 'excel' && excel.stale && !excel.loading) loadExcel();
    if (view === 'slides' && slidesStale && !loading) loadSlides();
  }, [view]);   // eslint-disable-line react-hooks/exhaustive-deps

  // 왼쪽 탭에 맞춰 쪽·시트로 이동
  useEffect(() => {
    if (!focus) return;
    if (focus.sheet && excel.data) {
      const i = excel.data.sheets.findIndex(s => s.name === focus.sheet);
      if (i >= 0) setSheet(i);
    }
    const titles = data?.titles || [];
    let no = focus.page;
    if (!no && focus.match) {
      const re = new RegExp(focus.match, 'i');
      no = titles.find(t => re.test(t.title))?.no;
    }
    if (no) { setPage(no); setActive(no); }
  }, [focus, data, excel.data]);

  const busy = loading || pdfState.loading || excel.loading;
  const stale = view === 'excel' ? excel.stale : slidesStale;
  useEffect(() => { onStatus?.({ busy, stale }); }, [busy, stale, onStatus]);

  const goSlide = (no) => {
    setActive(no);
    bodyRef.current?.querySelector(`[data-slide="${no}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  const setSkip = async (id, on) => {   // 원본 쪽 빼기·되살리기 → 저장 후 다시 만들기
    const cur = new Set((data?.pages || []).filter(p => p.skipped).map(p => p.id));
    if (on) cur.add(id); else cur.delete(id);
    setSkipBusy(true);
    try {
      await apiJson(`/api/reviews/${c.id}/source-skip/`, jsonBody('PUT', { ids: [...cur] }));
      await loadSlides();
    } catch (err) { setError(err.message); } finally { setSkipBusy(false); }
  };

  const tabCls = (key) => `inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-sm font-bold ${view === key ? 'bg-white text-violet-700 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`;
  const pages = data?.pages || (data?.titles || []).map(t => ({ ...t, id: null }));

  return (
    <div className="flex-1 flex flex-col min-w-0 min-h-0">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-slate-200 bg-slate-50">
        <div className="flex bg-slate-200/70 rounded-lg p-0.5">
          <button onClick={() => setView('slides')} className={tabCls('slides')}><Presentation size={14} /> 슬라이드</button>
          <button onClick={() => setView('excel')} className={tabCls('excel')}><FileSpreadsheet size={14} /> 엑셀</button>
        </div>
        <span className="text-xs text-slate-500 mr-auto">
          {busy ? <span className="inline-flex items-center gap-1 text-violet-600"><Loader2 size={12} className="animate-spin" /> 다시 만드는 중…</span>
            : stale ? <span className="text-amber-700">편집값이 바뀌었습니다{auto ? ' (곧 다시 만듦)' : ' — 다 고친 뒤 [일괄 갱신]을 눌러 주세요'}</span>
              : '지금 입력값(저장 전 포함)으로 만든 결과 · 만든 자료에는 남지 않음'}
        </span>
        {view === 'slides' && pdfUrl && (
          <a href={pdfUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs border border-slate-200 bg-white text-slate-600 hover:bg-slate-50">
            <ExternalLink size={13} /> 새 창</a>
        )}
        <button onClick={() => refresh(auto ? undefined : 'all')} disabled={busy} title={auto ? '지금 입력값으로 다시 만들기' : '슬라이드·엑셀을 지금 입력값으로 한 번에 다시 만들기'}
          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs border disabled:opacity-50 ${!auto && stale ? 'bg-violet-600 border-violet-600 text-white font-bold hover:bg-violet-700' : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'}`}>
          <RefreshCw size={13} className={busy ? 'animate-spin' : ''} /> {auto ? '다시 만들기' : '일괄 갱신'}</button>
      </div>

      {view === 'excel' ? (
        excel.data ? <ExcelView sheets={excel.data.sheets} sheet={sheet} setSheet={setSheet} onEdit={onExcelEdit} dim={excel.loading} />
          : excel.loading ? <Center><Loader2 className="animate-spin text-violet-500" /> 엑셀을 만드는 중입니다…</Center>
            : excel.error ? <Center><Warn>{excel.error}</Warn></Center> : null
      ) : (
        <>
          {pdfUrl ? (
            <div className="flex-1 flex min-h-0">
              {pages.length > 0 && ((list ?? !!data?.pages)
                ? <PageList pages={pages} page={page} setPage={setPage} onSkip={data?.pages ? setSkip : null} busy={skipBusy || busy} onHide={() => setList(false)} />
                : <button onClick={() => setList(true)} title="쪽 목록 보기" className="shrink-0 px-1 border-r border-slate-200 text-slate-400 hover:text-violet-600"><PanelLeftOpen size={16} /></button>)}
              <iframe key={`${pdfUrl}#${page}`} title="슬라이드 미리 보기" src={`${pdfUrl}#page=${page}&view=Fit`} className={`flex-1 w-full border-0 bg-slate-100 ${pdfState.loading ? 'opacity-60' : ''}`} />
            </div>
          ) : (loading || pdfState.loading) ? (
            <Center><Loader2 className="animate-spin text-violet-500" /> {loading ? '문서를 만드는 중입니다…' : `PPT를 만들어 PDF로 바꾸는 중입니다… ${pdfState.elapsed ? `${pdfState.elapsed}초 · ` : ''}다른 사람의 변환이 있으면 순서대로 합니다 (오래 걸려도 멈추지 않으니 기다려 주세요)`}</Center>
          ) : error ? (
            <Center><Warn>{error}</Warn></Center>
          ) : data && !data.pdf ? (
            <TableSlides data={data} active={active} goSlide={goSlide} bodyRef={bodyRef} />
          ) : pdfState.error ? (
            <Center><Warn>{pdfState.error}</Warn></Center>
          ) : null}
          {pdfUrl && error && <div className="px-3 py-2 border-t border-amber-200 bg-amber-50 text-xs text-amber-800">{error} (아래는 그 전 결과)</div>}
        </>
      )}
    </div>
  );
}

// 서버에 LibreOffice가 없을 때: 슬라이드 대신 PPT 안의 표
function TableSlides({ data, active, goSlide, bodyRef }) {
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="px-4 py-2 text-xs text-amber-800 bg-amber-50 border-b border-amber-200">
        서버에 LibreOffice가 없어 슬라이드 그림 대신 PPT 안의 표만 보여 드립니다. (관리자, RHEL 서버: sudo dnf install libreoffice-impress google-noto-sans-cjk-ttc-fonts 뒤 systemctl restart itam)</div>
      {data.slides.length === 0 ? <Center>PPT에 표가 없습니다. 템플릿에 표가 있는지 확인해 주세요.</Center>
        : (
          <div className="flex-1 flex min-h-0">
            <nav className="w-48 shrink-0 border-r border-slate-200 overflow-y-auto py-2">
              {data.slides.map(s => (
                <button key={s.no} onClick={() => goSlide(s.no)}
                  className={`w-full text-left px-3 py-1.5 text-xs hover:bg-violet-50 ${active === s.no ? 'bg-violet-50 text-violet-700 font-bold' : 'text-slate-600'}`}>
                  <span className="text-slate-400 mr-1.5">{s.no}</span>{s.title}
                </button>
              ))}
            </nav>
            <div ref={bodyRef} className="flex-1 overflow-auto p-4 space-y-6 bg-slate-50">
              {data.slides.map(s => (
                <section key={s.no} data-slide={s.no} className="bg-white rounded-xl border border-slate-200 p-4 scroll-mt-4">
                  <h3 className="text-sm font-bold text-slate-700 mb-3"><span className="text-slate-400 mr-2">슬라이드 {s.no}</span>{s.title}</h3>
                  <div className="space-y-4">{s.tables.map((rows, ti) => <PreviewTable key={ti} rows={rows} />)}</div>
                </section>
              ))}
            </div>
          </div>
        )}
    </div>
  );
}

// 엑셀 보기에서 입력한 글 → 저장 형식 (% 칸: 서버 리소스 표는 % 숫자, 아래 표는 '20%')
function excelInput(key, raw, isPct) {
  const s = String(raw).trim();
  if (!isPct || s === '') return s;
  const n = s.replace('%', '').replace(/,/g, '').trim();
  if (Number.isNaN(Number(n))) return s;
  return key.startsWith('c|') ? `${n}%` : n;
}
const shown = (cell) => {
  if (cell.v === '' || cell.v == null) return '';
  if (cell.p && typeof cell.v === 'number') return String(Math.round(cell.v * 1000000) / 10000);
  return String(cell.v);
};

// 엑셀 미리 보기: 시트 탭 + 칸 (병합·굵게·바탕색·글자색은 엑셀 그대로). k가 있는 노란 칸은 바로 입력
function ExcelView({ sheets, sheet, setSheet, onEdit, dim }) {
  const cur = sheets[sheet] || sheets[0];
  const drag = useRef(null);
  // 마우스로 끌어서 좌우·위아래로 넘기기 (입력 칸 위에서는 끌지 않음)
  const onDown = (e) => {
    if (e.button !== 0 || e.target.tagName === 'INPUT') return;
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
  const inputs = cur.rows.some(r => r.some(cell => cell.k));
  return (
    <div className="flex-1 flex flex-col min-h-0">
      {inputs && onEdit && (
        <div className="px-3 py-1.5 text-xs text-amber-900 bg-amber-50 border-b border-amber-200">
          <b>노란 칸</b>은 여기서 바로 입력할 수 있습니다 (Enter 또는 칸 밖을 누르면 반영). 값은 왼쪽 <b>리소스 산정</b> 탭에 들어가고, 계산값(예상 사용율·필요 용량 등)이 다시 나옵니다. 저장은 리소스 산정 탭 또는 '모두 저장'.</div>
      )}
      <div className={`flex-1 overflow-auto bg-slate-50 p-3 cursor-grab active:cursor-grabbing select-none ${dim ? 'opacity-70' : ''}`}
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
        <table className="text-[11px] border-collapse bg-white">
          {cur.widths && <colgroup>{cur.widths.map((w, i) => <col key={i} style={{ minWidth: w, width: w }} />)}</colgroup>}
          <tbody>
            {cur.rows.map((cells, ri) => (
              <tr key={ri}>
                {cells.map((cell, ci) => (cell.k && onEdit ? (
                  <td key={ci} colSpan={cell.cs || 1} rowSpan={cell.rs || 1} style={{ background: cell.bg }} className="border border-slate-300 p-0 align-middle">
                    <input key={`${cell.k}=${cell.v}`} defaultValue={shown(cell)} aria-label={cell.k} title={cell.p ? '% 숫자로 입력 (예: 45)' : '직접 입력'}
                      onBlur={e => e.target.value !== shown(cell) && onEdit(cell.k, excelInput(cell.k, e.target.value, cell.p))}
                      onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') { e.currentTarget.value = shown(cell); e.currentTarget.blur(); } }}
                      className="w-full min-w-[3rem] h-full px-1 py-0.5 bg-transparent text-center select-text outline-none focus:ring-2 focus:ring-violet-400 focus:bg-white" />
                  </td>
                ) : (
                  <td key={ci} colSpan={cell.cs || 1} rowSpan={cell.rs || 1}
                    style={{ background: cell.bg, color: cell.fg }}
                    className={`border border-slate-300 px-1.5 py-0.5 whitespace-pre-line align-middle text-center ${cell.b ? 'font-bold' : ''}`}>{cell.t}</td>
                )))}
              </tr>
            ))}
          </tbody>
        </table>
        {cur.cut && <p className="text-xs text-slate-500 mt-2">행이 많아 앞부분만 보여 드립니다. 전체는 엑셀을 내려받아 확인해 주세요.</p>}
      </div>
      <div className="flex gap-1 px-3 border-t border-slate-200 bg-slate-100 overflow-x-auto">
        {sheets.map((sh, i) => (
          <button key={sh.name} onClick={() => setSheet(i)}
            className={`px-4 py-1.5 text-xs font-medium border-x border-b rounded-b-md -mt-px whitespace-nowrap ${i === sheet ? 'bg-white text-emerald-700 border-slate-300' : 'text-slate-500 border-transparent hover:text-slate-700'}`}>
            {sh.name}</button>
        ))}
      </div>
    </div>
  );
}

// 쪽 목록. 바탕 PPT 심의건이면 원본 쪽은 '빼기'(PPT 만들기 때 지움), 뺀 쪽은 아래에 '되살리기'
function PageList({ pages, page, setPage, onSkip, busy, onHide }) {
  const live = pages.filter(p => !p.skipped);
  const gone = pages.filter(p => p.skipped);
  return (
    <nav className="w-56 shrink-0 border-r border-slate-200 overflow-y-auto text-xs bg-white">
      <div className="flex items-start gap-1 px-2 py-2 bg-slate-50 border-b border-slate-200 text-slate-600">
        <div className="flex-1"><b className="text-slate-700">쪽 목록</b>
          {onSkip && <> · 원본 PPT에서 필요 없는 쪽은 <b>빼기</b> (저장되고 PPT 만들기에 반영)</>}</div>
        <button onClick={onHide} title="쪽 목록 접기" className="text-slate-400 hover:text-violet-600"><PanelLeftClose size={15} /></button>
      </div>
      {live.map(p => (
        <div key={`${p.no}-${p.id}`} className={`flex items-center gap-1.5 px-2 py-1.5 border-b border-slate-100 ${page === p.no ? 'bg-violet-50' : 'hover:bg-slate-50'}`}>
          <button onClick={() => setPage(p.no)} className="flex-1 min-w-0 text-left">
            <div className="truncate" title={p.title}><span className="font-bold text-slate-700 mr-1">{p.no}</span>
              <span className="text-slate-600">{p.title}</span></div>
            {onSkip && <div className="text-[10px] text-slate-400">{p.id ? `원본 ${p.src_no}쪽` : 'ITAMS가 만든 쪽'}</div>}
          </button>
          {onSkip && p.id && <button disabled={busy} onClick={() => onSkip(p.id, true)} title="이 쪽 빼기"
            className="shrink-0 inline-flex items-center gap-1 px-1.5 py-1 rounded border border-slate-200 text-slate-500 hover:text-red-600 hover:border-red-200 disabled:opacity-40"><EyeOff size={12} /></button>}
        </div>
      ))}
      {gone.length > 0 && <div className="px-2 pt-3 pb-1 font-bold text-slate-500">뺀 쪽 {gone.length}개</div>}
      {gone.map(p => (
        <div key={`g${p.id}`} className="flex items-center gap-1.5 px-2 py-1.5 border-b border-slate-100 text-slate-400">
          <div className="flex-1 min-w-0 line-through truncate">원본 {p.src_no}쪽 · {p.title}</div>
          <button disabled={busy} onClick={() => onSkip(p.id, false)} title="되살리기"
            className="shrink-0 inline-flex items-center gap-1 px-1.5 py-1 rounded border border-slate-200 text-slate-500 hover:text-violet-700 disabled:opacity-40"><Undo2 size={12} /></button>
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
