import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { deleteVerseSubscription, fetchVerseSubscription, savePhone, saveVerseSubscription, setDefaultBible, setShareFaqQuestions, setTwoStep, setUsername } from './api'
import { useBibleChoices } from './bibleChoices'
import ChangePasswordSection from './ChangePasswordSection'
import EncryptionPasswordSection from './EncryptionPasswordSection'
import PlanningCenterSection from './PlanningCenterSection'
import CloseAccountSection from './CloseAccountSection'
import HeadShotSection from './HeadShotSection'
import MessagePermissionsSection from './MessagePermissionsSection'
import { deliveryChoice } from './deliveryChoice'
import TextMessageChoices from './TextMessageChoices'
import { formatUsPhone, nextPhoneValue } from './phoneFormat'
import { ownTimeZone } from './timeZones'
import VerseADayChoice from './VerseADayChoice'
import PersonalDetailsSection from './PersonalDetailsSection'
import type { AccountUser, Book } from './types'
import type { View } from './views'

interface MyAccountPageProps {
  user: AccountUser | null
  // False until the site knows whether anyone is logged in.
  isAccountKnown: boolean
  // True once the visitor has closed their account in this visit (the page says so).
  wasAccountClosed: boolean
  onUserChanged: (user: AccountUser) => void
  onNavigate: (view: View) => void
  // After the member closes their account: the site forgets them (this page then says it was closed).
  onAccountClosed: () => void
  // For the verse a day's "Verses from" list.
  books: Book[]
  // Log in with Planning Center is set up: the page offers to connect the account (PlanningCenterSection).
  offersPlanningCenter?: boolean
  // The result a Planning Center sign-in came back with (?planning-center=...), "" for none.
  planningCenterResult?: string
  // The site has its Planning Center token: only then is "Connected to Planning Center" shown (the owner's rule,
  // 2026-12-19: nothing of Planning Center without it).
  hasPlanningCenter?: boolean
}

