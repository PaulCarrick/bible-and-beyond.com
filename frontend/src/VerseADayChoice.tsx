import { useMemo } from 'react'
import { useBibleChoices } from './bibleChoices'
import { bookGroups } from './bookGroups'
import { allTimeZones } from './timeZones'
import type { Book } from './types'

interface VerseADayChoiceProps {
  isOn: boolean
  sendTime: string
  timeZone: string
  // Where the verses come from: books bookStart to bookEnd (1 to 66, the whole Bible, to start).
  books: Book[]
  bookStart: number
  bookEnd: number
  onBookRangeChange: (bookStart: number, bookEnd: number) => void
  // The Bible the verse comes in ('' for the site's own, the BSB; a YouVersion Bible too; 2026-12-04).
  bible: string
  onBibleChange: (bible: string) => void
  onIsOnChange: (value: boolean) => void
  onSendTimeChange: (value: string) => void
  onTimeZoneChange: (value: string) => void
}

// "Send me a verse a day" (the sign-up form and the My account page; the owner's request, 2026-11-15), with its
// time of day and time zone once ticked. The verse comes by email, text or both, as the member chose under "How
// should we send you messages?" (verse_a_day.py, sms.deliver). "Verses from" (the owner's request, 2026-12-02)
// keeps them to part of the Bible: the whole Bible, one of the search pages' parts (bookGroups) or one book.
function VerseADayChoice({
  isOn, sendTime, timeZone, books, bookStart, bookEnd, onBookRangeChange, bible, onBibleChange, onIsOnChange, onSendTimeChange,
  onTimeZoneChange,
}: VerseADayChoiceProps) {
  const bibleChoices = useBibleChoices()
  const zones = useMemo(() => allTimeZones(), [])
  const chosen = `${bookStart}-${bookEnd}`
  // A saved range that is none of the choices (it cannot be made here now) is still shown as it is.
  const isListed =
    chosen === '1-66' ||
    bookGroups.some((group) => `${group.bookStart}-${group.bookEnd}` === chosen) ||
    (bookStart === bookEnd && books.some((book) => book.number === bookStart))
  return (
    <div className="prayer-options verse-a-day-choice">
      <label className="inline-label">
        <input type="checkbox" checked={isOn} onChange={(event) => onIsOnChange(event.target.checked)} />
        Send me a verse a day
        <small>
          A Bible verse chosen at random from well-known passages, each day by email, text or both (as you chose
          above), with a link to read it in context.
        </small>
      </label>
      {isOn && (
        <div className="verse-a-day-time">
          <label className="contact-field">
            Time of day
            <input type="time" value={sendTime} step={300} onChange={(event) => onSendTimeChange(event.target.value)} />
          </label>
          <label className="contact-field">
            Verses from
            <select
              value={chosen}
              onChange={(event) => {
                const [start, end] = event.target.value.split('-').map(Number)
                onBookRangeChange(start, end)
              }}
            >
              <option value="1-66">The whole Bible</option>
              {!isListed && (
                <option value={chosen}>
                  {books.find((book) => book.number === bookStart)?.name ?? `Book ${bookStart}`} to{' '}
                  {books.find((book) => book.number === bookEnd)?.name ?? `Book ${bookEnd}`}
                </option>
              )}
              <optgroup label="Part of the Bible">
                {bookGroups.map((group) => (
                  <option key={group.name} value={`${group.bookStart}-${group.bookEnd}`}>
                    {group.name}
                  </option>
                ))}
              </optgroup>
              {books.length > 0 && (
                <optgroup label="One book">
                  {books.map((book) => (
                    <option key={book.number} value={`${book.number}-${book.number}`}>
                      {book.name}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          {(bibleChoices.local.length > 1 || bibleChoices.youVersion.length > 0) && (
            <label className="contact-field">
              Bible
              <select value={bible} onChange={(event) => onBibleChange(event.target.value)}>
                <option value="">The site&rsquo;s own (BSB)</option>
                {bibleChoices.local.filter((each) => each.code !== 'BSB').map((each) => (
                  <option key={each.code} value={each.code}>{each.name} ({each.code})</option>
                ))}
                {bibleChoices.youVersion.length > 0 && (
                  <optgroup label="From YouVersion">
                    {bibleChoices.youVersion.map((each) => (
                      <option key={each.code} value={each.code}>{each.name}</option>
                    ))}
                  </optgroup>
                )}
              </select>
            </label>
          )}
          <label className="contact-field">
            Time zone
            <select value={timeZone} onChange={(event) => onTimeZoneChange(event.target.value)}>
              {zones.map((zone) => (
                <option key={zone} value={zone}>
                  {zone.replace(/_/g, ' ')}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
    </div>
  )
}

export default VerseADayChoice
