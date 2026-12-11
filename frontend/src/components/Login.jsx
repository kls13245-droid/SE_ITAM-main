import { useEffect, useState } from 'react';
import { User as UserIcon, Lock, AlertTriangle, ArrowRight, Eye, EyeOff, Info } from 'lucide-react';

/*
 * 로그인 화면 (2026-12-11 새 디자인: 밝은 화면, 가운데 카드 하나 — 로고 + 입력)
 *  - 아이디 저장: 이 브라우저에만 아이디를 기억 (localStorage, 비밀번호는 저장하지 않음)
 *  - 비밀번호 보기 버튼, 비밀번호 초기화 문의 안내
 */
const SAVED_KEY = 'itam-saved-username';
const readSaved = () => { try { return localStorage.getItem(SAVED_KEY) || ''; } catch { return ''; } };

const inputCls = 'w-full bg-slate-50 hover:bg-slate-100/70 focus:bg-white border border-slate-200 focus:border-blue-500 text-slate-900 text-[15px] rounded-2xl py-3.5 pl-12 pr-12 outline-none focus:ring-4 focus:ring-blue-500/10 transition-all placeholder-slate-400';

export default function Login({ loginForm, setLoginForm, loginError, onSubmit }) {
  const [remember, setRemember] = useState(() => !!readSaved());
  const [showPw, setShowPw] = useState(false);
  const [resetInfo, setResetInfo] = useState(false);

  // 저장해 둔 아이디를 처음 한 번 채움
  useEffect(() => {
    const saved = readSaved();
    if (saved) setLoginForm(f => (f.username ? f : { ...f, username: saved }));
  }, [setLoginForm]);

  const submit = (e) => {
    try {
      if (remember && loginForm.username.trim()) localStorage.setItem(SAVED_KEY, loginForm.username.trim());
      else localStorage.removeItem(SAVED_KEY);
    } catch { /* 저장소를 못 쓰는 브라우저는 무시 */ }
    onSubmit(e);
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4 sm:p-8 font-sans">
      <div className="w-full max-w-[520px] bg-white rounded-3xl border border-slate-200/80 shadow-[0_20px_60px_-20px_rgba(15,23,42,0.18)]">
        <div className="p-8 sm:p-12 flex flex-col">
          {/* 회사 로고(mirero) 아래 MiSM을 검정으로 넣은 그림 (흰 카드 위라 바탕 없이). 어두운 바탕용은 mirero-mism-logo.png */}
          <img src={`${import.meta.env.BASE_URL}mirero-mism-logo-dark.png`} alt="mirero MiSM" className="mb-8 h-14 w-auto self-start" />
          <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight text-slate-900">시스템 로그인</h1>
          <p className="text-[15px] text-slate-500 mt-2">사내 인프라 자산 및 유지보수 통합 포털에 접속합니다.</p>

          <form onSubmit={submit} className="mt-9 space-y-6">
            <div>
              <label htmlFor="login-username" className="block text-sm font-bold text-slate-700 mb-2">사번 또는 아이디 <span className="text-slate-400 font-semibold">(USERNAME)</span></label>
              <div className="relative">
                <UserIcon size={19} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
                <input id="login-username" type="text" autoComplete="username" autoFocus={!loginForm.username}
                  value={loginForm.username} onChange={e => setLoginForm({ ...loginForm, username: e.target.value })}
                  className={inputCls} placeholder="아이디를 입력하세요" required />
              </div>
            </div>
            <div>
              <label htmlFor="login-password" className="block text-sm font-bold text-slate-700 mb-2">비밀번호 <span className="text-slate-400 font-semibold">(PASSWORD)</span></label>
              <div className="relative">
                <Lock size={19} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
                <input id="login-password" type={showPw ? 'text' : 'password'} autoComplete="current-password" autoFocus={!!loginForm.username}
                  value={loginForm.password} onChange={e => setLoginForm({ ...loginForm, password: e.target.value })}
                  className={inputCls} placeholder="비밀번호를 입력하세요" required />
                <button type="button" onClick={() => setShowPw(v => !v)} aria-label={showPw ? '비밀번호 숨기기' : '비밀번호 보기'} title={showPw ? '비밀번호 숨기기' : '비밀번호 보기'}
                  className="absolute right-2 top-1/2 -translate-y-1/2 p-2.5 rounded-xl text-slate-400 hover:text-slate-700 hover:bg-slate-100">
                  {showPw ? <EyeOff size={19} /> : <Eye size={19} />}
                </button>
              </div>
            </div>

            <div className="flex items-center justify-between gap-3 text-sm">
              <label className="inline-flex items-center gap-2.5 text-slate-600 cursor-pointer select-none">
                <input type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)}
                  className="w-[18px] h-[18px] rounded accent-blue-600 cursor-pointer" />
                아이디 저장
              </label>
              <button type="button" onClick={() => setResetInfo(v => !v)} aria-expanded={resetInfo}
                className="text-slate-500 hover:text-slate-900 font-medium">비밀번호 초기화 문의</button>
            </div>
            {resetInfo && (
              <div className="flex items-start gap-2 text-sm text-slate-600 bg-slate-50 border border-slate-200 rounded-2xl px-4 py-3">
                <Info size={16} className="mt-0.5 shrink-0 text-blue-500" />
                비밀번호는 ITAM 관리자에게 초기화를 요청해 주세요. 관리자가 새 비밀번호를 정해 알려 드립니다.
              </div>
            )}

            {loginError && (
              <div role="alert" className="flex items-center gap-2 text-sm font-semibold text-rose-700 bg-rose-50 border border-rose-200 rounded-2xl px-4 py-3">
                <AlertTriangle size={16} className="shrink-0" />{loginError}
              </div>
            )}

            <button type="submit"
              className="w-full bg-blue-600 hover:bg-blue-700 active:scale-[0.99] text-white font-bold text-base py-4 rounded-2xl shadow-[0_8px_20px_-6px_rgba(37,99,235,0.55)] flex items-center justify-center gap-2 transition-all">
              로그인 <ArrowRight size={18} />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
