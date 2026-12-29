import { useEffect, useRef, useState } from 'react'
import type { FocusEvent, PointerEvent } from 'react'
import { headShotAddress } from './api'
import type { AccountUser } from './types'

interface AccountMenuProps {
  // Who is logged in (nobody, unless they chose to).
  user: AccountUser | null
  // False while "Login required" is on: only an administrator sets up accounts then (Site users).
  canSetUpAccount: boolean
  onShowAccount: () => void
  onShowNotes: () => void
  onShowLists: () => void
  onShowCards: () => void
  // My forms (MyFormsPage.tsx): shown only when the member has forms to fill in or has sent some (hasForms).
  onShowForms: () => void
  hasForms: boolean
  onShowTasks: () => void
  // My groups/teams (MyGroupsPage.tsx): shown only to someone in a group or team, or who leads one.
  onShowMyGroups: () => void
  // Team songs (TeamSongsPage.tsx): shown only to a member of a team allowed to view songs (user.can_view_songs).
  onShowTeamSongs: () => void
  onShowAppointments: () => void
  // My messages (MyMessagesPage.tsx): the administrators' messages to this member.
  onShowMessages: () => void
  onLogIn: () => void
  onSetUpAccount: () => void
  onLogOut: () => void
}

// How long the menu stays open after the mouse leaves it, so moving from the icon to an entry does not close it.
const CLOSE_DELAY_MILLISECONDS = 300

// The outline of a head and shoulders in a circle: the account icon when the member has no picture (or nobody is
// logged in).
export function PersonOutline() {
  return (
    <svg className="account-person" viewBox="0 0 40 40" aria-hidden="true" focusable="false">
      <circle cx="20" cy="20" r="18.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <circle cx="20" cy="15" r="6" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M8.5 32.5c1.8-6 6.3-9 11.5-9s9.7 3 11.5 9" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  )
}

// The member's address, else their phone, else their username (an account may have only that).
function loginName(user: AccountUser): string {
  return user.email || user.phone || user.username || ''
}

// The name a menu shows for the member: their name, else what they log in with.
function displayName(user: AccountUser): string {
  const name = [user.first_name, user.last_name].filter(Boolean).join(' ')
  return name || loginName(user)
}

