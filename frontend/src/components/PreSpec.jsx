import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus, X, Loader2, Download, Trash2, Copy, Send, CheckCircle2, AlertTriangle, Lock, Unlock, ArrowLeft,
  Save, ChevronRight, LayoutTemplate, ExternalLink, Info,
} from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import { btnGhost, input } from './receivingUi';
import MenuIcon from './MenuIcon';

/*
 * 설계 › 가SPEC (2026-12-28 박동인 요청) — 흐름도 연결점 ①·② (기준정보 → 가SPEC → H/W Spec 산정)
 *  탭 '가SPEC · 가견적': 고객사·라인 + 사이트(건물) + 제품 → 표준사양서를 불러와 고치고 → 기존 견적 단가로 가견적 산출
 *                      → 엑셀(가견적 산출서) / 가견적 확정 / H/W Spec 산정으로 넘기기(심의건 + 구매 사양 생성, PJT 코드는 나중에도 됨)
 *  탭 '표준사양서'     : 제품별 기본 구성. 기존 심의건·가SPEC에서 복사해 만들고 버전을 올림
 *  탭 '사이트 capa'    : 남은 랙 U(사이트 현황 자동, 직접 입력하면 그 값)·전력·포트·IP
 *  줄 모양 = 심의 구매 사양 줄 (넘길 때 그대로 구매 사양이 됨). 단가 칸은 직접 넣을 때만 (비우면 견적서 단가로 자동)
 */

const ACCENT = '#4F46E5';
const btnMain = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold text-white disabled:opacity-50 disabled:cursor-not-allowed';
const lbl = 'block text-xs font-semibold text-slate-600 mb-1';
const box = 'border border-slate-200 rounded px-1.5 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400/40 bg-white disabled:bg-slate-50';
const cell = `${box} w-full`;
const won = (v) => (v == null || v === '' ? '-' : Math.round(v).toLocaleString('ko-KR'));
const eok = (v) => (v == null ? '-' : v >= 1e8 ? `${(v / 1e8).toFixed(2)}억` : v >= 1e4 ? `${Math.round(v / 1e4).toLocaleString()}만` : won(v));
const STATE = {
  ok: ['단가 있음', 'bg-emerald-50 text-emerald-700'], old: ['오래된 단가', 'bg-amber-50 text-amber-700'],
  partial: ['일부 없음', 'bg-orange-50 text-orange-700'], none: ['단가 없음', 'bg-red-50 text-red-700'],
  manual: ['직접 입력', 'bg-indigo-50 text-indigo-700'], existing: ['기존 장비', 'bg-slate-100 text-slate-500'],
  own: ['자사 SW', 'bg-slate-100 text-slate-500'],
};
const PS_STATUS = { DRAFT: 'text-blue-700 bg-blue-50', DONE: 'text-emerald-700 bg-emerald-50', HANDED: 'text-violet-700 bg-violet-50' };
const DISK_TYPES = ['SSD', 'NVMe', 'M.2', 'HDD', 'SAS'];
const BLANK = {
  server: () => ({ block: 'server', name: '', maker: '', model: '', qty: 1, origin: 'new', data: { cpu: '', cpu_qty: 2, mem: '', mem_qty: '', os: '', disks: [], gpus: [] } }),
  storage: () => ({ block: 'storage', name: '', maker: '', model: '', qty: 1, origin: 'new', data: { disks: [] } }),
  etc: () => ({ block: 'etc', kind: 'KVM', name: '', maker: '', model: '', qty: 1, origin: 'new', data: { spec: '' } }),
  nw: () => ({ block: 'nw', kind: 'L2', name: '', maker: '', model: '', qty: 1, origin: 'new', data: { spec: '' } }),
  license: () => ({ block: 'license', kind: 'OS', name: '', maker: '', model: '', qty: '', origin: 'new', data: { version: '', edition: '', basis: '' } }),
};

