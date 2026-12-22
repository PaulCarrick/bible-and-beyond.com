import { savedCardAddress } from './api'
import type { ScheduledGroupCard } from './api'
import RetryingPicture from './RetryingPicture'

function outcome(card: ScheduledGroupCard): string {
  const to = card.to_one_member ? `one member of ${card.group}` : `everyone in ${card.group}`
  const how = card.is_video ? 'The video with music, to' : 'To'
  return card.repeats ? `${how} ${to}, next on ${card.when}. ${card.repeats}.` : `${how} ${to}, on ${card.when}.`
}

// The cards that the scheduled messages of the groups and teams the member leads will carry, on My cards (the owner's
// request, 2026-12-22; group_cards.py). Only shown: they are changed on the group's page of the admin site.
function MyGroupCards({ cards }: { cards: ScheduledGroupCard[] }) {
  return (
    <section aria-labelledby="my-group-cards-heading">
      <h2 id="my-group-cards-heading">Scheduled for your groups and teams</h2>
      <p>
        Cards in the scheduled messages of the groups and teams you lead. To change or remove one, open the group in the
        admin site.
      </p>
      <ul className="my-cards-list">
        {cards.map((card) => (
          <li key={card.id} className="my-card">
            {card.thumbnail && (
              <RetryingPicture src={savedCardAddress(card.thumbnail)} alt="" loading="lazy" className="my-scheduled-card-picture" />
            )}
            <div className="my-card-details">
              <p className="my-card-group">{card.group}</p>
              {card.subject && <p className="my-card-caption">{card.subject}</p>}
              <p>{card.title.length > 60 ? `${card.title.slice(0, 60).trimEnd()}…` : card.title}</p>
              <p className="field-hint">{outcome(card)}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default MyGroupCards
