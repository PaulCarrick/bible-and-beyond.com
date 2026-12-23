import { useContext, useEffect, useState } from 'react'
import { deleteSavedCard, fetchCardVideos, fetchSavedCards, fetchScheduledCards, savedCardAddress, savedCardPicture } from './api'
import type { SavedCard, SavedCardVideo, ScheduledCard, ScheduledGroupCard } from './api'
import { AccountContext } from './AccountContext'
import CardVideoMaker from './CardVideoMaker'
import MyCardVideos from './MyCardVideos'
import MyGroupCards from './MyGroupCards'
import MyScheduledCards from './MyScheduledCards'
import RetryingPicture from './RetryingPicture'
import CustomCardMaker, { SendCard } from './CustomCardMaker'
import type { Translation } from './types'
import type { View } from './views'

interface MyCardsPageProps {
  translations: Translation[]
  onNavigate: (view: View) => void
}

// The name of a downloaded card or video, without its ending.
function fileName(card: SavedCard): string {
  return card.caption ? card.caption.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') : 'my-card'
}

// My cards (in the account icon's menu, after My lists; the owner's request, 2026-11-26): every verse card the
// member downloaded or sent from Make your own card (saved_cards.py), newest first, each with Edit (the card maker
// opens on it; saving changes that card), Download, Send, Video (the card with music) and Delete, as in the maker.
function MyCardsPage({ translations, onNavigate }: MyCardsPageProps) {
  const { user } = useContext(AccountContext)
  const [cards, setCards] = useState<SavedCard[] | null>(null)
  const [videos, setVideos] = useState<SavedCardVideo[]>([])
  const [scheduled, setScheduled] = useState<ScheduledCard[]>([])
  const [groupCards, setGroupCards] = useState<ScheduledGroupCard[]>([])
  const [problem, setProblem] = useState('')
  const [editing, setEditing] = useState<SavedCard | null>(null)
  // The card whose Send box is open, the one whose video box is open, and the one asked "delete it?".
  const [sendingId, setSendingId] = useState(0)
  const [videoId, setVideoId] = useState(0)
  const [confirmingId, setConfirmingId] = useState(0)

  function load() {
    fetchSavedCards()
      .then((found) => {
        setCards(found)
        setProblem('')
      })
      .catch((error: Error) => setProblem(error.message))
  }

  function loadVideos() {
    fetchCardVideos()
      .then(setVideos)
      .catch((error: Error) => setProblem(error.message))
  }

  function loadScheduled() {
    fetchScheduledCards()
      .then((found) => {
        setScheduled(found.cards)
        setGroupCards(found.group_cards)
      })
      .catch((error: Error) => setProblem(error.message))
  }

  useEffect(() => {
    if (user) {
      load()
      loadVideos()
      loadScheduled()
    }
  }, [user])

  async function download(card: SavedCard) {
    try {
      const picture = await savedCardPicture(card)
      const address = URL.createObjectURL(picture)
      const link = document.createElement('a')
      link.href = address
      link.download = `${fileName(card)}.jpg`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(address), 10000)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function remove(card: SavedCard) {
    try {
      await deleteSavedCard(card.id)
      setConfirmingId(0)
      setCards((current) => (current ?? []).filter((each) => each.id !== card.id))
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  if (!user) {
    return (
      <div className="welcome my-cards">
        <h1>My cards</h1>
        <p>
          Your verse cards are kept here when you are logged in.{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('login')}>
            Log in
          </button>
        </p>
      </div>
    )
  }

  if (editing) {
    return (
      <div className="welcome my-cards">
        <h1>My cards</h1>
        <CustomCardMaker
          key={editing.id}
          translations={translations}
          editing={editing}
          onSaved={(kept) => setEditing(kept)}
          onClose={() => {
            setEditing(null)
            load()
            loadVideos()
            loadScheduled()
          }}
        />
      </div>
    )
  }

  return (
    <div className="welcome my-cards">
      <h1>My cards</h1>
      <p>
        The cards you save, download or send from <em>Make your own card</em> are kept here, newest first. Edit one to change
        its verse, shape or background.{' '}
        <button type="button" className="link-button" onClick={() => onNavigate('verseOfTheDay')}>
          Make a new card
        </button>
      </p>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {scheduled.length > 0 && <MyScheduledCards cards={scheduled} onChange={setScheduled} />}
      {groupCards.length > 0 && <MyGroupCards cards={groupCards} />}
      {(scheduled.length > 0 || groupCards.length > 0) && <h2>Your cards</h2>}
      {cards === null && !problem && <p>Loading…</p>}
      {cards?.length === 0 && <p>You have no cards yet.</p>}
      <ul className="my-cards-list">
        {(cards ?? []).map((card) => (
          <li key={card.id} className="my-card">
            <RetryingPicture
              key={card.thumbnail}
              src={savedCardAddress(card.thumbnail)}
              alt={card.message_html ? card.words : `${card.words} ${card.caption}`}
              width={240}
              height={card.orientation === 'landscape' ? 192 : 300}
              loading="lazy"
            />
            <div className="my-card-details">
              {/* A card with your own message is named by the start of its words, then its reference when it keeps the verse. */}
              <p className="my-card-caption">
                {card.message_html
                  ? card.words.length > 60
                    ? `${card.words.slice(0, 60).trimEnd()}…`
                    : card.words
                  : card.caption}
                {card.message_place && ` · ${card.caption}`}
              </p>
              <p className="field-hint">
                {new Date(card.created_at).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })}
              </p>
              <div className="note-actions">
                <button type="button" className="secondary-button" onClick={() => setEditing(card)}>
                  Edit
                </button>
                <button type="button" className="secondary-button" onClick={() => void download(card)}>
                  Download
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  aria-expanded={sendingId === card.id}
                  onClick={() => setSendingId(sendingId === card.id ? 0 : card.id)}
                >
                  Send
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  aria-expanded={videoId === card.id}
                  onClick={() => setVideoId(videoId === card.id ? 0 : card.id)}
                >
                  Video with music
                </button>
                <button type="button" className="secondary-button" onClick={() => setConfirmingId(card.id)}>
                  Delete
                </button>
              </div>
              {confirmingId === card.id && (
                <p className="my-card-confirm">
                  Delete this card?{' '}
                  <button type="button" className="secondary-button small-button danger-button" onClick={() => void remove(card)}>
                    Yes, delete it
                  </button>{' '}
                  <button type="button" className="secondary-button small-button" onClick={() => setConfirmingId(0)}>
                    Cancel
                  </button>
                </p>
              )}
              {sendingId === card.id && (
                <SendCard
                  card={{ savedCardId: card.id }}
                  caption={card.caption}
                  video={videos.find((video) => video.card_id === card.id)}
                  onSent={loadScheduled}
                />
              )}
              {videoId === card.id && (
                <CardVideoMaker getCardId={() => Promise.resolve(card.id)} fileName={fileName(card)} onMade={loadVideos} />
              )}
            </div>
          </li>
        ))}
      </ul>
      {videos.length > 0 && <MyCardVideos videos={videos} onChange={setVideos} />}
    </div>
  )
}

export default MyCardsPage