function Modal({ title, onClose, children, wide }) {
  return (
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className={`bg-white rounded-xl shadow-xl w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} max-h-[90vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b shrink-0">
          <h3 className="font-bold text-slate-800">{title}</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="p-5 overflow-auto">{children}</div>
      </div>
    </div>
  );
}

function Badge({ state }) {
  const [t, c] = STATE[state] || [state, 'bg-slate-100 text-slate-600'];
  return <span className={`inline-block whitespace-nowrap text-[11px] font-semibold rounded px-1.5 py-0.5 ${c}`}>{t}</span>;
}

function Header({ view, title, desc, children }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
      <div>
        <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view={view} size={22} /> {title}</h2>
        {desc && <p className="text-sm text-slate-500 mt-0.5">{desc}</p>}
      </div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

/* ================= 사양 줄 편집 (구매 사양 줄 모양) ================= */
function PartRows({ rows, onChange, fields, addLabel, disabled }) {
  const set = (i, k, v) => onChange(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="space-y-1">
      {rows.map((r, i) => (
        <div key={i} className="flex items-center gap-1">
          {fields.map(([k, w, ph, opts]) => (opts
            ? <select key={k} disabled={disabled} className={`${box} ${w}`} value={r[k] ?? ''} onChange={(e) => set(i, k, e.target.value)}>
              <option value="">{ph}</option>{opts.map((o) => <option key={o}>{o}</option>)}</select>
            : <input key={k} disabled={disabled} className={`${box} ${w}`} placeholder={ph} value={r[k] ?? ''} onChange={(e) => set(i, k, e.target.value)} />))}
          {!disabled && <button className="p-0.5 text-slate-400 hover:text-red-600" onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label="빼기"><X size={13} /></button>}
        </div>
      ))}
      {!disabled && <button className="text-xs text-indigo-600 hover:underline" onClick={() => onChange([...rows, {}])}>+ {addLabel}</button>}
    </div>
  );
}

function LineEditor({ lines, onChange, meta, est, showPrice, disabled }) {
  const [open, setOpen] = useState({});
  const rowsOf = (b) => lines.map((it, i) => [it, i]).filter(([it]) => it.block === b);
  const estOf = (i) => est?.rows?.find((r) => r.index === i);
  const set = (i, patch) => onChange(lines.map((it, j) => (j === i ? { ...it, ...patch } : it)));
  const setData = (i, k, v) => set(i, { data: { ...(lines[i].data || {}), [k]: v } });
  const add = (b) => onChange([...lines, BLANK[b]()]);
  const copy = (i) => onChange([...lines.slice(0, i + 1), JSON.parse(JSON.stringify(lines[i])), ...lines.slice(i + 1)]);
  const del = (i) => onChange(lines.filter((_, j) => j !== i));
  const inp = (i, k, w = 'w-24', ph = '') => <input disabled={disabled} className={`${box} ${w}`} placeholder={ph} value={lines[i][k] ?? ''} onChange={(e) => set(i, { [k]: e.target.value })} />;
  const dinp = (i, k, w = 'w-20', ph = '', list) => <input disabled={disabled} list={list} className={`${box} ${w}`} placeholder={ph} value={(lines[i].data || {})[k] ?? ''} onChange={(e) => setData(i, k, e.target.value)} />;
  const origin = (i) => (
    <select disabled={disabled} className={`${box} w-20`} value={lines[i].origin || 'new'} onChange={(e) => set(i, { origin: e.target.value })}>
      <option value="new">신규</option><option value="existing">기존</option>{lines[i].block === 'license' && <option value="auto">자동</option>}
    </select>
  );
  const priceCell = (i) => {
    const r = estOf(i);
    return (
      <>
        {showPrice && <td className="px-1"><input disabled={disabled} className={`${box} w-28 text-right`} placeholder={r?.auto_unit || r?.unit ? won(r.auto_unit ?? r.unit) : '자동'}
          value={lines[i].unit_price ?? ''} onChange={(e) => set(i, { unit_price: e.target.value.replace(/[^\d]/g, '') })} title="대당 단가를 직접 넣으면 그 값을 씁니다 (비우면 견적서 단가)" /></td>}
        {est && <td className="px-2 text-right whitespace-nowrap">
          <div className="font-semibold tabular-nums">{r && r.amount ? won(r.amount) : '-'}</div>
          {r && <button className="mt-0.5" onClick={() => setOpen((o) => ({ ...o, [i]: !o[i] }))} title="단가 근거 보기"><Badge state={r.state} /></button>}
        </td>}
        {!disabled && <td className="px-1 whitespace-nowrap">
          <button className="p-1 text-slate-400 hover:text-indigo-600" onClick={() => copy(i)} title="복사"><Copy size={14} /></button>
          <button className="p-1 text-slate-400 hover:text-red-600" onClick={() => del(i)} title="지우기"><Trash2 size={14} /></button>
        </td>}
      </>
    );
  };
  const detailRow = (i, span) => {
    const r = estOf(i);
    if (!open[i] || !r) return null;
    return (
      <tr key={`d${i}`} className="bg-slate-50"><td colSpan={span} className="px-3 py-2">
        {r.note && <p className="text-xs text-slate-500 mb-1">{r.note}</p>}
        {r.parts?.length ? (
          <table className="text-xs w-full [&_td]:px-2 [&_th]:px-2">
            <thead className="text-slate-500"><tr><th className="text-left py-0.5">부품</th><th className="text-right">개수(대당)</th><th className="text-right">단가</th><th className="text-right">금액</th><th className="text-left pl-3">기준일 · 공급사</th><th className="text-left pl-3">견적서 내역 · 찾은 방법</th></tr></thead>
            <tbody>{r.parts.map((p, k) => (
              <tr key={k} className="border-t border-slate-200">
                <td className="py-0.5">{p.name}</td><td className="text-right">{p.qty}</td><td className="text-right tabular-nums">{won(p.unit)}</td>
                <td className="text-right tabular-nums">{won(p.amount)}</td>
                <td className="pl-3">{p.src ? <>{p.src.date} · {p.src.vendor} {p.state === 'old' && <Badge state="old" />}</> : <Badge state="none" />}</td>
                <td className="pl-3 text-slate-500">{p.src?.desc}{p.src?.basis ? ` · ${p.src.basis}${p.src.n > 1 ? ` (후보 ${p.src.n})` : ''}` : ''} · <i>{p.how}</i></td>
              </tr>))}</tbody>
          </table>) : <p className="text-xs text-slate-500">부품 단가 없음</p>}
      </td></tr>
    );
  };
  const th = 'px-1 py-1 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
  const tail = (est ? 1 : 0) + (showPrice ? 1 : 0) + (disabled ? 0 : 1);
  const tailHead = <>{showPrice && <th className={th}>대당 단가(직접)</th>}{est && <th className={`${th} text-right`}>금액</th>}{!disabled && <th />}</>;

  const section = (b, label, head, body, span) => {
    const rows = rowsOf(b);
    return (
      <div key={b} className="mb-3">
        <div className="flex items-center gap-2 mb-1">
          <h4 className="text-sm font-bold text-slate-700">{label} <span className="text-slate-400 font-normal">{rows.length}</span></h4>
          {!disabled && <button className="text-xs text-indigo-600 hover:underline inline-flex items-center gap-0.5" onClick={() => add(b)}><Plus size={12} /> 줄 추가</button>}
        </div>
        {rows.length > 0 && (
          <div className="overflow-x-auto border border-slate-200 rounded-lg">
            <table className="text-sm min-w-full">
              <thead className="bg-slate-50"><tr>{head}{tailHead}</tr></thead>
              <tbody>{rows.map(([, i]) => [
                <tr key={i} className="border-t border-slate-100 align-top">{body(i)}{priceCell(i)}</tr>,
                detailRow(i, span + tail)])}</tbody>
            </table>
          </div>)}
      </div>
    );
  };

  return (
    <div>
      <datalist id="ps-cpus">{(meta?.cpus || []).map((c) => <option key={c} value={c} />)}</datalist>
      <datalist id="ps-models">{(meta?.server_models || []).map((c) => <option key={c} value={c} />)}</datalist>
      {section('server', '서버', <><th className={th}>장비명</th><th className={th}>수량</th><th className={th}>구분</th><th className={th}>제조사</th><th className={th}>모델</th>
        <th className={th}>CPU × 개수</th><th className={th}>메모리(GB) × 개수</th><th className={th}>디스크 (종류·크기·단위·개수)</th><th className={th}>GPU</th><th className={th}>OS</th></>,
      (i) => {
        const d = lines[i].data || {};
        return (<>
          <td className="px-1 py-1">{inp(i, 'name', 'w-44', 'DB-A/S')}</td><td className="px-1">{inp(i, 'qty', 'w-14')}</td><td className="px-1">{origin(i)}</td>
          <td className="px-1">{inp(i, 'maker', 'w-20', 'DELL')}</td>
          <td className="px-1"><input disabled={disabled} list="ps-models" className={`${box} w-44`} placeholder="PowerEdge R760" value={lines[i].model ?? ''} onChange={(e) => set(i, { model: e.target.value })} /></td>
          <td className="px-1 whitespace-nowrap">{dinp(i, 'cpu', 'w-36', 'Xeon Gold 6430', 'ps-cpus')} × {dinp(i, 'cpu_qty', 'w-12')}</td>
          <td className="px-1 whitespace-nowrap">{dinp(i, 'mem', 'w-16', '64')} × {dinp(i, 'mem_qty', 'w-12')}</td>
          <td className="px-1"><PartRows disabled={disabled} rows={d.disks || []} onChange={(v) => setData(i, 'disks', v)} addLabel="디스크"
            fields={[['type', 'w-20', '종류', DISK_TYPES], ['size', 'w-16', '크기'], ['unit', 'w-16', '단위', ['GB', 'TB']], ['qty', 'w-12', '개수']]} /></td>
          <td className="px-1"><PartRows disabled={disabled} rows={d.gpus || []} onChange={(v) => setData(i, 'gpus', v)} addLabel="GPU" fields={[['model', 'w-24', 'L40S'], ['qty', 'w-10', '개수']]} /></td>
          <td className="px-1">{dinp(i, 'os', 'w-28', 'RHEL 9.2')}</td>
        </>);
      }, 10)}
      {section('storage', '스토리지', <><th className={th}>장비명</th><th className={th}>수량</th><th className={th}>구분</th><th className={th}>제조사</th><th className={th}>모델</th><th className={th}>디스크 (종류·크기·단위·개수)</th></>,
        (i) => (<>
          <td className="px-1 py-1">{inp(i, 'name', 'w-44', 'DM-STORAGE')}</td><td className="px-1">{inp(i, 'qty', 'w-14')}</td><td className="px-1">{origin(i)}</td>
          <td className="px-1">{inp(i, 'maker', 'w-20', 'Pure')}</td><td className="px-1">{inp(i, 'model', 'w-40', 'FlashArray X20')}</td>
          <td className="px-1"><PartRows disabled={disabled} rows={(lines[i].data || {}).disks || []} onChange={(v) => setData(i, 'disks', v)} addLabel="디스크"
            fields={[['type', 'w-20', '종류', DISK_TYPES], ['size', 'w-16', '크기'], ['unit', 'w-16', '단위', ['GB', 'TB']], ['count', 'w-12', '개수']]} /></td>
        </>), 6)}
      {['etc', 'nw'].map((b) => section(b, b === 'etc' ? 'ETC (KVM·SAN·Rack …)' : 'NW (스위치)',
        <><th className={th}>유형</th><th className={th}>장비명</th><th className={th}>수량</th><th className={th}>구분</th><th className={th}>제조사</th><th className={th}>모델</th><th className={th}>Spec</th></>,
        (i) => (<>
          <td className="px-1 py-1">{inp(i, 'kind', 'w-16', b === 'etc' ? 'KVM' : 'L2')}</td><td className="px-1">{inp(i, 'name', 'w-32')}</td>
          <td className="px-1">{inp(i, 'qty', 'w-14')}</td><td className="px-1">{origin(i)}</td>
          <td className="px-1">{inp(i, 'maker', 'w-20')}</td><td className="px-1">{inp(i, 'model', 'w-40')}</td><td className="px-1">{dinp(i, 'spec', 'w-48')}</td>
        </>), 7))}
      {section('license', 'License', <><th className={th}>유형</th><th className={th}>제조사</th><th className={th}>제품</th><th className={th}>버전</th><th className={th}>에디션</th><th className={th}>수량</th><th className={th}>구분</th></>,
        (i) => (<>
          <td className="px-1 py-1">{inp(i, 'kind', 'w-16', 'OS')}</td><td className="px-1">{inp(i, 'maker', 'w-24', 'MicroSoft')}</td>
          <td className="px-1">{inp(i, 'model', 'w-44', 'Windows Server DSP')}</td><td className="px-1">{dinp(i, 'version', 'w-16', '2025')}</td>
          <td className="px-1">{dinp(i, 'edition', 'w-24')}</td><td className="px-1">{inp(i, 'qty', 'w-14', '자동')}</td><td className="px-1">{origin(i)}</td>
        </>), 7)}
    </div>
  );
}

/* ================= 가견적 요약 · capa ================= */
function EstimatePanel({ est, capa, basis, contingency, onBasis, onCont, bases, disabled, live }) {
  if (!est) return null;
  const t = est.totals, cov = est.coverage;
  return (
    <div className="space-y-3">
      <div className="bg-white border border-slate-200 rounded-xl p-4">
        <div className="flex items-center justify-between mb-2">
          <h4 className="font-bold text-slate-800">가견적</h4>
          {!live && <span className="text-[11px] font-semibold text-emerald-700 bg-emerald-50 rounded px-1.5 py-0.5 inline-flex items-center gap-1"><Lock size={11} /> 확정 {String(est.made_at).slice(0, 10)}</span>}
        </div>
        <div className="grid grid-cols-2 gap-2 mb-3">
          <label className="text-xs text-slate-500">단가 기준
            <select disabled={disabled} className={`${cell} mt-0.5`} value={basis} onChange={(e) => onBasis(e.target.value)}>
              {bases.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}</select></label>
          <label className="text-xs text-slate-500">예비율 (%)
            <input disabled={disabled} className={`${cell} mt-0.5 text-right`} value={contingency} onChange={(e) => onCont(e.target.value)} /></label>
        </div>
        <dl className="text-sm space-y-1">
          {[['H/W', t.hw], ['S/W', t.sw], ['공급가 합계', t.supply], [`예비비 ${est.contingency}%`, t.contingency]].map(([k, v]) => (
            <div key={k} className="flex justify-between"><dt className="text-slate-500">{k}</dt><dd className="tabular-nums">{won(v)}</dd></div>))}
          <div className="flex justify-between border-t pt-1.5 mt-1.5 text-base font-bold" style={{ color: ACCENT }}><dt>가견적 (VAT 별도)</dt><dd className="tabular-nums">{won(t.total)}</dd></div>
          <div className="flex justify-between text-xs text-slate-500"><dt>VAT 포함</dt><dd className="tabular-nums">{won(t.total_vat)} ({eok(t.total_vat)})</dd></div>
        </dl>
        <div className="mt-3">
          <div className="flex justify-between text-xs text-slate-500 mb-1"><span>단가를 찾은 줄</span><span>{cov.found}/{cov.lines} ({cov.rate}%)</span></div>
          <div className="h-2 bg-slate-100 rounded-full overflow-hidden"><div className="h-full rounded-full" style={{ width: `${cov.rate}%`, background: cov.rate === 100 ? '#059669' : '#D97706' }} /></div>
          {(cov.missing > 0 || cov.old > 0) && <p className="text-xs text-amber-700 mt-1.5 flex gap-1"><AlertTriangle size={13} className="shrink-0 mt-0.5" />
            {cov.missing > 0 && `단가 없는 줄 ${cov.missing}개 — 대당 단가를 직접 넣거나 파츠 단가에 견적서를 올려 주세요. `}
            {cov.old > 0 && `${est.old_days}일 넘은 단가 ${cov.old}줄.`}</p>}
          <p className="text-[11px] text-slate-400 mt-1.5">기존 견적서 단가로 낸 예상 금액입니다 (공급사 견적 아님). 금액 옆 표시를 누르면 부품별 근거가 보입니다.</p>
        </div>
      </div>
      {capa && (
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <div className="flex items-center justify-between mb-2">
            <h4 className="font-bold text-slate-800">사이트 capa</h4>
            <span className={`text-[11px] font-semibold rounded px-1.5 py-0.5 ${capa.state === 'ok' ? 'bg-emerald-50 text-emerald-700' : capa.state === 'short' ? 'bg-red-50 text-red-700' : 'bg-slate-100 text-slate-500'}`}>
              {capa.state === 'ok' ? '여유 있음' : capa.state === 'short' ? '부족' : '확인 필요'}</span>
          </div>
          <p className="text-xs text-slate-500 mb-2">{capa.text}{capa.capa?.free_u_src === 'auto' && ' (랙 U = 사이트 현황 자동값)'}</p>
          {capa.rows?.length > 0 && (
            <table className="text-sm w-full">
              <thead className="text-xs text-slate-500"><tr><th className="text-left">항목</th><th className="text-right">필요</th><th className="text-right">남음</th><th className="text-right">판정</th></tr></thead>
              <tbody>{capa.rows.map((r) => (
                <tr key={r.key} className="border-t border-slate-100">
                  <td className="py-1">{r.label}</td><td className="text-right tabular-nums">{r.need.toLocaleString()}</td>
                  <td className="text-right tabular-nums">{r.free == null ? '-' : r.free.toLocaleString()}</td>
                  <td className={`text-right text-xs font-semibold ${r.state === 'short' ? 'text-red-600' : r.state === 'ok' ? 'text-emerald-600' : 'text-slate-400'}`}>{r.text}</td>
                </tr>))}</tbody>
            </table>)}
          <p className="text-[11px] text-slate-400 mt-1.5">새 장비 {capa.need?.devices || 0}대 · 랙 {capa.need?.racks || 0}개 분량. 전력·LAN은 심의 랙 실장도와 같은 기준.</p>
        </div>)}
    </div>
  );
}

/* ================= 새 가SPEC ================= */
function SitePick({ meta, site, building, onChange }) {
  const s = meta?.sites?.find((x) => x.code === site);
  return (
    <div className="grid grid-cols-2 gap-2">
      <select className={`${input} w-full`} value={site || ''} onChange={(e) => onChange(e.target.value, '')}>
        <option value="">사이트 선택</option>{(meta?.sites || []).map((x) => <option key={x.code} value={x.code}>{x.name} ({x.code}) · {x.region}</option>)}
      </select>
      <select className={`${input} w-full`} value={building || ''} onChange={(e) => onChange(site, e.target.value)} disabled={!s}>
        <option value="">건물 (전체)</option>{(s?.buildings || []).map((b) => <option key={b}>{b}</option>)}
      </select>
    </div>
  );
}

function NewPreSpec({ meta, onClose, onCreated, showToast }) {
  const [f, setF] = useState({ title: '', line_code: '', site: '', building: '', product: '', kind: '신규', start: 'standard', standard: '', from_case: '' });
  const [busy, setBusy] = useState(false);
  const stds = (meta?.standards || []).filter((s) => !f.product || s.product.toUpperCase() === f.product.toUpperCase());
  const set = (k, v) => setF((o) => ({ ...o, [k]: v }));
  const save = async () => {
    setBusy(true);
    try {
      const body = { title: f.title, line_code: f.line_code, site: f.site, building: f.building, product: f.product, kind: f.kind };
      if (f.start === 'standard' && f.standard) body.standard = Number(f.standard);
      if (f.start === 'case' && f.from_case) body.from_case = Number(f.from_case);
      const r = await apiJson('/api/presales/', jsonBody('POST', body));
      onCreated(r);
    } catch (e) { showToast(e.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <Modal title="새 가SPEC" onClose={onClose}>
      <div className="space-y-3">
        <div><label className={lbl}>업무명</label><input className={`${input} w-full`} value={f.title} onChange={(e) => set('title', e.target.value)} placeholder="예: 테일러 T1 DM25 신규" autoFocus /></div>
        <div><label className={lbl}>고객사 · 라인</label>
          <select className={`${input} w-full`} value={f.line_code} onChange={(e) => set('line_code', e.target.value)}>
            <option value="">고르기 (PJT 코드 표의 라인)</option>{(meta?.lines || []).map((l) => <option key={l.code} value={l.code}>{l.name} ({l.code})</option>)}
          </select></div>
        <div><label className={lbl}>사이트 · 건물 (capa 비교)</label><SitePick meta={meta} site={f.site} building={f.building} onChange={(s, b) => setF((o) => ({ ...o, site: s, building: b }))} /></div>
        <div className="grid grid-cols-2 gap-2">
          <div><label className={lbl}>제품</label><input list="ps-products" className={`${input} w-full`} value={f.product} onChange={(e) => set('product', e.target.value)} placeholder="DM" />
            <datalist id="ps-products">{(meta?.products || []).map((p) => <option key={p} value={p} />)}</datalist></div>
          <div><label className={lbl}>구분</label><select className={`${input} w-full`} value={f.kind} onChange={(e) => set('kind', e.target.value)}>{(meta?.kinds || []).map((k) => <option key={k}>{k}</option>)}</select></div>
        </div>
        <div>
          <label className={lbl}>사양 시작</label>
          <div className="flex gap-3 text-sm mb-2">
            {[['standard', '표준사양서'], ['case', '기존 심의건 복사'], ['blank', '빈 문서']].map(([k, t]) => (
              <label key={k} className="inline-flex items-center gap-1"><input type="radio" checked={f.start === k} onChange={() => set('start', k)} /> {t}</label>))}
          </div>
          {f.start === 'standard' && (stds.length
            ? <select className={`${input} w-full`} value={f.standard} onChange={(e) => set('standard', e.target.value)}>
              <option value="">표준사양서 고르기</option>{stds.map((s) => <option key={s.id} value={s.id}>{s.product} · {s.name} v{s.version} {s.status === 'OK' ? '(확정)' : '(초안)'} — {s.summary}</option>)}</select>
            : <p className="text-xs text-slate-500">{f.product ? `${f.product} 표준사양서가 아직 없습니다.` : '표준사양서가 아직 없습니다.'} '표준사양서' 탭에서 기존 심의건으로 만들 수 있습니다.</p>)}
          {f.start === 'case' && <select className={`${input} w-full`} value={f.from_case} onChange={(e) => set('from_case', e.target.value)}>
            <option value="">심의건 고르기</option>{(meta?.cases || []).map((c) => <option key={c.id} value={c.id}>{c.title}{c.product ? ` · ${c.product}` : ''}{c.line ? ` · ${c.line}` : ''}</option>)}</select>}
        </div>
        <p className="text-xs text-slate-500 flex gap-1"><Info size={13} className="shrink-0 mt-0.5" /> PJT 코드 발급 전에도 시작할 수 있습니다. 번호는 PS-연도-일련으로 매기고, PJT 코드는 넘길 때 연결합니다.</p>
        <div className="flex justify-end gap-2 pt-1">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnMain} style={{ background: ACCENT }} disabled={busy || !f.title.trim()} onClick={save}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 만들기</button>
        </div>
      </div>
    </Modal>
  );
}

function HandOver({ p, onClose, onDone, showToast }) {
  const [pjt, setPjt] = useState(p.pjt_code || '');
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { onDone(await apiJson(`/api/presales/${p.id}/hand-over/`, jsonBody('POST', { pjts: pjt.trim() ? [pjt.trim()] : [] }))); }
    catch (e) { showToast(e.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <Modal title="H/W Spec 산정으로 넘기기" onClose={onClose}>
      <div className="space-y-3 text-sm">
        <p>이 가SPEC으로 <b>심의건(작성중)과 구매 사양 줄 {p.lines.length}개</b>를 만들고, H/W Spec 산정 › 견적서에서 견적요청을 바로 시작할 수 있게 합니다.</p>
        <ul className="text-xs text-slate-600 list-disc pl-5 space-y-0.5">
          <li>직접 넣은 단가 칸은 넘기지 않습니다 (가견적 사본은 이 가SPEC에 남습니다).</li>
          <li>넘긴 뒤에는 사양을 넘긴 심의건에서 고칩니다. 이 가SPEC은 메모만 고칠 수 있습니다.</li>
        </ul>
        <div><label className={lbl}>PJT 코드 (선택 — 회사 발급 코드, 끝 01)</label>
          <input className={`${input} w-full font-mono`} value={pjt} onChange={(e) => setPjt(e.target.value)} placeholder="H26-SECT1X-DM025-01" />
          {!pjt.trim() && <p className="text-xs text-orange-700 mt-1 flex gap-1"><AlertTriangle size={13} /> 없으면 'PJT 코드 없음'으로 넘기고, 견적서 목록에서 계속 확인합니다.</p>}</div>
        <div className="flex justify-end gap-2 pt-1">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnMain} style={{ background: '#7C3AED' }} disabled={busy} onClick={go}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} 넘기기</button>
        </div>
      </div>
    </Modal>
  );
}

/* ================= 가SPEC 화면 ================= */
function PreSpecDetail({ id, meta, onBack, onList, showToast, askDelete, onOpenQuote, onStdSaved }) {
  const [p, setP] = useState(null);
  const [lines, setLines] = useState([]);
  const [form, setForm] = useState({});
  const [est, setEst] = useState(null);
  const [capa, setCapa] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState('');
  const [hand, setHand] = useState(false);
  const timer = useRef(null);

  const apply = useCallback((d) => {
    setP(d); setLines(d.lines || []); setEst(d.estimate); setCapa(d.capa); setDirty(false);
    setForm({ title: d.title, line_code: d.line_code, site: d.site, building: d.building, product: d.product, kind: d.kind, pjt_code: d.pjt_code, note: d.note, price_basis: d.price_basis, contingency: d.contingency });
  }, []);
  useEffect(() => { apiJson(`/api/presales/${id}/`).then((r) => apply(r.prespec)).catch((e) => showToast(e.message, 'error')); }, [id, apply, showToast]);

  const locked = p && p.status !== 'DRAFT';
  const handed = p?.status === 'HANDED';
  // 고칠 때마다 저장 없이 다시 계산 (0.6초 뒤)
  useEffect(() => {
    if (!p || !dirty || locked) return undefined;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      apiJson(`/api/presales/${p.id}/estimate/`, jsonBody('POST', { lines, price_basis: form.price_basis, contingency: form.contingency, site: form.site, building: form.building }))
        .then((r) => { setEst(r.estimate); setCapa(r.capa); }).catch(() => {});
    }, 600);
    return () => clearTimeout(timer.current);
  }, [lines, form.price_basis, form.contingency, form.site, form.building, dirty, locked, p]);

  const edit = (k, v) => { setForm((o) => ({ ...o, [k]: v })); setDirty(true); };
  const editLines = (v) => { setLines(v); setDirty(true); };
  const save = async () => {
    setBusy('save');
    try {
      const body = handed ? { note: form.note } : { ...form, lines };
      const r = await apiJson(`/api/presales/${p.id}/`, jsonBody('PUT', body));
      apply(r.prespec); onList?.(); showToast('저장했습니다.');
    } catch (e) { showToast(e.message, 'error'); } finally { setBusy(''); }
  };
  const act = async (key, url, method, msg) => {
    setBusy(key);
    try { const r = await apiJson(url, jsonBody(method, {})); apply(r.prespec); onList?.(); if (msg) showToast(msg); }
    catch (e) { showToast(e.message, 'error'); } finally { setBusy(''); }
  };
  const confirm = async () => {
    if (dirty) { await save(); }
    act('confirm', `/api/presales/${p.id}/confirm/`, 'POST', '가견적을 확정했습니다. 단가가 바뀌어도 이 금액이 남습니다.');
  };
  const saveStd = async () => {
    const name = window.prompt('표준사양서 이름 (예: DM 기본 구성 · HA)', `${form.product || '제품'} 기본 구성`);
    if (!name) return;
    try {
      if (dirty) await save();
      await apiJson('/api/presales/standards/', jsonBody('POST', { product: form.product || '공통', name, from_prespec: p.id }));
      onStdSaved?.(); showToast('표준사양서로 저장했습니다.');
    } catch (e) { showToast(e.message, 'error'); }
  };
  if (!p) return <div className="p-10 text-center text-slate-400"><Loader2 className="animate-spin inline" /></div>;
  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
        <div>
          <button className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1 mb-1" onClick={() => { if (!dirty || window.confirm('저장하지 않은 내용이 있습니다. 나갈까요?')) onBack(); }}><ArrowLeft size={13} /> 목록</button>
          <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="prespec" size={22} /> <span className="font-mono text-base text-slate-500">{p.no}</span> {form.title}</h2>
          <p className="text-xs text-slate-500 mt-1 flex flex-wrap gap-x-2 gap-y-1 items-center">
            <span className={`font-semibold rounded px-1.5 py-0.5 ${PS_STATUS[p.status]}`}>{p.status_label}</span>
            {p.standard_label && <span>· 표준사양서 <b>{p.standard_label}</b></span>}
            {p.case && <button className="text-violet-700 font-semibold inline-flex items-center gap-0.5 hover:underline" onClick={() => onOpenQuote(p.case)}>· 넘긴 심의건 「{p.case_title}」 <ExternalLink size={11} /></button>}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(!locked || handed) && <button className={btnMain} style={{ background: ACCENT }} disabled={!dirty || !!busy} onClick={save}>{busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 저장</button>}
          <a className={btnGhost} href={`${API_BASE_URL}/api/presales/${p.id}/excel/`} download><Download size={14} /> 가견적 산출서</a>
          <button className={btnGhost} onClick={saveStd}><LayoutTemplate size={14} /> 표준사양서로 저장</button>
          {p.status === 'DRAFT' && <button className={btnGhost} disabled={!!busy || !lines.length} onClick={confirm}><CheckCircle2 size={14} /> 가견적 확정</button>}
          {p.status === 'DONE' && <button className={btnGhost} disabled={!!busy} onClick={() => act('unconfirm', `/api/presales/${p.id}/confirm/`, 'DELETE', '확정을 풀었습니다.')}><Unlock size={14} /> 확정 풀기</button>}
          {!handed && <button className={btnMain} style={{ background: '#7C3AED' }} disabled={!lines.length || dirty} title={dirty ? '먼저 저장해 주세요' : ''} onClick={() => setHand(true)}><Send size={14} /> H/W Spec 산정으로 넘기기</button>}
          {!handed && <button className={`${btnGhost} text-red-600`} onClick={() => askDelete({ title: '가SPEC 지우기', target: `${p.no} ${p.title}`, url: `/api/presales/${p.id}/`, onDone: () => { onList?.(); onBack(); showToast('지웠습니다.'); } })}><Trash2 size={14} /></button>}
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl p-4 mb-3 grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-2 text-sm">
        <label className="col-span-2 text-xs text-slate-500">업무명<input disabled={locked} className={`${cell} mt-0.5`} value={form.title || ''} onChange={(e) => edit('title', e.target.value)} /></label>
        <label className="col-span-2 text-xs text-slate-500">고객사 · 라인
          <select disabled={locked} className={`${cell} mt-0.5`} value={form.line_code || ''} onChange={(e) => edit('line_code', e.target.value)}>
            <option value="">-</option>{(meta?.lines || []).map((l) => <option key={l.code} value={l.code}>{l.name} ({l.code})</option>)}
            {form.line_code && !(meta?.lines || []).some((l) => l.code === form.line_code) && <option value={form.line_code}>{p.line_name} ({form.line_code})</option>}</select></label>
        <div className="col-span-2 text-xs text-slate-500">사이트 · 건물
          <div className="grid grid-cols-2 gap-1 mt-0.5">
            <select disabled={locked} className={cell} value={form.site || ''} onChange={(e) => { edit('site', e.target.value); edit('building', ''); }}>
              <option value="">-</option>{(meta?.sites || []).map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select>
            <select disabled={locked || !form.site} className={cell} value={form.building || ''} onChange={(e) => edit('building', e.target.value)}>
              <option value="">전체</option>{(meta?.sites?.find((s) => s.code === form.site)?.buildings || []).map((b) => <option key={b}>{b}</option>)}</select>
          </div></div>
        <label className="text-xs text-slate-500">제품<input disabled={locked} list="ps-products2" className={`${cell} mt-0.5`} value={form.product || ''} onChange={(e) => edit('product', e.target.value)} />
          <datalist id="ps-products2">{(meta?.products || []).map((x) => <option key={x} value={x} />)}</datalist></label>
        <label className="text-xs text-slate-500">구분<select disabled={locked} className={`${cell} mt-0.5`} value={form.kind || ''} onChange={(e) => edit('kind', e.target.value)}>
          <option value="">-</option>{(meta?.kinds || []).map((k) => <option key={k}>{k}</option>)}</select></label>
        <label className="col-span-2 text-xs text-slate-500">PJT 코드 (있으면)<input disabled={locked} className={`${cell} mt-0.5 font-mono`} value={form.pjt_code || ''} onChange={(e) => edit('pjt_code', e.target.value)} placeholder="발급 전이면 비워 둠" /></label>
        <label className="col-span-2 md:col-span-4 lg:col-span-6 text-xs text-slate-500">메모<input className={`${cell} mt-0.5`} value={form.note || ''} onChange={(e) => edit('note', e.target.value)} placeholder="고객 요청 사항, 가정 등" /></label>
      </div>
      {locked && !handed && <p className="text-xs text-emerald-700 bg-emerald-50 rounded-lg px-3 py-2 mb-3 flex gap-1"><Lock size={13} className="shrink-0 mt-0.5" /> 가견적을 확정해서 사양·단가 기준을 잠갔습니다. 고치려면 '확정 풀기'를 눌러 주세요.</p>}
      {handed && <p className="text-xs text-violet-700 bg-violet-50 rounded-lg px-3 py-2 mb-3 flex gap-1"><Send size={13} className="shrink-0 mt-0.5" /> H/W Spec 산정으로 넘겼습니다. 사양은 넘긴 심의건에서 고칩니다.</p>}

      <div className="grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-3 items-start">
        <div className="bg-white border border-slate-200 rounded-xl p-4 min-w-0">
          <LineEditor lines={lines} onChange={editLines} meta={meta} est={est} showPrice disabled={locked} />
          {!lines.length && <p className="text-sm text-slate-400 py-6 text-center">사양 줄이 없습니다. 구역마다 '줄 추가'로 넣어 주세요.</p>}
        </div>
        <div className="xl:sticky xl:top-3">
          <EstimatePanel est={est} capa={capa} basis={form.price_basis} contingency={form.contingency} bases={meta?.bases || []}
            onBasis={(v) => edit('price_basis', v)} onCont={(v) => edit('contingency', v.replace(/[^\d.]/g, ''))} disabled={locked} live={p.estimate_live} />
        </div>
      </div>
      {hand && <HandOver p={{ ...p, lines }} onClose={() => setHand(false)} showToast={showToast}
        onDone={(r) => { setHand(false); apply(r.prespec); onList?.(); showToast('H/W Spec 산정으로 넘겼습니다.'); }} />}
    </div>
  );
}

function PreSpecList({ items, onOpen, onNew }) {
  const [q, setQ] = useState('');
  const shown = items.filter((x) => !q || `${x.no} ${x.title} ${x.line_name} ${x.product} ${x.site_name}`.toUpperCase().includes(q.toUpperCase()));
  return (
    <div>
      <Header view="prespec" title="가SPEC · 가견적" desc="고객사·사이트 capa와 표준사양서로 사양을 잡고, 기존 견적 단가로 가견적을 냅니다. 끝나면 H/W Spec 산정으로 넘깁니다.">
        <input className={`${input} w-56`} placeholder="번호·업무명·라인·제품" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className={btnMain} style={{ background: ACCENT }} onClick={onNew}><Plus size={14} /> 새 가SPEC</button>
      </Header>
      <div className="flex items-center gap-1 text-xs text-slate-500 mb-3 flex-wrap">
        {['고객사·사이트 capa', '표준사양서', '기존 견적 단가'].map((t) => <span key={t} className="bg-slate-100 rounded px-2 py-0.5">{t}</span>)}
        <ChevronRight size={13} /><span className="bg-indigo-50 text-indigo-700 font-semibold rounded px-2 py-0.5">가SPEC → 가견적 산출서</span>
        <ChevronRight size={13} /><span className="bg-blue-50 text-blue-700 rounded px-2 py-0.5">H/W Spec 산정 (견적요청)</span>
        <ChevronRight size={13} /><span className="bg-green-50 text-green-700 rounded px-2 py-0.5">심의</span>
      </div>
      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="text-sm min-w-full">
          <thead className="bg-slate-50 text-xs text-slate-500"><tr>
            {['번호', '업무명', '고객사 · 라인', '사이트', '제품', '사양', '가견적 (VAT 별도)', '상태', '수정'].map((h) => <th key={h} className="text-left px-3 py-2 whitespace-nowrap">{h}</th>)}</tr></thead>
          <tbody>
            {shown.map((x) => (
              <tr key={x.id} className="border-t border-slate-100 hover:bg-indigo-50/40 cursor-pointer" onClick={() => onOpen(x.id)}>
                <td className="px-3 py-2 font-mono text-xs">{x.no}</td>
                <td className="px-3 py-2 font-semibold text-slate-800">{x.title}{!x.pjt_code && <span className="ml-1.5 text-[11px] text-slate-400 font-normal">PJT 발급 전</span>}</td>
                <td className="px-3 py-2">{x.line_name ? `${x.line_name} (${x.line_code})` : '-'}</td>
                <td className="px-3 py-2">{x.site_name ? `${x.site_name}${x.building ? ` ${x.building}` : ''}` : '-'}</td>
                <td className="px-3 py-2">{x.product || '-'}</td>
                <td className="px-3 py-2 text-xs text-slate-500">{x.summary || '-'}</td>
                <td className="px-3 py-2 text-right tabular-nums font-semibold">{x.total != null ? won(x.total) : <span className="text-slate-400 font-normal">-</span>}{x.estimate_fixed && <Lock size={11} className="inline ml-1 text-emerald-600" />}</td>
                <td className="px-3 py-2"><span className={`text-xs font-semibold rounded px-1.5 py-0.5 ${PS_STATUS[x.status]}`}>{x.status_label}</span></td>
                <td className="px-3 py-2 text-xs text-slate-500 whitespace-nowrap">{String(x.updated_at || '').slice(0, 10)}</td>
              </tr>))}
            {!shown.length && <tr><td colSpan={9} className="px-3 py-10 text-center text-slate-400">{items.length ? '찾는 가SPEC이 없습니다.' : '아직 가SPEC이 없습니다. \'새 가SPEC\'으로 시작해 주세요.'}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ================= 표준사양서 ================= */
function NewStd({ meta, onClose, onCreated, showToast }) {
  const [f, setF] = useState({ product: '', name: '', start: 'case', from_case: '', from_std: '' });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const body = { product: f.product, name: f.name };
      if (f.start === 'case') body.from_case = Number(f.from_case) || null;
      if (f.start === 'std') body.from_std = Number(f.from_std) || null;
      onCreated(await apiJson('/api/presales/standards/', jsonBody('POST', body)));
    } catch (e) { showToast(e.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <Modal title="새 표준사양서" onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <div><label className={lbl}>제품</label><input list="ps-products3" className={`${input} w-full`} value={f.product} onChange={(e) => setF({ ...f, product: e.target.value })} placeholder="DM" autoFocus />
            <datalist id="ps-products3">{(meta?.products || []).map((p) => <option key={p} value={p} />)}</datalist></div>
          <div><label className={lbl}>이름</label><input className={`${input} w-full`} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="기본 구성 · HA" /></div>
        </div>
        <div className="flex gap-3 text-sm">
          {[['case', '기존 심의건에서 복사'], ['std', '다른 표준사양서에서'], ['blank', '빈 문서']].map(([k, t]) => (
            <label key={k} className="inline-flex items-center gap-1"><input type="radio" checked={f.start === k} onChange={() => setF({ ...f, start: k })} /> {t}</label>))}
        </div>
        {f.start === 'case' && <select className={`${input} w-full`} value={f.from_case} onChange={(e) => setF({ ...f, from_case: e.target.value })}>
          <option value="">심의건 고르기 (구매 사양이 있는 건)</option>{(meta?.cases || []).map((c) => <option key={c.id} value={c.id}>{c.title}{c.product ? ` · ${c.product}` : ''}</option>)}</select>}
        {f.start === 'std' && <select className={`${input} w-full`} value={f.from_std} onChange={(e) => setF({ ...f, from_std: e.target.value })}>
          <option value="">표준사양서 고르기</option>{(meta?.standards || []).map((s) => <option key={s.id} value={s.id}>{s.product} · {s.name} v{s.version}</option>)}</select>}
        <p className="text-xs text-slate-500">같은 제품·이름으로 다시 만들면 버전이 하나 올라갑니다 (이전 버전은 그대로 남음).</p>
        <div className="flex justify-end gap-2">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnMain} style={{ background: ACCENT }} disabled={busy || !f.product.trim() || !f.name.trim()} onClick={save}><Plus size={14} /> 만들기</button>
        </div>
      </div>
    </Modal>
  );
}

function StdView({ meta, reloadMeta, showToast, askDelete }) {
  const [items, setItems] = useState(meta?.standards || []);
  const [sel, setSel] = useState(null);
  const [lines, setLines] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => apiJson('/api/presales/standards/').then((r) => setItems(r.items)).catch((e) => showToast(e.message, 'error')), [showToast]);
  useEffect(() => { load(); }, [load]);
  const open = (id) => apiJson(`/api/presales/standards/${id}/`).then((r) => { setSel(r.standard); setLines(r.standard.lines); setDirty(false); }).catch((e) => showToast(e.message, 'error'));
  const save = async (extra = {}) => {
    try {
      const r = await apiJson(`/api/presales/standards/${sel.id}/`, jsonBody('PUT', { lines, note: sel.note, ...extra }));
      setSel(r.standard); setLines(r.standard.lines); setDirty(false); load(); reloadMeta(); showToast('저장했습니다.');
    } catch (e) { showToast(e.message, 'error'); }
  };
  const groups = useMemo(() => {
    const g = {};
    items.forEach((s) => { (g[s.product] = g[s.product] || []).push(s); });
    return Object.entries(g);
  }, [items]);
  if (sel) {
    return (
      <div>
        <button className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1 mb-1" onClick={() => setSel(null)}><ArrowLeft size={13} /> 목록</button>
        <Header view="stdspec" title={`${sel.product} · ${sel.name} v${sel.version}`} desc={sel.source_label || '직접 만든 표준사양서'}>
          <span className={`text-xs font-semibold rounded px-2 py-1 ${sel.status === 'OK' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{sel.status_label}</span>
          <button className={btnGhost} onClick={() => save({ status: sel.status === 'OK' ? 'DRAFT' : 'OK' })}>{sel.status === 'OK' ? '초안으로' : <><CheckCircle2 size={14} /> 확정</>}</button>
          <button className={btnMain} style={{ background: ACCENT }} disabled={!dirty} onClick={() => save()}><Save size={14} /> 저장</button>
          <button className={`${btnGhost} text-red-600`} onClick={() => askDelete({ title: '표준사양서 지우기', target: `${sel.product} ${sel.name} v${sel.version}`, url: `/api/presales/standards/${sel.id}/`, onDone: () => { setSel(null); load(); reloadMeta(); showToast('지웠습니다.'); } })}><Trash2 size={14} /></button>
        </Header>
        <div className="grid grid-cols-1 xl:grid-cols-[1fr_280px] gap-3 items-start">
          <div className="bg-white border border-slate-200 rounded-xl p-4 min-w-0"><LineEditor lines={lines} onChange={(v) => { setLines(v); setDirty(true); }} meta={meta} /></div>
          <div className="bg-white border border-slate-200 rounded-xl p-4 text-sm space-y-1">
            <h4 className="font-bold text-slate-800 mb-1">필요 자원 (신규 장비)</h4>
            <div className="flex justify-between"><span className="text-slate-500">장비</span><span>{sel.need?.devices}대</span></div>
            <div className="flex justify-between"><span className="text-slate-500">랙 U</span><span>{sel.need?.u}U (랙 {sel.need?.racks}개)</span></div>
            <div className="flex justify-between"><span className="text-slate-500">전력</span><span>{(sel.need?.power_w || 0).toLocaleString()}W</span></div>
            <div className="flex justify-between"><span className="text-slate-500">LAN · IP</span><span>{sel.need?.ports}포트 · {sel.need?.ips}개</span></div>
            <label className="block text-xs text-slate-500 pt-2">메모<textarea className={`${cell} mt-0.5`} rows={3} value={sel.note || ''} onChange={(e) => { setSel({ ...sel, note: e.target.value }); setDirty(true); }} /></label>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div>
      <Header view="stdspec" title="표준사양서" desc="제품별 기본 구성입니다. 가SPEC을 시작할 때 불러옵니다. 기존 심의건의 구매 사양을 복사해 만들 수 있습니다.">
        <button className={btnMain} style={{ background: ACCENT }} onClick={() => setAdding(true)}><Plus size={14} /> 새 표준사양서</button>
      </Header>
      {!groups.length && <div className="bg-white border border-slate-200 rounded-xl p-10 text-center text-slate-400">아직 표준사양서가 없습니다. 기존 심의건(예: 테일러 DM25)에서 복사해 시작해 보세요.</div>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {groups.map(([prod, list]) => (
          <div key={prod} className="bg-white border border-slate-200 rounded-xl p-4">
            <h4 className="font-bold text-slate-800 mb-2">{prod}</h4>
            <ul className="space-y-1">{list.map((s) => (
              <li key={s.id}><button className="w-full text-left rounded-lg px-2 py-1.5 hover:bg-indigo-50" onClick={() => open(s.id)}>
                <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">{s.name} <span className="text-xs text-slate-400 font-normal">v{s.version}</span>
                  <span className={`ml-auto text-[11px] rounded px-1.5 ${s.status === 'OK' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>{s.status_label}</span></div>
                <div className="text-xs text-slate-500">{s.summary || '줄 없음'}{s.source_label ? ` · ${s.source_label}` : ''}</div>
              </button></li>))}</ul>
          </div>))}
      </div>
      {adding && <NewStd meta={meta} onClose={() => setAdding(false)} showToast={showToast}
        onCreated={(r) => { setAdding(false); load(); reloadMeta(); setSel(r.standard); setLines(r.standard.lines); }} />}
    </div>
  );
}

/* ================= 사이트 capa ================= */
function CapaRow({ row, onSave }) {
  // 남은 랙 U: 직접 넣은 값만 칸에 (자동값은 칸 안의 흐린 안내 글자) — 저장할 때 자동값이 직접 입력으로 굳지 않게
  const [f, setF] = useState(() => ({ ...row, free_u: row.free_u_src === 'manual' ? row.free_u : '' }));
  const [dirty, setDirty] = useState(false);
  const num = (k, ph) => <input className={`${box} w-24 text-right`} placeholder={ph} value={f[k] ?? ''} onChange={(e) => { setF({ ...f, [k]: e.target.value.replace(/[^\d]/g, '') }); setDirty(true); }} />;
  const a = row.auto;
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="px-2 py-1.5 font-semibold whitespace-nowrap">{row.building || '사이트 전체'}</td>
      <td className="px-2 py-1.5 text-xs text-slate-500 whitespace-nowrap">{a.racks ? `랙 ${a.racks} · ${a.used_u}/${a.total_u}U 사용 · 남음 ${a.free_u}U` : '사이트 현황에 랙 없음'}</td>
      <td className="px-2">{num('free_u', a.racks ? `자동 ${a.free_u}` : '')}</td>
      <td className="px-2">{num('new_racks', '')}</td>
      <td className="px-2">{num('free_power_w', 'W')}</td>
      <td className="px-2">{num('free_ports', '')}</td>
      <td className="px-2">{num('free_ips', '')}</td>
      <td className="px-2"><input type="date" className={`${box} w-36`} value={f.checked_on || ''} onChange={(e) => { setF({ ...f, checked_on: e.target.value }); setDirty(true); }} /></td>
      <td className="px-2"><input className={`${box} w-56`} value={f.note || ''} placeholder="반입 조건·전기 공사 일정" onChange={(e) => { setF({ ...f, note: e.target.value }); setDirty(true); }} /></td>
      <td className="px-2">{dirty && <button className="text-xs font-semibold text-white rounded px-2 py-1" style={{ background: ACCENT }}
        onClick={() => onSave({ site: row.site, building: row.building, ...Object.fromEntries(['free_u', 'new_racks', 'free_power_w', 'free_ports', 'free_ips', 'checked_on', 'note'].map((k) => [k, f[k] ?? ''])) })}>저장</button>}</td>
    </tr>
  );
}

function CapaView({ showToast }) {
  const [sites, setSites] = useState(null);
  const [add, setAdd] = useState({});
  const load = useCallback(() => apiJson('/api/presales/capa/').then((r) => setSites(r.sites)).catch((e) => showToast(e.message, 'error')), [showToast]);
  useEffect(() => { load(); }, [load]);
  const save = async (body) => {
    try { const r = await apiJson('/api/presales/capa/', jsonBody('PUT', body)); setSites(r.sites); showToast('저장했습니다.'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  if (!sites) return <div className="p-10 text-center text-slate-400"><Loader2 className="animate-spin inline" /></div>;
  const th = 'px-2 py-1.5 text-left text-xs font-semibold text-slate-500 whitespace-nowrap';
  return (
    <div>
      <Header view="sitecapa" title="사이트 capa" desc="가SPEC이 사이트에 들어가는지 확인하는 기준입니다. 랙 U는 사이트 현황(랙·실장 장비)에서 자동으로 세고, 직접 넣으면 그 값을 씁니다." />
      <div className="space-y-3">
        {sites.map((s) => {
          const shown = new Set(s.rows.map((r) => r.building));
          const rest = s.buildings.filter((b) => !shown.has(b));
          return (
            <div key={s.code} className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
              <div className="flex items-center gap-2 px-4 py-2 border-b border-slate-100">
                <h4 className="font-bold text-slate-800">{s.name} <span className="text-xs text-slate-400 font-normal">{s.code} · {s.region}</span></h4>
                {rest.length > 0 && <div className="ml-auto flex items-center gap-1">
                  <select className={`${box} w-24`} value={add[s.code] || ''} onChange={(e) => setAdd({ ...add, [s.code]: e.target.value })}>
                    <option value="">건물</option>{rest.map((b) => <option key={b}>{b}</option>)}</select>
                  <button className="text-xs text-indigo-600 hover:underline disabled:opacity-40" disabled={!add[s.code]} onClick={() => save({ site: s.code, building: add[s.code] })}>+ 건물 줄</button>
                </div>}
              </div>
              <table className="text-sm min-w-full">
                <thead className="bg-slate-50"><tr>
                  <th className={th}>구역</th><th className={th}>사이트 현황 (자동)</th><th className={th}>남은 랙 U</th><th className={th}>새 랙 자리</th>
                  <th className={th}>남은 전력(W)</th><th className={th}>남은 포트</th><th className={th}>남은 IP</th><th className={th}>확인일</th><th className={th}>메모</th><th /></tr></thead>
                <tbody>{s.rows.map((r) => <CapaRow key={`${r.building || '_'}-${r.updated_at || ''}`} row={r} onSave={save} />)}</tbody>
              </table>
            </div>);
        })}
      </div>
    </div>
  );
}

/* ================= 진입 ================= */
export default function PreSpec({ view, showToast, askDelete, onOpenQuote }) {
  const [meta, setMeta] = useState(null);
  const [items, setItems] = useState([]);
  const [openId, setOpenId] = useState(null);
  const [adding, setAdding] = useState(false);
  const loadMeta = useCallback(() => apiJson('/api/presales/meta/').then(setMeta).catch((e) => showToast(e.message, 'error')), [showToast]);
  const loadList = useCallback(() => apiJson('/api/presales/').then((r) => setItems(r.items)).catch((e) => showToast(e.message, 'error')), [showToast]);
  useEffect(() => { loadMeta(); if (view === 'prespec') loadList(); }, [view, loadMeta, loadList]);

  return (
    <div className="p-4 md:p-6">
      {view === 'stdspec' && (meta ? <StdView meta={meta} reloadMeta={loadMeta} showToast={showToast} askDelete={askDelete} /> : <Loader2 className="animate-spin text-slate-400" />)}
      {view === 'sitecapa' && <CapaView showToast={showToast} />}
      {view === 'prespec' && (openId
        ? <PreSpecDetail id={openId} meta={meta} onBack={() => setOpenId(null)} onList={loadList} showToast={showToast} askDelete={askDelete} onOpenQuote={onOpenQuote} onStdSaved={loadMeta} />
        : <PreSpecList items={items} onOpen={setOpenId} onNew={() => setAdding(true)} />)}
      {adding && <NewPreSpec meta={meta} onClose={() => setAdding(false)} showToast={showToast}
        onCreated={(r) => { setAdding(false); setItems(r.items); setOpenId(r.prespec.id); }} />}
    </div>
  );
}
