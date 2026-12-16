import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, FileSpreadsheet, Loader2, Upload, FileKey2, ShieldCheck, Cpu, BellRing } from 'lucide-react';
import { apiFetch, apiJson, jsonBody } from '../api/client';
import FileButton from './FileButton';
import LcLicenses from './LcLicenses';
import LcModels from './LcModels';
import LcWarranty from './LcWarranty';
import { Badge, Dday, Modal } from './lifecycleUi';
import { ANNOUNCE_STYLE, btnGhost, btnPrimary, td, th } from './lifecycleStyle';
import MenuIcon from './MenuIcon';

/*
 * 수명·라이선스 메뉴 (2026-12-09, 박정식 요청)
 *  - 만료 관리: 구독 만료·유지보수 종료·워런티 종료·EOL·EOSL을 한곳에 (30·60·90일, 지남)
 *  - S/W 라이선스: 영구·구독 관리대장 (LcLicenses)
 *  - 워런티: 장비 S/N별 기간 (LcWarranty)
 *  - EOL·EOSL: 모델 수명 주기 (LcModels)
 *  - monday 이관 (관리자): EOL 보드·구독 라이선스 보드 엑셀, H/W 현황 워런티 종료 칸
 */
const TABS = [
  ['expiry', '만료 관리', BellRing], ['licenses', 'S/W 라이선스', FileKey2], ['warranty', '워런티', ShieldCheck], ['models', 'EOL·EOSL', Cpu],
];

