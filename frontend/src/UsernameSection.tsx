import { useState } from 'react'
import type { KeyboardEvent } from 'react'
import { setUsername } from './api'
import type { AccountUser } from './types'

interface UsernameSectionProps {
  user: AccountUser
  onUserChanged: (user: AccountUser) => void
}

// "Username" on My account (added 2026-12-01 at the owner's request): optional; once saved, the member may log in
// with it instead of their email address or phone number (which still work). A plain container with a
// type="button" Save, not a form (see "Notes" in CLAUDE.md); Enter in the box saves.
function UsernameSection({ user, onUserChanged }: UsernameSectionProps) {
  const [username, setUsernameText] = useState(user.username ?? '')
  const [isSaving, setIsSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')

  async function save() {
    if (isSaving) {
      return
    }
    setMessage('')
    setErrorMessage('')
    setIsSaving(true)
    try {
      const saved = await setUsername(username)
      onUserChanged(saved)
      setUsernameText(saved.username ?? '')
      setMessage(saved.username ? `Saved. You can log in with “${saved.username}”.` : 'Your username was removed.')
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'The username could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  function saveOnEnter(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter') {
      event.preventDefault()
      void save()
    }
  }

  return (
    <section className="username-setting" aria-labelledby="username-heading">
      <h2 id="username-heading">Username</h2>
      <div className="contact-form">
        <label className="contact-field">
          Username (optional)
          <input
            type="text"
            value={username}
            maxLength={30}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            onChange={(event) => setUsernameText(event.target.value)}
            onKeyDown={saveOnEnter}
          />
          <small>
            If you choose one, you can log in with it instead of your email address or phone number (they still work
            too). 3 to 30 letters, digits, dots, hyphens or underscores, with at least one letter. Leave it empty for
            none.
          </small>
        </label>
        {errorMessage && (
          <p className="error" role="alert">
            {errorMessage}
          </p>
        )}
        {message && <p role="status">{message}</p>}
        <div className="note-actions">
          <button
            type="button"
            className="primary-button"
            onClick={() => void save()}
            disabled={isSaving || username.trim() === (user.username ?? '')}
          >
            {isSaving ? 'Saving…' : 'Save username'}
          </button>
        </div>
      </div>
    </section>
  )
}

export default UsernameSection
