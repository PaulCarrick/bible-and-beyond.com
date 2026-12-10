import { useMemo } from 'react'
import type { MouseEvent } from 'react'
import { formattedHtmlForPage } from './api'
import { highlightHtml } from './highlightHtml'
import { readVerseAddress, verseAddress } from './verseAddress'

interface FormattedTextProps {
  // Cleaned HTML from the server (a PDF or Word upload), with each Scripture reference a
  // <button class="reference-link" data-verse="book:chapter:verse">.
  html: string
  // Words searched for, highlighted.
  terms: string[]
  // The Bible a reference opens in when it goes to a new tab (Shift, Ctrl or Cmd held, or the middle button).
  translation: string
  onOpenReference: (book: number, chapter: number, verse: number, shownText: string, element: HTMLElement) => void
  // Its links (other than verse links) open in a new tab: asked for by the devotionals and commentaries only.
  linksInNewTab?: boolean
}

function referenceIn(event: MouseEvent<HTMLDivElement>) {
  const target = event.target as HTMLElement
  return target.closest<HTMLButtonElement>('button.reference-link[data-verse]')
}

// The sites a reading's verse links may point at and still open here: this site and the main one.
const siteHosts = new Set(['freestudy.bible', 'www.freestudy.bible', 'bible-and-beyond.com', 'www.bible-and-beyond.com'])

// A link in a reading to a verse in this site's Bible reader (such as https://freestudy.bible/?read=BSB&book=19&
// chapter=142&verse=6, as Word documents carry) becomes a reference button, so a click opens the verse in context
// here like the other references, instead of reloading the page or leaving for another site.
function verseLinksAsReferences(html: string): string {
  if (!html.includes('read=')) {
    return html
  }
  const template = document.createElement('template')
  template.innerHTML = html
  for (const link of Array.from(template.content.querySelectorAll<HTMLAnchorElement>('a[href]'))) {
    let address: URL
    try {
      address = new URL(link.getAttribute('href') ?? '', window.location.origin)
    } catch {
      continue
    }
    if (address.host !== window.location.host && !siteHosts.has(address.host)) {
      continue
    }
    const verse = readVerseAddress(address.search)
    if (!verse || verse.kind !== 'bible') {
      continue
    }
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'reference-link'
    button.dataset.verse = `${verse.book}:${verse.chapter}:${verse.verse}`
    button.append(...Array.from(link.childNodes))
    link.replaceWith(button)
  }
  return template.innerHTML
}

// A text that keeps its formatting (headings, bold, italic, lists, quotations, tables, pictures, footnotes). The
// server cleaned it when it was saved; here the search words are wrapped in <mark> in its text only, the
// pictures are fetched from the service, and a click on a reference opens it like the references of plain texts.
function FormattedText({ html, terms, translation, onOpenReference, linksInNewTab = false }: FormattedTextProps) {
  const termsKey = terms.join('\u0000')
  const shown = useMemo(
    () => verseLinksAsReferences(formattedHtmlForPage(highlightHtml(html, termsKey === '' ? [] : termsKey.split('\u0000')), linksInNewTab)),
    [html, termsKey, linksInNewTab],
  )

  function open(event: MouseEvent<HTMLDivElement>, newTab: boolean) {
    const reference = referenceIn(event)
    if (!reference) {
      return
    }
    const [book, chapter, verse] = (reference.dataset.verse ?? '').split(':').map(Number)
    if (!book || !chapter || !verse) {
      return
    }
    event.preventDefault()
    if (newTab) {
      window.open(verseAddress(translation, book, chapter, verse), '_blank', 'noopener')
    } else {
      onOpenReference(book, chapter, verse, reference.textContent ?? '', reference)
    }
  }

  return (
    <div
      className="formatted-text"
      dangerouslySetInnerHTML={{ __html: shown }}
      onClick={(event) => open(event, event.shiftKey || event.ctrlKey || event.metaKey)}
      onAuxClick={(event) => {
        if (event.button === 1) {
          open(event, true)
        }
      }}
      onMouseDown={(event) => {
        // Shift-click on a reference would select text, and the middle button would start scrolling.
        if (referenceIn(event) && (event.shiftKey || event.button === 1)) {
          event.preventDefault()
        }
      }}
    />
  )
}

export default FormattedText
