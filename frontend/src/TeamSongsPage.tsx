import { useEffect, useMemo, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from 'pdfjs-dist'
import type { PDFViewer } from 'pdfjs-dist/web/pdf_viewer.mjs'
import { fetchPlanSongs, fetchTeamSongs, teamSongItemAddress } from './api'
import type { TeamSong, TeamSongLibrary, TeamSongView } from './api'
import { loadViewer } from './MyFormFill'

// What is shown of one item: its id (a song item's number, or "p" and a number for a file from a plan), how and what.
interface Shown {
  id: string
  view: TeamSongView
  name: string
}

const NOT_VIEWABLE = 'This file can’t be viewed here.'

// The right-click menu offers "Save as" on pictures, recordings and videos, so it is turned off on them.
function blockMenu(event: MouseEvent) {
  event.preventDefault()
}

// Does the song have every word typed (any case, any part of a word), in its title, author or an arrangement's name?
// With nothing typed in Find songs, the songs are shown this many at a time (2026-12-20, the owner's choice: the
// library has 700+ songs).
const PAGE_SIZE = 20

function matches(song: TeamSong, words: string[]): boolean {
  const text = [song.title, song.author, ...song.arrangements.map((arrangement) => arrangement.name)].join(' ').toLowerCase()
  return words.every((word) => text.includes(word))
}

// A PDF drawn in the page with PDF.js, with no download or print button (the owner's rule: view only).
function PdfView({ address }: { address: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const viewerRef = useRef<HTMLDivElement>(null)
  const [isShown, setIsShown] = useState(false)
  const [problem, setProblem] = useState('')

  useEffect(() => {
    let isCurrent = true
    let loadingTask: PDFDocumentLoadingTask | null = null
    let pdfViewer: PDFViewer | null = null
    let resizeObserver: ResizeObserver | null = null

    async function show() {
      const [{ pdfjs, viewer }, response] = await Promise.all([
        loadViewer(),
        fetch(address, { credentials: 'include' }),
      ])
      if (!response.ok) {
        throw new Error(response.status === 502 ? 'Planning Center did not send the file. Please try again in a moment.' : 'The file could not be opened. Please try again.')
      }
      const data = new Uint8Array(await response.arrayBuffer())
      if (!isCurrent || !containerRef.current || !viewerRef.current) {
        return
      }
      loadingTask = pdfjs.getDocument({ data })
      const pdfDocument = await loadingTask.promise
      if (!isCurrent || !containerRef.current || !viewerRef.current) {
        return
      }
      const eventBus = new viewer.EventBus()
      const linkService = new viewer.PDFLinkService({ eventBus, externalLinkTarget: viewer.LinkTarget.BLANK })
      const shownViewer = new viewer.PDFViewer({
        container: containerRef.current,
        viewer: viewerRef.current,
        eventBus,
        linkService,
        annotationMode: pdfjs.AnnotationMode.ENABLE,
        textLayerMode: 0,
      })
      pdfViewer = shownViewer
      linkService.setViewer(shownViewer)
      eventBus.on('pagesinit', () => {
        shownViewer.currentScaleValue = 'page-width'
        if (isCurrent) {
          setIsShown(true)
        }
      })
      shownViewer.setDocument(pdfDocument)
      linkService.setDocument(pdfDocument)
      resizeObserver = new ResizeObserver(() => {
        if (shownViewer.currentScaleValue === 'page-width') {
          shownViewer.currentScaleValue = 'page-width'
        }
      })
      resizeObserver.observe(containerRef.current)
    }

    show().catch((error: Error) => {
      if (isCurrent) {
        setProblem(error.message || 'The file could not be opened. Please try again.')
      }
    })
    return () => {
      isCurrent = false
      resizeObserver?.disconnect()
      pdfViewer?.setDocument(null as unknown as PDFDocumentProxy)
      void loadingTask?.destroy()
    }
  }, [address])

  return (
    <div className="my-form-pdf-frame team-song-pdf" onContextMenu={blockMenu}>
      <div ref={containerRef} className="my-form-pdf" tabIndex={-1}>
        <div ref={viewerRef} className="pdfViewer" />
      </div>
      {!isShown && !problem && <p className="my-form-pdf-loading">Opening the file… The first time can take a moment.</p>}
      {problem && <p className="my-form-pdf-loading error">{problem}</p>}
    </div>
  )
}

// Words (lyrics or a chord chart typed in Planning Center, or a text file), shown as written.
function TextView({ address }: { address: string }) {
  const [text, setText] = useState<string | null>(null)
  const [problem, setProblem] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    fetch(address, { credentials: 'include', signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error('The words could not be opened. Please try again.')
        }
        setText(await response.text())
      })
      .catch((error: Error) => {
        if (error.name !== 'AbortError') {
          setProblem(error.message)
        }
      })
    return () => controller.abort()
  }, [address])

  if (problem) {
    return <p className="error">{problem}</p>
  }
  if (text === null) {
    return <p className="field-hint">Opening…</p>
  }
  return <pre className="team-song-text">{text}</pre>
}

