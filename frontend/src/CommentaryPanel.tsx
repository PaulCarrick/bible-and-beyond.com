import { useBibleChoices } from './bibleChoices'
import CommentaryCredit from './CommentaryCredit'
import { SITE_BIBLE, useDefaultBible } from './defaultBible'
import NoteText from './NoteText'
import type { CommentaryResponse, ContextKind, VerseTarget } from './types'

interface CommentaryPanelProps {
  commentary: CommentaryResponse
  // The commentary asked for. It differs from commentary.selected while another one is loading.
  requestedId: string
  onChangeCommentary: (commentaryId: string) => void
  // Words searched for in the commentaries, shown in bold in the note (none otherwise).
  terms: string[]
  // The Bible a reference opens in.
  translation: string
  onOpenVerse: (kind: ContextKind, target: VerseTarget) => void
}

function CommentaryPanel({
  commentary,
  requestedId,
  onChangeCommentary,
  terms,
  translation,
  onOpenVerse,
}: CommentaryPanelProps) {
  const isLoading = commentary.selected !== requestedId
  const chosen = commentary.commentaries.find((entry) => entry.id === commentary.selected)
  // A reference opens in the member's Default version. The window itself keeps a Bible of this site, so when that
  // is only the BSB standing in for a YouVersion Default version, the references use the YouVersion one (2026-12-11).
  const defaultBible = useDefaultBible()
  const { youVersion } = useBibleChoices()
  const referenceTranslation =
    translation === SITE_BIBLE && youVersion.some((each) => each.code === defaultBible) ? defaultBible : translation

  // A reference opens its verse in context, on top of this window, so Back returns to the note.
  function openReference(book: number, chapter: number, verse: number, shownText: string) {
    onOpenVerse('context', { translation: referenceTranslation, book_number: book, chapter, verse, reference: shownText })
  }

  return (
    <>
      <div className="related-tabs" role="group" aria-label="Which commentary to show">
        {commentary.commentaries.map((entry) => (
          <button
            type="button"
            key={entry.id}
            className="related-tab"
            title={entry.name}
            aria-pressed={requestedId === entry.id}
            onClick={() => onChangeCommentary(entry.id)}
          >
            {entry.short_name}
          </button>
        ))}
      </div>

      {isLoading ? (
        <p>Loading…</p>
      ) : (
        <>
          <p className="commentary-covers">
            {chosen?.name}: notes on {commentary.covers}
          </p>
          <p>
            <button
              type="button"
              className="link-button"
              onClick={() =>
                onOpenVerse('note', {
                  translation,
                  book_number: commentary.book_number,
                  chapter: commentary.chapter,
                  verse: commentary.note_verse,
                  reference: `${commentary.covers} (${chosen?.short_name ?? ''})`,
                  subject: {
                    item_type: 'commentary',
                    source_code: commentary.selected,
                    book_number: commentary.book_number,
                    chapter: commentary.chapter,
                    verse: commentary.note_verse,
                  },
                })
              }
            >
              Notes
              <span className="visually-hidden"> on this commentary note</span>
            </button>
          </p>
          <div className="commentary-text">
            <NoteText linksInNewTab text={commentary.text} html={commentary.html} originalPages={commentary.original_pages} references={commentary.references} terms={terms} translation={referenceTranslation} onOpenReference={openReference} />
          </div>
          {commentary.chapter_introduction && (
            <details className="commentary-introduction">
              <summary>
                Introduction to {commentary.book_name} {commentary.chapter}
              </summary>
              <NoteText linksInNewTab
                text={commentary.chapter_introduction}
                html={commentary.chapter_introduction_html}
                originalPages={commentary.chapter_introduction_pages}
                translation={referenceTranslation}
                references={commentary.chapter_introduction_references}
                terms={[]}
                onOpenReference={openReference}
              />
            </details>
          )}
          {commentary.book_introduction && (
            <details className="commentary-introduction">
              <summary>Introduction to {commentary.book_name}</summary>
              <NoteText linksInNewTab
                text={commentary.book_introduction}
                html={commentary.book_introduction_html}
                originalPages={commentary.book_introduction_pages}
                translation={referenceTranslation}
                references={commentary.book_introduction_references}
                terms={[]}
                onOpenReference={openReference}
              />
            </details>
          )}
          <p className="related-note">
            <CommentaryCredit origin={commentary.commentaries.find((entry) => entry.id === commentary.selected)} />
          </p>
        </>
      )}
    </>
  )
}

export default CommentaryPanel
