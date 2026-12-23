import { useContext, useEffect, useId, useMemo, useRef, useState } from 'react'
import { chooseBible } from './defaultBible'
import {
  cardBackgroundAddress,
  fetchBibleChapter,
  fetchBibleContents,
  fetchYouVersionBibles,
  fetchCardBackgrounds,
  fetchCardPictures,
  fetchCardRecipients,
  fetchCustomCard,
  removeCardPicture,
  saveCardPicture,
  saveCustomCard,
  sendCustomCard,
} from './api'
import { cardPicture } from './cardPicture'
import { cardFonts, cardSizes, cardTypes, defaultCardStyle } from './cardStyle'
import type { CardStyle } from './cardStyle'
import type { CardBackground, CardOrientation, CardPosition, CardToSend, CardVerse, DayCard, MessagePlace, SavedCard, SavedCardVideo } from './api'
import { AccountContext } from './AccountContext'
import CardVideoMaker from './CardVideoMaker'
import { ownTimeZone } from './timeZones'
import RichTextEditor from './RichTextEditor'
import type { RichTextEditorHandle } from './RichTextEditor'
import SendMeACopy from './SendMeACopy'
import type { BibleContents, BibleVerse, ReaderTranslation, Translation } from './types'

interface CustomCardMakerProps {
  translations: Translation[]
  // A saved card being edited (My cards' Edit): the maker starts on it, and saving, downloading or sending the
  // card replaces it.
  editing?: SavedCard
  // A card was kept on My cards (downloaded, sent or saved).
  onSaved?: (card: SavedCard) => void
  // Edit only: back to the list (Cancel, or after Save changes or Save a Copy).
  onClose?: () => void
  // False inside the Verse of the day page's sections, whose heading button already says "Make your own card".
  showHeading?: boolean
}

// Where the maker starts: John 3:16 in the BSB (else the first Bible stored here).
const STARTING_VERSE = { book: 43, chapter: 3, verse: 16 }
// The most characters of a member's own message (the server's custom_cards.MESSAGE_TEXT_LIMIT).
const MESSAGE_LIMIT = 1000
// The most verses one card may have (the server's verse_text.MOST_VERSES).
const MOST_RANGE_VERSES = 12
const PLAIN = 'plain'
const cardPositions: { value: CardPosition; label: string }[] = [
  { value: 'top', label: 'Top' },
  { value: 'middle', label: 'Middle' },
  { value: 'bottom', label: 'Bottom' },
]