function ItemView({ shown }: { shown: Shown }) {
  const address = teamSongItemAddress(shown.id)
  switch (shown.view) {
    case 'text':
      return <TextView address={address} />
    case 'pdf':
      return <PdfView address={address} />
    case 'image':
      return <img className="team-song-image" src={address} alt={shown.name} onContextMenu={blockMenu} draggable={false} />
    case 'audio':
      return <audio className="team-song-audio" controls preload="none" controlsList="nodownload" onContextMenu={blockMenu} src={address} />
    case 'video':
      return (
        <video
          className="team-song-video"
          controls
          preload="none"
          controlsList="nodownload"
          disablePictureInPicture
          onContextMenu={blockMenu}
          src={address}
        />
      )
    default:
      return <p className="field-hint">{NOT_VIEWABLE}</p>
  }
}

// Team songs (2026-12-20, the owner's request): the Planning Center songs for a member of a team whose Can View Songs
// box is ticked, from the account menu. Each song's arrangements with their lyrics, chord charts and attachments, then
// the files and links on the songs of the last few and next few plans. Everything is viewed in the page: nothing
// offers a download.
//
// With a plan (2026-12-21, the owner's request: a Songs button on a My schedule item of a team that may view songs),
// only that plan's songs, in its order, every one listed, with a way back to My schedule.
interface TeamSongsPageProps {
  planId?: string
  onBack?: () => void
}

