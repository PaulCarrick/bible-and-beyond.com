import type { PrayerChainRequest } from './api'
import { highlight } from './highlight'

interface PrayerChainCardProps {
  request: PrayerChainRequest
  // The words searched for, shown highlighted (none outside a search).
  highlightTerms: string[]
}

// One of the Prayer Chain's requests from Planning Center among the Prayer Wall's own (2026-12-22). They only come from
// there, so there is nothing to press: no Reply, Answered, Edit or Delete. Plain text, never drawn as HTML.
function PrayerChainCard({ request, highlightTerms }: PrayerChainCardProps) {
  return (
    <li className="note conversation-post">
      <h2 className="note-title">{highlight(request.name || 'No name given', highlightTerms, false)}</h2>
      <p className="conversation-byline">
        <time dateTime={request.date}>{new Date(request.date).toLocaleDateString(undefined, { dateStyle: 'medium' })}</time>
      </p>
      <p className="prayer-post-options">For the Prayer Chain only: please keep it private</p>
      <p className="prayer-chain-text">{highlight(request.text, highlightTerms, false)}</p>
    </li>
  )
}

export default PrayerChainCard
