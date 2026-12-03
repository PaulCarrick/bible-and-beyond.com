import { useEffect, useState } from 'react'
import { audioBookAddress } from './api'

// Where an item can be opened: its groups (books, months or parts) and their units (chapters or days).
export interface LibraryChoices {
  // A short line about what it covers, such as "The whole Bible" or "4 parts, 114 chapters".
  summary: string
  groupLabel: string
  unitLabel: string
  groups: { number: number; name: string; units: { number: number; label: string }[] }[]
  // Where the choosers start (the first chapter, or today for a daily devotional).
  start: { group: number; unit: number }
}

export interface LibraryListItem {
  id: string
  name: string
  // The author, or another line under the name; may be empty.
  detail: string
  // Its audio book's address, played beside Read as "Play audio book" (Other books and commentaries; 2026-12-03).
  audio?: string | null
}

interface LibraryListProps {
  heading: string
  intro: string
  items: LibraryListItem[]
  isHidden: boolean
  loadChoices: (id: string, signal: AbortSignal) => Promise<LibraryChoices>
  onRead: (id: string, group: number, unit: number) => void
}

// The first page of the commentaries, devotionals and other books: every item with its own choosers (book and
// chapter, month and day, or part and chapter) and a Read button that opens the reader there. Each item loads
// what it has only once the list is first shown.
function LibraryList({ heading, intro, items, isHidden, loadChoices, onRead }: LibraryListProps) {
  return (
    <div className="welcome library-list" hidden={isHidden}>
      <h1>{heading}</h1>
      <p>{intro}</p>
      <ul className="library-items">
        {items.map((item) => (
          <LibraryItem key={item.id} item={item} isHidden={isHidden} loadChoices={loadChoices} onRead={onRead} />
        ))}
      </ul>
    </div>
  )
}

interface LibraryItemProps {
  item: LibraryListItem
  isHidden: boolean
  loadChoices: LibraryListProps['loadChoices']
  onRead: LibraryListProps['onRead']
}

// At most three cards ask for their contents at a time, and one the server turns away (too many requests at once:
// nginx allows about five a second per visitor) tries again after a pause. With thirty books the list asked for all
// at once and most were refused ("its contents could not be loaded"; found 2026-12-03).
const MOST_AT_ONCE = 3
let asking = 0
const waiting: (() => void)[] = []

async function inTurn<T>(work: () => Promise<T>): Promise<T> {
  if (asking >= MOST_AT_ONCE) {
    await new Promise<void>((resolve) => waiting.push(resolve))
  }
  asking += 1
  try {
    return await work()
  } finally {
    asking -= 1
    waiting.shift()?.()
  }
}

async function withRetries<T>(work: () => Promise<T>, signal: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await work()
    } catch (error) {
      if (signal.aborted || attempt >= 3) {
        throw error
      }
      await new Promise((resolve) => setTimeout(resolve, 1000 * (attempt + 1)))
    }
  }
}

function LibraryItem({ item, isHidden, loadChoices, onRead }: LibraryItemProps) {
  const [choices, setChoices] = useState<LibraryChoices | null>(null)
  const [group, setGroup] = useState<number | null>(null)
  const [unit, setUnit] = useState<number | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (isHidden || choices !== null) {
      return
    }
    const controller = new AbortController()
    inTurn(() => (controller.signal.aborted ? Promise.reject(new Error('aborted')) : withRetries(() => loadChoices(item.id, controller.signal), controller.signal)))
      .then((loaded) => {
        setChoices(loaded)
        setGroup(loaded.start.group)
        setUnit(loaded.start.unit)
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setFailed(true)
        }
      })
    return () => controller.abort()
  }, [isHidden, choices, item.id, loadChoices])

  const groups = choices?.groups ?? []
  const units = groups.find((entry) => entry.number === group)?.units ?? []

  function chooseGroup(number: number) {
    setGroup(number)
    const newUnits = groups.find((entry) => entry.number === number)?.units ?? []
    // Keep the day when the month changes (a daily devotional), if that month has it; else the first.
    setUnit(newUnits.some((entry) => entry.number === unit) && choices?.unitLabel === 'Day' ? unit : (newUnits[0]?.number ?? 1))
  }

  return (
    <li className="library-item">
      <h3>{item.name}</h3>
      <p className="library-item-detail">
        {[item.detail, choices?.summary ?? ''].filter((part) => part !== '').join(' · ')}
        {failed && ' · its contents could not be loaded'}
      </p>
      <div className="library-item-choosers">
        <label className="inline-label">
          {choices?.groupLabel ?? 'Part'}
          <select
            value={group ?? ''}
            disabled={choices === null}
            aria-label={`${choices?.groupLabel ?? 'Part'} of ${item.name}`}
            onChange={(event) => chooseGroup(Number(event.target.value))}
          >
            {groups.map((entry) => (
              <option key={entry.number} value={entry.number}>
                {entry.name}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-label">
          {choices?.unitLabel ?? 'Chapter'}
          <select
            value={unit ?? ''}
            disabled={choices === null}
            aria-label={`${choices?.unitLabel ?? 'Chapter'} of ${item.name}`}
            onChange={(event) => setUnit(Number(event.target.value))}
          >
            {units.map((entry) => (
              <option key={entry.number} value={entry.number}>
                {entry.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className="primary-button"
          disabled={choices === null && !failed}
          onClick={() => onRead(item.id, group ?? choices?.start.group ?? 1, unit ?? choices?.start.unit ?? 1)}
        >
          Read
        </button>
        {item.audio && (
          <div className="library-audio">
            <span className="library-audio-label" aria-hidden="true">
              Play audio book
            </span>
            {/* No download (like the songs); preload none, so nothing is fetched until it is played. */}
            <audio
              controls
              preload="none"
              controlsList="nodownload"
              src={audioBookAddress(item.audio)}
              aria-label={`Play the audio book of ${item.name}`}
              onContextMenu={(event) => event.preventDefault()}
            />
          </div>
        )}
      </div>
    </li>
  )
}

export default LibraryList
