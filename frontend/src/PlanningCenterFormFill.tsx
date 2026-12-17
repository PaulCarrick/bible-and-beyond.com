import { useEffect, useRef, useState } from 'react'
import { fetchPlanningCenterFormFields, sendPlanningCenterForm } from './api'
import type { PlanningCenterAddress, PlanningCenterAnswer, PlanningCenterField, PlanningCenterFormToFill } from './api'

interface PlanningCenterFormFillProps {
  formId: string
  onSent: (title: string, isNew: boolean) => void
  onCancel: () => void
}

const EMPTY_ADDRESS: PlanningCenterAddress = {
  street_line_1: '', street_line_2: '', city: '', state: '', zip: '', country_code: 'US',
}

const ADDRESS_BOXES: { part: keyof PlanningCenterAddress, label: string, autoComplete: string }[] = [
  { part: 'street_line_1', label: 'Street', autoComplete: 'address-line1' },
  { part: 'street_line_2', label: 'Apartment, suite (optional)', autoComplete: 'address-line2' },
  { part: 'city', label: 'City', autoComplete: 'address-level2' },
  { part: 'state', label: 'State', autoComplete: 'address-level1' },
  { part: 'zip', label: 'ZIP code', autoComplete: 'postal-code' },
  { part: 'country_code', label: 'Country (two letters, such as US)', autoComplete: 'country' },
]

