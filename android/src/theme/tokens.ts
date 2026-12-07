/** Design tokens from docs/UI_UX_DESIGN.md section 9 */
export const colors = {
  background: "#070B14",
  surface: "#101827",
  elevatedSurface: "#172338",
  border: "#2A3A56",
  textPrimary: "#E8F0FF",
  textSecondary: "#A5B4CC",
  textMuted: "#8394AE",
  primaryAccent: "#35C8FF",
  secondaryAccent: "#8A7FFF",
  success: "#31C48D",
  warning: "#F5B942",
  danger: "#EF6464",
  focusRing: "#35C8FF"
} as const;

export const typography = {
  /** Inter for Latin with Noto Sans Devanagari + system sans fallback for Hindi */
  fontFamilyLatin: "Inter",
  fontFamilyDevanagari: "NotoSansDevanagari-Regular",
  fontFamilyFallback: "sans-serif"
} as const;
