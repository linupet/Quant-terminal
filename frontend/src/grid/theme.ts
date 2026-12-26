import { themeBalham } from 'ag-grid-community'

/** AG Grid i terminalens färger. Typsnittet är terminalens egna, inget hämtas från Google. */
export const gridTheme = themeBalham.withParams({
  backgroundColor: 'var(--bg-panel)',
  foregroundColor: 'var(--text)',
  headerBackgroundColor: 'var(--bg)',
  headerTextColor: 'var(--text-muted)',
  oddRowBackgroundColor: 'var(--bg-panel)',
  rowHoverColor: 'var(--bg-hover)',
  selectedRowBackgroundColor: 'var(--bg-selected)',
  borderColor: 'var(--line)',
  accentColor: 'var(--amber)',
  fontFamily: 'var(--font-mono)',
  headerFontFamily: 'var(--font-mono)',
  fontSize: 11,
  headerFontSize: 11,
  rowHeight: 20,
  headerHeight: 22,
  spacing: 3,
  wrapperBorder: false,
  wrapperBorderRadius: 0,
  browserColorScheme: 'dark',
})
