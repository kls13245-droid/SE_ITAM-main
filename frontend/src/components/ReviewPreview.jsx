import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, Loader2, RefreshCw, ExternalLink, Table2, Presentation, AlertTriangle } from 'lucide-react';
import { apiFetch, apiJson } from '../api/client';

/**
 * ADB 심의 미리 보기 (전체 화면 창)
 *  - 지금 입력값으로 PPT를 만들어 보여 주되 '만든 자료'에는 남기지 않는다
 *  - 표: PPT 안의 표를 슬라이드별로 (서버에 따로 설치할 것 없음)
 *  - 슬라이드: PPT를 PDF로 바꿔 구성도까지 그대로 (서버에 LibreOffice가 있을 때만)
 */
export default function ReviewPreview({ c, beforeLoad, onClose }) {
  const [tab, setTab] = useState('tables');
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

  // 처음 열 때 표를 불러온다. 닫을 때 PDF 임시 주소를 지운다
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadTables();
    return () => { if (pdfRef.current) URL.revokeObjectURL(pdfRef.current); };
  }, [loadTables]);

  // Esc로 닫기, 창이 열린 동안 뒤 화면 스크롤 막기
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [onClose]);

  const openSlides = () => {
    setTab('slides');
    if (!pdfUrl && !pdfState.loading) loadPdf();
  };
  const refresh = () => {
    dropPdf();
    loadTables();
    if (tab === 'slides') loadPdf();
  };
  const goSlide = (no) => {
    setActive(no);
    bodyRef.current?.querySelector(`[data-slide="${no}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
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
            <button onClick={() => setTab('tables')} className={tabCls('tables')}><Table2 size={15} /> 표</button>
            <button onClick={() => openSlides()} className={tabCls('slides')}><Presentation size={15} /> 슬라이드</button>
          </div>
          {tab === 'slides' && pdfUrl && (
            <a href={pdfUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50">
              <ExternalLink size={14} /> 새 창에서 열기</a>
          )}
          <button onClick={refresh} disabled={loading || pdfState.loading} title="입력을 바꾼 뒤 다시 보기"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-50">
            <RefreshCw size={14} className={loading || pdfState.loading ? 'animate-spin' : ''} /> 다시 만들기</button>
          <button onClick={onClose} title="닫기 (Esc)" className="p-2 rounded-lg text-slate-500 hover:bg-slate-100"><X size={18} /></button>
        </div>

        {/* 본문 */}
        {tab === 'tables' ? (
          loading ? <Center><Loader2 className="animate-spin text-violet-500" /> 미리 보기를 만드는 중입니다…</Center>
            : error ? <Center><Warn>{error}</Warn></Center>
              : !data ? null
                : data.slides.length === 0 ? <Center>PPT에 표가 없습니다. 템플릿에 표가 있는지 확인해 주세요.</Center>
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
                  )
        ) : (
          pdfState.loading ? <Center><Loader2 className="animate-spin text-violet-500" /> 슬라이드를 PDF로 바꾸는 중입니다… (몇 초 걸립니다)</Center>
            : pdfState.error ? <Center><Warn>{pdfState.error}</Warn></Center>
              : pdfUrl ? <iframe title="슬라이드 미리 보기" src={pdfUrl} className="flex-1 w-full border-0 bg-slate-100" />
                : null
        )}
      </div>
    </div>,
    document.body,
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
