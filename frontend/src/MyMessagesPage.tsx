import { useEffect, useState } from 'react'
import { fetchMessages } from './api'
import MessageVideo from './MessageVideo'
import type { MemberMessage } from './types'

const LEVEL_NAMES = { notification: 'Notification', warning: 'Warning', important: 'Important' }

// My messages (added 2026-12-03): every message the administrators sent this member, newest first, each coloured by
// its level as in the banner (MessagesBanner.tsx). Opened from the banner's Show all and the account menu.
function MyMessagesPage() {
  const [messages, setMessages] = useState<MemberMessage[] | null>(null)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    fetchMessages()
      .then(setMessages)
      .catch((error) => setErrorMessage(error instanceof Error ? error.message : 'Your messages could not be loaded.'))
  }, [])

  return (
    <div className="my-messages">
      <h1>My messages</h1>
      <p>Messages from the site&rsquo;s administrators, newest first. Each is shown once in the banner at the top of the Welcome page, and kept here once you have seen it.</p>
      {errorMessage && <p className="error">{errorMessage}</p>}
      {messages === null && !errorMessage && <p>Loading…</p>}
      {messages !== null && messages.length === 0 && <p>You have no messages.</p>}
      {messages?.map((message) => (
        <article key={message.id} className={`member-message member-message-${message.level}`}>
          <p className="member-message-level">{LEVEL_NAMES[message.level]}</p>
          <div className="member-message-text" dangerouslySetInnerHTML={{ __html: message.html }} />
          {message.video && <MessageVideo video={message.video} />}
          <p className="member-message-meta">
            {message.sent_by ? `From ${message.sent_by}, ` : ''}
            {new Date(message.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}
          </p>
        </article>
      ))}
    </div>
  )
}

export default MyMessagesPage
