import { useEffect, useRef, useState } from 'react'
import { fetchUnreadMessages } from './api'
import MessageDetails from './MessageDetails'
import MessageVideo from './MessageVideo'
import type { MemberMessage } from './types'

interface MessagesBannerProps {
  userId: number
  onShowAll: () => void
  onOpenPage: (page: 'appointments' | 'tasks') => void
}

// The banner at the top of the Welcome page with a logged-in member's unread messages from the administrators (added
// 2026-12-03 at the owner's request; member_messages.py; at first it floated over the top of every page, and the owner
// asked for it in the Welcome page instead). It is mounted only while the Welcome page is shown and asks once; the
// server marks the messages read as it hands them over, so each is shown once. All unread ones are shown together, newest
// first, each coloured by its level (notification green, warning yellow, important red). Show all opens My messages;
// × closes the banner. Today's appointments and scheduled tasks (day_notices.py) come first, in yellow, once each too.
function MessagesBanner({ userId, onShowAll, onOpenPage }: MessagesBannerProps) {
  const [messages, setMessages] = useState<MemberMessage[]>([])
  const [isClosed, setIsClosed] = useState(false)
  // Asked once per account: in development React runs effects twice, and a second ask would get nothing (the first
  // marked them read) and must not clear what was shown.
  const askedFor = useRef<number | null>(null)

  useEffect(() => {
    if (askedFor.current === userId) {
      return
    }
    askedFor.current = userId
    fetchUnreadMessages()
      .then((unread) => {
        if (unread.length > 0) {
          setMessages(unread)
          setIsClosed(false)
        }
      })
      .catch(() => undefined)
  }, [userId])

  if (isClosed || messages.length === 0) {
    return null
  }
  return (
    <section className="messages-banner" aria-label={messages.length === 1 ? 'A message for you' : 'Messages for you'}>
      {messages.map((message) => (
        <div key={message.id} className={`member-message member-message-${message.level}`}>
          <div className="member-message-text" dangerouslySetInnerHTML={{ __html: message.html }} />
          {message.video && <MessageVideo video={message.video} />}
          <MessageDetails message={message} onOpenPage={onOpenPage} />
        </div>
      ))}
      <div className="messages-banner-actions">
        <button
          type="button"
          className="secondary-button small-button"
          onClick={() => {
            // My messages lists them all, so the banner closes as it opens.
            setIsClosed(true)
            onShowAll()
          }}
        >
          Show all
        </button>
        <button type="button" className="secondary-button small-button" aria-label="Close the messages" onClick={() => setIsClosed(true)}>
          ×
        </button>
      </div>
    </section>
  )
}

export default MessagesBanner
