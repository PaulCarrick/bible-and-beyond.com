import { useState } from 'react'
import { cancelScheduledCard, savedCardAddress } from './api'
import type { ScheduledCard } from './api'
import RetryingPicture from './RetryingPicture'

interface MyScheduledCardsProps {
  cards: ScheduledCard[]
  onChange: (cards: ScheduledCard[]) => void
}

function outcome(card: ScheduledCard): string {
  if (card.state === 'waiting') {
    return `${card.is_video ? 'The video with music, to' : 'To'} ${card.to}, on ${card.when}.`
  }
  return card.state === 'sent'
    ? `${card.is_video ? 'The video was sent' : 'Sent'} to ${card.to} by ${card.sent_by} (it was set for ${card.when}).`
    : `Not sent to ${card.to} (it was set for ${card.when}). ${card.problem}`
}

// The cards the member chose to send later, on My cards (the owner's request, 2026-12-22): those waiting, to cancel,
// and for a week those that went or failed (scheduled_cards.py).
function MyScheduledCards({ cards, onChange }: MyScheduledCardsProps) {
  const [confirmingId, setConfirmingId] = useState(0)
  const [problem, setProblem] = useState('')

  async function remove(card: ScheduledCard) {
    setProblem('')
    try {
      onChange(await cancelScheduledCard(card.id))
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setConfirmingId(0)
    }
  }

  return (
    <section aria-labelledby="my-scheduled-cards-heading">
      <h2 id="my-scheduled-cards-heading">Scheduled cards</h2>
      <p>
        Each goes as it was when you scheduled it, even if you change or delete the card since. Those that went are listed
        for a week.
      </p>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      <ul className="my-cards-list">
        {cards.map((card) => (
          <li key={card.id} className="my-card">
            <RetryingPicture src={savedCardAddress(card.thumbnail)} alt="" loading="lazy" className="my-scheduled-card-picture" />
            <div className="my-card-details">
              <p className="my-card-caption">{card.title.length > 60 ? `${card.title.slice(0, 60).trimEnd()}…` : card.title}</p>
              <p className={card.state === 'failed' ? 'error' : 'field-hint'}>{outcome(card)}</p>
              {confirmingId === card.id ? (
                <p className="my-card-confirm">
                  Cancel this card? It will not be sent.{' '}
                  <button type="button" className="secondary-button small-button danger-button" onClick={() => void remove(card)}>
                    Yes, cancel it
                  </button>{' '}
                  <button type="button" className="secondary-button small-button" onClick={() => setConfirmingId(0)}>
                    Keep it
                  </button>
                </p>
              ) : (
                <div className="note-actions">
                  {card.state === 'waiting' ? (
                    <button type="button" className="secondary-button" onClick={() => setConfirmingId(card.id)}>
                      Cancel sending
                    </button>
                  ) : (
                    <button type="button" className="secondary-button" onClick={() => void remove(card)}>
                      Remove from the list
                    </button>
                  )}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default MyScheduledCards
