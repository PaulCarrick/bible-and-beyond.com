import { useContext, useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { AccountContext } from './AccountContext'
import { useDefaultBible } from './defaultBible'
import ArchiveResults from './ArchiveResults'
import { searchEverything } from './api'
import type { SiteSearchGroup, SiteSearchKind, SiteSearchResult } from './api'
import { highlight, renderExcerpt } from './highlight'
import { siteItem } from './listItems'
import type { ListItem } from './listItems'
import { collectPages, useListPicks } from './listPicks'
import ListSaveBox from './ListSaveBox'
import ListTick from './ListTick'
import ListSelectAll from './ListSelectAll'
import type { Destination } from './types'
import { verseButtonProps } from './verseAddress'
import type { View } from './views'

interface WelcomeSearchProps {
  isHidden: boolean
  // On its own page (Search everything in the sidebar) rather than under the welcome cards.
  isPage: boolean
  // Open a reader at a place: the Bible, the commentaries, the devotionals or the other books.
  onOpen: (destination: Destination, view: View) => void
  // Show a song on the music page.
  onOpenSong: (songId: string) => void
  // Show the answer to a question of the FAQ.
  onOpenFaq: (question: string) => void
  // Show a map on the maps page.
  onOpenMap: (mapId: string) => void
  // The How are you? page (2026-12-03): no search box; the feeling chosen in the sidebar's list (a new id each time)
  // is searched for with AI over everything (the server allows these words to anyone, site_search.FEELINGS).
  feeling?: { word: string; id: number } | null
}

const perGroup = 5

type MatchMode = 'all' | 'any' | 'phrase' | 'ai' | 'archive'

const groupTitles: Record<SiteSearchKind, string> = {
  bible: 'Bible verses',
  commentary: 'Commentaries',
  devotional: 'Devotionals',
  book: 'Other resources',
  music: 'Christian media',
  map: 'Maps',
  faq: 'FAQ',
}

const hitWords: Record<SiteSearchKind, string> = { bible: 'verse', commentary: 'note', devotional: 'reading', book: 'passage', music: 'song', map: 'map', faq: 'question' }

function countLabel(kind: SiteSearchKind, total: number) {
  return `${total.toLocaleString()} ${hitWords[kind]}${total === 1 ? '' : 's'}`
}

// The search form under the welcome cards: one search over the Bible (one Bible, so a verse is listed once), the
// commentaries, the devotionals and the other books. The hits come in groups, a few of each with "Show more",
// and each opens its reader at that place. It stays mounted, so the hits are still there after going Back.
function WelcomeSearch({ isHidden, isPage, onOpen, onOpenSong, onOpenFaq, onOpenMap, feeling }: WelcomeSearchProps) {
  const queryId = useId()
  const defaultBible = useDefaultBible()
  const [query, setQuery] = useState('')
  // Results ticked for a list (My lists), from any group, kept through Show more and other searches.
  const listPicks = useListPicks()
  const { user: listMember } = useContext(AccountContext)
  const [matchMode, setMatchMode] = useState<MatchMode>('all')
  const [searched, setSearched] = useState<{ query: string; matchMode: MatchMode } | null>(null)
  const [groups, setGroups] = useState<SiteSearchGroup[]>([])
  // The groups shown open (2026-12-03, the owner's request): each is a section that opens and closes, and a new
  // search opens only the Bible verses.
  const [openKinds, setOpenKinds] = useState<Set<SiteSearchKind>>(new Set(['bible']))
  const [isSearching, setIsSearching] = useState(false)
  const [loadingMore, setLoadingMore] = useState<SiteSearchKind | null>(null)
  const [errorMessage, setErrorMessage] = useState('')
  // An AI search whose Bible verses could not be suggested (Gemini was busy); the other groups still show.
  const [bibleUnavailable, setBibleUnavailable] = useState(false)
  // A new number for each Internet Archive search (ArchiveResults does the searching).
  const [archiveSearchId, setArchiveSearchId] = useState(0)
  const controller = useRef<AbortController | null>(null)
  const { user } = useContext(AccountContext)
  // "Use AI" is only for a logged-in account an administrator allowed (the server checks too).
  const canUseAi = user?.open_ai_queries === true
  const effectiveMatchMode = matchMode === 'ai' && !canUseAi ? 'all' : matchMode

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    await runSearch({ query: query.trim(), matchMode: effectiveMatchMode })
  }

  async function runSearch(wanted: { query: string; matchMode: MatchMode }) {
    if (wanted.query === '') {
      return
    }
    controller.current?.abort()
    if (wanted.matchMode === 'archive') {
      setGroups([])
      setBibleUnavailable(false)
      setErrorMessage('')
      setIsSearching(false)
      setSearched(wanted)
      setArchiveSearchId((number) => number + 1)
      return
    }
    const request = new AbortController()
    controller.current = request
    setIsSearching(true)
    setErrorMessage('')
    try {
      const found = await searchEverything({ ...wanted, page: 1, perPage: perGroup }, request.signal)
      if (!request.signal.aborted) {
        setGroups(found.groups)
        // The Bible verses open; with none (the AI could not suggest them), the first section, so something shows.
        const first = found.groups.some((group) => group.kind === 'bible') ? 'bible' : found.groups[0]?.kind
        setOpenKinds(new Set(first ? [first] : []))
        setBibleUnavailable(found.bible_unavailable === true)
        setSearched(wanted)
      }
    } catch (error) {
      if (!request.signal.aborted) {
        setErrorMessage(error instanceof Error ? error.message : 'The search could not be done.')
      }
    } finally {
      if (!request.signal.aborted) {
        setIsSearching(false)
      }
    }
  }

  // How are you?: each feeling chosen in the sidebar is searched for. runSearch is called for the new choice only.
  const feelingId = feeling?.id
  useEffect(() => {
    if (feeling) {
      void runSearch({ query: feeling.word, matchMode: 'ai' })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [feelingId])

  async function showMore(group: SiteSearchGroup) {
    if (!searched) {
      return
    }
    setLoadingMore(group.kind)
    setErrorMessage('')
    try {
      const found = await searchEverything(
        { ...searched, kind: group.kind, page: group.page + 1, perPage: perGroup },
        new AbortController().signal,
      )
      const next = found.groups[0]
      setGroups((shown) =>
        shown.map((entry) =>
          entry.kind === group.kind ? { ...entry, page: next.page, results: [...entry.results, ...next.results] } : entry,
        ),
      )
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'More could not be loaded.')
    } finally {
      setLoadingMore(null)
    }
  }

  function renderHit(group: SiteSearchGroup, result: SiteSearchResult): { place: ReactNode; text: ReactNode; link: ReactNode } {
    if (result.kind === 'bible') {
      // The hits are found in one Bible (the BSB), but Read in the Bible opens the member's Default version, a
      // YouVersion Bible included; the reader falls back to the BSB when it cannot show that one (2026-12-11).
      const verse = { translation: defaultBible || result.translation, book: result.book_number, chapter: result.chapter, verse: result.verse }
      return {
        place: <strong>{result.reference}</strong>,
        text: highlight(result.text, group.terms ?? [], true),
        link: (
          <button
            type="button"
            className="link-button"
            {...verseButtonProps(verse, () => onOpen({ id: Date.now(), kind: 'bible', ...verse }, 'read'))}
          >
            Read in the Bible
          </button>
        ),
      }
    }
    if (result.kind === 'commentary') {
      return {
        place: (
          <>
            <strong>{result.commentary_name}</strong> on {result.reference}
          </>
        ),
        text: renderExcerpt(result.text),
        link: (
          <button
            type="button"
            className="link-button"
            onClick={() =>
              onOpen(
                { id: Date.now(), kind: 'commentary', commentary: result.commentary_id, book: result.book_number, chapter: result.chapter, verse: result.verse },
                'browse',
              )
            }
          >
            Read the note
          </button>
        ),
      }
    }
    if (result.kind === 'faq') {
      return {
        place: (
          <>
            <strong>{result.question}</strong> · {result.group}
          </>
        ),
        text: renderExcerpt(result.text),
        link: (
          <button type="button" className="link-button" onClick={() => onOpenFaq(result.question)}>
            Show the answer
          </button>
        ),
      }
    }
    if (result.kind === 'map') {
      return {
        place: (
          <>
            <strong>{result.title}</strong>
            {result.verses_text ? ` · ${result.verses_text}` : ''}
          </>
        ),
        text: renderExcerpt(result.text),
        link: (
          <button type="button" className="link-button" onClick={() => onOpenMap(result.id)}>
            Open this map
          </button>
        ),
      }
    }
    if (result.kind === 'music') {
      return {
        place: (
          <>
            <strong>{result.title}</strong>
            {result.author ? ` · ${result.author}` : ''}
          </>
        ),
        text: renderExcerpt(result.text),
        link: (
          <button type="button" className="link-button" onClick={() => onOpenSong(result.id)}>
            Play this song
          </button>
        ),
      }
    }
    const parts = [result.section_title !== result.book_name ? result.section_title : '', result.unit_title, result.heading].filter(
      (part) => part !== '',
    )
    return {
      place: (
        <>
          <strong>{result.book_name}</strong>
          {parts.map((part) => ` · ${part}`).join('')}
        </>
      ),
      text: renderExcerpt(result.text),
      link: (
        <button
          type="button"
          className="link-button"
          onClick={() =>
            onOpen(
              { id: Date.now(), kind: 'devotional', devotional: result.book, section: result.section, unit: result.unit },
              group.kind === 'book' ? 'books' : 'devotionals',
            )
          }
        >
          {group.kind === 'book' ? 'Read this chapter' : 'Read this reading'}
        </button>
      ),
    }
  }

  return (
    <section
      className={`welcome welcome-search${isPage ? ' is-page' : ''}`}
      hidden={isHidden}
      aria-labelledby={`${queryId}-heading`}
    >
      {feeling !== undefined ? (
        <>
          <h1 id={`${queryId}-heading`}>How are you?</h1>
          {feeling ? (
            <p>
              You feel <strong>{feeling.word.toLowerCase()}</strong>. Here are Bible verses, commentaries, devotionals,
              books and songs for it, found with AI. Choose another feeling from the list under <em>How are you?</em> in the menu.
            </p>
          ) : (
            <p>
              Click <em>How are you?</em> in the menu and choose how you feel from the list that opens under it, and the
              whole site is searched with AI for it: Bible verses, commentaries, devotionals, books and songs that speak to that feeling.
            </p>
          )}
          <p className="option-note">
            An AI (Google&rsquo;s Gemini) suggests the Bible verses, and the rest are the passages nearest in meaning,
            closest first. It can be wrong, so read each one in its place.
          </p>
        </>
      ) : (
        <>
      {isPage ? <h1 id={`${queryId}-heading`}>Search everything</h1> : <h2 id={`${queryId}-heading`}>Search everything</h2>}
      <p>Search the Bible, the commentaries, the devotionals, the other resources, the Christian media, the maps and the FAQ at once.</p>
      <form className="book-search-form" onSubmit={handleSubmit}>
        <label htmlFor={queryId} className="visually-hidden">
          Words to search for
        </label>
        <div className="search-row">
          <input
            id={queryId}
            type="text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={effectiveMatchMode === 'ai' ? 'Example: the beatitudes' : 'Example "born again" or forgiveness'}
          />
          <button type="submit" className="primary-button" disabled={query.trim() === '' || isSearching}>
            {effectiveMatchMode === 'ai' ? 'Search with AI' : effectiveMatchMode === 'archive' ? 'Search the Internet Archive' : 'Search'}
          </button>
        </div>
        <div className="book-search-options">
          <label>
            Match{' '}
            <select value={effectiveMatchMode} onChange={(event) => setMatchMode(event.target.value as MatchMode)}>
              <option value="all">All the words</option>
              <option value="any">Any of the words</option>
              <option value="phrase">The exact phrase</option>
              {canUseAi && <option value="ai">Use AI to find related passages</option>}
              <option value="archive">Search the Internet Archive</option>
            </select>
          </label>
        </div>
        {effectiveMatchMode === 'archive' && (
          <p className="option-note">
            Searches inside the books and documents of the Internet Archive (archive.org), including its lending library
            of books still under copyright, which anyone can borrow free for an hour with an Archive account. The
            results open on archive.org.
          </p>
        )}
        {effectiveMatchMode === 'ai' && (
          <p className="option-note">
            AI finds what is closest in meaning to what you type, even in other words: an AI (Google&rsquo;s Gemini)
            suggests the Bible verses, and the commentaries, devotionals, other resources and songs are those nearest in
            meaning, closest first. It can be wrong, so read each one in its place.
          </p>
        )}
      </form>
        </>
      )}

      {errorMessage && <p className="error">{errorMessage}</p>}
      {isSearching && <p>Searching…</p>}
      {bibleUnavailable && !isSearching && (
        <p className="option-note">
          The AI could not suggest Bible verses just now (it was too busy); try the search again in a minute for them.
        </p>
      )}
      {searched?.matchMode === 'archive' && <ArchiveResults query={searched.query} kind="texts" searchId={archiveSearchId} />}
      {searched && searched.matchMode !== 'archive' && !isSearching && groups.length === 0 && !errorMessage && <p>Nothing was found.</p>}
      {searched && groups.length > 0 && (
        // One for the whole search (the owner's wish, 2026-11-17): every hit of every group, behind Show more too,
        // group after group in the order shown (the server gives 25 at a time).
        <ListSelectAll
          picks={listPicks}
          total={groups.reduce((sum, group) => sum + group.total, 0)}
          searchKey={JSON.stringify(searched)}
          fetchAll={async (limit) => {
            const items: ListItem[] = []
            for (const group of groups) {
              if (items.length >= limit) {
                break
              }
              const results: SiteSearchResult[] = await collectPages(
                (page) =>
                  searchEverything({ ...searched, kind: group.kind, page, perPage: 25 }, new AbortController().signal).then(
                    (found) => found.groups[0] ?? { results: [], total: 0 },
                  ),
                limit - items.length,
              )
              items.push(...results.map((result) => siteItem(result, group.kind)))
            }
            return items
          }}
        />
      )}
      {groups.map((group) => {
        const isOpen = openKinds.has(group.kind)
        const sectionId = `${queryId}-${group.kind}`
        return (
        <div key={group.kind} className={`welcome-search-group${isSearching ? ' is-loading' : ''}`}>
          <h3>
            <button
              type="button"
              className="welcome-search-heading"
              aria-expanded={isOpen}
              aria-controls={sectionId}
              onClick={() =>
                setOpenKinds((open) => {
                  const next = new Set(open)
                  if (next.has(group.kind)) {
                    next.delete(group.kind)
                  } else {
                    next.add(group.kind)
                  }
                  return next
                })
              }
            >
              <span className="welcome-search-arrow" aria-hidden="true">
                ▶
              </span>
              {groupTitles[group.kind]}
              {group.kind === 'bible' && group.translation ? ` (${group.translation})` : ''}
              <span className="welcome-search-count"> · {countLabel(group.kind, group.total)}</span>
            </button>
          </h3>
          <div id={sectionId} hidden={!isOpen}>
          <ul className="result-list book-results">
            {group.results.map((result, index) => {
              const hit = renderHit(group, result)
              return (
                <li key={index} className={listMember ? 'result book-result has-list-tick' : 'result book-result'}>
                  <div className="book-result-place">{hit.place}</div>
                  <p className="book-result-text">{hit.text}</p>
                  {hit.link}
                  <ListTick item={siteItem(result, group.kind)} picks={listPicks} />
                </li>
              )
            })}
          </ul>
          {group.results.length < group.total && (
            <button type="button" className="secondary-button welcome-search-more" disabled={loadingMore !== null} onClick={() => showMore(group)}>
              {loadingMore === group.kind ? 'Loading…' : `Show more ${hitWords[group.kind]}s`}
            </button>
          )}
          </div>
        </div>
        )
      })}
      <ListSaveBox picks={listPicks} />
    </section>
  )
}

export default WelcomeSearch
