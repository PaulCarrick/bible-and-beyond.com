import { useEffect, useImperativeHandle, useRef } from 'react'
import type { Ref } from 'react'
import Quill from 'quill'
import 'quill/dist/quill.snow.css'

// The fonts of the full toolbar (the verse card maker): the default is the card's script face (App.css .card-editor),
// then serif, sans serif, monospace and eight Google Fonts (public/fonts, each with its OFL licence), kept as classes (ql-font-serif ...) that the card drawing reads
// (ml-service/card_text.py). Other editors have no font control, so this changes nothing for them.
const FontClass = Quill.import('formats/font') as { whitelist: string[] }
FontClass.whitelist = ['serif', 'sans', 'monospace', 'great-vibes', 'pacifico', 'caveat', 'playfair', 'lora', 'montserrat', 'cinzel', 'lobster']
Quill.register(FontClass as never, true)

// What a page can ask of the editor.
export interface RichTextEditorHandle {
  // The text as a little clean HTML (paragraphs, bold, italic, links, lists...).
  getHtml: () => string
  isEmpty: () => boolean
  clear: () => void
  // Puts saved HTML into the editor, to be changed.
  setHtml: (html: string) => void
}

interface RichTextEditorProps {
  ref?: Ref<RichTextEditorHandle>
  placeholder: string
  // Names the editor for people who cannot see it.
  labelledBy: string
  // Called after each change the person makes (the verse card maker redraws its preview).
  onChange?: () => void
  // Every formatting control (added 2026-12-04 for the verse card maker, whose card is drawn as the editor shows it):
  // font, size, headings, bold, italic, underline, strike, colours, sub- and superscript, quote, code, lists, indent,
  // alignment, link and Remove formatting. getHtml then gives the editor's own HTML (with its classes and list items),
  // which the card drawing reads; setHtml takes it back.
  full?: boolean
}

// The full toolbar, as Quill expects it (its snow theme draws the icons and fills the empty lists).
const FULL_TOOLBAR = `
<span class="ql-formats">
  <select class="ql-font" aria-label="Font"><option selected></option><option value="serif"></option><option value="sans"></option><option value="monospace"></option><option value="great-vibes"></option><option value="pacifico"></option><option value="caveat"></option><option value="playfair"></option><option value="lora"></option><option value="montserrat"></option><option value="cinzel"></option><option value="lobster"></option></select>
  <select class="ql-size" aria-label="Size"><option value="small"></option><option selected></option><option value="large"></option><option value="huge"></option></select>
  <select class="ql-header" aria-label="Heading"><option value="1"></option><option value="2"></option><option value="3"></option><option selected></option></select>
</span>
<span class="ql-formats">
  <button type="button" class="ql-bold" aria-label="Bold"></button>
  <button type="button" class="ql-italic" aria-label="Italic"></button>
  <button type="button" class="ql-underline" aria-label="Underline"></button>
  <button type="button" class="ql-strike" aria-label="Strikethrough"></button>
</span>
<span class="ql-formats">
  <select class="ql-color" aria-label="Text colour"></select>
  <select class="ql-background" aria-label="Highlight colour"></select>
</span>
<span class="ql-formats">
  <button type="button" class="ql-script" value="sub" aria-label="Subscript"></button>
  <button type="button" class="ql-script" value="super" aria-label="Superscript"></button>
</span>
<span class="ql-formats">
  <button type="button" class="ql-blockquote" aria-label="Quote"></button>
  <button type="button" class="ql-code-block" aria-label="Code"></button>
</span>
<span class="ql-formats">
  <button type="button" class="ql-list" value="ordered" aria-label="Numbered list"></button>
  <button type="button" class="ql-list" value="bullet" aria-label="Bulleted list"></button>
  <button type="button" class="ql-list" value="check" aria-label="Checklist"></button>
  <button type="button" class="ql-indent" value="-1" aria-label="Indent less"></button>
  <button type="button" class="ql-indent" value="+1" aria-label="Indent more"></button>
</span>
<span class="ql-formats">
  <select class="ql-align" aria-label="Alignment"></select>
</span>
<span class="ql-formats">
  <button type="button" class="ql-link" aria-label="Link"></button>
  <button type="button" class="ql-clean" aria-label="Remove formatting"></button>
</span>`

// The editor used for the contact message and for notes: Quill, with the toolbar of bold, italic, strike,
// link, heading, quote, code, lists, undo and redo.
function RichTextEditor({ ref, placeholder, labelledBy, onChange, full = false }: RichTextEditorProps) {
  const toolbarReference = useRef<HTMLDivElement>(null)
  const editorReference = useRef<HTMLDivElement>(null)
  const quillReference = useRef<Quill | null>(null)
  // The latest onChange, so Quill's listener (added once) always calls the current one.
  const onChangeReference = useRef(onChange)

  useEffect(() => {
    onChangeReference.current = onChange
  }, [onChange])

  useEffect(() => {
    if (quillReference.current || !editorReference.current || !toolbarReference.current) {
      return
    }
    quillReference.current = new Quill(editorReference.current, {
      theme: 'snow',
      modules: { toolbar: toolbarReference.current, history: { delay: 1000, maxStack: 100 } },
      placeholder,
    })
    quillReference.current.on('text-change', (_delta, _oldContents, source) => {
      if (source === 'user') {
        onChangeReference.current?.()
      }
    })
  }, [placeholder])

  useImperativeHandle(ref, () => ({
    // Quill 2 writes every space as &nbsp;, which turns each paragraph into one long word that the browser can
    // only break mid-word. Plain spaces wrap normally (the server makes the same change when it cleans the text).
    getHtml: () =>
      (full ? (quillReference.current?.root.innerHTML ?? '') : (quillReference.current?.getSemanticHTML() ?? '')).replaceAll('&nbsp;', ' '),
    isEmpty: () => (quillReference.current?.getText().trim() ?? '') === '',
    clear: () => quillReference.current?.setText(''),
    setHtml: (html: string) => {
      const quill = quillReference.current
      if (quill) {
        quill.setContents(quill.clipboard.convert({ html }), 'silent')
        quill.history.clear()
      }
    },
  }))

  return (
    <div className={full ? 'contact-editor card-editor' : 'contact-editor'} role="group" aria-labelledby={labelledBy}>
      <div ref={toolbarReference} className="contact-toolbar">
        {full ? <span dangerouslySetInnerHTML={{ __html: FULL_TOOLBAR }} /> : <>
        <span className="ql-formats">
          <button type="button" className="ql-bold" aria-label="Bold" />
          <button type="button" className="ql-italic" aria-label="Italic" />
          <button type="button" className="ql-strike" aria-label="Strikethrough" />
          <button type="button" className="ql-link" aria-label="Link" />
        </span>
        <span className="ql-formats">
          <button type="button" className="ql-header" value="2" aria-label="Heading" />
          <button type="button" className="ql-blockquote" aria-label="Quote" />
          <button type="button" className="ql-code-block" aria-label="Code" />
          <button type="button" className="ql-list" value="bullet" aria-label="Bulleted list" />
          <button type="button" className="ql-list" value="ordered" aria-label="Numbered list" />
        </span>
        </>}
        <span className="ql-formats">
          <button type="button" onClick={() => quillReference.current?.history.undo()} aria-label="Undo">
            ↶
          </button>
          <button type="button" onClick={() => quillReference.current?.history.redo()} aria-label="Redo">
            ↷
          </button>
        </span>
      </div>
      <div ref={editorReference} className="contact-text" />
    </div>
  )
}

export default RichTextEditor