// My account (added 2026-11-15 with text messages, the owner's request): the logged-in member's address, their
// phone number with "This is a cell number", how their messages reach them (Send via Email, Send via SMS; added
// 2026-11-16) and the verse a day, which they can change here, and their picture (HeadShotSection, 2026-11-23).
// Opened from Account settings in the account menu at the top right. Below them, a section of its own changes
// the password (ChangePasswordSection), and at the foot the
// member can close their account (CloseAccountSection, 2026-11-17). The optional username (top of the form) and
// two-step login (above Save) were added 2026-12-01 and are saved with Save.
function MyAccountPage({ user, isAccountKnown, wasAccountClosed, onUserChanged, onNavigate, onAccountClosed, books, offersPlanningCenter = false, planningCenterResult = '', hasPlanningCenter = false }: MyAccountPageProps) {
  const [phone, setPhone] = useState(user?.phone ?? '')
  const [phoneIsCell, setPhoneIsCell] = useState(user?.phone_is_cell ?? false)
  const [sendViaEmail, setSendViaEmail] = useState(user?.send_via_email ?? true)
  const [sendViaSms, setSendViaSms] = useState(user?.send_via_sms ?? false)
  const [sendMultimedia, setSendMultimedia] = useState(user?.send_multimedia ?? false)
  // The optional username (an empty box changes nothing) and two-step login (2026-12-01), saved with Save.
  const [username, setUsernameText] = useState(user?.username ?? '')
  const [twoStep, setTwoStepChoice] = useState(user?.two_step ?? false)
  // Share my FAQ questions (2026-12-11): only for an account that may ask its own questions; on to start.
  const [shareFaqQuestions, setShareFaqQuestionsChoice] = useState(user?.share_faq_questions ?? true)
  // Default version (2026-12-06): the Bible the site's Bible lists start on; '' for the site's own (the BSB).
  const [defaultBible, setDefaultBibleChoice] = useState(user?.default_bible ?? '')
  const bibleChoices = useBibleChoices()
  // The verse a day: undefined while loading.
  const [verseLoaded, setVerseLoaded] = useState<boolean | undefined>(undefined)
  const [verseADay, setVerseADay] = useState(false)
  const [verseTime, setVerseTime] = useState('07:00')
  const [verseBookStart, setVerseBookStart] = useState(1)
  // A new verse a day starts in the member's Default version.
  const [verseBible, setVerseBible] = useState(user?.default_bible ?? '')
  const [verseBookEnd, setVerseBookEnd] = useState(66)
  const [timeZone, setTimeZone] = useState(ownTimeZone)
  const [isSaving, setIsSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const userId = user?.id ?? null

  useEffect(() => {
    if (userId === null) {
      return
    }
    const controller = new AbortController()
    fetchVerseSubscription(controller.signal)
      .then((found) => {
        setVerseADay(found !== null)
        if (found) {
          setVerseTime(found.send_time)
          setTimeZone(found.timezone)
          setVerseBookStart(found.book_start ?? 1)
          setVerseBookEnd(found.book_end ?? 66)
          setVerseBible(found.bible ?? '')
        }
        setVerseLoaded(found !== null)
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setErrorMessage(error.message)
        }
      })
    return () => controller.abort()
  }, [userId])

  if (user === null && !isAccountKnown) {
    return (
      <div className="account-page">
        <h1>My account</h1>
        <p>Loading…</p>
      </div>
    )
  }
  if (user === null && wasAccountClosed) {
    return (
      <div className="account-page">
        <h1>My account</h1>
        <p role="status">
          Your account has been closed and you have been logged out everywhere. We have sent one last email to your
          address to say so; the site will send you nothing more. Thank you for using the site. To have it reopened,
          ask us through the Contact page.
        </p>
        <div className="note-actions">
          <button type="button" className="secondary-button" onClick={() => onNavigate('welcome')}>
            Go to the welcome page
          </button>
        </div>
      </div>
    )
  }
  if (user === null) {
    return (
      <div className="account-page">
        <h1>My account</h1>
        <p>
          Please{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('login')}>
            log in
          </button>{' '}
          first.
        </p>
      </div>
    )
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (isSaving) {
      return
    }
    setIsSaving(true)
    setMessage('')
    setErrorMessage('')
    const hasPhone = phone.trim() !== ''
    try {
      // The username first: a taken one stops the save before anything else changes.
      if (username.trim() !== '' && username.trim() !== (user?.username ?? '')) {
        await setUsername(username)
      }
      const hasEmail = Boolean(user?.email)
      const choice = deliveryChoice(phone, phoneIsCell, sendViaEmail, sendViaSms, hasEmail)
      let saved = await savePhone(phone, hasPhone && (phoneIsCell || !hasEmail), choice.sendViaEmail, choice.sendViaSms, sendMultimedia)
      if (verseADay) {
        await saveVerseSubscription(verseTime, timeZone, verseBookStart, verseBookEnd, verseBible)
      } else if (verseLoaded) {
        await deleteVerseSubscription()
      }
      setVerseLoaded(verseADay)
      if (defaultBible !== (saved.default_bible ?? '')) {
        saved = await setDefaultBible(defaultBible)
      }
      if (user?.open_ai_queries && shareFaqQuestions !== (saved.share_faq_questions ?? true)) {
        saved = await setShareFaqQuestions(shareFaqQuestions)
      }
      // After the phone, so a cell number added in the same save can carry the login link.
      if (twoStep !== (saved.two_step === true)) {
        saved = await setTwoStep(twoStep)
      }
      onUserChanged(saved)
      setUsernameText(saved.username ?? '')
      setTwoStepChoice(saved.two_step === true)
      setShareFaqQuestionsChoice(saved.share_faq_questions ?? true)
      setDefaultBibleChoice(saved.default_bible ?? '')
      setPhone(saved.phone)
      setPhoneIsCell(saved.phone_is_cell)
      setSendViaEmail(saved.send_via_email)
      setSendViaSms(saved.send_via_sms)
      setSendMultimedia(saved.send_multimedia)
      setMessage(
        saved.sms_opt_in && !user?.sms_opt_in
          ? 'Saved. Texts are on: we have sent a text to confirm.'
          : 'Saved.',
      )
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'That could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <div className="account-page">
      <h1>My account</h1>
      <p>
        Logged in as <strong>{user.email || user.phone || user.username}</strong>
        {user.first_name || user.last_name ? ` (${[user.first_name, user.last_name].filter(Boolean).join(' ')})` : ''}.
      </p>
      {user.shares_login && (
        <p className="account-note">
          Someone else logs in with the same {user.email ? 'email address' : 'phone number'}, so you log in with your
          username, <strong>{user.username}</strong>.
        </p>
      )}
      {!user.email && !user.logs_in_with_phone && !user.shares_login && (
        <p className="account-note">
          Your account has no email address: you log in with your username, and nothing is sent to you by email. Add your
          cell phone number below so you can get a new password if you forget yours.
        </p>
      )}
      {!user.email && user.logs_in_with_phone && !user.shares_login && (
        <p className="account-note">
          Your account has no email address: you log in with your phone number, and nothing is sent to you by email.
          {!user.phone_verified && ' Type the code we texted you (at the top of the page) to confirm your number.'}
        </p>
      )}
      {user.sms_stopped && !user.sms_opt_in && (
        <p className="account-note">
          You replied STOP to one of our texts, so texts are off and your messages come by email for now. Save
          with <em>Send via SMS</em> ticked below to turn texts back on (you may also need to reply START to our
          number).
        </p>
      )}
      <HeadShotSection user={user} onUserChanged={onUserChanged} />
      <form className="contact-form" onSubmit={handleSubmit}>
        <label className="contact-field">
          Default version
          <select value={defaultBible} onChange={(event) => setDefaultBibleChoice(event.target.value)}>
            <option value="">Berean Standard Bible (BSB), the site&rsquo;s own</option>
            {bibleChoices.local.filter((each) => each.code !== 'BSB').map((each) => (
              <option key={each.code} value={each.code}>{each.name} ({each.code})</option>
            ))}
            {bibleChoices.youVersion.length > 0 && (
              <optgroup label="From YouVersion">
                {bibleChoices.youVersion.map((each) => (
                  <option key={each.code} value={each.code}>{each.name}</option>
                ))}
              </optgroup>
            )}
            {defaultBible !== '' && ![...bibleChoices.local, ...bibleChoices.youVersion].some((each) => each.code === defaultBible) && (
              <option value={defaultBible}>{defaultBible}</option>
            )}
          </select>
          <small>
            The Bible the site starts on: the Bible reader, the search, the verses shown from commentaries,
            devotionals and notes, Verse of the day, the card maker and a new verse a day. Where one of them cannot
            offer it, the Berean Standard Bible is used.
          </small>
        </label>
        <label className="contact-field">
          Username (optional)
          <input
            type="text"
            value={username}
            maxLength={30}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            onChange={(event) => setUsernameText(event.target.value)}
          />
          <small>
            {user.shares_login || (!user.email && !user.logs_in_with_phone)
              ? 'You log in with it.'
              : 'If you choose one, you can log in with it instead of your email address or phone number (they still work too).'}{' '}
            3 to 30 letters, digits, dots, hyphens or underscores, with at least one letter.
          </small>
        </label>
        <label className="contact-field">
          {user.email || !user.logs_in_with_phone ? 'Phone (optional)' : user.shares_login ? 'Cell phone number' : 'Cell phone number (you log in with it)'}
          <input
            type="tel"
            value={phone}
            maxLength={40}
            autoComplete="tel"
            placeholder="+1 (555) 123-4567"
            required={!user.email && user.logs_in_with_phone}
            onChange={(event) => setPhone(nextPhoneValue(phone, event.target.value))}
            onBlur={() => setPhone(formatUsPhone(phone))}
          />
        </label>
        <TextMessageChoices
          phone={phone}
          phoneIsCell={phoneIsCell}
          sendViaEmail={sendViaEmail}
          sendViaSms={sendViaSms}
          sendMultimedia={sendMultimedia}
          onPhoneIsCellChange={setPhoneIsCell}
          onSendViaEmailChange={setSendViaEmail}
          onSendViaSmsChange={setSendViaSms}
          onSendMultimediaChange={setSendMultimedia}
          hasEmail={Boolean(user.email)}
        />
        {verseLoaded !== undefined && (
          <VerseADayChoice
            isOn={verseADay}
            sendTime={verseTime}
            timeZone={timeZone}
            books={books}
            bookStart={verseBookStart}
            bookEnd={verseBookEnd}
            onBookRangeChange={(start, end) => {
              setVerseBookStart(start)
              setVerseBookEnd(end)
            }}
            bible={verseBible}
            onBibleChange={setVerseBible}
            onIsOnChange={setVerseADay}
            onSendTimeChange={setVerseTime}
            onTimeZoneChange={setTimeZone}
          />
        )}
        {user.email && !user.email_verified && (sendViaSms || verseADay) && (
          <p className="account-note">
            Texts and the verse a day start once you have confirmed your email address, as the other emails do.
          </p>
        )}
        {!user.email && !user.phone_verified && (sendViaSms || verseADay) && (
          <p className="account-note">Texts and the verse a day start once you have confirmed your phone number.</p>
        )}
        {user.logs_in_with_phone && phone !== user.phone && (
          <p className="account-note">A new number is the one you log in with; we will text it a code to confirm it.</p>
        )}
        <div className="prayer-options">
          {user.open_ai_queries && (
            <label className="inline-label">
              <input
                type="checkbox"
                checked={shareFaqQuestions}
                onChange={(event) => setShareFaqQuestionsChoice(event.target.checked)}
              />
              Share my FAQ questions
              <small>
                The questions you ask on the FAQ page are listed for everyone under "Questions others have asked",
                without your name. Untick it to keep the questions you ask from now on to yourself.
              </small>
            </label>
          )}
          <label className="inline-label">
            <input type="checkbox" checked={twoStep} onChange={(event) => setTwoStepChoice(event.target.checked)} />
            Two-step login
            <small>
              After your password, we send a link to finish logging in, by email or text message (you choose each
              time). A device can be remembered so it does not ask again.
            </small>
          </label>
          {/* Shown, not chosen (the owner's request, 2026-12-05): ticked when the account is connected to a person in
              Planning Center (by an administrator, when the email address is confirmed, or with Connect Planning Center). */}
          {hasPlanningCenter && (
            <label className="inline-label">
              <input type="checkbox" checked={user.planning_center === true} disabled readOnly />
              Connected to Planning Center
              <small>
                {user.planning_center
                  ? 'Your account is linked to you in your church’s Planning Center, so you can import your schedule and your groups’ events.'
                  : 'Your account is not linked to Planning Center yet. An administrator can connect it.'}
              </small>
            </label>
          )}
        </div>
        {errorMessage && (
          <p className="error" role="alert">
            {errorMessage}
          </p>
        )}
        {message && <p role="status">{message}</p>}
        <div className="note-actions">
          <button type="submit" className="primary-button" disabled={isSaving}>
            {isSaving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>
      <PersonalDetailsSection user={user} onUserChanged={onUserChanged} />
      {(user.receives_forms || user.encryption_password_set) && (
        <EncryptionPasswordSection user={user} onUserChanged={onUserChanged} />
      )}
      <MessagePermissionsSection />
      <ChangePasswordSection />
      {offersPlanningCenter && (
        <PlanningCenterSection user={user} onUserChanged={onUserChanged} result={planningCenterResult} />
      )}
      <CloseAccountSection onClosed={onAccountClosed} />
    </div>
  )
}

export default MyAccountPage
