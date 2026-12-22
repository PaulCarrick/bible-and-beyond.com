import { useEffect, useState } from 'react'
import type { ImgHTMLAttributes } from 'react'

// How long to wait before each new try, in milliseconds.
const waits = [1500, 3000, 6000, 12000]

interface RetryingPictureProps extends ImgHTMLAttributes<HTMLImageElement> {
  src: string
  alt: string
}

// A picture that is asked for again when it does not load. The web server refuses a visitor's requests over its limit
// (429), and on a page that loads much at once the pictures are the last asked for: on 2026-12-22 every picture on My
// cards was refused, and refreshing refused them again. Give it a key when its src can change.
function RetryingPicture({ src, alt, ...others }: RetryingPictureProps) {
  const [tries, setTries] = useState(0)
  const [hasFailed, setHasFailed] = useState(false)

  useEffect(() => {
    if (!hasFailed || tries >= waits.length) {
      return
    }
    // A little apart, so the pictures of a page are not all asked for at the same moment again.
    const timer = window.setTimeout(() => {
      setHasFailed(false)
      setTries(tries + 1)
    }, waits[tries] + Math.random() * 1000)
    return () => window.clearTimeout(timer)
  }, [hasFailed, tries])

  // Another address each time, as the browser may not ask again for one that failed.
  const address = tries === 0 ? src : `${src}${src.includes('?') ? '&' : '?'}try=${tries}`
  return <img {...others} src={address} alt={alt} onError={() => setHasFailed(true)} />
}

export default RetryingPicture
