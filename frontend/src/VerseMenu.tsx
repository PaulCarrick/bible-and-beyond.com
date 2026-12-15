import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import type { ContextKind } from './types'
import { fullVerseAddress, openVerseInNewTab, wantsNewTab } from './verseAddress'
import type { VerseInBible } from './verseAddress'

export interface VerseMenuItem {
  // A window to open, 'listen': read aloud from this verse (the Bible reader; useReadAloud.ts), or 'copyLink':
  // copy the verse's whole address, which the menu does itself.
  kind: ContextKind | 'listen' | 'copyLink'
  label: string
  // Shows the verse itself (Show in Context, Full Chapter), so Shift, Ctrl or Cmd with a click, or the middle
  // button, opens the verse in the Bible reader in a new tab instead.
  opensVerse?: boolean
}

interface VerseMenuProps {
  // Where the menu opens: the pointer, or the corner of the verse number for a keyboard or a tap.
  x: number
  y: number
  // The verse the menu is about, such as "John 3:16".
  heading: string
  items: VerseMenuItem[]
  // The verse, for the items that can open it in a new tab.
  verse: VerseInBible
  onChoose: (kind: ContextKind | 'listen') => void
  onClose: () => void
}

const edgeMargin = 8
// How long "Link copied" shows before the menu closes.
const copiedMilliseconds = 1200

// A small menu of what can be done with a verse. It opens at the pointer and stays inside the window.
// Arrow keys move through it, Enter chooses, Escape or a click elsewhere closes it.
function VerseMenu({ x, y, heading, items, verse, onChoose, onClose }: VerseMenuProps) {
  const menu = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState({ left: x, top: y })
  // After Copy verse link: copied, or the address to copy by hand when the browser would not let the page copy it.
  const [copied, setCopied] = useState<{ done: boolean; address: string } | null>(null)

  useLayoutEffect(() => {
    const box = menu.current?.getBoundingClientRect()
    if (box) {
      setPosition({
        left: Math.max(edgeMargin, Math.min(x, window.innerWidth - box.width - edgeMargin)),
        top: Math.max(edgeMargin, Math.min(y, window.innerHeight - box.height - edgeMargin)),
      })
    }
  }, [x, y, copied])

  useEffect(() => {
    if (!copied?.done) {
      return
    }
    const timer = window.setTimeout(onClose, copiedMilliseconds)
    return () => window.clearTimeout(timer)
  }, [copied, onClose])

  async function copyLink() {
    const address = fullVerseAddress(verse.translation, verse.book, verse.chapter, verse.verse)
    try {
      await navigator.clipboard.writeText(address)
      setCopied({ done: true, address })
    } catch {
      setCopied({ done: false, address })
    }
  }

  useEffect(() => {
    menu.current?.querySelector<HTMLButtonElement>('button')?.focus()
    function closeOnOutsideClick(event: MouseEvent) {
      if (menu.current && !menu.current.contains(event.target as Node)) {
        onClose()
      }
    }
    // Scrolling or resizing would leave the menu away from its verse.
    window.addEventListener('mousedown', closeOnOutsideClick)
    window.addEventListener('scroll', onClose, { passive: true })
    window.addEventListener('resize', onClose)
    return () => {
      window.removeEventListener('mousedown', closeOnOutsideClick)
      window.removeEventListener('scroll', onClose)
      window.removeEventListener('resize', onClose)
    }
  }, [onClose])

  function handleKeyDown(event: ReactKeyboardEvent) {
    const buttons = [...(menu.current?.querySelectorAll<HTMLButtonElement>('button') ?? [])]
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      buttons[(index + 1) % buttons.length]?.focus()
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      buttons[(index - 1 + buttons.length) % buttons.length]?.focus()
    } else if (event.key === 'Home') {
      event.preventDefault()
      buttons[0]?.focus()
    } else if (event.key === 'End') {
      event.preventDefault()
      buttons[buttons.length - 1]?.focus()
    } else if (event.key === 'Tab') {
      event.preventDefault()
      onClose()
    }
  }

  return (
    <div
      ref={menu}
      className="verse-menu"
      role="menu"
      aria-label={`Options for ${heading}`}
      style={{ left: position.left, top: position.top }}
      onKeyDown={handleKeyDown}
      onContextMenu={(event) => event.preventDefault()}
    >
      <div className="verse-menu-heading">{heading}</div>
      {items.map((item) => (
        <button
          type="button"
          role="menuitem"
          key={item.kind}
          className="verse-menu-item"
          onClick={(event) => {
            if (item.kind === 'copyLink') {
              void copyLink()
            } else if (item.opensVerse && wantsNewTab(event)) {
              openVerseInNewTab(verse)
              onClose()
            } else {
              onChoose(item.kind as ContextKind | 'listen')
            }
          }}
          onAuxClick={(event) => {
            if (item.opensVerse && event.button === 1) {
              event.preventDefault()
              openVerseInNewTab(verse)
              onClose()
            }
          }}
        >
          {item.kind === 'copyLink' && copied?.done ? 'Link copied ✓' : item.label}
        </button>
      ))}
      {copied && !copied.done && (
        <div className="verse-menu-copy">
          Copy this link:
          <input
            type="text"
            readOnly
            value={copied.address}
            aria-label="The verse's link"
            onFocus={(event) => event.currentTarget.select()}
            ref={(input) => input?.focus()}
          />
        </div>
      )}
    </div>
  )
}

export default VerseMenu
