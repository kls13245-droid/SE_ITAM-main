import { useEffect, useMemo, useState } from 'react';
import { SquareKanban, Search, X, ExternalLink, AlertTriangle, RefreshCw, Clock } from 'lucide-react';
import { apiJson } from '../api/client';

/*
 * 작업 보드 (2026-12-09, 읽기 전용).
 * /api/workboard/ 가 돌려주는 카드를 4칸(할 일·진행 중·리뷰·완료)으로 보여 준다.
 * 지금은 팀 작업 보드(Claude 아티팩트) 사본을 테스트로 쓰고, 나중에 백엔드가 ITAM의
 * 유지보수·심의건 등을 세어 같은 모양으로 돌려주면 이 화면은 그대로 쓴다.
 */

const COL_STYLE = {
  todo: { dot: 'bg-slate-400', head: 'text-slate-600' },
  doing: { dot: 'bg-emerald-500', head: 'text-emerald-700' },
  review: { dot: 'bg-amber-500', head: 'text-amber-700' },
  done: { dot: 'bg-blue-600', head: 'text-blue-700' },
};
const HUES = ['bg-teal-600', 'bg-orange-600', 'bg-indigo-600', 'bg-lime-700', 'bg-fuchsia-700', 'bg-sky-700'];
const DONE_LIMIT = 8;

const ago = (t) => {
  if (!t) return '';
  const m = Math.floor((Date.now() - t) / 60000);
  if (m < 1) return '방금';
  if (m < 60) return `${m}분 전`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}시간 전`;
  return `${Math.floor(h / 24)}일 전`;
};
const dayKey = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`; };
const dayLabel = (ms) => {
  const d = new Date(ms); d.setHours(0, 0, 0, 0);
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const n = Math.round((t - d) / 864e5);
  return n === 0 ? '오늘' : n === 1 ? '어제' : `${d.getMonth() + 1}월 ${d.getDate()}일`;
};
const hm = (ms) => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const ddayText = (due) => {
  if (!due) return null;
  const [y, m, d] = due.split('-').map(Number);
  if (!y) return null;
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const n = Math.round((new Date(y, m - 1, d) - t) / 864e5);
  return { n, text: n < 0 ? `${-n}일 지남` : n === 0 ? '오늘 마감' : `D-${n}` };
};
const linkLabel = (link) => {
  const m = link.match(/\/(?:issues|pull)\/(\d+)/);
  if (m) return `#${m[1]}`;
  if (/claude\.ai\/artifact/.test(link)) return '시안';
  return '링크';
};

function Avatar({ name, hue, size = 'w-6 h-6 text-[11px]' }) {
  return <span className={`${size} ${hue} rounded-full grid place-items-center text-white font-bold shrink-0`}>{(name || '?').trim()[0] || '?'}</span>;
}

