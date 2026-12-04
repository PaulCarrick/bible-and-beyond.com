import { useEffect, useRef, useState } from 'react'
import type { FormEvent, PointerEvent as ReactPointerEvent } from 'react'
import { askSiteHelp } from './api'
import MarkdownText from './MarkdownText'

type Turn = { role: 'visitor' | 'assistant'; text: string }
type Place = { left: number; top: number }

// Where the popup and the robot button were dragged to, kept for the tab (both start at the bottom right).
const PLACE_KEY = 'siteHelpChatPlace'
const BUTTON_PLACE_KEY = 'siteHelpChatButtonPlace'
const MARGIN = 8
// A press that moves less than this is a click (it opens the chat), not a drag.
const DRAG_DISTANCE = 5

const opening: Turn = {
  role: 'assistant',
  text: 'Hello! Ask me how to use this site. For example: *How do I make a prayer request?* or *How do I see the original words of a verse?*',
}

function keptInside(place: Place, box: HTMLElement | null): Place {
  const width = box?.offsetWidth ?? 320
  const height = box?.offsetHeight ?? 420
  return {
    left: Math.min(Math.max(MARGIN, place.left), Math.max(MARGIN, window.innerWidth - width - MARGIN)),
    top: Math.min(Math.max(MARGIN, place.top), Math.max(MARGIN, window.innerHeight - height - MARGIN)),
  }
}

function savedPlace(key: string = PLACE_KEY): Place | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? 'null')
    return saved && typeof saved.left === 'number' && typeof saved.top === 'number' ? saved : null
  } catch {
    return null
  }
}

// The chat's helper: a small round robot in the site's blue and gold that floats, blinks and has a glowing antenna
// (the owner's request, 2026-12-04). It stands still for visitors who ask for less motion (App.css).
function HelperIcon() {
  return (
    <svg className="helper-icon" viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <g className="helper-icon-body">
        <line x1="32" y1="14" x2="32" y2="7" stroke="#1a6ebd" strokeWidth="2.5" strokeLinecap="round" />
        <circle className="helper-icon-light" cx="32" cy="6" r="3.5" fill="#e0a526" />
        <rect x="11" y="14" width="42" height="34" rx="15" fill="#1a6ebd" />
        <rect x="16" y="20" width="32" height="22" rx="10" fill="#eef4fb" />
        <g className="helper-icon-eyes">
          <ellipse cx="25" cy="30" rx="3.2" ry="4" fill="#1d2733" />
          <ellipse cx="39" cy="30" rx="3.2" ry="4" fill="#1d2733" />
          <circle cx="26.2" cy="28.6" r="1.1" fill="#fff" />
          <circle cx="40.2" cy="28.6" r="1.1" fill="#fff" />
        </g>
        <path d="M27 36.5 Q32 40.5 37 36.5" fill="none" stroke="#1d2733" strokeWidth="2" strokeLinecap="round" />
        <circle cx="20" cy="36" r="2" fill="#f2a7a7" opacity="0.8" />
        <circle cx="44" cy="36" r="2" fill="#f2a7a7" opacity="0.8" />
        <rect x="6" y="26" width="5" height="10" rx="2.5" fill="#e0a526" />
        <rect x="53" y="26" width="5" height="10" rx="2.5" fill="#e0a526" />
        <path d="M24 48 h16 l-3 6 h-10 z" fill="#1a6ebd" />
      </g>
    </svg>
  )
}

