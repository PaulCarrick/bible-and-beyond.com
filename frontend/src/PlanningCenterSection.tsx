import { useState } from 'react'
import { disconnectPlanningCenter } from './api'
import { goToPlanningCenter, planningCenterMessages } from './planningCenterLogin'
import type { AccountUser } from './types'

interface PlanningCenterSectionProps {
  user: AccountUser
  onUserChanged: (user: AccountUser) => void
  // The result a Planning Center sign-in came back with (?planning-center=...), "" for none.
  result: string
}

// "Planning Center" on the My account page (added 2026-12-05): connects the account to the member's Planning
// Center account, so Log in with Planning Center works for it, or disconnects it. Connecting sends them to Planning
// Center to sign in; the account is matched by that sign-in, never by an email address.
function PlanningCenterSection({ user, onUserChanged, result }: PlanningCenterSectionProps) {
  const [isWorking, setIsWorking] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')
  const [isDisconnected, setIsDisconnected] = useState(false)
  const shown = isDisconnected ? undefined : planningCenterMessages[result]

  async function disconnect() {
    setIsWorking(true)
    setErrorMessage('')
    try {
      onUserChanged(await disconnectPlanningCenter())
      setIsDisconnected(true)
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'It could not be disconnected.')
    } finally {
      setIsWorking(false)
    }
  }

  return (
    <section className="change-password planning-center-section" aria-labelledby="planning-center-heading">
      <h2 id="planning-center-heading">Planning Center</h2>
      {shown && (
        <p className={shown.isError ? 'error' : undefined} role={shown.isError ? 'alert' : 'status'}>
          {shown.text}
        </p>
      )}
      {user.planning_center ? (
        <>
          <p>Your account is connected to your Planning Center account, so you can use <strong>Log in with Planning Center</strong> on the log-in page.</p>
          <button type="button" className="secondary-button" disabled={isWorking} onClick={disconnect}>
            {isWorking ? 'Please wait…' : 'Disconnect Planning Center'}
          </button>
        </>
      ) : (
        <>
          <p>
            Connect your account to your church&apos;s Planning Center so you can use <strong>Log in with Planning Center</strong> instead of
            your password. You will be asked to sign in to Planning Center; this site learns only who you are there.
          </p>
          {isDisconnected && <p role="status">Disconnected. Log in with your password from now on, or connect again.</p>}
          <button type="button" className="secondary-button" onClick={() => goToPlanningCenter('connect')}>
            Connect Planning Center
          </button>
        </>
      )}
      {errorMessage && (
        <p className="error" role="alert">
          {errorMessage}
        </p>
      )}
    </section>
  )
}

export default PlanningCenterSection
