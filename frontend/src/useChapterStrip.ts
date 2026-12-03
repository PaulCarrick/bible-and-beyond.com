import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

// A neighbour of a chapter: where to read on to (or back to), across book boundaries.
export interface StripNeighbour {
  book_number: number
  chapter: number
}

export interface StripChapter {
  book_number: number
  chapter: number
  previous: StripNeighbour | null
  next: StripNeighbour | null
}

// Far-off chapters are dropped so a long read does not pile up thousands of elements.
const defaultMaximumChapters = 9
// Start loading the next chapter this long before it would scroll into view.
const loadAheadPixels = 1200
const loadAheadMargin = `${loadAheadPixels}px 0px`
// After a jump to the top, chapters are not added above until the reader has scrolled this far down.
const releaseTopDistance = 800

export function chapterKey(book: number, chapter: number) {
  return `${book}:${chapter}`
}

// Continuous reading: chapters one after another that grow as the reader scrolls, up or down.
//
// start() loads the chapter to read first. After that the chapters before and after it are loaded
// when their ends come near, so the reader can scroll on past the starting point in either
// direction. Loading chapters above the screen must not move what is being read, so the chapter at
// the top of the screen is remembered before the change and put back at the same place after it.
//
// load fetches one chapter. Put the element returned by topSentinel and bottomSentinel at the
// ends of the list, and give each chapter's element the ref from registerChapter(book, chapter).
//
// maximumChapters (9 when not given) is how many chapters are kept on the page. Below the usual number (2 for a
// YouVersion Bible, the owner's rule), chapters are
// only added in the direction the reader is scrolling, so two short chapters that both fit the screen cannot make
// the reader load and drop them back and forth.
export function useChapterStrip<Chapter extends StripChapter>(
  load: (book: number, chapter: number, signal: AbortSignal) => Promise<Chapter>,
  maximumChapters = defaultMaximumChapters,
) {
  const [chapters, setChapters] = useState<Chapter[]>([])
  const [isStarting, setIsStarting] = useState(false)
  const [extending, setExtending] = useState<'previous' | 'next' | null>(null)
  const [errorMessage, setErrorMessage] = useState('')
  // The chapter at the top of the screen, as the reader scrolls.
  const [visibleChapter, setVisibleChapter] = useState<{ book: number; chapter: number } | null>(null)
  const [topElement, setTopElement] = useState<HTMLElement | null>(null)
  const [bottomElement, setBottomElement] = useState<HTMLElement | null>(null)
  const topEdge = useRef<HTMLElement | null>(null)
  const bottomEdge = useRef<HTMLElement | null>(null)

  const loadRef = useRef(load)
  const chaptersRef = useRef<Chapter[]>([])
  const controller = useRef<AbortController | null>(null)
  const isBusy = useRef(false)
  const elements = useRef(new Map<string, HTMLElement>())
  const anchor = useRef<{ key: string; top: number } | null>(null)
  const extendRef = useRef<(direction: 'previous' | 'next', pushed?: boolean) => void>(() => {})
  // Set by a jump to the top. Adding chapters above would carry the reader away from the top again.
  const isHoldingTop = useRef(false)
  const maximumRef = useRef(maximumChapters)
  // Which way the reader last scrolled (for a limited strip): null until they scroll.
  const scrollDirection = useRef<'up' | 'down' | null>(null)
  // Where the page was last seen, and where this hook itself moved it to (holding the reader's place is not the
  // reader scrolling, so it must not change scrollDirection).
  const lastScrollY = useRef(0)
  const movedTo = useRef<number | null>(null)
  // When the reader last did something that scrolls (wheel, touch, a key, a press on the scrollbar). A scroll
  // with none of that just before it is the page moving by itself (a new chapter chosen, a verse brought into
  // view), which must not count as the reader going up or down.
  const lastInputAt = useRef(0)
  const isPressing = useRef(false)

  useEffect(() => {
    loadRef.current = load
    chaptersRef.current = chapters
    maximumRef.current = maximumChapters
    topEdge.current = topElement
    bottomEdge.current = bottomElement
  })

  // The first chapter on screen, and where its top edge is, so it can be put back after a change.
  function captureAnchor() {
    for (const chapter of chaptersRef.current) {
      const key = chapterKey(chapter.book_number, chapter.chapter)
      const rectangle = elements.current.get(key)?.getBoundingClientRect()
      if (rectangle && rectangle.bottom > 0) {
        anchor.current = { key, top: rectangle.top }
        return
      }
    }
  }

  useLayoutEffect(() => {
    if (anchor.current === null) {
      return
    }
    const rectangle = elements.current.get(anchor.current.key)?.getBoundingClientRect()
    if (rectangle) {
      window.scrollBy(0, rectangle.top - anchor.current.top)
      movedTo.current = window.scrollY
      lastScrollY.current = window.scrollY
    }
    anchor.current = null
  }, [chapters])

  // Load the chapter to start reading at, replacing what is shown. Resolves true once it is shown.
  const start = useCallback(async (book: number, chapter: number) => {
    controller.current?.abort()
    const request = new AbortController()
    controller.current = request
    isBusy.current = false
    setIsStarting(true)
    setErrorMessage('')
    try {
      const first = await loadRef.current(book, chapter, request.signal)
      if (request.signal.aborted) {
        return false
      }
      anchor.current = null
      scrollDirection.current = null
      setChapters([first])
      setVisibleChapter({ book, chapter })
      setIsStarting(false)
      return true
    } catch (error) {
      if (!request.signal.aborted) {
        // Do not leave the reading that was shown before under the message: it is not what was asked for.
        setChapters([])
        setErrorMessage(error instanceof Error ? error.message : 'Could not load the chapter.')
        setIsStarting(false)
      }
      return false
    }
  }, [])

  // Whether the reader can see the very end of the strip in that direction (its edge is on the screen).
  function isAtEnd(direction: 'previous' | 'next') {
    const box = (direction === 'previous' ? topEdge.current : bottomEdge.current)?.getBoundingClientRect()
    return box ? (direction === 'previous' ? box.bottom > 0 : box.top < window.innerHeight) : false
  }

  // pushed: the reader asked for it by pushing on at the very end (push, below).
  async function extend(direction: 'previous' | 'next', pushed = false) {
    const list = chaptersRef.current
    const request = controller.current
    if (isBusy.current || list.length === 0 || request === null) {
      return
    }
    const edgeChapter = direction === 'previous' ? list[0] : list[list.length - 1]
    const neighbour = direction === 'previous' ? edgeChapter.previous : edgeChapter.next
    if (neighbour === null || (direction === 'previous' && isHoldingTop.current)) {
      return
    }
    // A limited strip adds chapters only the way the reader is going (the second one also before they scroll),
    // and once it is full only when the chapter it would drop has gone right off the screen, or the reader is at
    // the very end and still pushing on (two short chapters can fit the screen together, so neither can scroll off:
    // found 2026-12-03, stuck at Psalm 3 on a tall screen).
    const isLimited = maximumRef.current < defaultMaximumChapters
    if (isLimited) {
      const isFilling = list.length < maximumRef.current
      const goingUp = scrollDirection.current === 'up'
      if (direction === 'previous' ? !goingUp : goingUp) {
        return
      }
      const dropped = direction === 'previous' ? list[list.length - 1] : list[0]
      const box = elements.current.get(chapterKey(dropped.book_number, dropped.chapter))?.getBoundingClientRect()
      const isOffScreen = box ? (direction === 'previous' ? box.top > window.innerHeight : box.bottom < 0) : true
      if (!isFilling && !isOffScreen && !(pushed && isAtEnd(direction))) {
        return
      }
    }
    isBusy.current = true
    setExtending(direction)
    try {
      const loaded = await loadRef.current(neighbour.book_number, neighbour.chapter, request.signal)
      const latest = chaptersRef.current
      const latestEdge = direction === 'previous' ? latest[0] : latest[latest.length - 1]
      // Something else was started or loaded while this was on its way.
      if (request.signal.aborted || latestEdge !== edgeChapter || (direction === 'previous' && isHoldingTop.current)) {
        return
      }
      captureAnchor()
      const most = maximumRef.current
      setChapters((shown) =>
        direction === 'previous' ? [loaded, ...shown].slice(0, most) : [...shown, loaded].slice(-most),
      )
    } catch (error) {
      if (!request.signal.aborted) {
        setErrorMessage(error instanceof Error ? error.message : 'Could not load the chapter.')
      }
    } finally {
      isBusy.current = false
      setExtending(null)
    }
  }

  useEffect(() => {
    extendRef.current = extend
  })

  // Watch the two ends of the list. The watch is set up again after every change (and when the reader turns
  // round in a limited strip), so an end that is still near after a chapter was added loads the next one.
  const [turns, setTurns] = useState(0)
  useEffect(() => {
    if (topElement === null && bottomElement === null) {
      return
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            extendRef.current(entry.target === topElement ? 'previous' : 'next')
          }
        }
      },
      { rootMargin: loadAheadMargin },
    )
    if (topElement) {
      observer.observe(topElement)
    }
    if (bottomElement) {
      observer.observe(bottomElement)
    }
    return () => observer.disconnect()
  }, [topElement, bottomElement, chapters, turns])

  // Which chapter is at the top of the screen, for the book and chapter choosers to follow.
  useEffect(() => {
    let frame = 0
    function update() {
      frame = 0
      for (const chapter of chaptersRef.current) {
        const rectangle = elements.current.get(chapterKey(chapter.book_number, chapter.chapter))?.getBoundingClientRect()
        if (rectangle && rectangle.bottom > 140) {
          setVisibleChapter((shown) =>
            shown?.book === chapter.book_number && shown.chapter === chapter.chapter
              ? shown
              : { book: chapter.book_number, chapter: chapter.chapter },
          )
          return
        }
      }
    }
    lastScrollY.current = window.scrollY
    function noteInput() {
      lastInputAt.current = performance.now()
    }
    // The reader pushes on (wheel, swipe or key) even when the page cannot scroll any further: a limited strip
    // then moves on to the next (or previous) chapter. Once a chapter has been added this way, the next push waits
    // a moment, so a flick of a trackpad does not race through several short chapters.
    let lastPushAt = 0
    let touchStartY: number | null = null
    function push(direction: 'up' | 'down') {
      noteInput()
      if (maximumRef.current >= defaultMaximumChapters) {
        return
      }
      if (direction !== scrollDirection.current) {
        scrollDirection.current = direction
      }
      const way = direction === 'up' ? 'previous' : 'next'
      if (isAtEnd(way) && performance.now() - lastPushAt > 700) {
        lastPushAt = performance.now()
        extendRef.current(way, true)
      }
    }
    function handleWheel(event: WheelEvent) {
      if (event.deltaY !== 0) {
        push(event.deltaY > 0 ? 'down' : 'up')
      } else {
        noteInput()
      }
    }
    function handleTouchStart(event: TouchEvent) {
      touchStartY = event.touches[0]?.clientY ?? null
    }
    function handleTouchMove(event: TouchEvent) {
      const y = event.touches[0]?.clientY
      if (touchStartY !== null && y !== undefined && Math.abs(y - touchStartY) > 12) {
        // A finger moving up scrolls the page down.
        push(y < touchStartY ? 'down' : 'up')
        touchStartY = y
      } else {
        noteInput()
      }
    }
    // Page Up, Page Down and End scroll the page wherever the focus is (a chooser keeps it after a choice:
    // found 2026-12-03, Page Down then scrolled but never loaded), except while typing in a box. The arrows and
    // the space bar only when no chooser or button has the focus: there they change the choice or press it.
    function handleKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null
      const tag = target?.tagName ?? ''
      const isTyping = tag === 'TEXTAREA' || target?.isContentEditable === true || (tag === 'INPUT' && (target as HTMLInputElement).type !== 'checkbox' && (target as HTMLInputElement).type !== 'radio')
      const isControl = tag === 'SELECT' || tag === 'BUTTON' || tag === 'A' || tag === 'INPUT'
      if (isTyping) {
        return
      }
      const pageKey = event.key === 'PageDown' || event.key === 'End' ? 'down' : event.key === 'PageUp' ? 'up' : null
      const lineKey = isControl
        ? null
        : event.key === 'ArrowDown' || (event.key === ' ' && !event.shiftKey)
          ? 'down'
          : event.key === 'ArrowUp' || (event.key === ' ' && event.shiftKey)
            ? 'up'
            : null
      const direction = pageKey ?? lineKey
      if (pageKey && isControl && !event.altKey && !event.ctrlKey && !event.metaKey) {
        // With a chooser or button focused the browser does not reliably scroll the page for these keys (it often
        // stopped right after a chapter was swapped), so the page is scrolled here.
        event.preventDefault()
        if (event.key === 'End') {
          window.scrollTo({ top: document.documentElement.scrollHeight })
        } else {
          window.scrollBy({ top: (pageKey === 'down' ? 1 : -1) * Math.max(100, window.innerHeight - 80) })
        }
      }
      if (direction) {
        push(direction)
      } else {
        noteInput()
      }
    }
    function press() {
      isPressing.current = true
      noteInput()
    }
    function release() {
      isPressing.current = false
    }
    function handleScroll() {
      if (window.scrollY > releaseTopDistance) {
        isHoldingTop.current = false
      }
      const now = window.scrollY
      const byReader = isPressing.current || performance.now() - lastInputAt.current < 600
      if ((movedTo.current !== null && Math.abs(now - movedTo.current) < 2) || !byReader) {
        // The page moved by itself, not because the reader scrolled.
        movedTo.current = null
        lastScrollY.current = now
      } else if (now !== lastScrollY.current) {
        movedTo.current = null
        const direction = now < lastScrollY.current ? 'up' : 'down'
        lastScrollY.current = now
        if (direction !== scrollDirection.current) {
          scrollDirection.current = direction
          // An end that is already near is looked at again now that the reader goes its way.
          if (maximumRef.current < defaultMaximumChapters) {
            setTurns((count) => count + 1)
          }
        }
        if (maximumRef.current < defaultMaximumChapters) {
          // The ends may have been near all along (the watch only reports changes): look at them as the reader goes.
          const edge = direction === 'up' ? topEdge.current : bottomEdge.current
          const box = edge?.getBoundingClientRect()
          if (box && box.top < window.innerHeight + loadAheadPixels && box.bottom > -loadAheadPixels) {
            extendRef.current(direction === 'up' ? 'previous' : 'next')
          }
        }
      }
      if (frame === 0) {
        frame = window.requestAnimationFrame(update)
      }
    }
    window.addEventListener('scroll', handleScroll, { passive: true })
    window.addEventListener('wheel', handleWheel, { passive: true })
    window.addEventListener('touchstart', handleTouchStart, { passive: true })
    window.addEventListener('touchmove', handleTouchMove, { passive: true })
    window.addEventListener('keydown', handleKey)
    window.addEventListener('pointerdown', press)
    window.addEventListener('pointerup', release)
    return () => {
      window.removeEventListener('scroll', handleScroll)
      window.removeEventListener('wheel', handleWheel)
      window.removeEventListener('touchstart', handleTouchStart)
      window.removeEventListener('touchmove', handleTouchMove)
      window.removeEventListener('keydown', handleKey)
      window.removeEventListener('pointerdown', press)
      window.removeEventListener('pointerup', release)
      window.cancelAnimationFrame(frame)
    }
  }, [])

  // Go to the very top of the page. Until the reader scrolls down again no chapters are added above,
  // because adding them would move the page and the top would slip away.
  const scrollToTop = useCallback(() => {
    isHoldingTop.current = true
    window.scrollTo(0, 0)
  }, [])

  const registerChapter = useCallback(
    (book: number, chapter: number) => (element: HTMLElement | null) => {
      const key = chapterKey(book, chapter)
      if (element) {
        elements.current.set(key, element)
      } else {
        elements.current.delete(key)
      }
    },
    [],
  )

  return {
    chapters,
    isStarting,
    extending,
    errorMessage,
    visibleChapter,
    start,
    scrollToTop,
    registerChapter,
    topSentinel: setTopElement,
    bottomSentinel: setBottomElement,
  }
}
