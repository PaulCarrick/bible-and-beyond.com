import { useEffect, useRef, useState } from 'react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from 'pdfjs-dist'
import type { EventBus, PDFViewer } from 'pdfjs-dist/web/pdf_viewer.mjs'
import { fetchMyFormFields, fillMyForm, myFormPdfAddress } from './api'
import type { MyFormSent, MyFormToFill } from './api'

interface MyFormFillProps {
  formId: string
  onSent: (sent: MyFormSent) => void
  onCancel: () => void
}

// A field of the PDF as PDF.js describes it (getFieldObjects): one entry for each of its boxes.
interface PdfFieldBox {
  id: string
  type: string
  value?: unknown
  exportValues?: string
  editable?: boolean
}

const STEPS = ['page-width', '0.75', '1', '1.25', '1.5', '2']

// PDF.js (Mozilla's PDF viewer, the one Firefox uses) is loaded only when a form is opened: it is large.
async function loadViewer() {
  const pdfjs = await import('pdfjs-dist')
  // Built as a worker of its own with a .js name: web servers often send .mjs files with a type
  // browsers refuse for a module (Debian's nginx does), which stopped the PDF showing.
  if (!pdfjs.GlobalWorkerOptions.workerPort) {
    const { default: PdfWorker } = await import('pdfjs-dist/build/pdf.worker.min.mjs?worker')
    pdfjs.GlobalWorkerOptions.workerPort = new PdfWorker()
  }
  // The viewer's own module reads PDF.js from here.
  ;(globalThis as unknown as { pdfjsLib: typeof pdfjs }).pdfjsLib = pdfjs
  const viewer = await import('pdfjs-dist/web/pdf_viewer.mjs')
  await import('pdfjs-dist/web/pdf_viewer.css')
  return { pdfjs, viewer }
}

// What the member filled in, by the field's name: a checkbox true or false, a radio button the value of the one chosen,
// anything else its words. Each box is read from what was typed (the annotation storage), else from the PDF itself.
function valuesOf(pdfDocument: PDFDocumentProxy, fields: Map<string, PdfFieldBox[]>) {
  const storage = pdfDocument.annotationStorage
  const values: Record<string, string | boolean> = {}
  for (const [name, boxes] of fields) {
    for (const box of boxes) {
      if (!box.id || box.editable === false) {
        continue
      }
      const stored = (storage.getRawValue(box.id) as { value?: unknown } | undefined)?.value
      if (box.type === 'checkbox') {
        const checked = stored !== undefined ? stored === true : box.value === box.exportValues
        values[name] = values[name] === true || checked
      } else if (box.type === 'radiobutton') {
        const chosen = stored !== undefined ? stored === true : box.value === box.exportValues
        if (chosen && box.exportValues) {
          values[name] = box.exportValues
        }
      } else if (box.type === 'text' || box.type === 'combobox' || box.type === 'listbox') {
        const value = stored !== undefined ? stored : box.value
        const first = Array.isArray(value) ? value[0] : value
        values[name] = first === null || first === undefined ? '' : String(first)
      }
    }
  }
  return values
}