function planHeading(library: TeamSongLibrary): string {
  const plan = library.plan
  if (!plan) {
    return 'Songs for the plan'
  }
  const parts: string[] = []
  if (plan.date) {
    const [year, month, day] = plan.date.split('-').map(Number)
    parts.push(new Date(year, month - 1, day).toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' }))
  }
  if (plan.service_type) {
    parts.push(plan.service_type)
  }
  return parts.length ? `Songs for ${parts.join(' · ')}` : 'Songs for the plan'
}

function TeamSongsPage({ planId, onBack }: TeamSongsPageProps = {}) {
  const isPlan = Boolean(planId)
  const [library, setLibrary] = useState<TeamSongLibrary | null>(null)
  const [problem, setProblem] = useState('')
  const [query, setQuery] = useState('')
  const [shownCount, setShownCount] = useState(PAGE_SIZE)
  const [shown, setShown] = useState<Shown | null>(null)

  useEffect(() => {
    let isCurrent = true
    const request = planId ? fetchPlanSongs(planId) : fetchTeamSongs()
    request
      .then((found) => {
        if (isCurrent) {
          setLibrary(found)
        }
      })
      .catch((error: Error) => {
        if (isCurrent) {
          setProblem(error.message)
        }
      })
    return () => {
      isCurrent = false
    }
  }, [planId])

  const words = useMemo(() => query.toLowerCase().split(/\s+/).filter(Boolean), [query])
  const songs = useMemo(() => (library?.songs ?? []).filter((song) => matches(song, words)), [library, words])
  const planFiles = useMemo(
    () => (library?.plan_files ?? []).filter((file) => words.every((word) => file.label.toLowerCase().includes(word))),
    [library, words],
  )
  const planLinks = useMemo(
    () => (library?.plan_links ?? []).filter((link) => words.every((word) => link.label.toLowerCase().includes(word))),
    [library, words],
  )

  function toggle(item: Shown) {
    setShown((current) => (current?.id === item.id ? null : item))
  }

  function itemButton(item: Shown, label: string) {
    const isOpen = shown?.id === item.id
    return (
      <>
        <button
          type="button"
          className="link-button team-song-item-button"
          aria-expanded={item.view ? isOpen : undefined}
          disabled={!item.view}
          onClick={() => toggle(item)}
        >
          {label}
        </button>
        {!item.view && <span className="field-hint"> (can’t be viewed here)</span>}
        {isOpen && item.view && (
          <div className="team-song-view">
            <ItemView shown={item} />
          </div>
        )}
      </>
    )
  }

  return (
    <section className="team-songs-page">
      {onBack && (
        <p>
          <button type="button" className="secondary-button small-button" onClick={onBack}>← Back to My schedule</button>
        </p>
      )}
      <h1>{isPlan && library ? planHeading(library) : isPlan ? 'Songs for the plan' : 'Team songs'}</h1>
      <p>
        {isPlan ? 'The songs of this plan in Planning Center, in its order.' : 'The songs from Planning Center, for your team.'}
        {' '}Open a song to see its arrangements, then choose the lyrics, a chord chart or a file to view it here. The
        first time a file is opened it is fetched from Planning Center, which can take a moment; if it does not open, try
        again.
      </p>
      {problem && <p className="error" role="alert">{problem}</p>}
      {!library && !problem && <p>Loading the songs…</p>}
      {library && (
        <>
          <label className="team-songs-find">
            Find songs{' '}
            <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Title, author or arrangement" />
          </label>
          <h2>Songs</h2>
          {library.songs.length === 0 && <p>{isPlan ? 'This plan has no songs here yet.' : 'There are no songs yet.'}</p>}
          {isPlan && (library.missing ?? []).length > 0 && (
            <p className="field-hint">
              Also on the plan, but not yet in the songs here (a Sync songs brings them in): {(library.missing ?? []).join(', ')}.
            </p>
          )}
          {words.length > 0 && songs.length === 0 && library.songs.length > 0 && <p>No song has those words.</p>}
          {!isPlan && words.length === 0 && songs.length > PAGE_SIZE && (
            <p className="field-hint">
              The first {PAGE_SIZE} of {songs.length} songs are listed. If yours is not here, type its name in Find songs.
            </p>
          )}
          <div className="team-songs-list">
            {(words.length > 0 || isPlan ? songs : songs.slice(0, shownCount)).map((song) => (
              <details key={song.id} className="team-song">
                <summary>
                  <span className="team-song-title">{song.title}</span>
                  {song.author && <span className="team-song-author"> · {song.author}</span>}
                </summary>
                {song.arrangements.map((arrangement) => (
                  <div key={arrangement.id} className="team-song-arrangement">
                    <h3>{arrangement.name}</h3>
                    {arrangement.items.length === 0 && arrangement.links.length === 0 ? (
                      <p className="field-hint">Nothing for this arrangement yet.</p>
                    ) : (
                      <ul>
                        {arrangement.items.map((item) => (
                          <li key={item.id}>
                            {itemButton(
                              { id: item.id, view: item.view, name: item.name },
                              item.name === item.kind_name ? item.kind_name : `${item.kind_name}: ${item.name}`,
                            )}
                          </li>
                        ))}
                        {arrangement.links.map((link, index) => (
                          <li key={`link-${index}`}>
                            <a href={link.url} target="_blank" rel="noopener noreferrer">{link.label}</a>
                            {' '}<span className="field-hint">(opens in a new tab)</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </details>
            ))}
          </div>
          {!isPlan && words.length === 0 && songs.length > shownCount && (
            <p className="team-songs-more">
              Showing {shownCount} of {songs.length} songs. If the one you want is not listed, type its name in Find songs
              above.{' '}
              <button type="button" className="secondary-button small-button" onClick={() => setShownCount((count) => count + PAGE_SIZE)}>
                Show {Math.min(PAGE_SIZE, songs.length - shownCount)} more
              </button>
            </p>
          )}
          {library.plan_files.length > 0 && (
            <>
              <h2>Files from plans</h2>
              {planFiles.length === 0 ? <p>No file has those words.</p> : (
                <ul className="team-songs-plan-list">
                  {planFiles.map((file) => (
                    <li key={file.id}>{itemButton({ id: file.id, view: file.view, name: file.label }, file.label)}</li>
                  ))}
                </ul>
              )}
            </>
          )}
          {library.plan_links.length > 0 && (
            <>
              <h2>Links from plans</h2>
              {planLinks.length === 0 ? <p>No link has those words.</p> : (
                <ul className="team-songs-plan-list">
                  {planLinks.map((link, index) => (
                    <li key={`${link.url}-${index}`}>
                      <a href={link.url} target="_blank" rel="noopener noreferrer">{link.label}</a>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}

export default TeamSongsPage
