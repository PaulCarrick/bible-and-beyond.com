import { useState } from 'react'
import { saveDetails } from './api'
import type { AccountUser, PostalAddress } from './types'

// Birthday, anniversary and address on My account (planning_center_details.py; the owner's rule, 2026-12-05: read
// only when the account is connected to Planning Center, which keeps them and the Planning Center sync copies them
// in; typed here otherwise).

interface PersonalDetailsSectionProps {
  user: AccountUser
  onUserChanged: (user: AccountUser) => void
}

const emptyAddress: PostalAddress = { street_line_1: '', street_line_2: '', city: '', state: '', zip: '', country_code: '' }

const addressLabels: [keyof PostalAddress, string][] = [
  ['street_line_1', 'Street'],
  ['street_line_2', 'Street, second line'],
  ['city', 'City'],
  ['state', 'State'],
  ['zip', 'ZIP code'],
  ['country_code', 'Country (two letters, such as US)'],
]

function PersonalDetailsSection({ user, onUserChanged }: PersonalDetailsSectionProps) {
  const [birthday, setBirthday] = useState(user.birthday ?? '')
  const [anniversary, setAnniversary] = useState(user.anniversary ?? '')
  const [address, setAddress] = useState<PostalAddress>({ ...emptyAddress, ...(user.address ?? {}) })
  const [isSaving, setIsSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')

  if (user.planning_center) {
    return (
      <section className="change-password planning-center-details" aria-labelledby="personal-details-heading">
        <h2 id="personal-details-heading">Birthday, anniversary and address</h2>
        <dl>
          <dt>Birthday</dt>
          <dd>{user.birthday ? longDate(user.birthday) : 'None'}</dd>
          <dt>Anniversary</dt>
          <dd>{user.anniversary ? longDate(user.anniversary) : 'None'}</dd>
          <dt>Address</dt>
          <dd className="planning-center-address">{user.address ? addressLines(user.address).join('\n') : 'None'}</dd>
        </dl>
        <p>
          <small>These come from your church&apos;s Planning Center. To change them, ask your church office.</small>
        </p>
      </section>
    )
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setIsSaving(true)
    setMessage('')
    setErrorMessage('')
    try {
      onUserChanged(await saveDetails(birthday, anniversary, address))
      setMessage('Saved.')
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'They could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <section className="change-password planning-center-details" aria-labelledby="personal-details-heading">
      <h2 id="personal-details-heading">Birthday, anniversary and address</h2>
      <form className="contact-form" onSubmit={save}>
        <label className="contact-field">
          Birthday
          <input type="date" value={birthday} onChange={(event) => setBirthday(event.target.value)} />
        </label>
        <label className="contact-field">
          Anniversary
          <input type="date" value={anniversary} onChange={(event) => setAnniversary(event.target.value)} />
        </label>
        {addressLabels.map(([name, label]) => (
          <label key={name} className="contact-field">
            {label}
            <input
              type="text"
              maxLength={200}
              autoComplete={name === 'zip' ? 'postal-code' : name === 'country_code' ? 'country' : name === 'city' ? 'address-level2' : name === 'state' ? 'address-level1' : name === 'street_line_1' ? 'address-line1' : 'address-line2'}
              value={address[name]}
              onChange={(event) => setAddress({ ...address, [name]: event.target.value })}
            />
          </label>
        ))}
        <button type="submit" className="primary-button" disabled={isSaving}>
          {isSaving ? 'Saving…' : 'Save'}
        </button>
        {message && <p role="status">{message}</p>}
        {errorMessage && (
          <p className="error" role="alert">
            {errorMessage}
          </p>
        )}
      </form>
    </section>
  )
}

// "May 4, 1961" for "1961-05-04" (read as a calendar day, not a moment, so no time zone moves it).
function longDate(day: string): string {
  const [year, month, date] = day.split('-').map(Number)
  if (!year || !month || !date) return day
  return new Date(year, month - 1, date).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

// The address as the lines of an envelope.
function addressLines(address: PostalAddress): string[] {
  const place = [address.city, [address.state, address.zip].filter(Boolean).join(' ')].filter(Boolean).join(', ')
  const country = address.country_code && address.country_code.toUpperCase() !== 'US' ? address.country_code : ''
  return [address.street_line_1, address.street_line_2, place, country].filter(Boolean)
}

export default PersonalDetailsSection
