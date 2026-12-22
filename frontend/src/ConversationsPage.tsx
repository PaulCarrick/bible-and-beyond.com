import { useContext, useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { AccountContext } from './AccountContext'
import { fetchConversationPage, fetchPrayerChain, type PrayerChainRequest } from './api'
import ConversationPostCard from './ConversationPostCard'
import ConversationPostForm from './ConversationPostForm'
import { currentPrayerChainRequests, fetchCurrentPrayers } from './currentPrayers'
import PrayerChainCard from './PrayerChainCard'
import PrayerListEmailPanel from './PrayerListEmailPanel'
import MessageRequestsBox from './MessageRequestsBox'
import type { ConversationBoard, ConversationPage, ConversationPost } from './types'

interface ConversationsPageProps {
  // Which board this page shows: Conversations, or the Prayer Wall. Each shows only its own posts.
  board?: ConversationBoard
  // The page stays mounted while another is open, so a half-written post is not lost.
  isHidden: boolean
}

// What each board calls itself; everything else about the two pages is the same.
const boardWords: Record<ConversationBoard, { heading: string; intro: string; write: string; none: string }> = {
  conversations: {
    heading: 'Conversations',
    intro: 'Posts by members of this site, newest first, with their replies. Anyone can read and search them.',
    write: 'Write a post',
    none: 'Nobody has written a post yet.',
  },
  prayer: {
    heading: 'Prayer Wall',
    intro:
      'Prayer requests and praises from members of this site, newest first, with their replies. Anyone can read and search them, and pray along. A request can be posted anonymously, or privately (seen only by its author and the site owner).',
    write: 'Share a prayer request',
    none: 'There are no current prayer requests.',
  },
}

const postsPerPage = 10

// What the list shows: a post of the board or, on the Prayer Wall, one of the Prayer Chain's requests.
type ListEntry = { date: string; post: ConversationPost } | { date: string; request: PrayerChainRequest }

// Conversations: posts by the site's members, newest first, each with its replies. Anyone may read and search them,
// logged in or not (the owner's choice, 2026-11-14). Only accounts an administrator allowed (use_conversations; the
// server checks too, and says so in can_post) may write posts and replies and change or delete their own.
// The page asks search engines not to index it (members' names are on it); it is not in the sitemap either.
function ConversationsPage({ board = 'conversations', isHidden }: ConversationsPageProps) {
  const words = boardWords[board]
  const { user, onNavigate } = useContext(AccountContext)
  // isWhole: every post is in it, not one page of them (the Prayer Wall's current prayers).
  const [result, setResult] = useState<(ConversationPage & { isWhole: boolean }) | null>(null)
  // The Prayer Chain's requests from Planning Center, and the account they were given to: only the server decides who
  // gets them. Kept only while the Prayer Wall is shown, and never shown to another account.
  const [prayerChain, setPrayerChain] = useState<{ userId: number; requests: PrayerChainRequest[] } | null>(null)
  // What is typed in the search box, and what the list is actually searched for (set when it is submitted).
  const [searchText, setSearchText] = useState('')
  const [query, setQuery] = useState('')
  const [onlyMine, setOnlyMine] = useState(false)
  const [page, setPage] = useState(1)
  // Changed to ask for the list again (after a post is added or deleted).
  const [reload, setReload] = useState(0)
  const [errorMessage, setErrorMessage] = useState('')
  const [isWriting, setIsWriting] = useState(false)
  // From the server's answer, so it is right even before the account has loaded.
  const canPost = result?.can_post === true
  const userId = user?.id ?? null
  const searchWords = useMemo(() => query.split(/\s+/).filter((word) => word !== ''), [query])

  // While the page is shown, ask search engines not to index it (it shows members' names).
  useEffect(() => {
    if (isHidden) {
      return
    }
    const robots = document.createElement('meta')
    robots.name = 'robots'
    robots.content = 'noindex'
    document.head.appendChild(robots)
    return () => robots.remove()
  }, [isHidden])

  useEffect(() => {
    if (board !== 'prayer' || isHidden || userId === null) {
      return
    }
    let isCurrent = true
    fetchPrayerChain()
      .then((requests) => {
        if (isCurrent) {
          setPrayerChain({ userId, requests })
        }
      })
      // The wall shows its own prayers whatever happens to these.
      .catch(() => undefined)
    return () => {
      isCurrent = false
      setPrayerChain(null)
    }
  }, [board, isHidden, userId])

  useEffect(() => {
    if (isHidden) {
      return
    }
    const controller = new AbortController()
    // The Prayer Wall leaves out answered and old prayers, except among the member's own, so they can still reach them.
    const isWhole = board === 'prayer' && !onlyMine
    const loading =
      isWhole
        ? fetchCurrentPrayers(query, controller.signal)
        : fetchConversationPage({ board, query, onlyMine, page, perPage: postsPerPage }, controller.signal)
    loading
      .then((loaded) => {
        // Deleting the last post of the last page leaves that page empty: show the one before.
        if (!isWhole && loaded.posts.length === 0 && loaded.total > 0 && page > 1) {
          setPage(Math.ceil(loaded.total / postsPerPage))
        } else {
          setErrorMessage('')
          setResult({ ...loaded, isWhole })
        }
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setErrorMessage(error.message)
        }
      })
    return () => controller.abort()
  }, [board, isHidden, userId, query, onlyMine, page, reload])

  function handleSearch(event: FormEvent) {
    event.preventDefault()
    setQuery(searchText.trim())
    setPage(1)
  }

  function clearSearch() {
    setSearchText('')
    setQuery('')
    setPage(1)
  }

  const requests =
    result?.isWhole && prayerChain !== null && prayerChain.userId === userId
      ? currentPrayerChainRequests(prayerChain.requests, searchWords)
      : []
  const total = (result?.total ?? 0) + requests.length
  const pageCount = Math.max(1, Math.ceil(total / postsPerPage))
  // The whole list is paged here, so its last page may go away while it is open.
  const shownPage = result?.isWhole ? Math.min(page, pageCount) : page
  let entries: ListEntry[] = (result?.posts ?? []).map((post) => ({ date: post.created_at, post }))
  if (requests.length > 0) {
    entries.push(...requests.map((request) => ({ date: request.date, request })))
    entries.sort((first, second) => new Date(second.date).getTime() - new Date(first.date).getTime())
  }
  if (result?.isWhole) {
    entries = entries.slice((shownPage - 1) * postsPerPage, shownPage * postsPerPage)
  }
  const isFiltered = query !== '' || onlyMine

  return (
    <div className="notes-page conversations-page" hidden={isHidden}>
      <h1>{words.heading}</h1>
      <p>{words.intro}</p>
      {board === 'prayer' && (
        <p>
          Answered prayers, and those with no activity for six months, are not shown.
          {canPost && ' Your own are still under “Only my posts”.'}
        </p>
      )}
      {/* Anyone with an account may get the requests by email; posting still needs an invitation. */}
      {board === 'prayer' && <PrayerListEmailPanel />}
      {result !== null && !canPost && (
        <p className="conversation-readers-note">
          Members the site has invited can write posts and reply.{' '}
          {user === null ? (
            <>
              If you are one,{' '}
              <button type="button" className="link-button" onClick={() => onNavigate('login')}>
                log in
              </button>
              ; to ask to join, use the{' '}
            </>
          ) : (
            <>To ask to join, use the </>
          )}
          <button type="button" className="link-button" onClick={() => onNavigate('contact')}>
            Contact
          </button>{' '}
          page.
        </p>
      )}
      {/* Requests from people who would like to send this member posts (2026-11-23). */}
      {board === 'conversations' && userId !== null && (
        <MessageRequestsBox isHidden={isHidden} onAnswered={() => setReload((count) => count + 1)} />
      )}
      {canPost && (
        <>
          <p>Every member can reply to any post; only you can change or delete your own posts and replies.</p>
          <div className="notes-toolbar">
            <label className="inline-label">
              <input
                type="checkbox"
                checked={onlyMine}
                onChange={(event) => {
                  setOnlyMine(event.target.checked)
                  setPage(1)
                }}
              />
              Only my posts
            </label>
            {!isWriting && (
              <button type="button" className="primary-button" onClick={() => setIsWriting(true)}>
                {words.write}
              </button>
            )}
          </div>
        </>
      )}

      {/* Kept in the page while closed, so a half-written post stays and the editor is never made twice. */}
      <section className="conversation-new" hidden={!canPost || !isWriting} aria-label={words.write}>
        <h2>{words.write}</h2>
        <ConversationPostForm
          board={board}
          onSaved={() => {
            // The new post is the newest: show the list from its start, without a search that hides it.
            setSearchText('')
            setQuery('')
            setPage(1)
            setReload((count) => count + 1)
            setIsWriting(false)
          }}
          onCancel={() => setIsWriting(false)}
        />
      </section>

      <form className="notes-search" role="search" onSubmit={handleSearch}>
        <input
          type="search"
          value={searchText}
          maxLength={200}
          placeholder="Search the posts"
          aria-label="Search the posts by title, text, author or replies"
          onChange={(event) => setSearchText(event.target.value)}
        />
        <button type="submit" className="primary-button">
          Search
        </button>
        {(query !== '' || searchText !== '') && (
          <button type="button" className="secondary-button" onClick={clearSearch}>
            Clear search
          </button>
        )}
      </form>

      {errorMessage && <p className="error">{errorMessage}</p>}
      {result === null && !errorMessage && <p>Loading…</p>}
      {result !== null && (
        <p className="notes-count" role="status">
          {total === 0
            ? isFiltered
              ? 'No posts match.'
              : words.none
            : `${total} ${total === 1 ? 'post' : 'posts'}${isFiltered ? (total === 1 ? ' matches' : ' match') : ''}${
                query !== '' ? ` “${query}”` : ''
              }.`}
        </p>
      )}
      {entries.length > 0 && (
        <ul className="note-list">
          {entries.map((entry) => 'request' in entry ? (
            <PrayerChainCard key={`prayer-chain-${entry.request.id}`} request={entry.request} highlightTerms={searchWords} />
          ) : (
            <ConversationPostCard
              key={entry.post.id}
              post={entry.post}
              highlightTerms={searchWords}
              canReply={canPost}
              onChanged={(changed) => {
                setResult((current) =>
                  current ? { ...current, posts: current.posts.map((post) => (post.id === changed.id ? changed : post)) } : current,
                )
                // A prayer just marked answered leaves the list.
                if (changed.answered_at !== null && !onlyMine) {
                  setReload((count) => count + 1)
                }
              }}
              onDeleted={() => setReload((count) => count + 1)}
            />
          ))}
        </ul>
      )}

      {result !== null && pageCount > 1 && (
        <nav className="pagination" aria-label="Pages of posts">
          <button type="button" disabled={shownPage <= 1} onClick={() => setPage(1)}>
            First
          </button>
          <button type="button" disabled={shownPage <= 1} onClick={() => setPage(shownPage - 1)}>
            Previous
          </button>
          <span>
            Page {shownPage} of {pageCount}
          </span>
          <button type="button" disabled={shownPage >= pageCount} onClick={() => setPage(shownPage + 1)}>
            Next
          </button>
          <button type="button" disabled={shownPage >= pageCount} onClick={() => setPage(pageCount)}>
            Last
          </button>
        </nav>
      )}
    </div>
  )
}

export default ConversationsPage