// The site-help chatbot (the owner's request, 2026-12-04): a small round button at the bottom right of every page
// opens a popup that can be dragged anywhere by its title bar. It answers only questions about using the site, from
// the Help page (ml-service/site_help_chat.py). The conversation stays while moving between pages; nothing is kept
// on the server.
function SiteHelpChat() {
  const [isOpen, setIsOpen] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([opening])
  const [question, setQuestion] = useState('')
  const [isAsking, setIsAsking] = useState(false)
  const [problem, setProblem] = useState('')
  // null: the bottom right (the start); else where it was dragged.
  const [place, setPlace] = useState<Place | null>(() => savedPlace())
  // The robot button's place once dragged (null: the bottom right).
  const [buttonPlace, setButtonPlace] = useState<Place | null>(() => savedPlace(BUTTON_PLACE_KEY))
  // Set when a press on the button became a drag, so the click that ends it does not open the chat.
  const wasDragged = useRef(false)
  const panel = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const openButton = useRef<HTMLButtonElement>(null)
  const messages = useRef<HTMLDivElement>(null)
  const drag = useRef<{ dx: number; dy: number } | null>(null)

  useEffect(() => {
    if (isOpen) {
      input.current?.focus()
    }
  }, [isOpen])

  useEffect(() => {
    messages.current?.scrollTo({ top: messages.current.scrollHeight })
  }, [turns, isAsking, isOpen])

  // A smaller window keeps a moved robot on the screen too.
  useEffect(() => {
    if (!buttonPlace) {
      return
    }
    const keep = () => setButtonPlace((current) => (current ? keptInside(current, openButton.current) : current))
    window.addEventListener('resize', keep)
    return () => window.removeEventListener('resize', keep)
  }, [buttonPlace])

  // A smaller window (a phone turned, a window resized) keeps a moved popup on the screen.
  useEffect(() => {
    if (!place) {
      return
    }
    const keep = () => setPlace((current) => (current ? keptInside(current, panel.current) : current))
    window.addEventListener('resize', keep)
    return () => window.removeEventListener('resize', keep)
  }, [place])

  // Dragging the robot (the owner's request, 2026-12-04): a press that moves is a drag; a still one is a click.
  function startButtonDrag(event: ReactPointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) {
      return
    }
    const button = event.currentTarget
    const box = button.getBoundingClientRect()
    const start = { x: event.clientX, y: event.clientY }
    const offset = { dx: event.clientX - box.left, dy: event.clientY - box.top }
    let moved = false
    wasDragged.current = false
    const move = (moving: PointerEvent) => {
      if (!moved && Math.hypot(moving.clientX - start.x, moving.clientY - start.y) < DRAG_DISTANCE) {
        return
      }
      moved = true
      wasDragged.current = true
      setButtonPlace(keptInside({ left: moving.clientX - offset.dx, top: moving.clientY - offset.dy }, button))
    }
    const stop = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', stop)
      if (moved) {
        setButtonPlace((current) => {
          if (current) {
            sessionStorage.setItem(BUTTON_PLACE_KEY, JSON.stringify(current))
          }
          return current
        })
      }
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', stop)
  }

  // The popup opens beside the robot (its bottom right at the robot's) until the popup itself is dragged.
  function besideButton(): Place | null {
    if (!buttonPlace) {
      return null
    }
    const size = 58 // the button, 3.6rem
    const width = Math.min(352, window.innerWidth - 16)
    const height = Math.min(480, window.innerHeight - 32)
    return keptInside({ left: buttonPlace.left + size - width, top: buttonPlace.top + size - height }, null)
  }

  function close() {
    setIsOpen(false)
    openButton.current?.focus()
  }

  function startDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if ((event.target as HTMLElement).closest('button') || !panel.current) {
      return
    }
    const box = panel.current.getBoundingClientRect()
    drag.current = { dx: event.clientX - box.left, dy: event.clientY - box.top }
    const move = (moved: PointerEvent) => {
      if (drag.current) {
        setPlace(keptInside({ left: moved.clientX - drag.current.dx, top: moved.clientY - drag.current.dy }, panel.current))
      }
    }
    const stop = () => {
      drag.current = null
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', stop)
      setPlace((current) => {
        if (current) {
          sessionStorage.setItem(PLACE_KEY, JSON.stringify(current))
        }
        return current
      })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', stop)
    event.preventDefault()
  }

  async function ask(event: FormEvent) {
    event.preventDefault()
    const words = question.trim()
    if (!words || isAsking) {
      return
    }
    setProblem('')
    setQuestion('')
    const history = turns.slice(1)
    setTurns([...turns, { role: 'visitor', text: words }])
    setIsAsking(true)
    try {
      const answer = await askSiteHelp(words, history)
      setTurns((current) => [...current, { role: 'assistant', text: answer }])
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsAsking(false)
      input.current?.focus()
    }
  }

  if (!isOpen) {
    return (
      <button
        ref={openButton}
        type="button"
        className="site-help-chat-button"
        aria-label="How can I help? Open the help chat about using this site"
        title="How can I help? Ask me about using this site. Drag me to move me."
        style={buttonPlace ? { left: buttonPlace.left, top: buttonPlace.top, right: 'auto', bottom: 'auto' } : undefined}
        onPointerDown={startButtonDrag}
        onClick={() => {
          if (wasDragged.current) {
            wasDragged.current = false
            return
          }
          setIsOpen(true)
        }}
      >
        <HelperIcon />
      </button>
    )
  }

  return (
    <div
      ref={panel}
      className="site-help-chat"
      role="dialog"
      aria-label="Help chat"
      style={(() => {
        const shown = place ?? besideButton()
        return shown ? { left: shown.left, top: shown.top, right: 'auto', bottom: 'auto' } : undefined
      })()}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          close()
        }
      }}
    >
      <div className="site-help-chat-title" onPointerDown={startDrag}>
        <strong>Help chat</strong>
        <span className="site-help-chat-hint">drag to move</span>
        <button type="button" className="site-help-chat-close" aria-label="Close the help chat" onClick={close}>
          ×
        </button>
      </div>
      <div className="site-help-chat-messages" ref={messages} aria-live="polite">
        {turns.map((turn, index) => (
          <div key={index} className={`site-help-chat-turn is-${turn.role}`}>
            {turn.role === 'assistant' ? <MarkdownText markdown={turn.text} /> : <p>{turn.text}</p>}
          </div>
        ))}
        {isAsking && <div className="site-help-chat-turn is-assistant is-waiting">Thinking…</div>}
        {problem && <p className="error" role="alert">{problem}</p>}
      </div>
      <form className="site-help-chat-form" onSubmit={ask}>
        <input
          ref={input}
          type="text"
          value={question}
          maxLength={500}
          placeholder="Ask about using this site"
          aria-label="Your question about using this site"
          onChange={(event) => setQuestion(event.target.value)}
        />
        <button type="submit" className="primary-button small-button" disabled={isAsking || !question.trim()}>
          Ask
        </button>
      </form>
      <div className="site-help-chat-foot">
        <span>Answers come from an AI that reads the Help page, and may be wrong.</span>
        {turns.length > 1 && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setTurns([opening])
              setProblem('')
            }}
          >
            Start over
          </button>
        )}
      </div>
    </div>
  )
}

export default SiteHelpChat
