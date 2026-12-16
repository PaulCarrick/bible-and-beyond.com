import { useContext, useEffect, useState } from 'react'
import { fetchMyFormSubmission, fetchMyForms, myFormDownloadAddress, myFormSubmissionPdfAddress } from './api'
import type { MyForm, MyFormSubmission, MyFormSubmissionDetails } from './api'
import { AccountContext } from './AccountContext'
import type { View } from './views'

interface MyFormsPageProps {
  onNavigate: (view: View) => void
}

// My forms (in the account icon's menu for a member connected to Planning Center who has forms; the owner's request,
// 2026-12-16; my_forms.py): Add a form downloads a copy of one of the forms offered to the member's Planning Center
// membership, which they fill in and send with the PDF's own Submit button; the forms they sent in from such a copy
// are listed below, read only (their answers, and the filled-in PDF).
function MyFormsPage({ onNavigate }: MyFormsPageProps) {
  const { user } = useContext(AccountContext)
  const [forms, setForms] = useState<MyForm[] | null>(null)
  const [submissions, setSubmissions] = useState<MyFormSubmission[]>([])
  const [chosenId, setChosenId] = useState('')
  const [problem, setProblem] = useState('')
  // The submission whose answers are open, and what was fetched for each.
  const [openId, setOpenId] = useState(0)
  const [details, setDetails] = useState<Record<number, MyFormSubmissionDetails>>({})

  function load() {
    fetchMyForms()
      .then((found) => {
        setForms(found.forms)
        setSubmissions(found.submissions)
        setChosenId((current) => (found.forms.some((form) => form.id === current) ? current : found.forms[0]?.id ?? ''))
        setProblem('')
      })
      .catch((error: Error) => setProblem(error.message))
  }

  useEffect(() => {
    if (user) {
      load()
    }
  }, [user])

  function toggle(submission: MyFormSubmission) {
    if (openId === submission.id) {
      setOpenId(0)
      return
    }
    setOpenId(submission.id)
    if (!details[submission.id]) {
      fetchMyFormSubmission(submission.id)
        .then((found) => setDetails((current) => ({ ...current, [submission.id]: found })))
        .catch((error: Error) => setProblem(error.message))
    }
  }

  if (!user) {
    return (
      <div className="welcome my-forms">
        <h1>My forms</h1>
        <p>
          Your forms are here when you are logged in.{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('login')}>
            Log in
          </button>
        </p>
      </div>
    )
  }

  const chosen = forms?.find((form) => form.id === chosenId)

  return (
    <div className="welcome my-forms">
      <h1>My forms</h1>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {forms === null && !problem && <p>Loading…</p>}

      {forms !== null && (
        <section className="my-forms-add">
          <h2>Add a form</h2>
          {forms.length === 0 ? (
            <p>There are no forms for you to fill in now.</p>
          ) : (
            <>
              <p>
                Choose a form and download it. Fill it in with Adobe Acrobat or Adobe Reader (free), then press the form's
                own Submit button to send it. It then shows below. Most browsers' own PDF viewers cannot send a form.
              </p>
              <div className="my-forms-choose">
                <label>
                  Form{' '}
                  <select value={chosenId} onChange={(event) => setChosenId(event.target.value)}>
                    {forms.map((form) => (
                      <option key={form.id} value={form.id}>
                        {form.title}
                      </option>
                    ))}
                  </select>
                </label>
                {chosen && (
                  <a className="primary-button" href={myFormDownloadAddress(chosen.id)} download={`${chosen.id}.pdf`}>
                    Download the form
                  </a>
                )}
              </div>
              {chosen?.description && <p className="field-hint">{chosen.description}</p>}
              {chosen && (
                <p className="field-hint">
                  Send it within {chosen.download_days === 1 ? 'a day' : `${chosen.download_days} days`} of downloading it.
                  Each copy sends one form: download it again for another.
                </p>
              )}
            </>
          )}
        </section>
      )}

      {forms !== null && (
        <section className="my-forms-sent">
          <h2>Forms you sent in</h2>
          <p>
            <button type="button" className="secondary-button small-button" onClick={load}>
              Check again
            </button>
          </p>
          {submissions.length === 0 ? (
            <p>None yet. A form you download here and send in shows here.</p>
          ) : (
            <ul className="my-forms-list">
              {submissions.map((submission) => {
                const shown = details[submission.id]
                const isOpen = openId === submission.id
                return (
                  <li key={submission.id} className="my-forms-item">
                    <p>
                      <strong>{submission.form_title}</strong>{' '}
                      <span className="field-hint">
                        sent{' '}
                        {new Date(submission.submitted_at).toLocaleString(undefined, {
                          year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
                        })}
                      </span>
                    </p>
                    <div className="note-actions">
                      <button type="button" className="secondary-button small-button" aria-expanded={isOpen} onClick={() => toggle(submission)}>
                        {isOpen ? 'Hide the answers' : 'See the answers'}
                      </button>
                      <a className="secondary-button small-button" href={myFormSubmissionPdfAddress(submission.id)} target="_blank" rel="noopener noreferrer">
                        Open the filled-in PDF
                      </a>
                    </div>
                    {isOpen && !shown && <p>Loading…</p>}
                    {isOpen && shown && (
                      <table className="my-forms-answers">
                        <tbody>
                          {shown.values.map((value) => (
                            <tr key={value.name}>
                              <th scope="row">{value.name}</th>
                              <td>{value.value || '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}
    </div>
  )
}

export default MyFormsPage
