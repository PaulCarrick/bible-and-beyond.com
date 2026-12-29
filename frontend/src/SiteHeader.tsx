import AccountMenu from './AccountMenu'
import type { AccountUser } from './types'

const DEFAULT_TAGLINE = 'Read, search and study the Bible'

interface SiteHeaderProps {
  // The name of the site, as the administrator has set it.
  title: string
  // The words under the name: a site address's own (Site addresses in the admin), else the site's own words.
  tagline?: string | null
  // The emblem beside the name: the site's own (/logo-icon.svg) or one uploaded on the Site settings screen;
  // null while the settings are loading (its place is kept empty, so a replaced emblem never flashes the old one).
  iconAddress: string | null
  // On a phone the sidebar is a menu that the button opens and closes.
  isMenuOpen: boolean
  onToggleMenu: () => void
  onGoHome: () => void
  // Who is logged in (nobody, unless they chose to).
  user: AccountUser | null
  onSetUpAccount: () => void
  // False while "Login required" is on: only an administrator sets up accounts then (Site users).
  canSetUpAccount?: boolean
  onShowNotes: () => void
  onShowLists: () => void
  onShowCards: () => void
  onShowForms: () => void
  hasForms: boolean
  onShowTeamSongs: () => void
  onShowTasks: () => void
  onShowMyGroups: () => void
  onShowAppointments: () => void
  onShowMessages: () => void
  // The My account page (Account settings in the menu).
  onShowAccount: () => void
  onLogIn: () => void
  onLogOut: () => void
}

// The top of every page: the emblem and the name of the site, on a phone the button for the menu, and at the far
// right the account icon with its menu (AccountMenu.tsx; it replaced the row of account links on 2026-11-23).
function SiteHeader({ title, tagline, iconAddress, isMenuOpen, onToggleMenu, onGoHome, user, onSetUpAccount, canSetUpAccount = true, onShowNotes, onShowLists, onShowCards, onShowForms, hasForms, onShowTeamSongs, onShowTasks, onShowMyGroups, onShowAppointments, onShowMessages, onShowAccount, onLogIn, onLogOut }: SiteHeaderProps) {
  return (
    <header className="site-header">
      <button
        type="button"
        className="menu-button"
        aria-expanded={isMenuOpen}
        aria-controls="side-navigation"
        onClick={onToggleMenu}
      >
        <span aria-hidden="true">{isMenuOpen ? '✕' : '☰'}</span>
        <span className="visually-hidden">{isMenuOpen ? 'Close the menu' : 'Open the menu'}</span>
      </button>
      <button type="button" className="site-title" onClick={onGoHome}>
        {iconAddress === '/logo-icon.svg' ? (
          <img className="site-icon" src={iconAddress} alt="" width="44" height="44" />
        ) : iconAddress ? (
          // An uploaded emblem keeps its own size: no width or height here (see .site-icon.is-uploaded).
          <img className="site-icon is-uploaded" src={iconAddress} alt="" />
        ) : (
          <span className="site-icon" aria-hidden="true" />
        )}
        <span className="site-name">{title}</span>
      </button>
      <span className="site-tagline">{tagline || DEFAULT_TAGLINE}</span>
      <AccountMenu
        user={user}
        canSetUpAccount={canSetUpAccount}
        onShowAccount={onShowAccount}
        onShowNotes={onShowNotes}
        onShowLists={onShowLists}
        onShowCards={onShowCards}
        onShowForms={onShowForms}
        hasForms={hasForms}
        onShowTeamSongs={onShowTeamSongs}
        onShowTasks={onShowTasks}
        onShowMyGroups={onShowMyGroups}
        onShowAppointments={onShowAppointments}
        onShowMessages={onShowMessages}
        onLogIn={onLogIn}
        onSetUpAccount={onSetUpAccount}
        onLogOut={onLogOut}
      />
    </header>
  )
}

export default SiteHeader
