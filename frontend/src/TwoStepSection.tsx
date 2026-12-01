import { useState } from 'react'
import { setTwoStep } from './api'
import type { AccountUser } from './types'

interface TwoStepSectionProps {
  user: AccountUser
  onUserChanged: (user: AccountUser) => void
}

// The "Two-step login" checkbox on My account (added 2026-12-01). Off to start, saved as soon as it is
// ticked or unticked. The owner's rule: this checkbox is the only place two-step login is mentioned; nothing
// else on the site suggests or reminds anyone to turn it on.
function TwoStepSection({ user, onUserChanged }: TwoStepSectionProps) {
  const [isSaving, setIsSaving] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')

  async function change(enabled: boolean) {
    setErrorMessage('')
    setIsSaving(true)
    try {
      onUserChanged(await setTwoStep(enabled))
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'The change could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <section className="two-step-setting" aria-labelledby="two-step-heading">
      <h2 id="two-step-heading">Two-step login</h2>
      <label className="contact-checkbox">
        <input
          type="checkbox"
          checked={user.two_step === true}
          disabled={isSaving}
          onChange={(event) => void change(event.target.checked)}
        />
        Send me a link to finish logging in, after my password
      </label>
      <p className="account-note">
        You choose email or a text message each time, and can have a device remembered so it does not ask again.
      </p>
      {errorMessage && (
        <p className="error" role="alert">
          {errorMessage}
        </p>
      )}
    </section>
  )
}

export default TwoStepSection
