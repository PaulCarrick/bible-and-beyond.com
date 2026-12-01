import { useState } from 'react'
import { confirmTwoStep } from './api'

interface TwoStepConfirmPageProps {
  token: string
}

// The page a two-step login link opens (?two-step=TOKEN; 2026-12-01). It confirms only when the button is
// pressed, so a mail program that opens links to check them confirms nothing. It logs in the browser where the
// password was typed (which is waiting and asking), not this one, so the link works when opened on a phone.
function TwoStepConfirmPage({ token }: TwoStepConfirmPageProps) {
  const [isDone, setIsDone] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')

  async function confirm() {
    if (isSending) {
      return
    }
    setErrorMessage('')
    setIsSending(true)
    try {
      await confirmTwoStep(token)
      setIsDone(true)
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Something went wrong. Please try again.')
    } finally {
      setIsSending(false)
    }
  }

  return (
    <div className="account-page">
      <h1>Finish logging in</h1>
      {isDone ? (
        <p className="contact-sent" role="status">
          Done. You are logged in on the device where you typed your password; go back to it. You can close this page.
        </p>
      ) : (
        <>
          <p>Did you just type your password to log in? If so, press the button and you will be logged in there.</p>
          <p className="account-note">If it was not you, do not press it: someone may know your password, so please change it.</p>
          {errorMessage && (
            <p className="error" role="alert">
              {errorMessage}
            </p>
          )}
          <div className="note-actions">
            <button type="button" className="primary-button" onClick={() => void confirm()} disabled={isSending}>
              {isSending ? 'Please wait…' : 'Yes, log me in'}
            </button>
          </div>
        </>
      )}
    </div>
  )
}

export default TwoStepConfirmPage
