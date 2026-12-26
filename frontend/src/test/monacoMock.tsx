// Attrapp för @monaco-editor/react i tester: ett textfält med samma värde och etikett.
type Props = {
  value?: string
  onChange?: (value: string | undefined) => void
  options?: { readOnly?: boolean; ariaLabel?: string }
}

export default function Editor({ value, onChange, options }: Props) {
  return (
    <textarea
      aria-label={options?.ariaLabel}
      value={value ?? ''}
      readOnly={options?.readOnly}
      onChange={(e) => onChange?.(e.target.value)}
    />
  )
}

// Attrappen måste exportera både editorn och laddaren, som det riktiga paketet.
// oxlint-disable-next-line react/only-export-components
export const loader = { config: () => {} }
