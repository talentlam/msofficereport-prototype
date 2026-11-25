// Product name and wording in one place. Colours live as CSS variables at the top of styles.css,
// so a rebrand is this file + that block (+ a logo in Logo below).
export const BRAND = {
  name: "MS Office Report",
  tagline: "Report template studio",
};

/** A neutral monogram: a slide outline with a data bar. Replace with your own logo file if you have one. */
export function Logo({ size = 26 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <rect x="1.5" y="1.5" width="29" height="29" rx="3" fill="none" stroke="currentColor" strokeWidth="2.5" />
      <rect x="8" y="17" width="4" height="8" fill="currentColor" />
      <rect x="14" y="12" width="4" height="13" fill="currentColor" />
      <rect x="20" y="8" width="4" height="17" fill="var(--header-accent, var(--accent))" />
    </svg>
  );
}
