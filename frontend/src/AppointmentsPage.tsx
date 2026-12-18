import { useContext, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  answerAppointment,
  answerAppointmentProposal,
  cancelAppointment,
  changeAppointmentTime,
  checkAppointmentAvailability,
  createAppointment,
  fetchAppointments,
  fetchMyScheduledTasks,
  importPlanningCenterEvents,
  proposeAppointmentTime,
  uploadAppointmentFile,
  appointmentFileAddress,
  appointmentCalendarAddress,
} from './api'
import type { Appointment, AppointmentAvailability, AppointmentChoices, AppointmentLists, MemberScheduledTask } from './api'
import { AccountContext } from './AccountContext'
import RichTextEditor from './RichTextEditor'
import type { RichTextEditorHandle } from './RichTextEditor'
import { allTimeZones, ownTimeZone } from './timeZones'

// The invitation a "Propose another time" link names (/appointments?invitation=12), kept in the tab until the
// page uses it, so it survives logging in (App.tsx saves it).
export const INVITATION_FOCUS_KEY = 'appointmentInvitation'

const durations: [number, string][] = [
  [15, '15 minutes'], [30, '30 minutes'], [45, '45 minutes'], [60, '1 hour'], [90, '1 hour 30 minutes'],
  [120, '2 hours'], [180, '3 hours'], [240, '4 hours'], [480, '8 hours'],
]
const reminders: [number, string][] = [
  [0, 'No reminder'], [15, '15 minutes before'], [60, '1 hour before'], [1440, '1 day before'], [2880, '2 days before'],
  [10080, '1 week before'],
]
// Attachments: the Message a day rules (the server checks again, by each file's contents).
const attachmentTypes = '.pdf,.jpg,.jpeg,.png,.gif,.webp,.docx,.xlsx,.pptx,.txt'
const mostFiles = 5
const mostFileBytes = 10 * 1024 * 1024

