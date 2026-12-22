import { useEffect, useMemo, useState } from 'react';
import { Upload, Search, Database, CheckCircle, Loader2, X } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { CIS_OK, btnGhost, btnPrimary, input, upload } from './reviewUi';
import FileButton from './FileButton';
import CisCodeAdmin from './CisCodeAdmin';
import SlotSpecs from './SlotSpecs';
import ModelSpecs from './ModelSpecs';
import PartRegister from './PartRegister';
import PjtCodes from './PjtCodes';
import MireroProducts from './MireroProducts';
import MenuIcon from './MenuIcon';

/*
 * 기준정보 메뉴: 심의·입고·셋업이 같이 쓰는 목록 (원래 'ADB 심의' 메뉴 안의 탭이던 것)
 *  - CIS 코드 관리: 품목별 CIS 코드 추가·수정·삭제와 변경 이력 (CisCodeAdmin)
 *  - Part 등록: 서버·스토리지·CPU 등 기준정보 부품을 직접 입력 (PartRegister)
 *  - PCIe 슬롯: 서버 모델별 슬롯 (SlotSpecs)
 *  - 모델 Spec: NW·ETC 모델별 기준 Spec, 구매 사양에서 모델을 고르면 Spec 자동 채움 (ModelSpecs)
 *  - PJT 코드: monday '프로젝트 코드' 보드에서 가져온 코드 (관리자가 버튼으로 가져옴, PjtCodes)
 *  - 미래로 제품: monday '제품 버전' 보드에서 가져온 자사 제품·버전 (MireroProducts)
 *  - 선택 목록·CPU 사양·검증: 심의 매크로 엑셀의 '이름 관리자' 가져오기, 목록 보기, 검증
 * API는 그대로 /api/reviews/... (코드·DB 분리는 DB 재설계 때)
 */

const TABS = [['pjt', 'PJT 코드'], ['products', '미래로 제품'], ['codes', 'CIS 코드 관리'], ['parts', 'Part 등록'], ['slots', 'PCIe 슬롯'], ['modelspecs', '모델 Spec'], ['master', '선택 목록·CPU']];