// A form made in Planning Center, filled in on My forms as an ordinary web form (planning_center_forms.py,
// 2026-12-17): its questions come from Planning Center, the ones about the member start with their own details, and
// the answers go straight to Planning Center. The server checks them again.
function PlanningCenterFormFill({ formId, onSent, onCancel }: PlanningCenterFormFillProps) {
  const [form, setForm] = useState<PlanningCenterFormToFill | null>(null)
  const [answers, setAnswers] = useState<Record<string, PlanningCenterAnswer>>({})
  const [problem, setProblem] = useState('')
  const [missing, setMissing] = useState<string[]>([])
  const [isSending, setIsSending] = useState(false)
  const problemRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let isCurrent = true
    fetchPlanningCenterFormFields(formId)
      .then((found) => {
        if (isCurrent) {
          setForm(found)
          setAnswers(found.prefill ?? {})
        }
      })
      .catch((error: Error) => isCurrent && setProblem(error.message))
    return () => {
      isCurrent = false
    }
  }, [formId])

  useEffect(() => {
    if (problem) {
      problemRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    }
  }, [problem])

  function answer(fieldId: string, value: PlanningCenterAnswer) {
    setAnswers((current) => ({ ...current, [fieldId]: value }))
  }

  function isAnswered(field: PlanningCenterField): boolean {
    const value = answers[field.id]
    if (field.kind === 'boolean') {
      return value === true
    }
    if (Array.isArray(value)) {
      return value.length > 0
    }
    if (value && typeof value === 'object') {
      return ['street_line_1', 'city', 'state', 'zip'].every((part) => (value as PlanningCenterAddress)[part as keyof PlanningCenterAddress].trim() !== '')
    }
    return typeof value === 'string' && value.trim() !== ''
  }

  function send() {
    if (!form) {
      return
    }
    const empty = form.fields.filter((field) => field.required && field.kind !== 'heading' && field.kind !== 'boolean' && !isAnswered(field))
    if (empty.length > 0) {
      setMissing(empty.map((field) => field.id))
      setProblem(`The form was not sent: please answer ${empty.map((field) => `“${field.label}”`).join(', ')}.`)
      return
    }
    setMissing([])
    setIsSending(true)
    setProblem('')
    sendPlanningCenterForm(form.id, answers)
      .then((sent) => onSent(form.title, sent.received))
      .catch((error: Error) => setProblem(`The form was not sent: ${error.message}`))
      .finally(() => setIsSending(false))
  }

  function renderField(field: PlanningCenterField) {
    const value = answers[field.id]
    const label = (
      <>
        {field.label}
        {field.required && field.kind !== 'boolean' && <span className="required-mark" aria-hidden="true"> *</span>}
      </>
    )
    const hint = field.description && (
      <span className="field-hint pc-form-hint pc-form-html" dangerouslySetInnerHTML={{ __html: field.description }} />
    )
    const isMissing = missing.includes(field.id)
    const className = isMissing ? 'pc-form-field is-missing' : 'pc-form-field'
    if (field.kind === 'heading') {
      return (
        <div key={field.id} className="pc-form-heading">
          <h4>{field.label}</h4>
          {hint}
        </div>
      )
    }
    if (field.kind === 'boolean') {
      return (
        <div key={field.id} className={className}>
          <label className="checkbox-label">
            <input type="checkbox" checked={value === true} onChange={(event) => answer(field.id, event.target.checked)} />{' '}
            {label}
          </label>
          {hint}
        </div>
      )
    }
    if (field.kind === 'checkboxes') {
      const chosen = Array.isArray(value) ? value : []
      return (
        <fieldset key={field.id} className={className}>
          <legend>{label}</legend>
          {hint}
          {field.options.map((option) => (
            <label key={option.id} className="checkbox-label">
              <input
                type="checkbox"
                checked={chosen.includes(option.id)}
                onChange={(event) => answer(field.id, event.target.checked
                  ? [...chosen, option.id]
                  : chosen.filter((each) => each !== option.id))}
              />{' '}
              {option.label}
            </label>
          ))}
        </fieldset>
      )
    }
    if (field.kind === 'address') {
      const address = value && typeof value === 'object' && !Array.isArray(value) ? value as PlanningCenterAddress : EMPTY_ADDRESS
      return (
        <fieldset key={field.id} className={className}>
          <legend>{label}</legend>
          {hint}
          {ADDRESS_BOXES.map((box) => (
            <label key={box.part}>
              {box.label}
              <input
                type="text"
                autoComplete={box.autoComplete}
                maxLength={box.part === 'country_code' ? 2 : 500}
                value={address[box.part]}
                onChange={(event) => answer(field.id, { ...address, [box.part]: event.target.value })}
              />
            </label>
          ))}
        </fieldset>
      )
    }
    const text = typeof value === 'string' ? value : ''
    let input
    if (field.kind === 'textarea') {
      input = <textarea rows={5} maxLength={5000} value={text} onChange={(event) => answer(field.id, event.target.value)} />
    }
    else if (field.kind === 'select') {
      input = (
        <select value={text} onChange={(event) => answer(field.id, event.target.value)}>
          <option value="">Choose…</option>
          {field.options.map((option) => (
            <option key={option.id} value={option.id}>{option.label}</option>
          ))}
        </select>
      )
    }
    else {
      const types: Record<string, string> = { date: 'date', phone: 'tel' }
      const type = types[field.kind] ?? 'text'
      input = (
        <input
          type={type}
          inputMode={field.kind === 'number' ? 'decimal' : undefined}
          autoComplete={field.kind === 'phone' ? 'tel' : undefined}
          maxLength={500}
          value={text}
          onChange={(event) => answer(field.id, event.target.value)}
        />
      )
    }
    return (
      <div key={field.id} className={className}>
        <label>
          {label}
          {input}
        </label>
        {hint}
      </div>
    )
  }

  return (
    <div className="my-form-fill pc-form">
      {form && <h3>{form.title}</h3>}
      {form?.description_html && (
        <div className="pc-form-description pc-form-html" dangerouslySetInnerHTML={{ __html: form.description_html }} />
      )}
      {form && (
        <p className="field-hint">
          Your answers go to the church’s Planning Center. The questions marked * must be answered. Some of your own
          details from My account are filled in already; change them if they are not right.
        </p>
      )}
      {!form && !problem && <p>Loading the form…</p>}
      {problem && (
        <div ref={problemRef} className="error my-form-problem" role="alert">
          <p>{problem}</p>
        </div>
      )}
      {form && form.fields.map(renderField)}
      <div className="note-actions">
        <button type="button" className="primary-button" disabled={isSending || !form} onClick={send}>
          {isSending ? 'Sending…' : 'Send the form'}
        </button>
        <button type="button" className="secondary-button" disabled={isSending} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

export default PlanningCenterFormFill