function sizeLabel(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const statusWords = { waiting: 'Not answered yet', confirmed: 'Coming', declined: 'Not coming' }

// "Sunday, November 29, 2026" for a date written 2026-11-29.
function dayLabel(isoDate: string): string {
  const [year, month, day] = isoDate.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString(undefined, {
    weekday: 'long', year: 'numeric', month: 'long', day: 'numeric', timeZone: 'UTC',
  })
}

// The time in the visitor's own zone, when the appointment was made in another one.
function localTime(appointment: { starts_at: string; timezone: string }): string {
  if (appointment.timezone === ownTimeZone()) {
    return ''
  }
  return new Date(appointment.starts_at).toLocaleString(undefined, {
    weekday: 'long', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
  })
}

function tomorrow(): string {
  const day = new Date(Date.now() + 86400000)
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`
}

interface WhenFieldsProps {
  date: string
  time: string
  zone: string
  onDate: (value: string) => void
  onTime: (value: string) => void
  onZone: (value: string) => void
}

function WhenFields({ date, time, zone, onDate, onTime, onZone }: WhenFieldsProps) {
  const zones = useMemo(() => allTimeZones(), [])
  return (
    <>
      <label>
        Date
        <input type="date" value={date} onChange={(event) => onDate(event.target.value)} />
      </label>
      <label>
        Time
        <input type="time" value={time} onChange={(event) => onTime(event.target.value)} />
      </label>
      <label>
        Time zone
        <select value={zone} onChange={(event) => onZone(event.target.value)}>
          {zones.map((name) => (
            <option key={name} value={name}>{name.replace(/_/g, ' ')}</option>
          ))}
        </select>
      </label>
    </>
  )
}

interface NewAppointmentFormProps {
  choices: AppointmentChoices
  onMade: (lists: AppointmentLists) => void
  onCancel: () => void
}

type GroupMember = { id: number; name: string; required: boolean }
// A member chosen by name, or a group with its members listed one by one, each required or optional.
type Chosen = { kind: 'person' | 'group'; id: number; name: string; required: boolean; members: GroupMember[] }

// What the server is sent for the people and groups chosen.
function whoFor(chosen: Chosen[]) {
  return {
    people: chosen.filter((each) => each.kind === 'person').map(({ id, required }) => ({ id, required })),
    groups: chosen
      .filter((each) => each.kind === 'group')
      .map(({ id, required, members }) => ({ id, required, members: members.map((member) => ({ id: member.id, required: member.required })) })),
  }
}

function NewAppointmentForm({ choices, onMade, onCancel }: NewAppointmentFormProps) {
  const [title, setTitle] = useState('')
  const [date, setDate] = useState(tomorrow())
  const [time, setTime] = useState('10:00')
  const [zone, setZone] = useState(ownTimeZone())
  const [duration, setDuration] = useState(60)
  const [reminder, setReminder] = useState(1440)
  const [filter, setFilter] = useState('')
  const [personId, setPersonId] = useState(0)
  const [groupId, setGroupId] = useState(0)
  const [chosen, setChosen] = useState<Chosen[]>([])
  const [problem, setProblem] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [availability, setAvailability] = useState<AppointmentAvailability | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [savingWhat, setSavingWhat] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)

  function addFiles(list: FileList | null) {
    if (!list) {
      return
    }
    const more = [...files, ...[...list].filter((file) => !files.some((one) => one.name === file.name && one.size === file.size))]
    if (more.length > mostFiles) {
      setProblem(`Attach at most ${mostFiles} files.`)
    } else if (more.reduce((total, file) => total + file.size, 0) > mostFileBytes) {
      setProblem('The files can be at most 10 MB together.')
    } else {
      setProblem('')
      setFiles(more)
    }
    if (fileInput.current) {
      fileInput.current.value = ''
    }
  }
  const editorReference = useRef<RichTextEditorHandle>(null)
  const noteLabel = useId()

  // Who is busy then: checked a moment after the time, the length or the people change. A busy required person (or
  // you) blocks the appointment; a busy optional one is only a warning.
  useEffect(() => {
    let isCurrent = true
    const timer = window.setTimeout(() => {
      checkAppointmentAvailability({
        title: '', date, time, timezone: zone, duration_minutes: duration, reminder_minutes: null, note: { html: '' },
        ...whoFor(chosen),
      })
        .then((found) => { if (isCurrent) setAvailability(found) })
        .catch(() => { if (isCurrent) setAvailability(null) })
    }, 400)
    return () => {
      isCurrent = false
      window.clearTimeout(timer)
    }
  }, [date, time, zone, duration, chosen])

  const shownPeople = filter.trim()
    ? choices.people.filter((person) => person.name.toLowerCase().includes(filter.trim().toLowerCase()))
    : choices.people
  const has = (kind: Chosen['kind'], id: number) => chosen.some((each) => each.kind === kind && each.id === id)

  function add(kind: Chosen['kind'], id: number) {
    const found = kind === 'person' ? choices.people.find((each) => each.id === id) : choices.groups.find((each) => each.id === id)
    if (!found || has(kind, id)) {
      return
    }
    const members = kind === 'group' ? (choices.groups.find((each) => each.id === id)?.members ?? []).map((member) => ({ ...member, required: true })) : []
    setChosen([...chosen, { kind, id, name: found.name, required: true, members }])
    if (kind === 'person') {
      setPersonId(0)
    } else {
      setGroupId(0)
    }
  }

  async function save() {
    setProblem('')
    if (!title.trim()) {
      setProblem('Give the appointment a title.')
      return
    }
    if (chosen.length === 0) {
      setProblem('Add someone to invite: a member or a group.')
      return
    }
    setIsSaving(true)
    try {
      const editor = editorReference.current
      const sent = []
      for (const [index, file] of files.entries()) {
        setSavingWhat(`Sending ${file.name} (${index + 1} of ${files.length})…`)
        sent.push(await uploadAppointmentFile(file))
      }
      setSavingWhat('')
      const lists = await createAppointment({
        files: sent,
        title,
        date,
        time,
        timezone: zone,
        duration_minutes: duration,
        reminder_minutes: reminder || null,
        note: { html: editor && !editor.isEmpty() ? editor.getHtml() : '' },
        ...whoFor(chosen),
      })
      onMade(lists)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsSaving(false)
      setSavingWhat('')
    }
  }

  return (
    <div className="my-task-add appointment-form">
      <h2>Make an appointment</h2>
      <div className="my-task-add-fields">
        <label className="appointment-title-field">
          Title
          <input type="text" value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
        </label>
      </div>
      <div className="my-task-add-fields">
        <WhenFields date={date} time={time} zone={zone} onDate={setDate} onTime={setTime} onZone={setZone} />
      </div>
      <div className="my-task-add-fields">
        <label>
          How long
          <select value={duration} onChange={(event) => setDuration(Number(event.target.value))}>
            {durations.map(([minutes, words]) => <option key={minutes} value={minutes}>{words}</option>)}
          </select>
        </label>
        <label>
          Reminder
          <select value={reminder} onChange={(event) => setReminder(Number(event.target.value))}>
            {reminders.map(([minutes, words]) => <option key={minutes} value={minutes}>{words}</option>)}
          </select>
        </label>
      </div>
      <p className="field-hint">The reminder goes to you and to everyone who has not declined, the way each of them chose.</p>
      <strong id={noteLabel}>Note (optional)</strong>
      <RichTextEditor ref={editorReference} placeholder="Where, what to bring, anything they should know" labelledBy={noteLabel} />
      <h3 className="appointment-who-heading">Attachments (optional)</h3>
      <div className="appointment-files-choose">
        <input
          ref={fileInput}
          id={`${noteLabel}-files`}
          type="file"
          multiple
          accept={attachmentTypes}
          className="visually-hidden-file"
          onChange={(event) => addFiles(event.target.files)}
        />
        <button type="button" className="secondary-button" disabled={isSaving || files.length >= mostFiles} onClick={() => fileInput.current?.click()}>
          Choose files…
        </button>
        <span className="field-hint">PDF, pictures, Word, Excel, PowerPoint or plain text; up to 5 files, 10 MB together.</span>
      </div>
      {files.length > 0 && (
        <ul className="appointment-chosen">
          {files.map((file, index) => (
            <li key={`${file.name}-${file.size}`} className="appointment-chosen-row">
              <span>{file.name} ({sizeLabel(file.size)})</span>
              <button
                type="button"
                className="secondary-button small-button"
                aria-label={`Remove ${file.name}`}
                disabled={isSaving}
                onClick={() => setFiles(files.filter((_, place) => place !== index))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <h3 className="appointment-who-heading">Who</h3>
      <div className="my-task-add-fields">
        {choices.people.length > 10 && (
          <label>
            Find a member
            <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} />
          </label>
        )}
        <label>
          A member
          <select value={personId} onChange={(event) => add('person', Number(event.target.value))}>
            <option value={0}>Choose a member…</option>
            {shownPeople.filter((person) => !has('person', person.id)).map((person) => (
              <option key={person.id} value={person.id}>{person.name}</option>
            ))}
          </select>
        </label>
        {choices.groups.length > 0 && (
          <label>
            A group or team you are in
            <select value={groupId} onChange={(event) => add('group', Number(event.target.value))}>
              <option value={0}>Choose a group or team…</option>
              {[
                { label: 'Your groups', list: choices.groups.filter((group) => group.kind !== 'team') },
                { label: 'Your teams', list: choices.groups.filter((group) => group.kind === 'team') },
              ].map(({ label, list }) => {
                const free = list.filter((group) => !has('group', group.id))
                return free.length > 0 ? (
                  <optgroup key={label} label={label}>
                    {free.map((group) => (
                      <option key={group.id} value={group.id}>
                        {group.name} ({group.member_count} {group.member_count === 1 ? 'member' : 'members'})
                      </option>
                    ))}
                  </optgroup>
                ) : null
              })}
            </select>
          </label>
        )}
      </div>
      {chosen.length > 0 && (
        <ul className="appointment-chosen">
          {chosen.map((each, index) => (
            <li key={`${each.kind}-${each.id}`}>
              <div className="appointment-chosen-row">
                <span>{each.kind === 'group' ? <strong>{each.name}</strong> : each.name}</span>
                <select
                  aria-label={each.kind === 'group' ? `Everyone in ${each.name}: required or optional` : `Required or optional: ${each.name}`}
                  value={each.kind === 'group' ? (each.members.every((member) => member.required) ? 'required' : each.members.every((member) => !member.required) ? 'optional' : 'mixed') : each.required ? 'required' : 'optional'}
                  onChange={(event) => {
                    const required = event.target.value === 'required'
                    setChosen(chosen.map((other, place) => (place === index ? { ...other, required, members: other.members.map((member) => ({ ...member, required })) } : other)))
                  }}
                >
                  {each.kind === 'group' && each.members.some((member) => member.required) && each.members.some((member) => !member.required) && (
                    <option value="mixed" disabled>Some of each</option>
                  )}
                  <option value="required">{each.kind === 'group' ? 'All required' : 'Required'}</option>
                  <option value="optional">{each.kind === 'group' ? 'All optional' : 'Optional'}</option>
                </select>
                <button
                  type="button"
                  className="secondary-button small-button"
                  aria-label={`Take ${each.name} off`}
                  onClick={() => setChosen(chosen.filter((_, place) => place !== index))}
                >
                  Remove
                </button>
              </div>
              {each.kind === 'group' && (
                <ul className="appointment-group-members">
                  {each.members.length === 0 && <li>No one else in this group can be invited.</li>}
                  {each.members.map((member) => (
                    <li key={member.id} className="appointment-chosen-row">
                      <span>{member.name}</span>
                      <select
                        aria-label={`Required or optional: ${member.name}`}
                        value={member.required ? 'required' : 'optional'}
                        onChange={(event) => setChosen(chosen.map((other, place) => (place === index
                          ? { ...other, members: other.members.map((one) => (one.id === member.id ? { ...one, required: event.target.value === 'required' } : one)) }
                          : other)))}
                      >
                        <option value="required">Required</option>
                        <option value="optional">Optional</option>
                      </select>
                      <button
                        type="button"
                        className="secondary-button small-button"
                        aria-label={`Leave ${member.name} out`}
                        onClick={() => {
                          const left = each.members.filter((one) => one.id !== member.id)
                          // The last one left out takes the group off too.
                          setChosen(left.length === 0
                            ? chosen.filter((_, place) => place !== index)
                            : chosen.map((other, place) => (place === index ? { ...other, members: left } : other)))
                        }}
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="field-hint">
        Members are chosen by name. Choosing a group lists everyone in it who has an account, each required or optional; Remove leaves someone out. Each person is told the way they chose on
        their account (email, text or both) and can confirm or decline from the message without logging in.
      </p>
      {availability && availability.busy.length > 0 && (
        <div className={`appointment-busy${availability.blocked ? ' is-blocked' : ''}`} role="status">
          <strong>{availability.blocked ? 'Choose another time' : 'Some people already have something then'}</strong>
          <ul>
            {availability.busy.map((each) => (
              <li key={each.name}>
                {each.name} {each.reasons.join(' and ')} ({each.name === 'You' ? 'you must be free' : each.required ? 'required: must be free' : 'optional: invited anyway'})
              </li>
            ))}
          </ul>
          {availability.blocked && <p>A required person must be free. Change the time, or make them optional to invite them anyway.</p>}
        </div>
      )}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="my-task-add-buttons">
        <button type="button" className="primary-button" disabled={isSaving || Boolean(availability?.blocked)} onClick={save}>
          {isSaving ? savingWhat || 'Sending…' : 'Make it and send the invitations'}
        </button>
        <button type="button" className="secondary-button" disabled={isSaving} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

interface ProposeFormProps {
  appointment: Appointment
  onDone: (lists: AppointmentLists) => void
  onCancel: () => void
}

function ProposeForm({ appointment, onDone, onCancel }: ProposeFormProps) {
  const start = new Date(appointment.starts_at)
  const [date, setDate] = useState(appointment.starts_at.slice(0, 10))
  const [time, setTime] = useState(`${String(start.getHours()).padStart(2, '0')}:${String(start.getMinutes()).padStart(2, '0')}`)
  const [zone, setZone] = useState(ownTimeZone())
  const [message, setMessage] = useState('')
  const [problem, setProblem] = useState('')
  const [isSaving, setIsSaving] = useState(false)

  async function send() {
    setProblem('')
    setIsSaving(true)
    try {
      onDone(await proposeAppointmentTime(appointment.my_invitation!.id, { date, time, timezone: zone, message }))
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <div className="appointment-propose">
      <strong>Propose another time</strong>
      <div className="my-task-add-fields">
        <WhenFields date={date} time={time} zone={zone} onDate={setDate} onTime={setTime} onZone={setZone} />
      </div>
      <div className="my-task-add-fields">
        <label className="appointment-title-field">
          A message for {appointment.organizer} (optional)
          <input type="text" value={message} maxLength={500} onChange={(event) => setMessage(event.target.value)} />
        </label>
      </div>
      <p className="field-hint">{appointment.organizer} decides. If they accept, the appointment moves and everyone is asked to confirm the new time.</p>
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="my-task-add-buttons">
        <button type="button" className="primary-button" disabled={isSaving} onClick={send}>
          {isSaving ? 'Sending…' : 'Send the proposal'}
        </button>
        <button type="button" className="secondary-button" disabled={isSaving} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

interface ChangeTimeFormProps {
  appointment: Appointment
  onDone: (lists: AppointmentLists) => void
  onCancel: () => void
}

// The organizer moves the appointment, and may change its note too: the title, attachments and people stay, and
// everyone is asked again.
function ChangeTimeForm({ appointment, onDone, onCancel }: ChangeTimeFormProps) {
  const start = new Date(appointment.starts_at)
  const [date, setDate] = useState(
    `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}`,
  )
  const [time, setTime] = useState(`${String(start.getHours()).padStart(2, '0')}:${String(start.getMinutes()).padStart(2, '0')}`)
  const [zone, setZone] = useState(ownTimeZone())
  const [problem, setProblem] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const editorReference = useRef<RichTextEditorHandle>(null)
  const noteLabel = useId()

  // The editor is made with the form; fill it with the note as it is.
  useEffect(() => {
    editorReference.current?.setHtml(appointment.note_html)
  }, [appointment.note_html])

  async function save() {
    setProblem('')
    setIsSaving(true)
    try {
      const editor = editorReference.current
      const note = { html: editor && !editor.isEmpty() ? editor.getHtml() : '' }
      onDone(await changeAppointmentTime(appointment.id, { date, time, timezone: zone, note }))
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <div className="appointment-propose">
      <strong>Change the time</strong>
      <div className="my-task-add-fields">
        <WhenFields date={date} time={time} zone={zone} onDate={setDate} onTime={setTime} onZone={setZone} />
      </div>
      <strong id={noteLabel}>Note (optional)</strong>
      <RichTextEditor ref={editorReference} placeholder="Where, what to bring, anything they should know" labelledBy={noteLabel} />
      <p className="field-hint">
        The title, attachments and people stay the same. Everyone is sent the new time with the note and the attachments, and
        asked to confirm it again, and you get your copy.
      </p>
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="my-task-add-buttons">
        <button type="button" className="primary-button" disabled={isSaving} onClick={save}>
          {isSaving ? 'Sending…' : 'Send the new time'}
        </button>
        <button type="button" className="secondary-button" disabled={isSaving} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

interface AppointmentItemProps {
  appointment: Appointment
  isMine: boolean
  isFocused: boolean
  onChange: (lists: AppointmentLists) => void
}

function AppointmentItem({ appointment, isMine, isFocused, onChange }: AppointmentItemProps) {
  const [isBusy, setIsBusy] = useState(false)
  const [isConfirmingCancel, setIsConfirmingCancel] = useState(false)
  const [isProposing, setIsProposing] = useState(isFocused)
  const [isChangingTime, setIsChangingTime] = useState(false)
  const [problem, setProblem] = useState('')
  const itemReference = useRef<HTMLLIElement>(null)
  const mine = appointment.my_invitation
  const localWhen = localTime(appointment)
  const coming = !appointment.is_past && !appointment.cancelled

  useEffect(() => {
    if (isFocused) {
      itemReference.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }
  }, [isFocused])

  async function act(action: () => Promise<AppointmentLists>) {
    setIsBusy(true)
    setProblem('')
    try {
      onChange(await action())
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsBusy(false)
    }
  }

  const status = appointment.cancelled ? 'Cancelled' : isMine ? 'You organized it' : mine ? statusWords[mine.status] : ''
  return (
    <li className="my-task appointment" ref={itemReference}>
      <div className="my-task-heading">
        <h3>{appointment.title}</h3>
        <span className={`my-task-status${appointment.cancelled ? ' is-cancelled' : mine?.status === 'confirmed' || isMine ? ' is-confirmed' : ''}`}>
          {status}
        </span>
      </div>
      <p className="my-task-date">
        {appointment.when}
        <span className="my-task-owner"> · {appointment.length}{isMine ? '' : ` · with ${appointment.organizer}`}</span>
      </p>
      {localWhen && <p className="field-hint">Your time: {localWhen}</p>}
      {mine && <p className="field-hint">You are {mine.required ? 'required' : 'optional'}.</p>}
      {isMine && appointment.reminder_minutes ? <p className="field-hint">Reminder: {appointment.reminder}</p> : null}
      {/* Cleaned on the server with the site's allowlist, like the other editor text. */}
      {appointment.note_html && <div className="my-task-note" dangerouslySetInnerHTML={{ __html: appointment.note_html }} />}
      {coming && (
        <p className="appointment-files">
          Add to your calendar:{' '}
          <a href={appointment.calendar.google} target="_blank" rel="noopener noreferrer">Google Calendar</a>
          {' · '}
          <a href={appointment.calendar.outlook} target="_blank" rel="noopener noreferrer">Outlook.com</a>
          {' · '}
          <a href={appointmentCalendarAddress(appointment.id)}>Calendar file</a>
          <span className="my-task-owner"> (Apple Calendar, Outlook and others)</span>
        </p>
      )}
      {appointment.files.length > 0 && (
        <p className="appointment-files">
          Attached:{' '}
          {appointment.files.map((file, index) => (
            <span key={file.id}>
              {index > 0 && ', '}
              <a href={appointmentFileAddress(appointment.id, file.id)}>{file.name}</a> ({sizeLabel(file.size)})
            </span>
          ))}
        </p>
      )}
      <details className="appointment-people">
        <summary>
          Invited ({appointment.invitations.filter((each) => each.status === 'confirmed').length} coming,{' '}
          {appointment.invitations.filter((each) => each.status === 'declined').length} not coming,{' '}
          {appointment.invitations.filter((each) => each.status === 'waiting').length} not answered)
        </summary>
        <ul>
          {appointment.invitations.map((each) => (
            <li key={each.id}>
              <strong>{each.name}</strong> · {each.required ? 'required' : 'optional'} · {statusWords[each.status]}
              {each.group && <span className="my-task-owner"> · through {each.group}</span>}
              {isMine && each.notice && <span className="my-task-owner"> · {each.notice}</span>}
            </li>
          ))}
        </ul>
      </details>
      {isMine && coming && appointment.proposals && appointment.proposals.length > 0 && (
        <div className="appointment-proposals">
          {appointment.proposals.map((proposal) => (
            <div key={proposal.id} className="my-task-note">
              <p>
                <strong>{proposal.by}</strong> proposed another time: <strong>{proposal.when}</strong>
              </p>
              {proposal.message && <p>“{proposal.message}”</p>}
              <div className="my-task-actions">
                <button type="button" className="primary-button small-button" disabled={isBusy} onClick={() => act(() => answerAppointmentProposal(proposal.id, true))}>
                  Accept the new time
                </button>
                <button type="button" className="secondary-button small-button" disabled={isBusy} onClick={() => act(() => answerAppointmentProposal(proposal.id, false))}>
                  Keep the old time
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
      {!isMine && mine && coming && appointment.my_proposals?.map((proposal) => (
        <p key={proposal.id} className="field-hint">
          You proposed {proposal.when}; waiting for {appointment.organizer} to answer.
        </p>
      ))}
      {problem && <p className="error" role="alert">{problem}</p>}
      {coming && isMine && isChangingTime && (
        <ChangeTimeForm
          appointment={appointment}
          onDone={(lists) => {
            setIsChangingTime(false)
            onChange(lists)
          }}
          onCancel={() => setIsChangingTime(false)}
        />
      )}
      {coming && !isProposing && !isChangingTime && (
        <div className="my-task-actions">
          {isMine && (isConfirmingCancel ? (
            <>
              <span>Cancel this appointment? Everyone who has not declined will be told.</span>
              <button type="button" className="secondary-button small-button danger-button" disabled={isBusy} onClick={() => act(() => cancelAppointment(appointment.id))}>
                Yes, cancel it
              </button>
              <button type="button" className="secondary-button small-button" disabled={isBusy} onClick={() => setIsConfirmingCancel(false)}>
                No, keep it
              </button>
            </>
          ) : (
            <>
              <button type="button" className="secondary-button small-button" onClick={() => setIsChangingTime(true)}>
                Change the time
              </button>
              <button type="button" className="secondary-button small-button" onClick={() => setIsConfirmingCancel(true)}>
                Cancel the appointment
              </button>
            </>
          ))}
          {mine && (
            <>
              <button type="button" className="secondary-button small-button" disabled={isBusy || mine.status === 'confirmed'} onClick={() => act(() => answerAppointment(mine.id, true))}>
                Confirm
              </button>
              <button type="button" className="secondary-button small-button" disabled={isBusy || mine.status === 'declined'} onClick={() => act(() => answerAppointment(mine.id, false))}>
                Decline
              </button>
              <button type="button" className="secondary-button small-button" disabled={isBusy} onClick={() => setIsProposing(true)}>
                Propose another time
              </button>
            </>
          )}
        </div>
      )}
      {coming && mine && isProposing && (
        <ProposeForm
          appointment={appointment}
          onDone={(lists) => {
            setIsProposing(false)
            onChange(lists)
          }}
          onCancel={() => setIsProposing(false)}
        />
      )}
    </li>
  )
}

interface AppointmentsPageProps {
  // The site has its Planning Center token (Site settings), so Import from Planning Center can run.
  offersPlanningCenter?: boolean
}

function AppointmentsPage({ offersPlanningCenter = false }: AppointmentsPageProps) {
  const { user, onNavigate } = useContext(AccountContext)
  const [choices, setChoices] = useState<AppointmentChoices | null>(null)
  const [tasks, setTasks] = useState<MemberScheduledTask[]>([])
  const [problem, setProblem] = useState('')
  const [isMaking, setIsMaking] = useState(false)
  const [message, setMessage] = useState('')
  const [isImporting, setIsImporting] = useState(false)
  const [focus] = useState<number | null>(() => {
    const saved = Number(sessionStorage.getItem(INVITATION_FOCUS_KEY) ?? '')
    return Number.isInteger(saved) && saved > 0 ? saved : null
  })

  useEffect(() => {
    if (!user) {
      return
    }
    sessionStorage.removeItem(INVITATION_FOCUS_KEY)
    fetchAppointments()
      .then(setChoices)
      .catch((error: Error) => setProblem(error.message))
    if (user.in_a_group) {
      fetchMyScheduledTasks()
        .then((lists) => setTasks(lists.upcoming))
        .catch(() => setTasks([]))
    }
  }, [user])

  if (!user) {
    return (
      <section className="my-tasks-page">
        <h1>Appointments</h1>
        <p>Appointments are for members with an account. Please log in to make appointments and answer your invitations.</p>
        <button type="button" className="primary-button" onClick={() => onNavigate('login')}>Log in</button>
      </section>
    )
  }

  function update(lists: AppointmentLists) {
    setChoices((old) => (old ? { ...old, ...lists } : old))
  }

  // Import from Planning Center (planning_center_group_events.py; the owner's request, 2026-12-05): the coming events
  // of every Planning Center group the member is in, except those already here (by Planning Center's event id) and
  // canceled ones. Running it again adds only what is new, and takes off coming events Planning Center no longer
  // lists (deleted or canceled there, or a group the member left; the owner's request, 2026-12-05).
  async function importFromPlanningCenter() {
    setIsImporting(true)
    setMessage('')
    setProblem('')
    try {
      const { added, skipped, canceled, removed, groups, planning_center_events } = await importPlanningCenterEvents()
      setChoices((old) => (old ? { ...old, planning_center_events } : old))
      if (groups === 0) {
        setMessage(
          'Planning Center does not list you in any group, so there was nothing to import'
          + (removed > 0 ? `; removed ${removed} ${removed === 1 ? 'event' : 'events'} imported before.` : '.'),
        )
        return
      }
      const parts = [
        added === 0 ? 'No new events' : `Imported ${added} new ${added === 1 ? 'event' : 'events'}`,
        ...(skipped > 0 ? [`skipped ${skipped} already here`] : []),
        ...(canceled > 0 ? [`left out ${canceled} canceled`] : []),
        ...(removed > 0 ? [`removed ${removed} no longer in Planning Center`] : []),
      ]
      setMessage(`${parts.join(', ')}.`)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsImporting(false)
    }
  }

  const planningCenterEvents = choices?.planning_center_events ?? []

  const nothing = choices && choices.organized.length === 0 && choices.invited.length === 0
  return (
    <section className="my-tasks-page appointments-page">
      <h1>Appointments</h1>
      <p>
        Make an appointment with other members or with a group you are in, and answer the invitations you get. Everyone answers
        for themselves; anyone invited can propose another time, and you decide whether to move it.
      </p>
      {problem && <p className="error" role="alert">{problem}</p>}
      {message && <p className="my-task-message" role="status">{message}</p>}
      {choices && !isMaking && (
        <p className="my-tasks-buttons">
          <button type="button" className="primary-button" onClick={() => { setIsMaking(true); setMessage('') }}>
            Make an appointment
          </button>
          {user.planning_center && offersPlanningCenter && (
            <button
              type="button"
              className="secondary-button"
              disabled={isImporting}
              title="Adds the coming events of your Planning Center groups. Events already here are skipped; ones no longer there are taken off."
              onClick={importFromPlanningCenter}
            >
              {isImporting ? 'Importing…' : 'Import from Planning Center'}
            </button>
          )}
        </p>
      )}
      {choices && isMaking && (
        <NewAppointmentForm
          choices={choices}
          onMade={(lists) => {
            update(lists)
            setIsMaking(false)
            setMessage('Your appointment was made. The invitations are on their way.')
          }}
          onCancel={() => setIsMaking(false)}
        />
      )}
      {!choices && !problem && <p>Loading…</p>}
      {nothing && !isMaking && planningCenterEvents.length === 0 && <p>You have no coming appointments.</p>}
      {choices && choices.invited.length > 0 && (
        <>
          <h2>Invitations to you</h2>
          <ul className="my-tasks-list">
            {choices.invited.map((appointment) => (
              <AppointmentItem
                key={`invited-${appointment.id}`}
                appointment={appointment}
                isMine={false}
                isFocused={appointment.my_invitation?.id === focus}
                onChange={update}
              />
            ))}
          </ul>
        </>
      )}
      {choices && choices.organized.length > 0 && (
        <>
          <h2>Appointments you made</h2>
          <ul className="my-tasks-list">
            {choices.organized.map((appointment) => (
              <AppointmentItem key={`organized-${appointment.id}`} appointment={appointment} isMine isFocused={false} onChange={update} />
            ))}
          </ul>
        </>
      )}
      {planningCenterEvents.length > 0 && (
        <>
          <h2>From your Planning Center groups</h2>
          <ul className="my-tasks-list">
            {planningCenterEvents.map((event) => (
              <li key={`planning-center-${event.id}`} className="my-task">
                <div className="my-task-heading">
                  <h3>{event.name}</h3>
                </div>
                <p className="my-task-date">
                  {event.when}
                  {event.length && <> · {event.length}</>}
                </p>
                {localTime(event) && <p className="field-hint">Your time: {localTime(event)}</p>}
                <p className="my-task-date">
                  <span className="my-task-owner">
                    {event.group_name}
                    {event.location && <> · {event.location}</>}
                  </span>
                </p>
                {event.description && <p className="my-task-note planning-center-event-description">{event.description}</p>}
              </li>
            ))}
          </ul>
        </>
      )}
      {tasks.length > 0 && (
        <>
          <h2>Your scheduled tasks</h2>
          <ul className="my-tasks-list">
            {tasks.map((task) => (
              <li key={task.id} className="my-task">
                <div className="my-task-heading">
                  <h3>{task.task_name}</h3>
                  <span className={`my-task-status${task.confirmed ? ' is-confirmed' : ''}`}>
                    {task.confirmed ? 'Confirmed' : 'Not confirmed yet'}
                  </span>
                </div>
                <p className="my-task-date">
                  {dayLabel(task.on_date)}
                  {task.owner_name && <span className="my-task-owner"> · set by {task.owner_name}</span>}
                </p>
              </li>
            ))}
          </ul>
          <button type="button" className="secondary-button" onClick={() => onNavigate('tasks')}>Open My schedule</button>
        </>
      )}
      {choices && choices.past.length > 0 && (
        <details className="my-tasks-earlier">
          <summary>Earlier ({choices.past.length})</summary>
          <ul className="my-tasks-list">
            {choices.past.map((appointment) => (
              <AppointmentItem
                key={`past-${appointment.id}`}
                appointment={appointment}
                isMine={appointment.organizer_id === user.id}
                isFocused={false}
                onChange={update}
              />
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}

export default AppointmentsPage