export default function WorkBoard() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [who, setWho] = useState('all');
  const [q, setQ] = useState('');
  const [onlyBlk, setOnlyBlk] = useState(false);
  const [allDone, setAllDone] = useState(false);
  const [openId, setOpenId] = useState(null);

  const fetchBoard = () => apiJson('/api/workboard/').then(d => { setData(d); setError(''); }).catch(err => setError(err.message));
  const load = () => { setError(''); fetchBoard(); };
  useEffect(() => { fetchBoard(); }, []);
  useEffect(() => {
    if (!openId) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setOpenId(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openId]);

  const members = useMemo(() => data?.members || [], [data]);
  const hue = (n) => { const i = members.indexOf(n); return i < 0 ? 'bg-slate-400' : HUES[i % HUES.length]; };

  const tasks = useMemo(() => data?.tasks || [], [data]);
  const logs = useMemo(() => data?.logs || [], [data]);
  const logsByTask = useMemo(() => {
    const m = {};
    for (const l of logs) if (l.taskId) (m[l.taskId] ||= []).push(l);
    return m;
  }, [logs]);

  const query = q.trim().toLowerCase();
  const visible = tasks.filter(t => (who === 'all' || t.who === who) && (!onlyBlk || (t.blocked && t.status !== 'done'))
    && (!query || [t.title, t.note, t.link, t.why].join(' ').toLowerCase().includes(query)));
  const feed = logs.filter(l => (who === 'all' || l.who === who) && (!query || l.text.toLowerCase().includes(query))).slice(0, 40);

  if (error) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 text-sm text-red-600">
        작업 보드를 불러오지 못했습니다: {error}
        <button onClick={load} className="px-3 py-1.5 rounded-lg border border-slate-300 text-slate-600 hover:bg-white inline-flex items-center gap-1"><RefreshCw size={14} /> 다시 불러오기</button>
      </div>
    );
  }
  if (!data) return <div className="flex-1 flex items-center justify-center text-sm text-slate-400">불러오는 중...</div>;

  const done = tasks.filter(t => t.status === 'done').length;
  const pct = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
  const blkAll = tasks.filter(t => t.blocked && t.status !== 'done').length;
  const opened = openId ? tasks.find(t => t.id === openId) : null;

  const card = (t) => {
    const tl = logsByTask[t.id] || [];
    const last = tl[0];
    const dd = t.status === 'done' ? null : ddayText(t.due);
    const blk = t.blocked && t.status !== 'done';
    return (
      <button key={t.id} onClick={() => setOpenId(t.id)}
        className={`w-full text-left bg-white rounded-xl border p-3 shadow-sm hover:border-blue-300 hover:shadow transition ${blk ? 'border-red-300 border-l-4 border-l-red-500' : 'border-slate-200'}`}>
        <h4 className="text-sm font-semibold text-slate-800 leading-snug">{t.title}</h4>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 mt-2 text-xs text-slate-500">
          {t.who ? <span className="inline-flex items-center gap-1.5 text-slate-700 font-medium"><Avatar name={t.who} hue={hue(t.who)} size="w-5 h-5 text-[10px]" />{t.who}</span> : <span>담당자 없음</span>}
          {dd && <span className={dd.n < 0 ? 'text-red-600 font-bold' : ''}>{dd.text}</span>}
          {t.link && <span className="text-blue-600 font-semibold">{linkLabel(t.link)}</span>}
        </div>
        {blk && <div className="mt-2 text-xs text-red-600 font-medium">막힘{t.why ? `: ${t.why}` : ''}</div>}
        {!blk && t.why && <div className="mt-2 text-xs text-slate-500">배경: {t.why}</div>}
        {last && (
          <div className="mt-2 text-xs bg-emerald-50 text-slate-700 rounded-lg px-2 py-1.5 leading-snug">
            <b className="text-emerald-700 mr-1">{ago(last.at)}</b>{last.text}
            {tl.length > 1 && <span className="text-slate-400"> · 기록 {tl.length}</span>}
          </div>
        )}
        <div className="mt-2 pt-1.5 border-t border-slate-100 text-[11px] text-slate-400">{ago(t.updatedAt)} 갱신</div>
      </button>
    );
  };

  return (
    <div className="flex-1 flex flex-col gap-5 max-w-[1600px] mx-auto w-full min-w-0">
      {/* 제목 + 진행률 */}
      <div className="bg-slate-900 text-white rounded-2xl p-5 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-2xl font-bold tracking-tight flex items-center gap-2"><SquareKanban size={24} className="text-sky-400" /> 작업 보드</h2>
            <p className="text-sm text-slate-300 mt-1">
              전체 {tasks.length}개 중 {done}개 완료{blkAll ? <> · <span className="text-red-300 font-bold">막힘 {blkAll}개</span></> : ' · 막힘 없음'}
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="px-2.5 py-1 rounded-full bg-amber-400/15 text-amber-300 font-semibold border border-amber-400/30" title="지금은 팀 작업 보드 사본을 보여 줍니다. 나중에 ITAM 유지보수·심의건 집계로 바뀝니다.">
              {data.source === 'sample' ? '테스트 데이터' : '실데이터'} · {data.source_label}
            </span>
            <span className="px-2.5 py-1 rounded-full bg-white/10 text-slate-300">읽기 전용</span>
            <button onClick={load} className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300" title="다시 불러오기" aria-label="다시 불러오기"><RefreshCw size={15} /></button>
          </div>
        </div>
        <div className="flex items-center gap-3 mt-4 max-w-2xl">
          <div className="flex-1 h-2.5 rounded-full bg-white/15 overflow-hidden"><div className="h-full bg-sky-400 transition-all" style={{ width: `${pct}%` }} /></div>
          <b className="text-lg">{pct}%</b>
        </div>
        {/* 팀원별 지금 하는 일 (누르면 그 사람만) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 mt-4">
          {members.map(n => {
            const mine = tasks.filter(t => t.who === n);
            const doing = mine.filter(t => t.status === 'doing');
            const rev = mine.filter(t => t.status === 'review').length;
            const blk = mine.filter(t => t.blocked && t.status !== 'done').length;
            const on = who === n;
            return (
              <button key={n} onClick={() => setWho(on ? 'all' : n)} aria-pressed={on}
                className={`text-left rounded-xl px-3.5 py-2.5 border transition ${on ? 'bg-sky-400 text-slate-900 border-sky-400' : 'bg-white/5 border-white/15 hover:bg-white/10'}`}>
                <div className="flex items-center gap-2 font-semibold text-sm"><Avatar name={n} hue={hue(n)} />{n}
                  <span className={`ml-auto text-xs font-normal ${on ? 'text-slate-800' : 'text-slate-400'}`}>할 일 {mine.filter(t => t.status === 'todo').length} · 진행 {doing.length} · 리뷰 {rev}{blk ? ` · 막힘 ${blk}` : ''}</span>
                </div>
                <div className={`text-xs mt-1.5 truncate ${on ? 'text-slate-800' : 'text-slate-300'}`}>{doing.length ? `지금: ${doing[0].title}` : <span className="opacity-60">진행 중인 작업 없음</span>}</div>
              </button>
            );
          })}
        </div>
      </div>

      {/* 검색·거르기 */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[240px] max-w-xl">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} type="search" placeholder="작업 검색 (제목, 메모, PR 번호)"
            className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-200 bg-white text-sm outline-none focus:ring-2 focus:ring-blue-500" />
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-600"><input type="checkbox" checked={onlyBlk} onChange={e => setOnlyBlk(e.target.checked)} className="w-4 h-4" /> 막힌 작업만</label>
        {who !== 'all' && <button onClick={() => setWho('all')} className="text-xs px-2.5 py-1 rounded-full bg-sky-100 text-sky-800 inline-flex items-center gap-1">{who} 님만 보는 중 <X size={12} /></button>}
      </div>

      <div className="grid grid-cols-1 2xl:grid-cols-[1fr_340px] gap-5 items-start min-w-0">
        {/* 4칸 보드 */}
        <div className="grid grid-cols-[repeat(4,minmax(240px,1fr))] gap-3 overflow-x-auto pb-2 min-w-0">
          {data.columns.map(c => {
            let items = visible.filter(t => t.status === c.key);
            items = c.key === 'done'
              ? items.sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
              : items.sort((a, b) => ((b.blocked ? 1 : 0) - (a.blocked ? 1 : 0)) || (b.updatedAt || 0) - (a.updatedAt || 0));
            const total = items.length;
            const cut = c.key === 'done' && !allDone && total > DONE_LIMIT;
            if (cut) items = items.slice(0, DONE_LIMIT);
            const st = COL_STYLE[c.key] || COL_STYLE.todo;
            return (
              <section key={c.key} className="bg-slate-100 rounded-2xl p-2.5 flex flex-col gap-2 min-h-[200px]">
                <h3 className={`flex items-center gap-2 px-1.5 py-1 font-bold text-sm ${st.head}`}>
                  <span className={`w-2.5 h-2.5 rounded-full ${st.dot}`} />{c.label}
                  <span className="text-xs font-semibold text-slate-500 bg-white rounded-full px-2">{total}</span>
                </h3>
                {items.map(card)}
                {!total && <div className="text-xs text-slate-400 text-center py-6 border border-dashed border-slate-300 rounded-xl">해당 작업 없음</div>}
                {cut && <button onClick={() => setAllDone(true)} className="text-xs text-slate-500 underline py-1.5">완료 {total - DONE_LIMIT}개 더 보기</button>}
              </section>
            );
          })}
        </div>

        {/* 최근 활동 */}
        <aside className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4">
          <h3 className="font-bold text-slate-800 flex items-center gap-1.5"><Clock size={16} className="text-slate-500" /> 최근 활동</h3>
          <div className="mt-2 max-h-[70vh] overflow-y-auto pr-1">
            {!feed.length && <p className="text-xs text-slate-400 py-6 text-center">기록이 없습니다.</p>}
            {feed.map((l, i) => {
              const t = tasks.find(x => x.id === l.taskId);
              const head = i === 0 || dayKey(feed[i - 1].at) !== dayKey(l.at);
              return (
                <div key={l.id}>
                  {head && <div className="text-xs font-bold text-slate-500 mt-3 mb-1 pb-1 border-b border-slate-100">{dayLabel(l.at)}</div>}
                  <div className="grid grid-cols-[auto_1fr_auto] gap-2 py-1.5 items-start">
                    <Avatar name={l.who} hue={hue(l.who)} />
                    <div className="min-w-0">
                      <div className="text-xs text-slate-700 leading-snug"><b>{l.who || '누군가'}</b> {l.text}</div>
                      {t && <button onClick={() => setOpenId(t.id)} className="text-[11px] text-slate-400 underline decoration-slate-200 text-left">{t.title}</button>}
                    </div>
                    <time className="text-[11px] text-slate-400 whitespace-nowrap">{hm(l.at)}</time>
                  </div>
                </div>
              );
            })}
          </div>
        </aside>
      </div>

      {/* 카드 자세히 보기 */}
      {opened && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4" onClick={() => setOpenId(null)}>
          <div role="dialog" aria-modal="true" aria-label={opened.title} onClick={e => e.stopPropagation()}
            className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[85vh] flex flex-col">
            <div className="p-5 border-b flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 text-xs text-slate-500 mb-1">
                  <span className={`w-2 h-2 rounded-full ${(COL_STYLE[opened.status] || COL_STYLE.todo).dot}`} />
                  {data.columns.find(c => c.key === opened.status)?.label}
                  {opened.blocked && opened.status !== 'done' && <span className="text-red-600 font-bold inline-flex items-center gap-0.5"><AlertTriangle size={12} /> 막힘</span>}
                </div>
                <h3 className="text-lg font-bold text-slate-800 leading-snug">{opened.title}</h3>
              </div>
              <button onClick={() => setOpenId(null)} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500" aria-label="닫기"><X size={18} /></button>
            </div>
            <div className="p-5 overflow-y-auto space-y-4 text-sm">
              <dl className="grid grid-cols-[80px_1fr] gap-y-2 text-slate-700">
                <dt className="text-slate-500">담당자</dt><dd className="flex items-center gap-1.5">{opened.who ? <><Avatar name={opened.who} hue={hue(opened.who)} size="w-5 h-5 text-[10px]" />{opened.who}</> : '없음'}</dd>
                {opened.due && <><dt className="text-slate-500">마감일</dt><dd>{opened.due}</dd></>}
                {opened.link && <><dt className="text-slate-500">링크</dt><dd className="min-w-0">
                  {/^https:\/\//.test(opened.link)
                    ? <a href={opened.link} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline inline-flex items-center gap-1 break-all">{linkLabel(opened.link)} <ExternalLink size={12} /></a>
                    : opened.link}
                </dd></>}
                {opened.why && <><dt className="text-slate-500">{opened.blocked ? '막힌 이유' : '배경'}</dt><dd>{opened.why}</dd></>}
                <dt className="text-slate-500">갱신</dt><dd>{ago(opened.updatedAt)}</dd>
              </dl>
              {opened.note && <div><h4 className="text-xs font-bold text-slate-500 mb-1">메모</h4><p className="whitespace-pre-wrap leading-relaxed text-slate-700 bg-slate-50 rounded-lg p-3">{opened.note}</p></div>}
              <div>
                <h4 className="text-xs font-bold text-slate-500 mb-1">작업 기록 {(logsByTask[opened.id] || []).length}</h4>
                <ol className="space-y-2">
                  {(logsByTask[opened.id] || []).map(l => (
                    <li key={l.id} className="grid grid-cols-[auto_1fr] gap-2">
                      <Avatar name={l.who} hue={hue(l.who)} size="w-5 h-5 text-[10px]" />
                      <div>{l.text}<div className="text-[11px] text-slate-400">{l.who} · {dayLabel(l.at)} {hm(l.at)}</div></div>
                    </li>
                  ))}
                  {!(logsByTask[opened.id] || []).length && <li className="text-slate-400 text-xs">기록이 없습니다.</li>}
                </ol>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