// initialTab·initialSub·initialQ: 전체 검색에서 고른 항목이면 그 탭을 열고 검색어를 넣어 둔다 (2026-12-09)
export default function MasterData({ showToast, askDelete, initialTab = 'codes', initialSub = 'pjt', initialQ = '' }) {
  const [tab, setTab] = useState(initialTab);
  return (
    <div className="flex-1 flex flex-col min-w-0 animate-in fade-in duration-300">
      <div className="flex items-center justify-between mb-5">
        <h2 className="text-2xl font-bold text-slate-800 flex items-center"><MenuIcon view="master" size={24} className="mr-2" /> 기준정보</h2>
        <div className="flex bg-white border border-slate-200 rounded-lg p-1 shadow-sm">
          {TABS.map(([k, label]) => (
            <button key={k} onClick={() => setTab(k)}
              className={`px-4 py-1.5 rounded-md text-sm font-medium ${tab === k ? 'bg-teal-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
          ))}
        </div>
      </div>
      {tab === 'pjt' && <PjtCodes showToast={showToast} initialView={initialSub} initialQ={initialTab === 'pjt' ? initialQ : ''} />}
      {tab === 'products' && <MireroProducts showToast={showToast} initialQ={initialTab === 'products' ? initialQ : ''} />}
      {tab === 'codes' && <CisCodeAdmin showToast={showToast} askDelete={askDelete} initialQ={initialTab === 'codes' ? initialQ : ''} />}
      {tab === 'parts' && <PartRegister showToast={showToast} askDelete={askDelete} />}
      {tab === 'slots' && <SlotSpecs showToast={showToast} askDelete={askDelete} />}
      {tab === 'modelspecs' && <ModelSpecs showToast={showToast} askDelete={askDelete} />}
      {tab === 'master' && <Master showToast={showToast} />}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 기준정보 (이름 관리자)
// ---------------------------------------------------------------------------
// 품목 CIS 코드는 'CIS 코드 관리' 탭, 값 입력·수정은 'Part 등록' 탭에서 한다
const MASTER_TABS = [['lists', '선택 목록'], ['cpus', 'CPU 사양'], ['check', '검증']];
const CHECK_LEVEL = {
  fix: ['정리 가능', 'bg-blue-50 text-blue-700 border-blue-200'],
  ask: ['확인 필요', 'bg-amber-50 text-amber-700 border-amber-200'],
  info: ['참고', 'bg-slate-50 text-slate-500 border-slate-200'],
};
const IMPORT_LABELS = { codes: '품목 CIS 코드', lists: '선택 목록', cpus: 'CPU 사양' };

function Master({ showToast }) {
  const [data, setData] = useState(null);
  const [sub, setSub] = useState('lists');
  const [q, setQ] = useState('');
  const [importState, setImportState] = useState(null); // { file, preview, busy }
  const [checkState, setCheckState] = useState(null); // { issues, changes, busy }

  const load = () => apiJson('/api/reviews/master/').then(d => { setData(d); setCheckState(null); }).catch(err => showToast(err.message, 'error'));
  const runCheck = () => {
    setCheckState(s => ({ ...(s || {}), busy: true }));
    apiJson('/api/reviews/master/check/').then(d => setCheckState({ issues: d.issues, changes: null, busy: false }))
      .catch(err => { showToast(err.message, 'error'); setCheckState(null); });
  };
  const fixSafe = () => {
    setCheckState(s => ({ ...s, busy: true }));
    apiJson('/api/reviews/master/check/fix/', jsonBody('POST', {}))
      .then(d => {
        setCheckState({ issues: d.issues, changes: d.changes, busy: false });
        apiJson('/api/reviews/master/').then(setData).catch(() => {});
        showToast(`공백·중복 ${d.changes.length}건을 정리했습니다.`);
      })
      .catch(err => { showToast(err.message, 'error'); setCheckState(s => ({ ...s, busy: false })); });
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, []);

  const pickImport = (file) => {
    setImportState({ file, preview: null, busy: true });
    upload('/api/reviews/master/import/', file, { mode: 'preview' })
      .then(preview => setImportState({ file, preview, busy: false }))
      .catch(err => { showToast(err.message, 'error'); setImportState(null); });
  };
  const commitImport = () => {
    setImportState(s => ({ ...s, busy: true }));
    upload('/api/reviews/master/import/', importState.file)
      .then(() => { setImportState(null); load(); showToast('없는 값을 기준정보에 더했습니다.'); })
      .catch(err => { showToast(err.message, 'error'); setImportState(s => ({ ...s, busy: false })); });
  };

  const match = (...vals) => !q || vals.join(' ').toLowerCase().includes(q.toLowerCase());
  const missing = useMemo(() => (data?.codes || []).filter(p => !CIS_OK.test(p.cis_code.trim())).length, [data]);
  const groups = useMemo(() => {
    const out = {};
    (data?.lists || []).filter(l => match(l.label, l.name, l.values.join(' '))).forEach(l => { (out[l.group] ||= []).push(l); });
    return out;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, q]);

  if (!data) return <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;
  const empty = !data.codes.length && !data.lists.length;

  return (
    <div className="flex-1 flex flex-col min-h-0 gap-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 flex flex-wrap items-center gap-3">
        <Database size={18} className="text-violet-500" />
        <div className="text-sm text-slate-600 flex-1 min-w-[240px]">
          구매 사양 화면에서 고르는 기준정보입니다. <b>ITAMS가 기준</b>이라 매크로 엑셀을 올려도 이미 있는 값은 바꾸거나 지우지 않고, 없는 값만 더합니다.
          {missing > 0 && <span className="ml-2 text-amber-600 font-medium">CIS 코드 확인 필요 {missing}개 ('CIS 코드 관리' 탭)</span>}
        </div>
        <FileButton accept=".xlsm,.xlsx" onPick={pickImport} className={btnPrimary}><Upload size={14} /> 매크로 엑셀에서 없는 값 추가</FileButton>
      </div>

      {importState && (
        <div className="bg-violet-50 border border-violet-200 rounded-2xl p-5">
          <div className="flex justify-between items-center mb-3">
            <div className="text-sm font-bold text-violet-900">{importState.file.name} 가져오기 미리보기</div>
            <button onClick={() => setImportState(null)} className="text-slate-400 hover:text-slate-700"><X size={16} /></button>
          </div>
          {!importState.preview ? <div className="text-sm text-slate-500 flex items-center gap-2"><Loader2 size={14} className="animate-spin" /> 엑셀을 읽는 중...</div> : (
            <>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-3">
                {Object.entries(IMPORT_LABELS).map(([k, label]) => {
                  const r = importState.preview[k];
                  return (
                    <div key={k} className="bg-white rounded-xl border border-violet-100 p-3 text-sm">
                      <div className="font-bold text-slate-700">{label} <span className="font-normal text-slate-400">엑셀 {r.total}개</span></div>
                      <div className="text-xs text-slate-500 mt-1">추가 {r.added} · 빈칸 채움 {r.filled}
                        {r.skipped > 0 && <span title="화면이나 정리 명령으로 지우거나 이름을 바꾼 값"> · 예전에 지운 값이라 건너뜀 {r.skipped}</span>}</div>
                    </div>
                  );
                })}
              </div>
              {importState.preview.missing_cis?.length > 0 && (
                <p className="text-xs text-amber-700 mb-3">CIS 코드가 비었거나 덜 적힌 품목: {importState.preview.missing_cis.join(', ')}</p>
              )}
              <div className="flex justify-end gap-2">
                <button onClick={() => setImportState(null)} className={btnGhost}>취소</button>
                <button onClick={commitImport} disabled={importState.busy} className={btnPrimary}>
                  {importState.busy ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle size={14} />} 없는 값 추가하기
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {empty ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center text-slate-400">
          아직 기준정보가 없습니다. 처음 한 번은 위의 '매크로 엑셀에서 없는 값 추가'로 심의 매크로 엑셀을 올려 주세요.
        </div>
      ) : (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm flex flex-col min-h-0 flex-1">
          <div className="p-4 border-b border-slate-100 flex flex-wrap items-center gap-3">
            <div className="flex gap-1">
              {MASTER_TABS.map(([k, label]) => (
                <button key={k} onClick={() => { setSub(k); if (k === 'check' && !checkState) runCheck(); }}
                  className={`px-3 py-1.5 rounded-lg text-sm font-medium ${sub === k ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
                  {label} {data[k] && <span className="opacity-60">{data[k].length}</span>}
                </button>
              ))}
            </div>
            <div className="relative flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input value={q} onChange={e => setQ(e.target.value)} placeholder="검색" className={`${input} pl-8 py-1.5`} />
            </div>
          </div>
          <div className="overflow-y-auto flex-1">
            {sub === 'lists' && Object.entries(groups).map(([g, lists]) => (
              <div key={g} className="px-4 py-3 border-b border-slate-100">
                <div className="text-xs font-bold text-violet-600 uppercase mb-2">{g}</div>
                {lists.map(l => (
                  <div key={l.id} className="flex gap-3 py-1.5 text-sm">
                    <span className="w-56 shrink-0 text-sm font-medium text-slate-700" title={`엑셀 이름: ${l.name}\n위치: ${l.source}`}>{l.label || l.name}</span>
                    <div className="flex flex-wrap gap-1">{l.values.map((v, i) => <span key={i} className="px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded text-xs">{v}</span>)}</div>
                  </div>
                ))}
              </div>
            ))}
            {sub === 'check' && (
              <div className="p-4 space-y-3">
                <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
                  <span className="flex-1 min-w-[260px]">서버 모델·CPU 호환 목록·품목 CIS 코드가 서로 맞는지 확인합니다. 공백·중복은 바로 정리할 수 있고, 나머지는 확인한 뒤 고쳐 주세요. CIS 코드는 고객사에서 받은 뒤 'CIS 코드 관리' 탭에서 입력하고, 목록 값은 'Part 등록' 탭에서 고칩니다.</span>
                  <button onClick={runCheck} disabled={checkState?.busy} className={btnGhost}>
                    {checkState?.busy ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />} 다시 검사</button>
                  {(checkState?.issues || []).some(i => i.level === 'fix') && (
                    <button onClick={fixSafe} disabled={checkState?.busy} className={btnPrimary}>
                      <CheckCircle size={14} /> 공백·중복 정리 ({checkState.issues.filter(i => i.level === 'fix').length}건)</button>
                  )}
                </div>
                {checkState?.changes?.length > 0 && (
                  <div className="text-xs bg-blue-50 border border-blue-200 rounded-lg p-3 space-y-0.5">
                    <div className="font-bold text-blue-800 mb-1">정리한 내용</div>
                    {checkState.changes.map((c, i) => <div key={i}>{c.area} · {c.target}: {JSON.stringify(c.before)} → {JSON.stringify(c.after)}</div>)}
                  </div>
                )}
                {checkState?.issues && (checkState.issues.length === 0
                  ? <div className="text-sm text-emerald-600">문제가 없습니다.</div>
                  : (
                    <table className="w-full text-sm">
                      <thead className="bg-slate-50 text-slate-500 text-xs"><tr>
                        <th className="text-left px-3 py-2 w-24">구분</th><th className="text-left px-3 py-2 w-28">영역</th>
                        <th className="text-left px-3 py-2">대상</th><th className="text-left px-3 py-2">문제</th><th className="text-left px-3 py-2">수정안</th></tr></thead>
                      <tbody>
                        {checkState.issues.filter(i => match(i.area, i.target, i.problem)).map((i, n) => (
                          <tr key={n} className="border-t border-slate-50 align-top">
                            <td className="px-3 py-1.5"><span className={`px-1.5 py-0.5 rounded border text-xs whitespace-nowrap ${CHECK_LEVEL[i.level][1]}`}>{CHECK_LEVEL[i.level][0]}</span></td>
                            <td className="px-3 py-1.5 text-xs text-slate-500 whitespace-nowrap">{i.area}</td>
                            <td className="px-3 py-1.5 font-medium">{i.target}</td>
                            <td className="px-3 py-1.5 text-slate-600">{i.problem}</td>
                            <td className="px-3 py-1.5 text-slate-500">{i.suggestion}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ))}
              </div>
            )}
            {sub === 'cpus' && (
              <>
                <div className="px-4 py-2 text-xs text-slate-500 border-b border-slate-100">
                  SPEC 점수 = SPEC CPU2017 결과 중 CPU 모델·칩 수가 같은 것의 4종(int·fp × rate·speed) Base 평균을 다시 평균한 값 (고객사 계산식).
                  리소스 산정 시트의 CPU Spec 칸에 씁니다.{' '}
                  {data.spec_info ? <span className="font-medium text-slate-600">기준 파일: {data.spec_info.file} ({data.spec_info.count.toLocaleString()}건)</span>
                    : <span className="font-medium text-amber-600">SPEC 결과 파일이 없습니다 — 서버에서 python3 manage.py load_spec_results 를 실행해 주세요.</span>}
                </div>
                <table className="w-full text-sm">
                  <thead className="bg-slate-50 text-slate-500 text-xs sticky top-0"><tr><th className="text-left px-4 py-2">CPU</th><th className="text-left px-4 py-2">클럭 (GHz)</th><th className="text-left px-4 py-2">코어</th><th className="text-left px-4 py-2">SPEC 점수 (칩 수별)</th></tr></thead>
                  <tbody>
                    {data.cpus.filter(c => match(c.name)).map(c => (
                      <tr key={c.id} className="border-t border-slate-50"><td className="px-4 py-2 font-medium">{c.name}</td><td className="px-4 py-2">{c.clock}</td><td className="px-4 py-2">{c.cores}</td>
                        <td className="px-4 py-2">{Object.keys(c.spec || {}).length
                          ? Object.entries(c.spec).map(([k, v]) => <span key={k} className="mr-3"><span className="text-slate-400">{k}칩</span> <b className="text-indigo-700">{v}</b></span>)
                          : <span className="text-slate-300">-</span>}</td></tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
