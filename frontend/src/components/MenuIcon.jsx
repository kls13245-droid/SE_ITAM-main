import { locate, TONES } from './navConfig';

/*
 * 화면 제목 아이콘 = 메뉴 아이콘 (2026-12-16): 메뉴(navConfig)의 탭 → 하위 메뉴 → 상단 메뉴 아이콘을 차례로 찾아 같은 그림·색으로.
 * 메뉴 아이콘을 바꾸면 화면 제목 아이콘도 같이 바뀐다.
 */
export default function MenuIcon({ view, size = 22, className = '' }) {
  const { top, sub, tab } = locate(view);
  const Icon = tab?.icon || sub?.icon || top?.icon;
  if (!Icon) return null;
  const color = (TONES[sub?.tone] || [null, '#64748b'])[1];
  return <Icon size={size} strokeWidth={2.1} className={className} style={{ color }} aria-hidden="true" />;
}
