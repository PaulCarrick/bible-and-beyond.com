import { useState } from 'react'
import { confirmTwoStep, fetchCurrentUser } from './api'
import { withSiteBrand } from './siteBrand'

interface TwoStepConfirmPageProps {
  token: string
}

// After "Yes, log me in": how often, and how many times, to look for the login before going to the welcome page.
const LOOK_MILLISECONDS = 1000
const MOST_LOOKS = 6

// Goes to the welcome page once this browser is logged in (it is, when the link was opened in the same browser
// as the waiting page, which logs in within a few seconds), or after a few seconds whatever happens (another
// device: the welcome page then shows it logged out, and the waiting page is logged in). Added 2026-12-01 at the
// owner's request.
async function goToWelcomePage() {
  for (let look = 0; look < MOST_LOOKS; look += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, LOOK_MILLISECONDS))
    try {
      if (await fetchCurrentUser()) {
        break
      }
    } catch {
      // Look again.
    }
  }
  window.location.assign(withSiteBrand('/'))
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
      const user = await confirmTwoStep(token)
      setIsDone(true)
      if (user) {
        window.location.assign(withSiteBrand('/'))
      } else {
        void goToWelcomePage()
      }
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
          Done. You are logged in. Taking you to the welcome page…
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
