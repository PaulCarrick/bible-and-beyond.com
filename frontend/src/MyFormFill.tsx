import { useEffect, useRef, useState } from 'react'
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from 'pdfjs-dist'
import type { EventBus, PDFViewer } from 'pdfjs-dist/web/pdf_viewer.mjs'
import {
  fetchMyFormFields, fetchWorkingOnFields, fillMyForm, myFormPdfAddress, saveWorkingOnForm, workingOnPdfAddress,
} from './api'
import type { MyFormSent, MyFormToFill } from './api'

interface MyFormFillProps {
  formId: string
  // A form already sent in, to change (Forms I am Working On): it is shown with its answers and saved in place.
  submissionId?: number
  onSent: (sent: MyFormSent) => void
  onCancel: () => void
}

// A field of the PDF as PDF.js describes it (getFieldObjects): one entry for each of its boxes.
interface PdfFieldBox {
  id: string
  name?: string
  type: string
  value?: unknown
  exportValues?: string
  editable?: boolean
  actions?: Record<string, unknown> | null
}

const STEPS = ['page-width', '0.75', '1', '1.25', '1.5', '2']

// A button on the form that sends it in ("Submit", "Send the form"): known by its name or its tooltip, or as a button
// with nothing else to do (no link, reset or script of its own; a submit action is all PDF.js leaves out).
const SUBMIT_WORDS = /submit|send/i

// PDF.js (Mozilla's PDF viewer, the one Firefox uses) is loaded only when a form is opened: it is large.
export async function loadViewer() {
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

// Starts the fields named after the member's details (first_name, email, city ...) with what the site knows of them
// (the owner's request, 2026-12-17): put in the annotation storage before the pages are drawn, so they show filled in
// and are read back by valuesOf like anything typed. Only text boxes and lists the member can change.
function prefill(pdfDocument: PDFDocumentProxy, fields: Map<string, PdfFieldBox[]>, values: Record<string, string>) {
  const storage = pdfDocument.annotationStorage
  for (const [name, value] of Object.entries(values)) {
    for (const box of fields.get(name) ?? []) {
      if (!box.id || box.editable === false) {
        continue
      }
      if (box.type === 'text') {
        storage.setValue(box.id, { value })
      } else if (box.type === 'combobox' || box.type === 'listbox') {
        storage.setValue(box.id, { value: [value] })
      }
    }
  }
}

// A form filled in on the site (shown with a key of its form, so another form starts afresh) (My forms, the owner's request, 2026-12-16): the form's own PDF shown in the page with
// PDF.js, its fields filled in where they stand on it. Send the form sends what was typed to the site, which checks it
// as it checks every form and fills in the PDF itself; the page then says it was received, or what is missing.
function MyFormFill({ formId, submissionId, onSent, onCancel }: MyFormFillProps) {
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
  const sendRef = useRef<() => void>(() => {})
  const done = submissionId === undefined ? 'sent' : 'saved'
  const sendWords = submissionId === undefined ? 'Send the form' : 'Save the form'

  useEffect(() => {
    let isCurrent = true
    let eventBus: EventBus | null = null
    let resizeObserver: ResizeObserver | null = null
    let loadingTask: PDFDocumentLoadingTask | null = null

    async function show() {
      const [found, { pdfjs, viewer }] = await Promise.all([
        submissionId === undefined ? fetchMyFormFields(formId) : fetchWorkingOnFields(submissionId), loadViewer(),
      ])
      if (!isCurrent || !containerRef.current || !viewerRef.current) {
        return
      }
      setForm(found)
      const response = await fetch(
        submissionId === undefined ? myFormPdfAddress(formId) : workingOnPdfAddress(submissionId, true),
        { credentials: 'include', cache: 'no-store' },
      )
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
      prefill(pdfDocument, fieldsRef.current, found.prefill ?? {})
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
      // PDF.js does not carry out a form's own Submit button (a PDF's submit action is for Acrobat), so pressing it did
      // nothing at all (found 2026-12-17): a press on such a button sends the form as Send the form does.
      containerRef.current.addEventListener('click', pressSubmitButton)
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
    const container = containerRef.current
    function pressSubmitButton(event: MouseEvent) {
      const button = (event.target as Element | null)?.closest('.buttonWidgetAnnotation.pushButton')
      const annotationId = button?.getAttribute('data-annotation-id')
      if (!button || !annotationId || button.querySelector('a')) {
        return
      }
      for (const [name, boxes] of fieldsRef.current) {
        const box = boxes.find((candidate) => candidate.id === annotationId)
        if (box) {
          const words = `${name} ${box.name ?? ''} ${button.getAttribute('title') ?? ''} ${button.getAttribute('aria-label') ?? ''}`
          const hasScript = Object.keys(box.actions ?? {}).length > 0
          if (SUBMIT_WORDS.test(words) || !hasScript) {
            event.preventDefault()
            sendRef.current()
          }
          return
        }
      }
    }
    return () => {
      isCurrent = false
      container?.removeEventListener('click', pressSubmitButton)
      resizeObserver?.disconnect()
      pdfViewerRef.current?.setDocument(null as unknown as PDFDocumentProxy)
      pdfViewerRef.current = null
      void loadingTask?.destroy()
      documentRef.current = null
      fieldsRef.current = new Map()
    }
  }, [formId, submissionId])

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
    if (!form || !pdfDocument || isSending) {
      return
    }
    const values = valuesOf(pdfDocument, fieldsRef.current)
    const missing = form.fields
      .filter((field) => field.required)
      .filter((field) => (field.type === 'checkbox' ? values[field.name] !== true : !String(values[field.name] ?? '').trim()))
    if (missing.length > 0) {
      setProblem(
        missing.length === 1
          ? `The form was not ${done}: 1 required box is empty. It is outlined in red on the form.`
          : `The form was not ${done}: ${missing.length} required boxes are empty. They are outlined in red on the form.`,
      )
      setMissingLabels(missing.map((field) => shortLabel(field.label)))
      markMissing(missing.map((field) => field.name))
      return
    }
    markMissing([])
    setMissingLabels([])
    setIsSending(true)
    setProblem('')
    const sending = submissionId === undefined
      ? fillMyForm(form.id, values)
      : saveWorkingOnForm(submissionId, values, form.version ?? '')
        .then((saved) => ({ submission_id: submissionId, duplicate: !saved.changed, title: saved.title }))
    sending
      .then(onSent)
      .catch((error: Error) => setProblem(`The form was not ${done}: ${error.message}`))
      .finally(() => setIsSending(false))
  }

  useEffect(() => {
    sendRef.current = send
  })

  return (
    <div className="my-form-fill">
      {form && <h3>{form.title}</h3>}
      {form?.description && <p className="field-hint">{form.description}</p>}
      <p className="field-hint">
        Click in a box on the form to type in it. {form?.fields.some((field) => field.required) && 'The boxes the form marks as required must be filled in. '}
        When you are done, press the form's own Submit button or {sendWords} under it.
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
      {problem && <p className="error">{submissionId === undefined ? 'Not sent' : 'Not saved'}: see the message above the form.</p>}
      <div className="note-actions">
        <button type="button" className="primary-button" disabled={isSending || !isShown} onClick={send}>
          {isSending ? (submissionId === undefined ? 'Sending…' : 'Saving…') : sendWords}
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