// The account icon at the far top right (added 2026-11-23 at the owner's request, in place of the row of links): the
// member's head shot, or the outline of a head and shoulders. Hovering over it with a mouse, or clicking it, opens a
// menu: Account settings, My notes, My lists, My cards, My appointments, My forms (for a member connected to Planning Center
// with forms), My schedule (only for a member of a group), My groups/teams (only for
// someone in a group or team, or who leads one), Team songs (only for a member of a team
// allowed to view songs) and Log out, or Log in and Set up account for a visitor. Escape, a click
// elsewhere or choosing an entry closes it.
function AccountMenu({ user, canSetUpAccount, onShowAccount, onShowNotes, onShowLists, onShowCards, onShowForms, hasForms, onShowTasks, onShowMyGroups, onShowTeamSongs, onShowAppointments, onShowMessages, onLogIn, onSetUpAccount, onLogOut }: AccountMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  // The picture address that would not load (then the outline shows instead).
  const [failedPicture, setFailedPicture] = useState<string | null>(null)
  const wrapperRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const closeTimer = useRef<number | undefined>(undefined)
  const picture = user?.head_shot && user.head_shot !== failedPicture ? headShotAddress(user.head_shot) : null

  useEffect(() => {
    if (!isOpen) {
      return
    }
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
        buttonRef.current?.focus()
      }
    }
    document.addEventListener('mousedown', closeOnOutsideClick)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      document.removeEventListener('mousedown', closeOnOutsideClick)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [isOpen])

  useEffect(() => () => window.clearTimeout(closeTimer.current), [])

  // Hovering opens it only for a mouse: on a phone the tap is the click, which toggles it.
  const openOnHover = (event: PointerEvent) => {
    if (event.pointerType !== 'mouse') {
      return
    }
    window.clearTimeout(closeTimer.current)
    setIsOpen(true)
  }
  const closeAfterHover = (event: PointerEvent) => {
    if (event.pointerType !== 'mouse') {
      return
    }
    window.clearTimeout(closeTimer.current)
    closeTimer.current = window.setTimeout(() => {
      // Not while the keyboard is in the menu.
      if (!wrapperRef.current?.contains(document.activeElement) || document.activeElement === buttonRef.current) {
        setIsOpen(false)
      }
    }, CLOSE_DELAY_MILLISECONDS)
  }
  // Tabbing out of the menu closes it. (A blur with nowhere new to go is a click, which Safari does not focus;
  // a click outside is handled above.)
  const closeWhenFocusLeaves = (event: FocusEvent) => {
    const next = event.relatedTarget as Node | null
    if (next && !wrapperRef.current?.contains(next)) {
      setIsOpen(false)
    }
  }
  const choose = (action: () => void) => () => {
    window.clearTimeout(closeTimer.current)
    setIsOpen(false)
    action()
  }

  const label = user ? `Account menu for ${displayName(user)}` : 'Account menu: log in or set up an account'
  return (
    <div
      ref={wrapperRef}
      className={`account-menu${isOpen ? ' is-open' : ''}`}
      onPointerEnter={openOnHover}
      onPointerLeave={closeAfterHover}
      onBlur={closeWhenFocusLeaves}
    >
      <button
        ref={buttonRef}
        type="button"
        className={`account-menu-button${picture ? ' has-picture' : ''}`}
        aria-label={label}
        aria-expanded={isOpen}
        aria-controls="account-menu-list"
        onClick={() => setIsOpen(!isOpen)}
      >
        {picture ? <img src={picture} alt="" onError={() => setFailedPicture(user?.head_shot ?? null)} /> : <PersonOutline />}
      </button>
      {isOpen && (
        <div id="account-menu-list" className="account-menu-list">
          {user && (
            <div className="account-menu-who">
              <strong>{displayName(user)}</strong>
              {loginName(user) && displayName(user) !== loginName(user) && (
                <span>{loginName(user)}</span>
              )}
            </div>
          )}
          <ul>
            {user ? (
              <>
                <li>
                  <button type="button" onClick={choose(onShowAccount)}>Account settings</button>
                </li>
                <li>
                  <button type="button" onClick={choose(onShowMessages)}>My messages</button>
                </li>
                <li>
                  <button type="button" onClick={choose(onShowNotes)}>My notes</button>
                </li>
                <li>
                  <button type="button" onClick={choose(onShowLists)}>My lists</button>
                </li>
                <li>
                  <button type="button" onClick={choose(onShowCards)}>My cards</button>
                </li>
                <li>
                  <button type="button" onClick={choose(onShowAppointments)}>My appointments</button>
                </li>
                {hasForms && (
                  <li>
                    <button type="button" onClick={choose(onShowForms)}>My forms</button>
                  </li>
                )}
                {(user.in_a_group || user.planning_center) && (
                  <li>
                    <button type="button" onClick={choose(onShowTasks)}>My schedule</button>
                  </li>
                )}
                {(user.in_a_group || user.leads_a_group) && (
                  <li>
                    <button type="button" onClick={choose(onShowMyGroups)}>My groups/teams</button>
                  </li>
                )}
                {user.can_view_songs && (
                  <li>
                    <button type="button" onClick={choose(onShowTeamSongs)}>Team songs</button>
                  </li>
                )}
                <li className="account-menu-separated">
                  <button type="button" onClick={choose(onLogOut)}>Log out</button>
                </li>
              </>
            ) : (
              <>
                <li>
                  <button type="button" onClick={choose(onLogIn)}>Log in</button>
                </li>
                {canSetUpAccount && (
                  <li>
                    <button type="button" onClick={choose(onSetUpAccount)}>Set up account</button>
                  </li>
                )}
              </>
            )}
          </ul>
        </div>
      )}
    </div>
  )
}

export default AccountMenu
