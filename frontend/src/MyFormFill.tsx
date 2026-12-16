import { useEffect, useState } from 'react'
import { fetchMyFormFields, fillMyForm } from './api'
import type { MyFormField, MyFormSent, MyFormToFill } from './api'

interface MyFormFillProps {
  formId: string
  onSent: (sent: MyFormSent) => void
  onCancel: () => void
}

// A form filled in on the site (My forms, the owner's request, 2026-12-16): the PDF's own fields laid out as a web
// form (form_layout.py), under the headings their names give, with the words printed beside them on the PDF.
function MyFormFill({ formId, onSent, onCancel }: MyFormFillProps) {
  const [form, setForm] = useState<MyFormToFill | null>(null)
  const [values, setValues] = useState<Record<string, string | boolean>>({})
  const [problem, setProblem] = useState('')
  const [isSending, setIsSending] = useState(false)

  useEffect(() => {
    let isCurrent = true
    setForm(null)
    setValues({})
    setProblem('')
    fetchMyFormFields(formId)
      .then((found) => {
        if (isCurrent) {
          setForm(found)
        }
      })
      .catch((error: Error) => {
        if (isCurrent) {
          setProblem(error.message)
        }
      })
    return () => {
      isCurrent = false
    }
  }, [formId])

  function change(name: string, value: string | boolean) {
    setValues((current) => ({ ...current, [name]: value }))
  }

  function send() {
    if (!form) {
      return
    }
    const missing = form.fields
      .filter((field) => field.required)
      .filter((field) => (field.type === 'checkbox' ? values[field.name] !== true : !String(values[field.name] ?? '').trim()))
      .map((field) => field.label)
    if (missing.length > 0) {
      setProblem(`Please fill in: ${missing.join('; ')}.`)
      return
    }
    setIsSending(true)
    setProblem('')
    fillMyForm(form.id, values)
      .then(onSent)
      .catch((error: Error) => setProblem(error.message))
      .finally(() => setIsSending(false))
  }

  function input(field: MyFormField) {
    const id = `my-form-field-${field.name}`
    const label = (
      <>
        {field.label}
        {field.required && <span className="required-mark" aria-hidden="true"> *</span>}
      </>
    )
    if (field.type === 'checkbox') {
      return (
        <label className="my-form-checkbox" htmlFor={id}>
          <input id={id} type="checkbox" checked={values[field.name] === true} aria-required={field.required}
            onChange={(event) => change(field.name, event.target.checked)} />{' '}
          {label}
        </label>
      )
    }
    const value = String(values[field.name] ?? '')
    if (field.type === 'radio') {
      return (
        <fieldset className="my-form-radios">
          <legend>{label}</legend>
          {field.options.map((option) => (
            <label key={option}>
              <input type="radio" name={id} value={option} checked={value === option}
                onChange={() => change(field.name, option)} />{' '}
              {option}
            </label>
          ))}
        </fieldset>
      )
    }
    if (field.type === 'choice' && field.options.length > 0 && !field.editable) {
      return (
        <label htmlFor={id}>
          {label}
          <select id={id} value={value} required={field.required} onChange={(event) => change(field.name, event.target.value)}>
            <option value="">Choose…</option>
            {field.options.map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </label>
      )
    }
    return (
      <label htmlFor={id}>
        {label}
        {field.multiline ? (
          <textarea id={id} rows={4} value={value} required={field.required} maxLength={10000}
            onChange={(event) => change(field.name, event.target.value)} />
        ) : (
          <input id={id} type="text" value={value} required={field.required} maxLength={10000}
            list={field.type === 'choice' ? `${id}-options` : undefined}
            onChange={(event) => change(field.name, event.target.value)} />
        )}
        {field.type === 'choice' && (
          <datalist id={`${id}-options`}>
            {field.options.map((option) => <option key={option} value={option} />)}
          </datalist>
        )}
      </label>
    )
  }

  if (!form) {
    return problem ? <p className="error" role="alert">{problem}</p> : <p>Loading the form…</p>
  }

  // The fields under their headings, in the order they stand on the PDF.
  const sections: { heading: string, fields: MyFormField[] }[] = []
  for (const field of form.fields) {
    const last = sections[sections.length - 1]
    if (last && last.heading === field.section) {
      last.fields.push(field)
    } else {
      sections.push({ heading: field.section, fields: [field] })
    }
  }

  return (
    <div className="my-form-fill">
      <h3>{form.title}</h3>
      {form.description && <p className="field-hint">{form.description}</p>}
      {form.fields.some((field) => field.required) && <p className="field-hint">Boxes marked * must be filled in.</p>}
      {sections.map((section, index) => (
        <div key={`${section.heading}-${index}`} className="my-form-section">
          {section.heading && <h4>{section.heading}</h4>}
          {section.fields.map((field) => (
            <div key={field.name} className="my-form-field">
              {input(field)}
            </div>
          ))}
        </div>
      ))}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="note-actions">
        <button type="button" className="primary-button" disabled={isSending} onClick={send}>
          {isSending ? 'Sending…' : 'Send the form'}
        </button>
        <button type="button" className="secondary-button" disabled={isSending} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

export default MyFormFill
