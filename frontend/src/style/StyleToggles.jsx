/**
 * StyleToggles — bascule Lumière / classique, et clair / sombre en Lumière.
 *
 * Présent dans l'en-tête, sur l'écran de connexion et dans le guide. Rien n'est
 * rechargé : les deux styles habillent le même DOM, la saisie est conservée.
 *
 * @param {object} props
 * @param {string} [props.className] Classe du groupe, pour le placer.
 */
import { Moon, PanelTop, Rows3, Sun } from 'lucide-react'
import { setStyle, setTheme, useStyle, useTheme } from './style'

const BUTTON = 'style-toggle p-1.5 rounded-lg text-muted hover:bg-gray-100 hover:text-gray-900 transition-colors flex-none'

export default function StyleToggles({ className = '' }) {
  const lumiere = useStyle() === 'lumiere'
  const dark = useTheme() === 'dark'
  const styleLabel = lumiere ? 'Passer au style classique' : 'Passer au style Lumière'
  const themeLabel = dark ? 'Passer au thème clair' : 'Passer au thème sombre'
  const StyleIcon = lumiere ? Rows3 : PanelTop
  const ThemeIcon = dark ? Sun : Moon

  return (
    <div className={`flex items-center flex-none ${className}`}>
      {lumiere && (
        <button type="button" className={BUTTON} title={themeLabel} aria-label={themeLabel}
          data-theme-toggle onClick={() => setTheme(dark ? 'light' : 'dark')}>
          <ThemeIcon className="w-4 h-4" aria-hidden="true" />
        </button>
      )}
      <button type="button" className={BUTTON} title={styleLabel} aria-label={styleLabel}
        data-style-toggle onClick={() => setStyle(lumiere ? 'classique' : 'lumiere')}>
        <StyleIcon className="w-4 h-4" aria-hidden="true" />
      </button>
    </div>
  )
}
