import { useContext, useEffect, useState } from 'react'
import { fetchMyFormSubmission, fetchMyForms, myFormDownloadAddress, myFormSubmissionPdfAddress } from './api'
import type { MyForm, MyFormSent, MyFormSubmission, MyFormSubmissionDetails } from './api'
import { AccountContext } from './AccountContext'
import MyFormFill from './MyFormFill'
import type { View } from './views'

interface MyFormsPageProps {
  onNavigate: (view: View) => void
}

// My forms (in the account icon's menu for a logged-in member who has forms; the owner's request, 2026-12-16;
// my_forms.py): Add a form downloads a copy of one of the forms open to All or kept to a group the member is in, which they fill in and send with the PDF's own Submit button; the forms they sent in from such a copy
// are listed below, read only (their answers, and the filled-in PDF). Since the same day (the owner's request, as a
// PDF reader may hide the site's reply to its Submit button) a form can also be filled in on the site (MyFormFill: the
// PDF itself, shown with PDF.js), and the page says plainly whether it was received. Only administrators upload a
// filled-in PDF (Upload a filled-in form on the Drupal API forms page; the owner's rule, 2026-12-17).
function MyFormsPage({ onNavigate }: MyFormsPageProps) {
  const { user } = useContext(AccountContext)
  const [forms, setForms] = useState<MyForm[] | null>(null)
  const [submissions, setSubmissions] = useState<MyFormSubmission[]>([])
  const [chosenId, setChosenId] = useState('')
  const [problem, setProblem] = useState('')
  // The submission whose answers are open, and what was fetched for each.
  const [openId, setOpenId] = useState(0)
  const [details, setDetails] = useState<Record<number, MyFormSubmissionDetails>>({})
  // The form being filled in on the site, and the answer to the last form sent.
  const [fillingId, setFillingId] = useState('')
  const [answer, setAnswer] = useState<{ received: boolean, words: string } | null>(null)
  // Check again: whether it is asking, and what the last check found (the owner, 2026-12-17: a click showed nothing).
  const [isChecking, setIsChecking] = useState(false)
  const [checkResult, setCheckResult] = useState('')

  function load(): Promise<MyFormSubmission[] | null> {
    return fetchMyForms()
      .then((found) => {
        setForms(found.forms)
        setSubmissions(found.submissions)
        setChosenId((current) => (found.forms.some((form) => form.id === current) ? current : found.forms[0]?.id ?? ''))
        setProblem('')
        return found.submissions
      })
      .catch((error: Error) => {
        setProblem(error.message)
        return null
      })
  }

  function checkAgain() {
    const before = new Set(submissions.map((submission) => submission.id))
    setIsChecking(true)
    setCheckResult('')
    load().then((found) => {
      setIsChecking(false)
      if (found === null) {
        return
      }
      const time = new Date().toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
      const added = found.filter((submission) => !before.has(submission.id)).length
      const count = found.length === 1 ? '1 form' : `${found.length} forms`
      setCheckResult(added > 0
        ? `Checked at ${time}: ${added === 1 ? '1 new form' : `${added} new forms`} came in, ${count} in all.`
        : `Checked at ${time}: nothing new came in. ${found.length === 0 ? 'No forms yet.' : `${count} in all, listed below.`}`)
    })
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

  function received(sent: MyFormSent) {
    setFillingId('')
    setAnswer({
      received: true,
      words: sent.duplicate
        ? `“${sent.title}” was received already. You do not need to send it again.`
        : `Thank you. “${sent.title}” was received. It is listed under Forms you sent in, and a note is on its way to you.`,
    })
    load()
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
      {answer && (
        <p className={answer.received ? 'my-forms-answer is-received' : 'my-forms-answer is-refused'} role="status">
          {answer.words}
        </p>
      )}

      {forms !== null && (
        <section className="my-forms-add">
          <h2>Add a form</h2>
          {forms.length === 0 ? (
            <p>There are no forms for you to fill in now.</p>
          ) : (
            <>
              <p>
                Choose a form, then fill it in here on the site, or download it to fill in with Adobe Acrobat or Adobe
                Reader (free) and press the form's own Submit button.
              </p>
              <div className="my-forms-choose">
                <label>
                  Form{' '}
                  <select value={chosenId} onChange={(event) => {
                    setChosenId(event.target.value)
                    setFillingId('')
                  }}>
                    {forms.map((form) => (
                      <option key={form.id} value={form.id}>
                        {form.title}
                      </option>
                    ))}
                  </select>
                </label>
                {chosen && (
                  <button type="button" className="primary-button" onClick={() => {
                    setAnswer(null)
                    setFillingId(chosen.id)
                  }}>
                    Fill it out here
                  </button>
                )}
                {chosen && (
                  <a className="secondary-button" href={myFormDownloadAddress(chosen.link_name)} download={`${chosen.link_name}.pdf`}>
                    Download the form
                  </a>
                )}
              </div>
              {chosen?.description && <p className="field-hint">{chosen.description}</p>}
              {chosen && (
                <p className="field-hint">
                  A downloaded copy must be sent within {chosen.download_days === 1 ? 'a day' : `${chosen.download_days} days`},
                  and each copy sends one form. If its Submit button does not seem to work, fill it out here
                  instead.
                </p>
              )}
              {fillingId && (
                <MyFormFill key={fillingId} formId={fillingId} onSent={received} onCancel={() => setFillingId('')} />
              )}
            </>
          )}
        </section>
      )}

      {forms !== null && (
        <section className="my-forms-sent">
          <h2>Forms you sent in</h2>
          <p>
            <button type="button" className="secondary-button small-button" onClick={checkAgain} disabled={isChecking}>
              {isChecking ? 'Checking…' : 'Check again'}
            </button>
            {checkResult && (
              <span className="field-hint my-forms-check" role="status">
                {' '}{checkResult}
              </span>
            )}
          </p>
          {submissions.length === 0 ? (
            <p>None yet. A form you fill in here, or download here and send in, shows here.</p>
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
