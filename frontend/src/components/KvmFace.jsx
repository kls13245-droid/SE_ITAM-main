// 랙 KVM 콘솔 앞면 그림 (2026-12-22 강민수)
// 1U 서랍형 KVM: 양쪽 통풍 구멍, 가운데 손잡이, 오른쪽 USB·전원 LED. 제조사 로고는 넣지 않는다.
// LED 색 = 상태 (가동 중 초록 / 사용 불가 빨강). 랙 칸 크기에 맞춰 늘어나도록 preserveAspectRatio="none".

const LED = { OPER: '#22c55e', MAINT: '#ef4444' };

export default function KvmFace({ status, className = '' }) {
  const led = LED[status] || '#94a3b8';
  const holes = (x0) => Array.from({ length: 14 }, (_, i) => (
    <g key={`${x0}-${i}`}>
      <circle cx={x0 + i * 7} cy="15" r="1.6" fill="#05070a" />
      <circle cx={x0 + 3.5 + i * 7} cy="21" r="1.6" fill="#05070a" />
      <circle cx={x0 + i * 7} cy="27" r="1.6" fill="#05070a" />
    </g>
  ));
  return (
    <svg viewBox="0 0 480 44" preserveAspectRatio="none" className={className} aria-hidden="true">
      <defs>
        <linearGradient id="kvm-body" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#3b3f47" />
          <stop offset="0.5" stopColor="#1f2228" />
          <stop offset="1" stopColor="#121418" />
        </linearGradient>
        <linearGradient id="kvm-handle" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#4b5160" />
          <stop offset="1" stopColor="#23262d" />
        </linearGradient>
      </defs>
      {/* 랙 귀 */}
      <rect x="0" y="2" width="16" height="40" rx="2" fill="#2a2d33" />
      <rect x="464" y="2" width="16" height="40" rx="2" fill="#2a2d33" />
      <circle cx="8" cy="12" r="2.6" fill="#0b0c0e" /><circle cx="8" cy="32" r="2.6" fill="#0b0c0e" />
      <circle cx="472" cy="12" r="2.6" fill="#0b0c0e" /><circle cx="472" cy="32" r="2.6" fill="#0b0c0e" />
      {/* 본체 */}
      <rect x="16" y="1" width="448" height="42" rx="3" fill="url(#kvm-body)" />
      <rect x="16" y="31" width="448" height="12" fill="#0f1114" opacity="0.85" />
      {/* 통풍 구멍 */}
      <rect x="34" y="9" width="104" height="24" rx="3" fill="#2b2f36" />
      {holes(40)}
      <rect x="342" y="9" width="104" height="24" rx="3" fill="#2b2f36" />
      {holes(348)}
      {/* 가운데 손잡이 */}
      <path d="M150 6 H330 L338 10 V24 L330 28 H150 L142 24 V10 Z" fill="url(#kvm-handle)" stroke="#5b6270" strokeWidth="0.8" />
      <rect x="168" y="11" width="144" height="9" rx="2" fill="#16181c" />
      {/* USB · LED */}
      <rect x="396" y="34" width="13" height="6" rx="1" fill="#cbd5e1" />
      <rect x="398" y="35.5" width="9" height="2" fill="#334155" />
      <circle cx="424" cy="37" r="3.4" fill={led} />
      <circle cx="424" cy="37" r="6" fill={led} opacity="0.25" />
    </svg>
  );
}
