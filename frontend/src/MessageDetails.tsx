import type { MemberMessage } from './types'

interface MessageDetailsProps {
  message: MemberMessage
  onOpenPage: (page: 'appointments' | 'tasks') => void
}

// The line under a message in the banner and on My messages: who sent it and when, or, for a notice of the member's own
// day, a link to the page that has the appointment or task.
function MessageDetails({ message, onOpenPage }: MessageDetailsProps) {
  const { page } = message
  return (
    <p className="member-message-meta">
      {page && (
        <button type="button" className="link-button" onClick={() => onOpenPage(page)}>
          {page === 'appointments' ? 'Open My appointments' : 'Open My schedule'}
        </button>
      )}
      {message.sent_by ? `From ${message.sent_by}, ` : ''}
      {message.created_at && new Date(message.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}
    </p>
  )
}

export default MessageDetails
