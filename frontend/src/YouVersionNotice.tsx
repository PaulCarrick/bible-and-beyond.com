import { useState } from 'react'

interface YouVersionNoticeProps {
  // The Bible's copyright notice as YouVersion gives it (several lines), and the publisher's link when
  // youversion_reader.PUBLISHER_LINKS has one.
  copyright: string
  publisherLink: { text: string; url: string } | null | undefined
}

// The copyright notice of a YouVersion Bible in the reader (added 2026-12-03 at the owner's request, in place of a
// notice under every chapter): a slim bar fixed to the foot of the screen while the Bible is read, one line in
// small type (the notice's first line and the publisher's link); a click opens the full notice, another closes it.
// Bibles with no notice, or only "Public domain", have no bar.
function YouVersionNotice({ copyright, publisherLink }: YouVersionNoticeProps) {
  const [isOpen, setIsOpen] = useState(false)
  const lines = copyright
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
  // No bar for a Bible with no notice, or one that only says it is in the public domain.
  if (lines.length === 0 || /^public domain\.?$/i.test(lines.join(' '))) {
    return null
  }
  const link = publisherLink ? (
    <a href={publisherLink.url} target="_blank" rel="noopener noreferrer">
      {publisherLink.text}
    </a>
  ) : null
  return (
    <aside className={isOpen ? 'youversion-notice-bar is-open' : 'youversion-notice-bar'} aria-label="Copyright notice">
      {isOpen && (
        <div className="youversion-notice-full">
          {lines.map((line, index) => (
            <p key={index}>{line}</p>
          ))}
          <p className="youversion-source">Bible text through the YouVersion Platform.</p>
        </div>
      )}
      <div className="youversion-notice-line">
        <button
          type="button"
          className="youversion-notice-toggle"
          aria-expanded={isOpen}
          onClick={() => setIsOpen((open) => !open)}
        >
          <span className="youversion-notice-first">{lines[0]}</span>
          <span className="youversion-notice-more">{isOpen ? 'Less ▾' : 'Copyright ▴'}</span>
        </button>
        {link}
      </div>
    </aside>
  )
}

export default YouVersionNotice
