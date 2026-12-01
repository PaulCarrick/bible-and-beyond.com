import { useEffect, useRef, useState } from 'react'
import { fetchCurrentUser, sendTwoStepLink, twoStepStatus } from './api'
import type { TwoStepWay } from './api'
import type { AccountUser } from './types'

interface TwoStepLoginProps {
  // The ways the link can be sent (email first), and how many minutes the login waits for it.
  ways: TwoStepWay[]
  minutes: number
  onDone: (user: AccountUser) => void
  onCancel: () => void
}

// How often the waiting page asks whether the link has been confirmed.
const POLL_MILLISECONDS = 3000

// Two-step login (added 2026-12-01 at the owner's request), shown on the log-in page after a right password when
// the member turned it on (My account). First the member chooses email or text and whether to remember this
// device; then the page waits, asking the server every few seconds, and logs in by itself once the link is
// confirmed on any device. Plain containers and type="button", no form (see "Notes" in CLAUDE.md).
function TwoStepLogin({ ways, minutes, onDone, onCancel }: TwoStepLoginProps) {
  const [way, setWay] = useState<'email' | 'sms'>(ways[0]?.way ?? 'email')
  const [remember, setRemember] = useState(false)
  const [sentTo, setSentTo] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')
  const [isExpired, setIsExpired] = useState(false)
  // Kept in a ref so a new onDone from the parent does not restart the asking.
  const doneRef = useRef(onDone)
  useEffect(() => {
    doneRef.current = onDone
  }, [onDone])

  async function send() {
    if (isSending) {
      return
    }
    setErrorMessage('')
    setIsSending(true)
    try {
      setSentTo(await sendTwoStepLink(way, remember))
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'The link could not be sent. Please try again.')
    } finally {
      setIsSending(false)
    }
  }

  // While a link is out, ask whether it has been confirmed.
  useEffect(() => {
    if (!sentTo || isExpired) {
      return
    }
    let isCurrent = true
    const timer = window.setInterval(() => {
      twoStepStatus()
        .then((user) => {
          if (isCurrent && user) {
            window.clearInterval(timer)
            doneRef.current(user)
          }
        })
        .catch(async (error: Error) => {
          if (!isCurrent) {
            return
          }
          window.clearInterval(timer)
          // The link may have been opened in another tab of this browser, which then logged it in (the waiting
          // login is used up there): then go on as logged in rather than saying it expired.
          const user = await fetchCurrentUser().catch(() => null)
          if (user) {
            doneRef.current(user)
            return
          }
          setIsExpired(true)
          setErrorMessage(error.message)
        })
    }, POLL_MILLISECONDS)
    return () => {
      isCurrent = false
      window.clearInterval(timer)
    }
  }, [sentTo, isExpired])

  if (isExpired) {
    return (
      <div className="two-step">
        <p className="error" role="alert">
          {errorMessage}
        </p>
        <div className="note-actions">
          <button type="button" className="primary-button" onClick={onCancel}>
            Log in again
          </button>
        </div>
      </div>
    )
  }

  if (sentTo) {
    return (
      <div className="two-step" aria-live="polite">
        <p role="status">
          We sent a link {way === 'email' ? 'by email' : 'by text message'} to <strong>{sentTo}</strong>. Open it on any
          device and press <strong>Yes, log me in</strong>. This page will carry on by itself.
        </p>
        <p className="account-note">The link works for {minutes} minutes.</p>
        {errorMessage && (
          <p className="error" role="alert">
            {errorMessage}
          </p>
        )}
        <div className="note-actions">
          <button type="button" className="secondary-button" onClick={() => void send()} disabled={isSending}>
            {isSending ? 'Sending…' : 'Send it again'}
          </button>
          {ways.length > 1 && (
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setSentTo('')
                setErrorMessage('')
              }}
            >
              Send it another way
            </button>
          )}
          <button type="button" className="secondary-button" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="two-step">
      <fieldset className="two-step-ways">
        <legend>Where should we send your login link?</legend>
        {ways.map((choice) => (
          <label key={choice.way} className="contact-checkbox">
            <input type="radio" name="two-step-way" checked={way === choice.way} onChange={() => setWay(choice.way)} />
            {choice.way === 'email' ? 'Email' : 'Text message'} to {choice.to}
          </label>
        ))}
      </fieldset>
      <label className="contact-checkbox">
        <input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} />
        Remember this device
      </label>
      <p className="account-note">
        Then this device will not ask for a link again for a year. Do not tick it on a shared or public computer.
      </p>
      {errorMessage && (
        <p className="error" role="alert">
          {errorMessage}
        </p>
      )}
      <div className="note-actions">
        <button type="button" className="primary-button" onClick={() => void send()} disabled={isSending}>
          {isSending ? 'Sending…' : 'Send the link'}
        </button>
        <button type="button" className="secondary-button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

export default TwoStepLogin