// only='licenses' → 기준정보 › S/W 라이선스 메뉴 (탭 줄 없이 라이선스만). 그 밖에는 수명관리 (라이선스 탭 빼고)
// 만료 관리에서 라이선스 줄을 누르면 onOpenLicenses 로 S/W 라이선스 메뉴로 간다 (2026-12-11 메뉴 개편)
export default function Lifecycle({ showToast, askDelete, only, onOpenLicenses }) {
  const [tab, setTab] = useState(only || 'expiry');
  const tabs = only ? [] : TABS.filter(([k]) => k !== 'licenses');
  const openTab = (k) => (k === 'licenses' && !only && onOpenLicenses ? onOpenLicenses() : setTab(k));
  const [opts, setOpts] = useState(null);
  const [importing, setImporting] = useState(false);
  const [n, setN] = useState(0);   // 이관 뒤 탭 다시 그리기
  useEffect(() => { apiJson('/api/lifecycle/options/').then(setOpts).catch(e => showToast(e.message, 'error')); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="flex-1 flex flex-col min-w-0 animate-in fade-in duration-300">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
        <h2 className="text-2xl font-bold text-slate-800 flex items-center"><MenuIcon view={only ? 'swlicense' : 'lifecycle'} size={24} className="mr-2" /> {only ? 'S/W 라이선스' : '수명관리'}</h2>
        <div className="flex items-center gap-2">
          {tabs.length > 0 && <div className="flex bg-white border border-slate-200 rounded-lg p-1 shadow-sm">
            {tabs.map(([k, label, Icon]) => (
              <button key={k} onClick={() => setTab(k)}
                className={`px-4 py-1.5 rounded-md text-sm font-medium flex items-center gap-1.5 ${tab === k ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
                <Icon size={14} />{label}</button>
            ))}
          </div>}
          {opts?.is_admin && <button className={btnGhost} onClick={() => setImporting(true)}><Upload size={14} /> monday 이관</button>}
        </div>
      </div>
      {!opts ? <Loader2 className="animate-spin text-slate-400" /> : (
        <div key={n}>
          {tab === 'expiry' && <Expiry showToast={showToast} onOpen={openTab} />}
          {tab === 'licenses' && <LcLicenses opts={opts} showToast={showToast} askDelete={askDelete} />}
          {tab === 'warranty' && <LcWarranty opts={opts} showToast={showToast} />}
          {tab === 'models' && <LcModels opts={opts} showToast={showToast} askDelete={askDelete} />}
        </div>
      )}
      {importing && <ImportModal showToast={showToast} onClose={() => setImporting(false)} onApplied={() => setN(x => x + 1)} />}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 만료 관리
// ---------------------------------------------------------------------------
const TYPE = {
  license: ['S/W 라이선스', 'bg-sky-50 text-sky-700 border-sky-200', 'licenses'],
  warranty: ['워런티', 'bg-emerald-50 text-emerald-700 border-emerald-200', 'warranty'],
  model: ['EOL·EOSL', 'bg-violet-50 text-violet-700 border-violet-200', 'models'],
};
const STEPS = [['over', '지남', 'border-red-300 bg-red-50 text-red-700'], ['30', '30일 이내', 'border-red-200 bg-white text-red-600'],
  ['60', '60일 이내', 'border-orange-200 bg-white text-orange-600'], ['90', '90일 이내', 'border-amber-200 bg-white text-amber-700']];

function Expiry({ showToast, onOpen }) {
  const [days, setDays] = useState(90);
  const [data, setData] = useState(null);
  const [type, setType] = useState('');
  const [step, setStep] = useState('');
  useEffect(() => { apiJson(`/api/lifecycle/expiries/?days=${days}`).then(setData).catch(e => showToast(e.message, 'error')); }, [days]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return <Loader2 className="animate-spin text-slate-400" />;
  const items = data.items.filter(i => (!type || i.type === type) && (!step || String(i.step) === step));
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {STEPS.map(([k, label, cls]) => (
          <button key={k} onClick={() => setStep(step === k ? '' : k)} className={`text-left border rounded-xl p-3 ${cls} ${step === k ? 'ring-2 ring-indigo-400' : ''}`}>
            <div className="text-xs font-semibold">{label}</div><div className="text-2xl font-bold">{data.counts[k] || 0}</div>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex bg-white border border-slate-200 rounded-lg p-1">
          {[['', '전체'], ...Object.entries(TYPE).map(([k, v]) => [k, v[0]])].map(([k, label]) => (
            <button key={k} onClick={() => setType(k)} className={`px-3 py-1 rounded-md text-sm ${type === k ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
          ))}
        </div>
        <select className="border border-slate-200 rounded-lg px-3 py-1.5 text-sm bg-white outline-none focus:ring-2 focus:ring-blue-500" value={days} onChange={e => setDays(Number(e.target.value))}>
          {[90, 180, 365].map(d => <option key={d} value={d}>앞으로 {d}일</option>)}
        </select>
        <span className="text-xs text-slate-400">이미 지난 EOSL은 그 모델을 쓰는 장비가 있을 때만 보입니다 (지난 EOL은 빼고 EOL·EOSL 탭에서 확인). 폐기한 라이선스는 빠집니다.</span>
      </div>
      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        <table className="min-w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr><th className={th}>날짜</th><th className={th}>남은 날</th><th className={th}>구분</th><th className={th}>내용</th><th className={th}>대상</th><th className={th}>참고</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {items.length === 0 && <tr><td colSpan={6} className="p-6 text-center text-sm text-slate-400">해당하는 항목이 없습니다.</td></tr>}
            {items.map((i, k) => (
              <tr key={k} className="hover:bg-indigo-50/40 cursor-pointer" onClick={() => onOpen(TYPE[i.type][2])}>
                <td className={td}>{i.date}</td><td className={td}><Dday days={i.days_left} /></td>
                <td className={td}><Badge className={TYPE[i.type][1]}>{TYPE[i.type][0]}</Badge></td>
                <td className={td}><span className={i.severity === 'high' ? 'font-semibold text-slate-800' : ''}>{i.what}</span> · {i.title}</td>
                <td className={td}>{i.target}</td><td className={`${td} text-xs text-slate-500`}>{i.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// monday 이관 (관리자)
// ---------------------------------------------------------------------------
const KINDS = {
  eol: ['H/W EOL·EOSL 보드', "monday 'SE파트 - H/W EOL 및 EOSL'"],
  sub: ['구독 라이선스 보드', "monday '[라이센스]구독 라이센스 관리'"],
  field: ['H/W 현황 워런티', "H/W 현황의 '워런티 종료' 칸"],
};
const CAT = { server: '서버', storage: '스토리지', gpu: 'GPU', switch: '스위치', software: 'S/W', etc: '기타' };
const ACTION = { create: ['새로', 'text-emerald-700'], update: ['바뀜', 'text-blue-700'], same: ['같음', 'text-slate-400'], skip: ['건너뜀', 'text-slate-400'] };

async function postFile(kind, file, apply) {
  const fd = new FormData();
  fd.append('file', file);
  if (apply) fd.append('apply', '1');
  const res = await apiFetch(`/api/lifecycle/import/${kind}/`, { method: 'POST', body: fd });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error || `서버 오류 (${res.status})`);
  return data;
}

function ImportModal({ onClose, onApplied, showToast }) {
  const [kind, setKind] = useState('eol');
  const [file, setFile] = useState(null);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const seq = useRef(0);

  const run = (k, f, apply) => {
    const id = ++seq.current;
    setBusy(true); setErr('');
    const req = k === 'field' ? apiJson('/api/lifecycle/import/field-warranty/', jsonBody('POST', { apply })) : postFile(k, f, apply);
    return req.then(r => { if (id === seq.current) setRes(r); return r; })
      .catch(e => { if (id === seq.current) { setErr(e.message); setRes(null); } throw e; })
      .finally(() => { if (id === seq.current) setBusy(false); });
  };
  const change = (k) => { seq.current += 1; setKind(k); setFile(null); setRes(null); setErr(''); setBusy(false); if (k === 'field') run(k, null, false).catch(() => {}); };
  const pick = (f) => { setFile(f); run(kind, f, false).catch(() => {}); };
  const apply = () => run(kind, file, true).then(r => { showToast(r.message); onApplied(); onClose(); }).catch(() => {});

  return (
    <Modal wide title="monday 이관" icon={<FileSpreadsheet size={18} className="text-emerald-600" />} onClose={onClose} busy={busy}
      footer={<><button className={btnGhost} onClick={onClose} disabled={busy}>닫기</button>
        <button className={btnPrimary} onClick={apply} disabled={busy || !res || res.applied || (kind === 'field' ? !res.count : false)}>
          {busy && <Loader2 size={14} className="animate-spin" />}반영</button></>}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex bg-slate-100 rounded-lg p-1">
          {Object.entries(KINDS).map(([k, [label]]) => (
            <button key={k} onClick={() => change(k)} disabled={busy}
              className={`px-3 py-1 rounded-md text-sm ${kind === k ? 'bg-white shadow text-slate-800 font-medium' : 'text-slate-600'}`}>{label}</button>
          ))}
        </div>
        {kind !== 'field' && (
          <FileButton accept=".xlsx,.csv" onPick={pick} disabled={busy} className={btnPrimary}>
            {busy ? <Loader2 size={16} className="animate-spin" /> : <FileSpreadsheet size={16} />} 파일 고르기
          </FileButton>
        )}
        {file && <span className="text-sm text-slate-600">{file.name}</span>}
      </div>
      <p className="text-xs text-slate-500">
        {kind === 'field'
          ? <>H/W 현황에서 <b>S/N과 워런티 종료일이 있는 장비</b>를 워런티 기간 첫 줄로 옮깁니다. 이미 워런티 기록이 있는 S/N은 건너뜁니다.</>
          : <>{KINDS[kind][1]} 보드에서 <b>⋯ → 보드 내보내기 → 엑셀로 내보내기</b> 한 파일을 그대로 올리세요. 먼저 검사 결과만 보여 주고 <b>반영</b>을 눌러야 저장합니다. 여러 번 넣어도 같은 줄이 두 번 생기지 않습니다.</>}
        {kind === 'sub' && <> 라이선스 키는 암호화해 저장하고 이 화면에는 보이지 않습니다. <b>반영 후 monday 보드의 키 칸을 지워 주세요.</b></>}
      </p>
      {err && <div className="text-sm text-red-600 flex items-start gap-1.5"><AlertTriangle size={16} className="mt-0.5 shrink-0" />{err}</div>}

      {res && kind === 'field' && (
        <div className="space-y-2">
          <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 text-sm">옮길 장비 <b>{res.count}</b>대 · S/N 없어 건너뜀 {res.no_serial}대 · 이미 워런티 기록 있는 S/N {res.already}개</div>
          {res.sample.length > 0 && <table className="min-w-full"><thead><tr><th className={th}>S/N</th><th className={th}>호스트명</th><th className={th}>모델</th><th className={th}>워런티 종료</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{res.sample.map((x, i) => <tr key={i}><td className={`${td} font-mono text-xs`}>{x.serial_number}</td><td className={td}>{x.hostname}</td><td className={td}>{x.model_name}</td><td className={td}>{x.end}</td></tr>)}</tbody></table>}
        </div>
      )}
      {res && kind !== 'field' && (
        <>
          <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 text-sm text-slate-700">
            파일에서 <b>{res.read}</b>줄 · 새로 <b className="text-emerald-700">{res.created}</b> · 바뀜 <b className="text-blue-700">{res.updated}</b> · 같음 {res.unchanged}
            {res.skipped > 0 && <> · 건너뜀 {res.skipped}</>}{res.with_warnings > 0 && <> · 확인할 점 <b className="text-amber-700">{res.with_warnings}</b></>}
            {kind === 'sub' && <> · 키 {res.keys}개{!res.crypto_ready && res.keys > 0 && <span className="text-red-600"> (암호화 설정이 없어 반영할 수 없음)</span>}</>}
          </div>
          <div className="border border-slate-200 rounded-lg overflow-auto max-h-[50vh]">
            <table className="min-w-full">
              <thead className="bg-slate-50 sticky top-0">
                {kind === 'eol'
                  ? <tr><th className={th}>행</th><th className={th}>monday 이름</th><th className={th}>분류</th><th className={th}>제조사</th><th className={th}>모델</th><th className={th}>EOL</th><th className={th}>EOSL</th><th className={th}>발표</th><th className={th}>대체 모델</th><th className={th}>처리</th><th className={th}>확인할 점</th></tr>
                  : <tr><th className={th}>행</th><th className={th}>이름 (현장)</th><th className={th}>제조사</th><th className={th}>제품</th><th className={th}>버전</th><th className={th}>에디션</th><th className={th}>수량</th><th className={th}>만료일</th><th className={th}>키</th><th className={th}>처리</th><th className={th}>확인할 점</th></tr>}
              </thead>
              <tbody className="divide-y divide-slate-100">
                {res.rows.map(r => (
                  <tr key={r.row}>
                    <td className={`${td} text-xs text-slate-400`}>{r.row}</td>
                    {kind === 'eol' ? <>
                      <td className={td}>{r.source_name}</td><td className={td}>{CAT[r.category] || r.category}</td><td className={td}>{r.maker}</td><td className={`${td} font-medium`}>{r.model}</td>
                      <td className={td}>{r.eol_date || '-'}</td><td className={td}>{r.eosl_date || '-'}</td>
                      <td className={td}><Badge className={ANNOUNCE_STYLE[r.announce]}>{{ announced: '발표됨', none: '미발표', unknown: '미확인' }[r.announce]}</Badge></td>
                      <td className={td}>{r.successor || '-'}</td>
                    </> : <>
                      <td className={td}>{r.name}</td><td className={td}>{r.maker || '-'}</td><td className={td}>{r.product_name || '-'}</td><td className={td}>{r.version || '-'}</td>
                      <td className={td}>{r.edition || '-'}</td><td className={td}>{r.quantity ?? '-'}</td><td className={td}>{r.end || '-'}</td><td className={td}>{r.has_key ? '있음 (가림)' : '-'}</td>
                    </>}
                    <td className={`${td} ${ACTION[r.action]?.[1] || ''}`}>{ACTION[r.action]?.[0]}</td>
                    <td className={`${td} text-xs text-amber-700 whitespace-normal min-w-[180px]`}>{r.warnings.join(' · ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Modal>
  );
}
