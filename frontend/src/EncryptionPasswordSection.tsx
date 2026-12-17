import { useState } from 'react'
import type { KeyboardEvent } from 'react'
import { setEncryptionPassword } from './api'
import type { AccountUser } from './types'

// "Encryption password" on My account (added 2026-12-17 at the owner's request). When an administrator chooses this
// account to be emailed about a form sent in (Forms, on the admin site), the filled-in PDF is attached encrypted
// with this password (form_submission_emails.py), so nothing secret travels with the email; without one the email
// only says a form came in. Shown to accounts chosen for some form, and to any that has one set (to change or
// remove it). Like the other password boxes: hidden, with Show, and typed twice. A plain container with
// type="button" Save, not a form (see "Notes" in CLAUDE.md). The server never sends the password back.
interface EncryptionPasswordSectionProps {
  user: AccountUser
  onUserChanged: (user: AccountUser) => void
}

function EncryptionPasswordSection({ user, onUserChanged }: EncryptionPasswordSectionProps) {
  const [password, setPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [isShown, setIsShown] = useState(false)
  const [isSaving, setIsSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const isSet = Boolean(user.encryption_password_set)

  async function save(remove = false) {
    if (isSaving) {
      return
    }
    setMessage('')
    setErrorMessage('')
    if (!remove && !password) {
      setErrorMessage('Please type the encryption password twice.')
      return
    }
    setIsSaving(true)
    try {
      const saved = remove ? await setEncryptionPassword('', '') : await setEncryptionPassword(password, passwordConfirmation)
      setPassword('')
      setPasswordConfirmation('')
      setIsShown(false)
      onUserChanged(saved)
      setMessage(remove
        ? 'Your encryption password was removed. Form emails will come without the PDF until you set one again.'
        : 'Your encryption password was saved. The PDFs of forms emailed to you from now on open with it.')
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'The encryption password could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  function clear() {
    setPassword('')
    setPasswordConfirmation('')
    setIsShown(false)
    setMessage('')
    setErrorMessage('')
  }

  function saveOnEnter(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter') {
      event.preventDefault()
      void save()
    }
  }

  const inputType = isShown ? 'text' : 'password'
  return (
    <section className="change-password" aria-labelledby="encryption-password-heading">
      <h2 id="encryption-password-heading">Encryption password</h2>
      <p>
        {user.receives_forms
          ? 'You are emailed when certain forms are sent in. '
          : ''}
        The filled-in form is attached to those emails as a PDF encrypted with this password, and opens only with it.
        Choose one that is not the password you log in with, and keep it to yourself: the site never sends it to
        anyone. {isSet ? 'A password is set; type a new one to change it.' : 'None is set yet, so the emails come without the PDF.'}
      </p>
      <div className="contact-form">
        <label className="contact-field">
          Encryption password (at least 8 characters)
          <span className="password-with-show">
            <input
              type={inputType}
              value={password}
              maxLength={128}
              autoComplete="new-password"
              onChange={(event) => setPassword(event.target.value)}
              onKeyDown={saveOnEnter}
            />
            <button
              type="button"
              className="secondary-button small-button"
              aria-pressed={isShown}
              onClick={() => setIsShown((shown) => !shown)}
            >
              {isShown ? 'Hide' : 'Show'}
            </button>
          </span>
        </label>
        <label className="contact-field">
          Encryption password again
          <input
            type={inputType}
            value={passwordConfirmation}
            maxLength={128}
            autoComplete="new-password"
            onChange={(event) => setPasswordConfirmation(event.target.value)}
            onKeyDown={saveOnEnter}
          />
        </label>
        {errorMessage && (
          <p className="error" role="alert">
            {errorMessage}
          </p>
        )}
        {message && <p role="status">{message}</p>}
        <div className="note-actions">
          <button type="button" className="primary-button" disabled={isSaving} onClick={() => void save()}>
            {isSaving ? 'Saving…' : isSet ? 'Change the encryption password' : 'Save the encryption password'}
          </button>
          <button type="button" className="secondary-button" disabled={isSaving} onClick={clear}>
            Cancel
          </button>
          {isSet && (
            <button type="button" className="secondary-button" disabled={isSaving} onClick={() => void save(true)}>
              Remove it
            </button>
          )}
        </div>
      </div>
    </section>
  )
}

export default EncryptionPasswordSection