// A form filled in on the site (shown with a key of its form, so another form starts afresh) (My forms, the owner's request, 2026-12-16): the form's own PDF shown in the page with
// PDF.js, its fields filled in where they stand on it. Send the form sends what was typed to the site, which checks it
// as it checks every form and fills in the PDF itself; the page then says it was received, or what is missing.
function MyFormFill({ formId, onSent, onCancel }: MyFormFillProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const viewerRef = useRef<HTMLDivElement>(null)
  const documentRef = useRef<PDFDocumentProxy | null>(null)
  const pdfViewerRef = useRef<PDFViewer | null>(null)
  const fieldsRef = useRef<Map<string, PdfFieldBox[]>>(new Map())
  const [form, setForm] = useState<MyFormToFill | null>(null)
  const [isShown, setIsShown] = useState(false)
  const [scale, setScale] = useState('page-width')
  const [problem, setProblem] = useState('')
  const [missingLabels, setMissingLabels] = useState<string[]>([])
  const problemRef = useRef<HTMLDivElement | null>(null)
  const [isSending, setIsSending] = useState(false)

  useEffect(() => {
    let isCurrent = true
    let eventBus: EventBus | null = null
    let resizeObserver: ResizeObserver | null = null
    let loadingTask: PDFDocumentLoadingTask | null = null

    async function show() {
      const [found, { pdfjs, viewer }] = await Promise.all([fetchMyFormFields(formId), loadViewer()])
      if (!isCurrent || !containerRef.current || !viewerRef.current) {
        return
      }
      setForm(found)
      const response = await fetch(myFormPdfAddress(formId), { credentials: 'include', cache: 'no-store' })
      if (!response.ok) {
        throw new Error('The form could not be opened. Please try again.')
      }
      const data = new Uint8Array(await response.arrayBuffer())
      loadingTask = pdfjs.getDocument({ data })
      const pdfDocument = await loadingTask.promise
      if (!isCurrent) {
        return
      }
      documentRef.current = pdfDocument
      fieldsRef.current = ((await pdfDocument.getFieldObjects()) ?? new Map()) as Map<string, PdfFieldBox[]>
      eventBus = new viewer.EventBus()
      const linkService = new viewer.PDFLinkService({ eventBus, externalLinkTarget: viewer.LinkTarget.BLANK })
      const pdfViewer = new viewer.PDFViewer({
        container: containerRef.current,
        viewer: viewerRef.current,
        eventBus,
        linkService,
        annotationMode: pdfjs.AnnotationMode.ENABLE_FORMS,
        textLayerMode: 0,
      })
      linkService.setViewer(pdfViewer)
      pdfViewerRef.current = pdfViewer
      eventBus.on('pagesinit', () => {
        pdfViewer.currentScaleValue = 'page-width'
        if (isCurrent) {
          setIsShown(true)
        }
      })
      pdfViewer.setDocument(pdfDocument)
      linkService.setDocument(pdfDocument)
      // Fit the width again when the page around it changes size (a phone turned, a window resized).
      resizeObserver = new ResizeObserver(() => {
        if (pdfViewer.currentScaleValue === 'page-width') {
          pdfViewer.currentScaleValue = 'page-width'
        }
      })
      resizeObserver.observe(containerRef.current)
    }

    show().catch((error: Error) => {
      if (isCurrent) {
        setProblem(error.message || 'The form could not be opened. Please try again.')
      }
    })
    return () => {
      isCurrent = false
      resizeObserver?.disconnect()
      pdfViewerRef.current?.setDocument(null as unknown as PDFDocumentProxy)
      pdfViewerRef.current = null
      void loadingTask?.destroy()
      documentRef.current = null
      fieldsRef.current = new Map()
    }
  }, [formId])

  // Brings a message into view when it appears: it sits above the form, which may be scrolled out of sight.
  useEffect(() => {
    if (problem) {
      problemRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    }
  }, [problem, missingLabels])

  function zoom(value: string) {
    setScale(value)
    if (pdfViewerRef.current) {
      pdfViewerRef.current.currentScaleValue = value
    }
  }

  // Marks the boxes of the fields still to fill in, and scrolls the form (not the page) to the first, so the
  // message above the form stays in view.
  function markMissing(names: string[]) {
    const container = containerRef.current
    if (!container) {
      return
    }
    container.querySelectorAll('.my-form-missing').forEach((element) => element.classList.remove('my-form-missing'))
    let first: Element | null = null
    for (const name of names) {
      for (const box of fieldsRef.current.get(name) ?? []) {
        const element = container.querySelector(`[data-annotation-id="${CSS.escape(box.id)}"]`)
        if (element) {
          element.classList.add('my-form-missing')
          first ??= element
        }
      }
    }
    if (first) {
      const top = first.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop
      container.scrollTo({ top: Math.max(0, top - container.clientHeight / 3), behavior: 'smooth' })
    }
  }

  function send() {
    const pdfDocument = documentRef.current
    if (!form || !pdfDocument) {
      return
    }
    const values = valuesOf(pdfDocument, fieldsRef.current)
    const missing = form.fields
      .filter((field) => field.required)
      .filter((field) => (field.type === 'checkbox' ? values[field.name] !== true : !String(values[field.name] ?? '').trim()))
    if (missing.length > 0) {
      setProblem(
        missing.length === 1
          ? 'The form was not sent: 1 required box is empty. It is outlined in red on the form.'
          : `The form was not sent: ${missing.length} required boxes are empty. They are outlined in red on the form.`,
      )
      setMissingLabels(missing.map((field) => shortLabel(field.label)))
      markMissing(missing.map((field) => field.name))
      return
    }
    markMissing([])
    setMissingLabels([])
    setIsSending(true)
    setProblem('')
    fillMyForm(form.id, values)
      .then(onSent)
      .catch((error: Error) => setProblem(`The form was not sent: ${error.message}`))
      .finally(() => setIsSending(false))
  }

  return (
    <div className="my-form-fill">
      {form && <h3>{form.title}</h3>}
      {form?.description && <p className="field-hint">{form.description}</p>}
      <p className="field-hint">
        Click in a box on the form to type in it. {form?.fields.some((field) => field.required) && 'The boxes the form marks as required must be filled in. '}
        When you are done, press Send the form under it.
      </p>
      <div className="my-form-zoom" role="group" aria-label="Size of the form">
        <label>
          Size{' '}
          <select value={scale} onChange={(event) => zoom(event.target.value)} disabled={!isShown}>
            {STEPS.map((step) => (
              <option key={step} value={step}>{step === 'page-width' ? 'Fit the width' : `${Math.round(Number(step) * 100)}%`}</option>
            ))}
          </select>
        </label>
      </div>
      {problem && (
        <div ref={problemRef} className="error my-form-problem" role="alert">
          <p>{problem}</p>
          {missingLabels.length > 0 && <p className="my-form-missing-list">Still empty: {missingLabels.join('; ')}.</p>}
        </div>
      )}
      <div className="my-form-pdf-frame">
        <div ref={containerRef} className="my-form-pdf" tabIndex={-1}>
          <div ref={viewerRef} className="pdfViewer" />
        </div>
        {!isShown && !problem && <p className="my-form-pdf-loading">Loading the form…</p>}
      </div>
      {problem && <p className="error">Not sent: see the message above the form.</p>}
      <div className="note-actions">
        <button type="button" className="primary-button" disabled={isSending || !isShown} onClick={send}>
          {isSending ? 'Sending…' : 'Send the form'}
        </button>
        <button type="button" className="secondary-button" disabled={isSending} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

// A field's words as a short name for the list of empty boxes: the first line, the closing "*" dropped, cut at
// 40 characters.
function shortLabel(label: string): string {
  const firstLine = label.split(/[\n:]/)[0].replace(/\s*\*\s*$/, '').trim() || label.trim()
  return firstLine.length > 40 ? `${firstLine.slice(0, 39).trimEnd()}…` : firstLine
}

export default MyFormFill
