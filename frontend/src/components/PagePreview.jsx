import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, RefreshCw, X, ExternalLink } from 'lucide-react';
import { Center, Warn } from './diagramUi';
import { fetchPdf, readMeta } from './previewApi';

/**
 * 편집 창 오른쪽 '이 쪽 미리 보기' (2026-12-16)
 *  - 지금 탭이 그리는 쪽만 실제 PPT 모양(PDF 한 장)으로. 저장 전 값 포함, 만든 자료에는 남지 않음
 *  - 열 때·'다시 만들기'를 누를 때만 서버에서 만든다 (값을 고칠 때마다 자동으로 만들지 않음)
 *  - 서버는 내용이 같으면 전에 바꾼 PDF를 바로 돌려준다
 */
export default function PagePreview({ c, drafts, sig, match, title, onClose }) {
  const [state, setState] = useState({ loading: true, error: '', elapsed: 0 });
  const [url, setUrl] = useState(null);
  const [info, setInfo] = useState(null);   // {only, cached, sig}
  const ctrl = useRef(null);
  const urlRef = useRef(null);
  const draftRef = useRef(drafts);
  const sigRef = useRef(sig);
  useEffect(() => { draftRef.current = drafts; sigRef.current = sig; }, [drafts, sig]);

  const load = useCallback(async () => {
    ctrl.current?.abort();
    const ac = new AbortController();
    ctrl.current = ac;
    const at = sigRef.current;
    setState({ loading: true, error: '', elapsed: 0 });
    try {
      const res = await fetchPdf(c.id, { drafts: draftRef.current || {}, only: match }, ac.signal,
        (sec) => setState(s => ({ ...s, elapsed: sec })));
      if (!res || ac.signal.aborted) return;
      const meta = readMeta(res);
      const blob = await res.blob();
      if (ac.signal.aborted) return;
      const u = URL.createObjectURL(blob);
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = u;
      setUrl(u);
      setInfo({ only: meta.only || [], cached: !!meta.cached, sig: at });
      setState({ loading: false, error: '', elapsed: 0 });
    } catch (err) {
      if (!ac.signal.aborted) setState({ loading: false, error: err.message, elapsed: 0 });
    }
  }, [c.id, match]);

  useEffect(() => {   // 열 때 한 번 (탭마다 key로 새로 엶). StrictMode 두 번 실행에도 한 번만 서버에 가도록 잠깐 미룸
    const t = setTimeout(load, 50);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => () => { ctrl.current?.abort(); if (urlRef.current) URL.revokeObjectURL(urlRef.current); }, []);

  const stale = info && info.sig !== sig;
  return (
    <aside className="w-[36%] min-w-[360px] border-l border-slate-200 flex flex-col bg-slate-50" aria-label="이 쪽 미리 보기">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-200 bg-white text-xs">
        <span className="font-bold text-slate-800 text-sm">이 쪽 미리 보기</span>
        <span className="text-slate-500 truncate" title={title}>{info?.only?.length ? info.only.map(o => `${o.no}쪽`).join('·') : title}</span>
        {info?.cached && !state.loading && <span className="text-emerald-600" title="내용이 같아 전에 만든 PDF를 그대로 썼습니다">· 바뀐 것 없음</span>}
        <span className="flex-1" />
        {url && <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50"><ExternalLink size={12} /> 새 창</a>}
        <button onClick={load} disabled={state.loading}
          className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border font-bold ${stale ? 'border-amber-400 bg-amber-50 text-amber-800' : 'border-slate-200 text-slate-600 hover:bg-slate-50'}`}>
          <RefreshCw size={12} className={state.loading ? 'animate-spin' : ''} /> {stale ? '고친 값으로 다시 만들기' : '다시 만들기'}</button>
        <button onClick={onClose} title="닫기" className="p-1 rounded-md text-slate-500 hover:bg-slate-100"><X size={14} /></button>
      </div>
      {stale && !state.loading && <div className="px-3 py-1.5 text-xs bg-amber-50 text-amber-800 border-b border-amber-200">값을 고쳤습니다. 오른쪽 위 '고친 값으로 다시 만들기'를 누르면 반영됩니다.</div>}
      <div className="flex-1 flex flex-col min-h-0 relative">
        {url && <iframe key={url} title="이 쪽 미리 보기" src={`${url}#view=Fit&toolbar=0`} className={`flex-1 w-full border-0 ${state.loading ? 'opacity-50' : ''}`} />}
        {state.loading && (
          <div className="absolute inset-0 flex items-center justify-center">
            <div className="bg-white/90 rounded-lg px-4 py-3 shadow text-sm text-slate-600 flex items-center gap-2">
              <Loader2 className="animate-spin text-violet-500" size={16} /> 이 쪽을 PPT 모양으로 만드는 중입니다… {state.elapsed ? `${state.elapsed}초` : ''}
            </div>
          </div>
        )}
        {!url && !state.loading && state.error && <Center><Warn>{state.error}</Warn></Center>}
        {url && state.error && <div className="absolute bottom-2 left-2 right-2"><Warn>{state.error}</Warn></div>}
      </div>
    </aside>
  );
}