// Make your own card (added 2026-11-26 at the owner's request), the second section of the Verse of the day page: choose
// a Bible stored on this site, a verse and a background (the verse a day pictures in use, as thumbnails, or plain
// blue), see the card, then download it, or (logged in) send it to a site user chosen by name or to an email
// address. The card is drawn on the server like the Verse of the day (custom_cards.py); sending draws it again
// there, so what is sent is what was shown. A logged-in member's card is kept on My cards whenever they download or
// send it (saved_cards.py; the owner's request, 2026-11-26), and My cards opens it here again to edit it.
// "Add my own message" (the owner's request, 2026-11-28), beside the verse: a rich text editor whose words take the
// place of the verse's on the card (the reference stays under them); the server cleans the HTML.
// "Retain verse" (the owner's request, 2026-12-23), beside it: the card keeps the verse and its reference too, with the
// message at the very top (Above Verse) or the very bottom (Below Verse), and Position then moving the verse; the verse's choices then stay on the page.
// "Use your own picture" and Portrait or Landscape (the owner's requests, 2026-12-22): a logged-in member's own photo
// as the background (cardPicture.ts makes it small enough to send; card_pictures.py keeps it for that member only),
// and the card's shape, portrait to start.
// Font, Style, Size and Color under the verse (the owner's request, the same day) change how the verse and its reference
// are written; hidden, like the verse, with a message of one's own, whose editor has its own.
// Position: the words at the top, middle or bottom, for a verse or a message (the owner's request, the same day).
function CustomCardMaker({ translations, editing, onSaved, onClose, showHeading = true }: CustomCardMakerProps) {
  const { user, onNavigate } = useContext(AccountContext)
  const bibles = useMemo(() => translations.filter((translation) => translation.source === 'local'), [translations])
  // The YouVersion Bibles licensed to the site's app (added 2026-12-04): their words come from YouVersion and the card
  // carries each one's copyright line. Empty without an App Key.
  const [youVersionBibles, setYouVersionBibles] = useState<ReaderTranslation[]>([])
  useEffect(() => {
    const controller = new AbortController()
    fetchYouVersionBibles(controller.signal)
      .then(setYouVersionBibles)
      .catch(() => setYouVersionBibles([]))
    return () => controller.abort()
  }, [])
  // The Bible chosen; until one is, the member's Default version when it is offered, else the BSB, else the first.
  const [pickedTranslation, setTranslation] = useState(editing?.translation ?? '')
  const translation = pickedTranslation || chooseBible([...bibles, ...youVersionBibles], user?.default_bible ?? '')
  const [contents, setContents] = useState<BibleContents | null>(null)
  const [book, setBook] = useState(editing?.book ?? STARTING_VERSE.book)
  const [chapter, setChapter] = useState(editing?.chapter ?? STARTING_VERSE.chapter)
  const [verses, setVerses] = useState<BibleVerse[]>([])
  const [verse, setVerse] = useState(editing?.verse ?? STARTING_VERSE.verse)
  // The last verse of a range (0: just the one verse; the owner's request, 2026-12-04).
  const [endVerse, setEndVerse] = useState(editing?.end_verse ?? 0)
  const chooseVerse = (number: number) => {
    setVerse(number)
    setEndVerse((last) => (last > number && last - number < MOST_RANGE_VERSES ? last : 0))
  }
  const [backgrounds, setBackgrounds] = useState<CardBackground[]>([])
  const [background, setBackground] = useState(editing?.background ?? PLAIN)
  const [orientation, setOrientation] = useState<CardOrientation>(editing?.orientation ?? 'portrait')
  const orientationName = useId()
  const [position, setPosition] = useState<CardPosition>(editing?.position ?? 'middle')
  const positionName = useId()
  const [style, setStyle] = useState<CardStyle>({
    face: editing?.face ?? defaultCardStyle.face,
    bold: editing?.bold ?? defaultCardStyle.bold,
    italic: editing?.italic ?? defaultCardStyle.italic,
    size: editing?.size ?? defaultCardStyle.size,
    color: editing?.color ?? defaultCardStyle.color,
  })
  const changeStyle = (changes: Partial<CardStyle>) => setStyle((current) => ({ ...current, ...changes }))
  // The member's own pictures, shown before the site's; what is happening with them, and a problem with one.
  const [ownPictures, setOwnPictures] = useState<CardBackground[]>([])
  const [isChangingPictures, setIsChangingPictures] = useState(false)
  const [pictureProblem, setPictureProblem] = useState('')
  const pictureInputReference = useRef<HTMLInputElement>(null)
  // What happened to the card on My cards ("Kept on My cards."), and whether it is being saved.
  const [keptMessage, setKeptMessage] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [card, setCard] = useState<DayCard | null>(null)
  const [isDrawing, setIsDrawing] = useState(false)
  const [problem, setProblem] = useState('')
  // "Add my own message": whether it is ticked, and the message as HTML from the editor ('' while it is empty).
  const [hasOwnMessage, setHasOwnMessage] = useState(Boolean(editing?.message_html))
  // "Retain verse": whether the card keeps the verse beside the message, and where the message stands.
  const [retainsVerse, setRetainsVerse] = useState(Boolean(editing?.message_place))
  const [messagePlace, setMessagePlace] = useState<MessagePlace>(editing?.message_place ?? 'above')
  const showsVerse = !hasOwnMessage || retainsVerse
  const [messageHtml, setMessageHtml] = useState(editing?.message_html ?? '')
  const messageEditorReference = useRef<RichTextEditorHandle>(null)
  const messageLabelId = useId()
  // The message the card is drawn with: none until something is written, or when the box is unticked.
  const ownMessage = hasOwnMessage && messageHtml ? messageHtml : undefined
  // About how many characters the message has (its words without the formatting), shown beside the limit.
  const messageLength = useMemo(
    () => new DOMParser().parseFromString(messageHtml || '', 'text/html').body.textContent?.length ?? 0,
    [messageHtml],
  )

  // When the editor opens, it starts with the message written so far (or the saved card's, when editing).
  useEffect(() => {
    if (hasOwnMessage) {
      // A new message starts centred, as cards were before; the toolbar changes it (the card follows the editor).
      messageEditorReference.current?.setHtml(messageHtml || '<p class="ql-align-center"><br></p>')
    }
    // Only when the box is ticked: while typing, the editor holds the message itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasOwnMessage])

  useEffect(() => {
    fetchCardBackgrounds()
      .then((found) => {
        setBackgrounds(found)
        // Start on the first picture, when there is one (a card being edited keeps its own).
        if (!editing) {
          setBackground(found[0]?.id ?? PLAIN)
        }
      })
      .catch(() => setBackgrounds([{ id: PLAIN, title: 'Plain blue', thumbnail: null }]))
    // Once, when the maker opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (user) {
      fetchCardPictures()
        .then(setOwnPictures)
        .catch(() => setOwnPictures([]))
    }
  }, [user])

  async function addOwnPicture(file: File | undefined) {
    if (!file) {
      return
    }
    setPictureProblem('')
    setIsChangingPictures(true)
    try {
      const added = await saveCardPicture(await cardPicture(file))
      setOwnPictures((current) => [added, ...current])
      setBackground(added.id)
    } catch (error) {
      setPictureProblem((error as Error).message)
    } finally {
      setIsChangingPictures(false)
      // So the same file can be chosen again.
      if (pictureInputReference.current) {
        pictureInputReference.current.value = ''
      }
    }
  }

  async function removeOwnPicture() {
    setPictureProblem('')
    setIsChangingPictures(true)
    try {
      setOwnPictures(await removeCardPicture(background))
      setBackground(backgrounds[0]?.id ?? PLAIN)
    } catch (error) {
      setPictureProblem((error as Error).message)
    } finally {
      setIsChangingPictures(false)
    }
  }

  // The books and chapters of the Bible chosen; a Bible without the book starts at its first.
  useEffect(() => {
    if (!translation) {
      return
    }
    const controller = new AbortController()
    fetchBibleContents(translation, controller.signal)
      .then((found) => {
        setContents(found)
        if (!found.books.some((entry) => entry.number === book)) {
          setBook(found.books[0].number)
          setChapter(found.books[0].chapters[0])
          setVerse(1)
        }
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setProblem(error.message)
        }
      })
    return () => controller.abort()
    // Only when the Bible changes: the book is checked against it then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [translation])

  // The verses of the chapter, to choose from (each with its first words).
  useEffect(() => {
    if (!translation) {
      return
    }
    const controller = new AbortController()
    fetchBibleChapter(translation, book, chapter, controller.signal)
      .then((found) => {
        setVerses(found.verses)
        if (!found.verses.some((entry) => entry.verse === verse)) {
          setVerse(found.verses[0]?.verse ?? 1)
          setEndVerse(0)
        }
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setVerses([])
          setProblem(error.message)
        }
      })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [translation, book, chapter])

  const chosen: CardVerse | null = translation && verses.some((entry) => entry.verse === verse)
    ? { translation, book, chapter, verse, end_verse: endVerse > verse ? endVerse : null, orientation, position, message_place: ownMessage && retainsVerse ? messagePlace : null, ...style }
    : null

  // The preview, drawn again whenever a choice changes (a moment later, so quick changes make one picture; a little
  // longer while a message is being typed).
  useEffect(() => {
    if (!chosen) {
      return
    }
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setIsDrawing(true)
      fetchCustomCard(chosen, background, controller.signal, ownMessage)
        .then((found) => {
          setCard(found)
          setProblem('')
        })
        .catch((error: Error) => {
          if (!controller.signal.aborted) {
            setProblem(error.message)
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setIsDrawing(false)
          }
        })
    }, ownMessage ? 600 : 250)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chosen?.translation, chosen?.book, chosen?.chapter, chosen?.verse, chosen?.end_verse, chosen?.message_place, orientation, position, style, background, ownMessage])

  // Save a Copy (the owner's request, 2026-12-23): keeps the card shown as a new card, the one being edited left as it
  // was, and goes back to the list, where the copy is first.
  async function saveCopy() {
    if (!chosen) {
      return
    }
    setIsSaving(true)
    try {
      await saveCustomCard(chosen, background, undefined, ownMessage, true)
      onClose?.()
    } catch (error) {
      setKeptMessage(`The copy could not be saved: ${(error as Error).message}`)
    } finally {
      setIsSaving(false)
    }
  }

  // Keeps the card shown on My cards (downloading it, or Save changes when editing).
  async function keepCard(): Promise<SavedCard | null> {
    if (!user || !chosen) {
      return null
    }
    setIsSaving(true)
    try {
      const kept = await saveCustomCard(chosen, background, editing?.id, ownMessage)
      setKeptMessage(editing ? 'Your changes were saved on My cards.' : 'Saved on My cards.')
      onSaved?.(kept)
      return kept
    } catch (error) {
      setKeptMessage(`It could not be kept on My cards: ${(error as Error).message}`)
      return null
    } finally {
      setIsSaving(false)
    }
  }

  if (bibles.length === 0) {
    return null
  }
  const books = contents?.books ?? []
  const chapters = books.find((entry) => entry.number === book)?.chapters ?? []
  // A card with only the member's own message has no caption (nothing of the verse is on it): "my-card.jpg".
  const fileName = card?.caption
    ? `${card.caption.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}.jpg`
    : card
      ? 'my-card.jpg'
      : 'verse-card.jpg'

  return (
    <section
      className={showHeading ? 'custom-card' : 'custom-card is-in-section'}
      aria-labelledby={showHeading ? 'custom-card-heading' : undefined}
    >
      {showHeading && <h2 id="custom-card-heading">{editing ? 'Edit your card' : 'Make your own card'}</h2>}
      <p>
        {editing
          ? 'Change the Bible, the verse and how it is written, your message, the position, the shape or the background. Save changes, download or send it, and your card on My cards is changed to match. Save a Copy keeps it as a new card and leaves this one as it was.'
          : 'Choose a Bible, a verse and a background, or write your own message in place of the verse. Then download the card, or send it to someone.'}
        {!editing && user && ' Save it to My cards to keep it; every card you download or send is kept there too.'}
      </p>

      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}

      {card && (
        <figure className={isDrawing ? 'day-card is-loading' : 'day-card'}>
          <img src={card.image} alt={`${card.words} ${card.caption}`.trim()} width={540} height={orientation === 'landscape' ? 432 : 675} />
          {card.caption && <figcaption>{card.caption}</figcaption>}
          {card.copyright && <p className="field-hint custom-card-copyright">{card.copyright}</p>}
        </figure>
      )}
      {!card && isDrawing && <p>Making the card…</p>}

      {card && (
        <>
          <div className="note-actions day-card-actions">
            {editing && (
              <button
                type="button"
                className="primary-button"
                disabled={isSaving || isDrawing}
                onClick={() => {
                  void keepCard().then((saved) => {
                    if (saved) {
                      onClose?.()
                    }
                  })
                }}
              >
                {isSaving ? 'Saving…' : 'Save changes'}
              </button>
            )}
            {editing && (
              <button
                type="button"
                className="secondary-button"
                disabled={isSaving || isDrawing}
                onClick={() => void saveCopy()}
              >
                Save a Copy
              </button>
            )}
            {!editing && user && (
              // Keeps the card without downloading or sending it (the owner's request, 2026-11-26).
              <button
                type="button"
                className="secondary-button"
                disabled={isSaving || isDrawing}
                onClick={() => void keepCard()}
              >
                {isSaving ? 'Saving…' : 'Save to My cards'}
              </button>
            )}
            <a
              className={editing ? 'secondary-button' : 'primary-button'}
              href={card.image}
              download={fileName}
              onClick={() => void keepCard()}
            >
              Download the card
            </a>
            {editing && (
              <button type="button" className="secondary-button" onClick={onClose}>
                Cancel
              </button>
            )}
          </div>
          {keptMessage && (
            <p className="field-hint" role="status">
              {keptMessage}
            </p>
          )}
        </>
      )}

      <div className="custom-card-choices">
        {/* A message of one's own without "Retain verse" leaves nothing of the verse, so its choosers are hidden. */}
        <label hidden={!showsVerse}>
          Bible
          <select value={translation} onChange={(event) => setTranslation(event.target.value)}>
            {bibles.map((bible) => (
              <option key={bible.code} value={bible.code}>
                {bible.name} ({bible.code})
              </option>
            ))}
            {youVersionBibles.length > 0 && (
              <optgroup label="From YouVersion">
                {youVersionBibles.map((bible) => (
                  <option key={bible.code} value={bible.code}>
                    {bible.name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </label>
        <label hidden={!showsVerse}>
          Book
          <select
            value={book}
            onChange={(event) => {
              const number = Number(event.target.value)
              setBook(number)
              setChapter(books.find((entry) => entry.number === number)?.chapters[0] ?? 1)
              setVerse(1)
              setEndVerse(0)
            }}
          >
            {books.map((entry) => (
              <option key={entry.number} value={entry.number}>
                {entry.name}
              </option>
            ))}
          </select>
        </label>
        <label hidden={!showsVerse}>
          Chapter
          <select
            value={chapter}
            onChange={(event) => {
              setChapter(Number(event.target.value))
              setVerse(1)
              setEndVerse(0)
            }}
          >
            {chapters.map((number) => (
              <option key={number} value={number}>
                {number}
              </option>
            ))}
          </select>
        </label>
        <label className="custom-card-verse" hidden={!showsVerse}>
          Verse
          <select value={verse} onChange={(event) => chooseVerse(Number(event.target.value))}>
            {verses.map((entry) => (
              <option key={entry.verse} value={entry.verse}>
                {entry.verse}: {entry.text.length > 70 ? `${entry.text.slice(0, 70)}…` : entry.text}
              </option>
            ))}
          </select>
        </label>
        <label hidden={!showsVerse}>
          To verse
          <select value={endVerse > verse ? endVerse : 0} onChange={(event) => setEndVerse(Number(event.target.value))}>
            <option value={0}>Just this verse</option>
            {verses
              .filter((entry) => entry.verse > verse && entry.verse < verse + MOST_RANGE_VERSES)
              .map((entry) => (
                <option key={entry.verse} value={entry.verse}>
                  {entry.verse}
                </option>
              ))}
          </select>
        </label>
        <label className="custom-card-own-message">
          <input
            type="checkbox"
            checked={hasOwnMessage}
            onChange={(event) => setHasOwnMessage(event.target.checked)}
          />{' '}
          Add my own message
        </label>
        {hasOwnMessage && (
          <label className="custom-card-own-message">
            <input type="checkbox" checked={retainsVerse} onChange={(event) => setRetainsVerse(event.target.checked)} />{' '}
            Retain verse
          </label>
        )}
        {hasOwnMessage && retainsVerse && (
          <label className="custom-card-own-message">
            My message:
            <select value={messagePlace} onChange={(event) => setMessagePlace(event.target.value as MessagePlace)}>
              <option value="above">Above Verse</option>
              <option value="below">Below Verse</option>
            </select>
          </label>
        )}
      </div>

      {showsVerse && (
        <div className="custom-card-choices">
          <label>
            Font
            <select value={style.face} onChange={(event) => changeStyle({ face: event.target.value })}>
              {cardFonts.map((font) => (
                <option key={font.value} value={font.value}>
                  {font.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Style
            <select
              value={cardTypes.find((type) => type.bold === style.bold && type.italic === style.italic)?.value}
              onChange={(event) => {
                const type = cardTypes.find((entry) => entry.value === event.target.value)
                if (type) {
                  changeStyle({ bold: type.bold, italic: type.italic })
                }
              }}
            >
              {cardTypes.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Size
            <select value={style.size} onChange={(event) => changeStyle({ size: event.target.value })}>
              {cardSizes.map((size) => (
                <option key={size.value} value={size.value}>
                  {size.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Color
            <input type="color" value={style.color} onChange={(event) => changeStyle({ color: event.target.value })} />
          </label>
          <p className="field-hint">
            {hasOwnMessage && 'These are for the verse; your message has its own in its editor. '}A verse too long for the
            size you choose is written smaller, so it fits the card.
          </p>
        </div>
      )}

      {hasOwnMessage && (
        <div className="custom-card-message">
          <p id={messageLabelId} className="field-hint">
            {retainsVerse
              ? `Your message goes ${messagePlace} the verse, at the very ${messagePlace === 'above' ? 'top' : 'bottom'} of the card.`
              : 'Your message takes the place of the verse on the card (nothing of the verse is shown).'}{' '}
            Up to {MESSAGE_LIMIT.toLocaleString()}{' '}
            characters ({messageLength.toLocaleString()} now); a long one is written smaller. The card shows it as the
            editor does: its fonts, sizes, bold and italics, colours, alignment, lists and new lines.
          </p>
          <RichTextEditor
            full
            ref={messageEditorReference}
            placeholder="Write your message here"
            labelledBy={messageLabelId}
            onChange={() => {
              const editor = messageEditorReference.current
              setMessageHtml(editor && !editor.isEmpty() ? editor.getHtml() : '')
            }}
          />
          {/* Over the limit the server refuses every new picture, so nothing (not even a new background) would
              change: say so plainly (found by the owner, 2026-12-04, with a message over the old 500). */}
          {messageLength > MESSAGE_LIMIT && (
            <p className="error" role="alert">
              Your message is {messageLength.toLocaleString()} characters, more than the {MESSAGE_LIMIT.toLocaleString()} a card
              can take. The card (and its background) will not change until it is shorter.
            </p>
          )}
        </div>
      )}

      <fieldset className="custom-card-shape">
        <legend>{hasOwnMessage && retainsVerse ? 'Position of the verse' : 'Position of the words'}</legend>
        {cardPositions.map((entry) => (
          <label key={entry.value}>
            <input
              type="radio"
              name={positionName}
              checked={position === entry.value}
              onChange={() => setPosition(entry.value)}
            />{' '}
            {entry.label}
          </label>
        ))}
        <p className="field-hint">
          Words that fill the card have no room to move: {showsVerse ? 'choose a smaller size' : 'make them shorter'}{' '}
          to see the difference.
        </p>
      </fieldset>

      <fieldset className="custom-card-shape">
        <legend>Shape</legend>
        <label>
          <input
            type="radio"
            name={orientationName}
            checked={orientation === 'portrait'}
            onChange={() => setOrientation('portrait')}
          />{' '}
          Portrait
        </label>
        <label>
          <input
            type="radio"
            name={orientationName}
            checked={orientation === 'landscape'}
            onChange={() => setOrientation('landscape')}
          />{' '}
          Landscape
        </label>
      </fieldset>

      <fieldset className="custom-card-backgrounds">
        <legend>Background</legend>
        <div className="custom-card-thumbnails" role="radiogroup" aria-label="Background">
          {[...ownPictures, ...backgrounds].map((entry) => (
            <button
              key={entry.id}
              type="button"
              role="radio"
              aria-checked={background === entry.id}
              className={background === entry.id ? 'custom-card-thumbnail is-chosen' : 'custom-card-thumbnail'}
              title={entry.title}
              onClick={() => setBackground(entry.id)}
            >
              {entry.thumbnail ? (
                <img src={cardBackgroundAddress(entry.thumbnail)} alt={entry.title} loading="lazy" />
              ) : (
                <span className="custom-card-plain">Plain</span>
              )}
            </button>
          ))}
        </div>
        {user ? (
          <div className="note-actions custom-card-own-picture">
            <input
              ref={pictureInputReference}
              className="visually-hidden"
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif,image/heic,image/heif"
              aria-label="Your own picture"
              tabIndex={-1}
              disabled={isChangingPictures}
              onChange={(event) => void addOwnPicture(event.target.files?.[0])}
            />
            <button
              type="button"
              className="secondary-button"
              disabled={isChangingPictures}
              onClick={() => pictureInputReference.current?.click()}
            >
              {isChangingPictures ? 'One moment…' : 'Use your own picture…'}
            </button>
            {ownPictures.some((entry) => entry.id === background) && (
              <button
                type="button"
                className="secondary-button"
                disabled={isChangingPictures}
                onClick={() => void removeOwnPicture()}
              >
                Remove this picture
              </button>
            )}
            <p className="field-hint">
              Your pictures are shown only to you, and to whoever you give a card made with one. The card
              shows the whole picture when it is tall and you choose Portrait, or wide and you choose Landscape;
              otherwise it shows the middle.
            </p>
          </div>
        ) : (
          <p className="field-hint">
            To use a picture of your own,{' '}
            <button type="button" className="link-button" onClick={() => onNavigate('login')}>
              log in
            </button>
            .
          </p>
        )}
        {pictureProblem && (
          <p className="error" role="alert">
            {pictureProblem}
          </p>
        )}
      </fieldset>

      {card && (
        <>
          {user ? (
            chosen && (
              <SendCard
                card={{ verse: chosen, background, cardId: editing?.id, message: ownMessage }}
                caption={card.caption}
                onSent={(kept) => {
                  if (kept) {
                    setKeptMessage(editing ? 'Your changes were saved on My cards.' : 'It is kept on My cards.')
                    onSaved?.(kept)
                  }
                }}
              />
            )
          ) : (
            <p className="custom-card-login">
              To send the card to someone, or make a video of it with music,{' '}
              <button type="button" className="link-button" onClick={() => onNavigate('login')}>
                log in
              </button>
              .
            </p>
          )}
          {user && chosen && (
            <CardVideoMaker
              getCardId={async () => (await keepCard())?.id ?? null}
              fileName={fileName.replace(/\.jpg$/, '')}
            />
          )}
        </>
      )}
    </section>
  )
}

interface SendCardProps {
  card: CardToSend
  caption: string
  // The video made of this saved card, when there is one: it can go instead of the picture.
  video?: SavedCardVideo
  // The card as kept on My cards after it went or was scheduled (null when it could not be kept).
  onSent?: (card: SavedCard | null) => void
}

// A moment as the values of a date box and a time box, on the visitor's own clock.
function dateAndTime(moment: Date): { date: string; time: string } {
  const twoDigits = (value: number) => String(value).padStart(2, '0')
  return {
    date: `${moment.getFullYear()}-${twoDigits(moment.getMonth() + 1)}-${twoDigits(moment.getDate())}`,
    time: `${twoDigits(moment.getHours())}:${twoDigits(moment.getMinutes())}`,
  }
}

// Send the card: to a site user chosen by name (they get it the way they chose on My account: email, text or
// both), or to an email address typed in; now, or at a date and time chosen (the owner's request, 2026-12-22).
export function SendCard({ card, caption, video, onSent }: SendCardProps) {
  const { user } = useContext(AccountContext)
  const hasEmail = Boolean(user?.email)
  const [mode, setMode] = useState<'member' | 'email'>('member')
  const [people, setPeople] = useState<{ id: number; name: string }[]>([])
  const [filter, setFilter] = useState('')
  const [recipientId, setRecipientId] = useState(0)
  const [email, setEmail] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [message, setMessage] = useState('')
  const [problem, setProblem] = useState('')
  // The boxes show the time now until they are changed; unchanged, the card goes at once.
  const [now, setNow] = useState(() => new Date())
  const [chosenTime, setChosenTime] = useState<{ date: string; time: string } | null>(null)
  // A card that has a video goes as the video unless the picture is chosen.
  const [choosesPicture, setChoosesPicture] = useState(false)
  const sendsVideo = Boolean(video) && !choosesPicture
  const [sendCopy, setSendCopy] = useState(false)
  const radioName = useId()
  const { date, time } = chosenTime ?? dateAndTime(now)

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 15000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    fetchCardRecipients()
      .then(setPeople)
      .catch((error: Error) => setProblem(error.message))
  }, [])

  const shown = filter.trim()
    ? people.filter((person) => person.name.toLowerCase().includes(filter.trim().toLowerCase()))
    : people

  async function send() {
    setMessage('')
    setProblem('')
    if (mode === 'member' && !recipientId) {
      setProblem('Choose who to send it to.')
      return
    }
    if (mode === 'email' && !email.trim()) {
      setProblem('Type the email address to send it to.')
      return
    }
    const sendAt = chosenTime ? new Date(`${date}T${time}`) : null
    if (sendAt && Number.isNaN(sendAt.getTime())) {
      setProblem('Choose the date and the time to send it.')
      return
    }
    setIsSending(true)
    try {
      const toSend = 'savedCardId' in card ? { ...card, sendsVideo } : card
      const sent = await sendCustomCard(toSend, mode === 'member' ? { recipientId } : { email: email.trim() }, sendAt, sendCopy)
      const kind = sendsVideo ? 'video' : 'card'
      const name = caption ? `The ${kind} of ${caption}` : `Your ${kind}`
      if (sent.scheduled) {
        setMessage(`${name} will be sent to ${sent.sent_to} on ${sent.scheduled}. It is listed on My cards, where you can cancel it.${sendCopy ? ' Your copy goes at the same time.' : ''}`)
      } else {
        const how = sent.ways.length === 2 ? 'by email and text' : `by ${sent.ways[0]}`
        const copy = sendCopy ? (sent.copied ? ' A copy was sent to you.' : ' Your copy could not be sent.') : ''
        setMessage(`${name} was sent to ${sent.sent_to} ${how}.${copy}`)
      }
      setChosenTime(null)
      setSendCopy(false)
      onSent?.(sent.card)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsSending(false)
    }
  }

  return (
    <fieldset className="custom-card-send">
      <legend>Send the card</legend>
      {video && (
        <div className="custom-card-send-to">
          <label>
            <input
              type="radio"
              name={`${radioName}-kind`}
              checked={sendsVideo}
              onChange={() => setChoosesPicture(false)}
            />{' '}
            The video with music ({video.song})
          </label>
          <label>
            <input
              type="radio"
              name={`${radioName}-kind`}
              checked={!sendsVideo}
              onChange={() => setChoosesPicture(true)}
            />{' '}
            The picture only
          </label>
          {sendsVideo && (
            <p className="field-hint">
              They get its picture with a play button; a click opens the video on this site. Anyone with the link can
              play it, and it is kept for a month after it goes.
            </p>
          )}
        </div>
      )}
      <div className="custom-card-send-to">
        <label>
          <input type="radio" name={radioName} checked={mode === 'member'} onChange={() => setMode('member')} /> To
          someone on this site
        </label>
        <label>
          <input type="radio" name={radioName} checked={mode === 'email'} onChange={() => setMode('email')} /> To an
          email address
        </label>
      </div>
      {mode === 'member' ? (
        <div className="custom-card-send-fields">
          {people.length > 10 && (
            <label>
              Find a person
              <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} />
            </label>
          )}
          <label>
            Send to
            <select value={recipientId} onChange={(event) => setRecipientId(Number(event.target.value))}>
              <option value={0}>Choose a person…</option>
              {shown.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </label>
          <p className="field-hint">They get it the way they chose on their account: by email, text or both.</p>
        </div>
      ) : (
        <div className="custom-card-send-fields">
          <label>
            Email address
            <input
              type="email"
              value={email}
              autoComplete="off"
              onChange={(event) => setEmail(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  void send()
                }
              }}
            />
          </label>
        </div>
      )}
      <div className="custom-card-send-fields custom-card-send-time">
        <label>
          Date
          <input
            type="date"
            value={date}
            min={dateAndTime(now).date}
            onChange={(event) => setChosenTime({ date: event.target.value, time })}
          />
        </label>
        <label>
          Time
          <input type="time" value={time} onChange={(event) => setChosenTime({ date, time: event.target.value })} />
        </label>
        {chosenTime && (
          <button type="button" className="secondary-button" onClick={() => setChosenTime(null)}>
            Send it now instead
          </button>
        )}
      </div>
      <p className="field-hint">
        {chosenTime
          ? `It goes within about five minutes after this time, on your own clock (${ownTimeZone()}).`
          : 'It goes now. To send it later, change the date or the time.'}
      </p>
      <SendMeACopy isTicked={sendCopy} onChange={setSendCopy} />
      <p className="field-hint">
        It says it is from you{hasEmail ? ', and replies to the email go to your own address' : ''}.
      </p>
      <div className="note-actions">
        <button type="button" className="primary-button" onClick={() => void send()} disabled={isSending}>
          {chosenTime
            ? isSending
              ? 'Scheduling…'
              : `Schedule the ${sendsVideo ? 'video' : 'card'}`
            : isSending
              ? 'Sending…'
              : `Send the ${sendsVideo ? 'video' : 'card'}`}
        </button>
      </div>
      {message && (
        <p className="success" role="status">
          {message}
        </p>
      )}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </fieldset>
  )
}

export default CustomCardMaker
