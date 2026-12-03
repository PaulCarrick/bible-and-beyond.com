import { useEffect } from 'react'

// Leaving full screen safely (added 2026-12-03). A video that is full screen when it is hidden (a playlist closing its
// song's section when the song ends) stays the browser's full-screen element; nothing shows, but its invisible
// full-screen layer covers the whole site and takes every click, and the owner had to close the tab. The music page
// waits for full screen to end before closing a song (leaveFullScreenWithin), and useFullScreenGuard, mounted once in
// App.tsx, leaves full screen whenever what is full screen cannot be seen.

type WebKitDocument = Document & { webkitFullscreenElement?: Element | null; webkitExitFullscreen?: () => void }
type WebKitVideo = HTMLVideoElement & { webkitDisplayingFullscreen?: boolean; webkitExitFullscreen?: () => void }

export function fullScreenElement(): Element | null {
  return document.fullscreenElement ?? (document as WebKitDocument).webkitFullscreenElement ?? null
}

// Whether an element cannot be seen: gone from the page, in a closed section, or with no box at all.
function isHidden(element: Element) {
  return !element.isConnected || element.closest('details:not([open])') !== null || element.getClientRects().length === 0
}

// Leaves full screen and resolves once the browser has (or after a second and a half, whatever happens).
export function exitFullScreen(): Promise<void> {
  if (fullScreenElement() === null) {
    return Promise.resolve()
  }
  return new Promise((resolve) => {
    let isDone = false
    function done() {
      if (!isDone) {
        isDone = true
        document.removeEventListener('fullscreenchange', done)
        document.removeEventListener('webkitfullscreenchange', done)
        resolve()
      }
    }
    document.addEventListener('fullscreenchange', done)
    document.addEventListener('webkitfullscreenchange', done)
    window.setTimeout(done, 1500)
    if (document.exitFullscreen) {
      document.exitFullscreen().then(done, done)
    } else {
      ;(document as WebKitDocument).webkitExitFullscreen?.()
    }
  })
}

// Leaves full screen when what is full screen is inside this element (a song's section about to close), and the
// full-screen players of Safari on iPhone and iPad (which are not the page's full screen). Resolves once it has.
export async function leaveFullScreenWithin(section: Element): Promise<void> {
  section.querySelectorAll('video').forEach((video) => {
    const player = video as WebKitVideo
    if (player.webkitDisplayingFullscreen) {
      player.webkitExitFullscreen?.()
    }
  })
  const element = fullScreenElement()
  if (element && section.contains(element)) {
    await exitFullScreen()
  }
}

// The safety net: once a second, and on every click, tap or key, anything full screen that cannot be seen is taken
// out of full screen, so the site can never be left locked behind an invisible full-screen layer.
export function useFullScreenGuard() {
  useEffect(() => {
    function check() {
      const element = fullScreenElement()
      if (element && isHidden(element)) {
        exitFullScreen()
      }
      document.querySelectorAll('video').forEach((video) => {
        const player = video as WebKitVideo
        if (player.webkitDisplayingFullscreen && isHidden(player)) {
          player.webkitExitFullscreen?.()
        }
      })
    }
    const timer = window.setInterval(check, 1000)
    window.addEventListener('pointerdown', check, true)
    window.addEventListener('keydown', check, true)
    document.addEventListener('fullscreenchange', check)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('pointerdown', check, true)
      window.removeEventListener('keydown', check, true)
      document.removeEventListener('fullscreenchange', check)
    }
  }, [])
}
