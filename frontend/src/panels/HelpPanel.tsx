import { COMMANDS } from '../command/commands'

const SHORTCUTS: [string, string][] = [
  ['/  eller  Ctrl+K', 'Gå till kommandofältet'],
  ['Enter', 'Utför kommandot eller valt förslag'],
  ['Tab', 'Fyll i förslaget'],
  ['↑ ↓', 'Förslag, eller tidigare kommandon när inga förslag visas'],
  ['Esc', 'Stäng förslagen, sedan töm och lämna fältet'],
]

/** Alla kommandon och kortkommandon. */
export function HelpPanel() {
  return (
    <div className="help">
      <h2 className="panel-heading">Kommandon</h2>
      <table className="help-table">
        <tbody>
          {COMMANDS.map((c) => (
            <tr key={c.syntax}>
              <td className="amber">{c.syntax}</td>
              <td>{c.description}</td>
              <td className="muted">{c.example}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h2 className="panel-heading">Kortkommandon</h2>
      <table className="help-table">
        <tbody>
          {SHORTCUTS.map(([keys, what]) => (
            <tr key={keys}>
              <td className="amber">{keys}</td>
              <td>{what}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h2 className="panel-heading">Validering</h2>
      <p>
        Innan en strategi används: pröva den med <span className="amber">WF</span> (walk-forward),
        se hur säker Sharpe är i <span className="amber">REPORT</span>, jämför motorerna i
        körningen, och titta på den avskilda testperioden en enda gång. Arbetsgången och hur
        siffrorna tolkas står i <span className="amber">docs/validering.md</span> i repot.
      </p>
      <h2 className="panel-heading">Tredjepartsprogramvara</h2>
      <p className="muted">
        Graferna använder TradingView Lightweight Charts™, Copyright © TradingView, Inc.,{' '}
        <a className="amber" href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
          tradingview.com
        </a>{' '}
        (Apache-2.0). Övriga licenser finns i KOSTNAD.md i repot.
      </p>
      <p className="muted">
        Gemener och versaler tolkas lika. GO kan utelämnas för en känd ticker:{' '}
        <span className="amber">NVDA</span> räcker.
      </p>
    </div>
  )
}
