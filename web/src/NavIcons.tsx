// Small line icons for the left navigation (24px grid, stroke = currentColor). Hand-drawn shapes except the gear,
// which is Feather's "settings" icon (MIT licence).
import type { ReactNode } from "react";

const S = ({ children, title }: { children: ReactNode; title?: string }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden={title ? undefined : true} role={title ? "img" : undefined}>
    {title && <title>{title}</title>}{children}
  </svg>
);

export const ICONS: Record<string, ReactNode> = {
  // a slide on a stand, with a small chart: the deck you start from
  template: <S><rect x="3" y="4" width="18" height="12" rx="1.5" /><path d="M12 16v4M8.5 20h7" /><path d="M7.5 13v-2M10.5 13V9M13.5 13v-3M16.5 13V8" /></S>,
  // a database: where the numbers come from
  data: <S><ellipse cx="12" cy="6" rx="7" ry="2.8" /><path d="M5 6v12c0 1.6 3.1 2.8 7 2.8s7-1.2 7-2.8V6" /><path d="M5 12c0 1.6 3.1 2.8 7 2.8s7-1.2 7-2.8" /></S>,
  // a page with a play mark: produce the deck
  render: <S><path d="M7 3h7l5 5v13H7z" /><path d="M14 3v5h5" /><path d="M10.8 11.5v6l4.6-3z" /></S>,
  // a calendar page with a tick: goes out on a day
  release: <S><rect x="4" y="5" width="16" height="15" rx="1.5" /><path d="M4 9.5h16M8.5 3v4M15.5 3v4" /><path d="M8.8 14.6l2.2 2.2 4.2-4.2" /></S>,
  // one page feeding several: kept once, used by many
  shared: <S><rect x="8.5" y="3" width="7" height="8" rx="1" /><path d="M12 11v3M5.5 17v-3h13v3" /><rect x="3.5" y="17" width="4" height="4" rx=".6" /><rect x="10" y="17" width="4" height="4" rx=".6" /><rect x="16.5" y="17" width="4" height="4" rx=".6" /><path d="M12 14v3" /></S>,
  // two overlapping pages: version A vs version B
  compare: <S><rect x="3" y="3.5" width="10.5" height="13.5" rx="1.5" /><rect x="10.5" y="7" width="10.5" height="13.5" rx="1.5" /><path d="M13.5 12.5h4.5M13.5 15.5h3" /></S>,
  // stacked tables: what every report is filled from
  store: <S><rect x="4" y="3.5" width="16" height="5" rx="1.2" /><rect x="4" y="9.8" width="16" height="5" rx="1.2" /><rect x="4" y="16" width="16" height="5" rx="1.2" /><path d="M7.2 6h.01M7.2 12.3h.01M7.2 18.5h.01" /></S>,
  // books on a shelf: saved templates and versions
  library: <S><path d="M4 4.5h4v15.5H4zM10 4.5h4v15.5h-4z" /><path d="M15.6 5.6l3.8-1 3.9 14.6-3.8 1z" /><path d="M4 8h4M10 8h4" /></S>,
  // a list with a magnifier: look up data points
  catalog: <S><path d="M4 6h11M4 10.5h7M4 15h5" /><circle cx="15.8" cy="14.8" r="3.6" /><path d="M18.4 17.4l2.8 2.8" /></S>,
  // gear (Feather "settings", MIT)
  setup: <S><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" /></S>,
  home: <S><path d="M4 11l8-6.5L20 11" /><path d="M6 9.8V19.5h12V9.8M10 19.5v-5h4v5" /></S>,
  // a person: one client
  clients: <S><circle cx="12" cy="8" r="3.6" /><path d="M5 20c.6-4 3.4-6 7-6s6.4 2 7 6" /></S>,
  // a stack of decks
  reports: <S><rect x="3.5" y="9" width="17" height="11" rx="1.5" /><path d="M5.5 6.5h13M7.5 4h9" /><path d="M8 16.5v-2.5M11 16.5V12M14 16.5v-3.5" /></S>,
  // a compass: find your way from the report to its data
  guide: <S><circle cx="12" cy="12" r="8.5" /><path d="M15.5 8.5l-2 5-5 2 2-5z" /></S>,
  sample: <S><path d="M12 3.5l1.7 4.6 4.6 1.7-4.6 1.7L12 16.1l-1.7-4.6-4.6-1.7 4.6-1.7z" /><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" /></S>,
  upload: <S><path d="M12 15.5V4M7.5 8.5L12 4l4.5 4.5" /><path d="M4.5 15v4.5h15V15" /></S>,
  code: <S><path d="M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5" /></S>,
  collapse: <S><path d="M14.5 6l-6 6 6 6" /></S>,
  expand: <S><path d="M9.5 6l6 6-6 6" /></S>,
};
