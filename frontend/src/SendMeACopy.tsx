import { useContext } from 'react'
import { AccountContext } from './AccountContext'

interface SendMeACopyProps {
  isTicked: boolean
  onChange: (isTicked: boolean) => void
}

// "Send me a copy" (the owner's request, 2026-12-22), on every form that sends an email: unticked to start. The copy
// goes to the member's own confirmed address, so it is offered only to a member who has one. Leave it out where the
// member leads the group the email goes to: the leader gets a copy already.
function SendMeACopy({ isTicked, onChange }: SendMeACopyProps) {
  const { user } = useContext(AccountContext)
  if (!user?.email || !user.email_verified) {
    return null
  }
  return (
    <label className="inline-label send-me-a-copy">
      <input type="checkbox" checked={isTicked} onChange={(event) => onChange(event.target.checked)} />
      Send me a copy
    </label>
  )
}

export default SendMeACopy
