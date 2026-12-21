import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { fetchLedPerson, fetchMyScheduledTasks, fetchOfferedTasks, ledPersonPictureAddress, importPlanningCenterSchedule, requestScheduledTask, saveMyTaskNote, withdrawPlanningCenterItem, withdrawScheduledTask } from './api'
import type { LedDay, LedPerson, LedTask, MemberScheduledTask, MemberWorkflowCard, OfferedTask } from './api'
import { AccountContext } from './AccountContext'
import RichTextEditor from './RichTextEditor'
import type { RichTextEditorHandle } from './RichTextEditor'
import type { View } from './views'

interface MyTasksPageProps {
  onNavigate: (view: View) => void
  // The site has its Planning Center token (Site settings), so Import from Planning Center can run.
  offersPlanningCenter: boolean
  // Opens the songs of a Planning Center plan (the Songs button on an item of a team that may view songs).
  onShowPlanSongs?: (planId: string) => void
}

type TaskLists = { upcoming: MemberScheduledTask[]; past: MemberScheduledTask[]; workflow_cards?: MemberWorkflowCard[]; led_days?: LedDay[] }

// "Sunday, November 29, 2026" for a date written 2026-11-29 (read as that calendar day, whatever the time zone).
function dayLabel(isoDate: string): string {
  const [year, month, day] = isoDate.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString(undefined, {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

interface TaskItemProps {
  task: MemberScheduledTask
  // Coming tasks can be removed and their note changed; past ones cannot.
  onRemove?: (task: MemberScheduledTask) => Promise<void>
  onSaveNote?: (task: MemberScheduledTask, html: string) => Promise<void>
  // Under its date's heading a coming task is one line: its name, whether it is confirmed and its buttons at the end,
  // with its note under it when it has one (the owner's request, 2026-12-19: no boxes, no other details).
  isBrief?: boolean
  onShowPlanSongs?: (planId: string) => void
}

function TaskItem({ task, onRemove, onSaveNote, isBrief = false, onShowPlanSongs }: TaskItemProps) {
  const [isConfirming, setIsConfirming] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  const [isEditing, setIsEditing] = useState(false)
  const [noteProblem, setNoteProblem] = useState('')
  const editorReference = useRef<RichTextEditorHandle>(null)

  // The editor is made when editing starts; fill it with the note as it is.
  useEffect(() => {
    if (isEditing) {
      editorReference.current?.setHtml(task.note_html)
    }
  }, [isEditing, task.note_html])

  async function saveNote() {
    const editor = editorReference.current
    if (!editor || !onSaveNote) {
      return
    }
    setIsBusy(true)
    setNoteProblem('')
    try {
      await onSaveNote(task, editor.isEmpty() ? '' : editor.getHtml())
      setIsEditing(false)
    } catch (error) {
      setNoteProblem((error as Error).message)
    } finally {
      setIsBusy(false)
    }
  }

  async function remove() {
    if (!onRemove) {
      return
    }
    setIsBusy(true)
    try {
      await onRemove(task)
    } finally {
      setIsBusy(false)
      setIsConfirming(false)
    }
  }

  const actions = onRemove && !isEditing && (
    <div className="my-task-actions">
      {isConfirming ? (
        <>
          <span>
            {task.source === 'planning_center'
              ? 'Take yourself off this? It also takes you off the plan in Planning Center.'
              : 'Take yourself off this task? Your group leader will be told by email.'}
          </span>
          <button type="button" className="secondary-button small-button danger-button" disabled={isBusy} onClick={remove}>
            Yes, remove it
          </button>
          <button type="button" className="secondary-button small-button" disabled={isBusy} onClick={() => setIsConfirming(false)}>
            Cancel
          </button>
        </>
      ) : (
        <>
          {onSaveNote && (
            <button
              type="button"
              className="secondary-button small-button"
              aria-label={`Edit the note on ${task.task_name} on ${dayLabel(task.on_date)}`}
              onClick={() => setIsEditing(true)}
            >
              Edit
            </button>
          )}
          <button
            type="button"
            className="secondary-button small-button"
            aria-label={`Remove ${task.task_name} on ${dayLabel(task.on_date)}`}
            onClick={() => setIsConfirming(true)}
          >
            Remove
          </button>
        </>
      )}
    </div>
  )

  const status = (
    <span className={`my-task-status${task.confirmed ? ' is-confirmed' : ''}`}>
      {task.confirmed ? 'Confirmed' : 'Not confirmed yet'}
    </span>
  )

  // Songs (2026-12-21, the owner's request): only on a place in a team whose Can View Songs box is ticked, for a member
  // who may view songs; the server gives songs_plan_id only then, and checks again when the songs are asked for.
  const planId = task.songs_plan_id
  const songsButton = planId && onShowPlanSongs ? (
    <button
      type="button"
      className="secondary-button small-button my-task-songs"
      title="The songs of this date's plan"
      onClick={() => onShowPlanSongs(planId)}
    >
      Songs
    </button>
  ) : null

  return (
    <li className={`my-task${isBrief ? ' is-brief' : ''}`}>
      {isBrief ? (
        <div className="my-task-heading">
          <h3>{task.task_name}</h3>
          <span className="my-task-heading-end">
            {status}
            {songsButton}
            {actions}
          </span>
        </div>
      ) : (
        <>
          <div className="my-task-heading">
            <h3>{task.task_name}</h3>
            <span className="my-task-heading-end">
              {status}
              {songsButton}
            </span>
          </div>
          <p className="my-task-date">
            {dayLabel(task.on_date)}
            {task.owner_name && <span className="my-task-owner"> · set by {task.owner_name}</span>}
          </p>
          {task.planning_center && <p className="my-task-planning-center">{task.planning_center}</p>}
          {/* Both are cleaned on the server (formatted_text.clean), like the other editor text the site shows. */}
          {task.description_html && <div className="my-task-text" dangerouslySetInnerHTML={{ __html: task.description_html }} />}
        </>
      )}
      {/* Kept under the heading too (the owner, 2026-12-18: "You can leave the warning"). */}
      {isBrief && task.planning_center && <p className="my-task-planning-center">{task.planning_center}</p>}
      {task.note_html && !isEditing && (
        <div className="my-task-note">
          {!isBrief && <strong>A note for you</strong>}
          <div dangerouslySetInnerHTML={{ __html: task.note_html }} />
        </div>
      )}
      {isEditing && (
        <div className="my-task-note-editor">
          <strong id={`my-task-note-label-${task.id}`}>Note</strong>
          <RichTextEditor ref={editorReference} placeholder="A note about this task" labelledBy={`my-task-note-label-${task.id}`} />
          {noteProblem && <p className="error" role="alert">{noteProblem}</p>}
          <div className="my-task-add-buttons">
            <button type="button" className="primary-button" disabled={isBusy} onClick={saveNote}>
              {isBusy ? 'Saving…' : 'Save'}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={isBusy}
              onClick={() => {
                setIsEditing(false)
                setNoteProblem('')
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {!isBrief && actions}
    </li>
  )
}

interface AddTaskBoxProps {
  onSaved: (lists: TaskLists, message: string) => void
  onCancel: () => void
}

interface OfferedDay {
  value: string
  label: string
  tasks: { id: number; name: string; group?: string }[]
}

// The offered tasks (each with its dates) turned into one entry per date, soonest first, each with the tasks free
// that day in name order. Dates with no task left never appear (offered() leaves out full and taken dates).
function byDate(offered: OfferedTask[]): OfferedDay[] {
  const days = new Map<string, OfferedDay>()
  for (const task of offered) {
    for (const day of task.dates) {
      const entry = days.get(day.value) ?? { value: day.value, label: day.label, tasks: [] }
      entry.tasks.push({ id: task.id, name: task.name, group: task.group })
      days.set(day.value, entry)
    }
  }
  const list = [...days.values()].sort((first, second) => first.value.localeCompare(second.value))
  for (const day of list) {
    day.tasks.sort((first, second) => first.name.localeCompare(second.name))
  }
  return list
}

// "December 20, 2026" for a date written 2026-12-20.
function dateHeading(isoDate: string): string {
  const [year, month, day] = isoDate.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

const pickKey = (taskId: number, onDate: string) => `${taskId}|${onDate}`

// The heading a task is put under: its group's shown name, else "Other tasks".
const OTHER_TASKS = 'Other tasks'
const groupOf = (group: string | undefined) => (group ?? '').trim() || OTHER_TASKS

// Items split by their group, in the order each group first appears (so by its soonest date when the items are in
// date order), with "Other tasks" last.
function byGroup<Item>(items: Item[], group: (item: Item) => string | undefined): { name: string; items: Item[] }[] {
  const found = new Map<string, Item[]>()
  for (const item of items) {
    const name = groupOf(group(item))
    found.set(name, [...(found.get(name) ?? []), item])
  }
  const list = [...found.entries()].map(([name, groupItems]) => ({ name, items: groupItems }))
  return [...list.filter((entry) => entry.name !== OTHER_TASKS), ...list.filter((entry) => entry.name === OTHER_TASKS)]
}

// One person on a task in a leader's section, as the leader picked them: who, which task, which date.
interface PickedPerson {
  id: number
  name: string
  taskId: number
  taskName: string
  onDate: string
}

// One task of a group the member leads, on one date: who is on it ("Baked Goods – Jane Doe"), or that no one is
// assigned to it, and how many more it needs when fewer are on it than it expects. Each name is a link that opens
// that person's details (the owner's request, 2026-12-21).
function LedTaskLine({ task, groupName, onDate, onPick }: {
  task: LedTask
  groupName: string
  onDate: string
  onPick: (person: PickedPerson) => void
}) {
  const taskName = nameUnderGroup(task.name, groupName)
  return (
    <li className={task.people.length === 0 ? 'is-open' : undefined}>
      {taskName} –{' '}
      {task.people.length > 0
        ? task.people.map((person, index) => (
            <span key={person.id}>
              {index > 0 && ', '}
              <button
                type="button"
                className="link-button"
                onClick={() => onPick({ id: person.id, name: person.name, taskId: task.id, taskName, onDate })}
              >
                {person.name}
              </button>
              {!person.confirmed && ' (not confirmed yet)'}
            </span>
          ))
        : 'No one is assigned to this.'}
      {task.people.length > 0 && task.open > 0 && (
        <span className="my-task-led-needed"> ({task.open} more needed)</span>
      )}
    </li>
  )
}

// A window over the page with a person on a task the leader's group has: their name at the top, their picture (the
// Planning Center photo, else their head shot), email address, phone and their note on that task, if any. Closed by
// ×, Escape or a click outside; the focus goes back to the name.
function LedPersonWindow({ person, onClose }: { person: PickedPerson; onClose: () => void }) {
  const [details, setDetails] = useState<LedPerson | null>(null)
  const [problem, setProblem] = useState('')
  const [hasPicture, setHasPicture] = useState(true)
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    fetchLedPerson(person.id, person.taskId, person.onDate)
      .then(setDetails)
      .catch((error: Error) => setProblem(error.message))
  }, [person])

  useEffect(() => {
    const returnTo = document.activeElement as HTMLElement | null
    closeButton.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      returnTo?.focus()
    }
  }, [onClose])

  return (
    <div className="led-person-backdrop" onClick={(event) => event.target === event.currentTarget && onClose()}>
      <div className="led-person-window" role="dialog" aria-modal="true" aria-labelledby="led-person-name">
        <div className="led-person-title">
          <h2 id="led-person-name">{details?.name ?? person.name}</h2>
          <button ref={closeButton} type="button" className="led-person-close" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <p className="led-person-task">
          {person.taskName}, {dayLabel(person.onDate)}
        </p>
        {problem && <p className="error" role="alert">{problem}</p>}
        {!details && !problem && <p>Loading…</p>}
        {details && (
          <>
            {details.has_picture && hasPicture && (
              <img
                className="led-person-picture"
                src={ledPersonPictureAddress(person.id, person.taskId, person.onDate)}
                alt={`Picture of ${details.name}`}
                onError={() => setHasPicture(false)}
              />
            )}
            <dl className="led-person-details">
              <dt>Email</dt>
              <dd>{details.email ? <a href={`mailto:${details.email}`}>{details.email}</a> : 'None given'}</dd>
              <dt>Phone</dt>
              <dd>{details.phone ? <a href={`tel:${details.phone.replace(/[^\d+]/g, '')}`}>{details.phone}</a> : 'None given'}</dd>
              {details.note_html && (
                <>
                  <dt>Their note on this task</dt>
                  <dd className="note-body" dangerouslySetInnerHTML={{ __html: details.note_html }} />
                </>
              )}
            </dl>
          </>
        )}
      </div>
    </div>
  )
}

// Under its group's heading a task's name need not repeat the group: "Musicians (Sunday Worship Service) – Banjo"
// is shown as "Banjo". A name that does not start with the group's is left as it is.
function nameUnderGroup(name: string, group: string): string {
  for (const dash of [' – ', ' - ', ' — ']) {
    const prefix = `${group}${dash}`
    if (name.startsWith(prefix) && name.length > prefix.length) {
      return name.slice(prefix.length)
    }
  }
  return name
}

// Add a task (the owner's request, 2026-11-30): a checklist with a heading for each date in the next two months and
// a box for each task of the member's groups still free that day, then one Save that asks for every ticked one
// (POST /scheduled-tasks/mine each, one after another). Each is added not confirmed and the group leader is emailed.
// No form element.
function AddTaskBox({ onSaved, onCancel }: AddTaskBoxProps) {
  const [offered, setOffered] = useState<OfferedTask[] | null>(null)
  const [groups, setGroups] = useState<string[]>([])
  const [picked, setPicked] = useState<Set<string>>(new Set())
  // The note typed under each ticked task (kept if it is unticked and ticked again).
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [problem, setProblem] = useState('')
  const [isSaving, setIsSaving] = useState(false)

  useEffect(() => {
    fetchOfferedTasks()
      .then((found) => {
        setOffered(found.tasks)
        setGroups(found.groups)
      })
      .catch((error: Error) => setProblem(error.message))
  }, [])

  const days = useMemo(() => (offered ? byDate(offered) : []), [offered])
  // With tasks of more than one group, each date's tasks go under a heading per group, closed to start (the
  // owner's request, 2026-12-19: a member of several teams saw dozens of tasks under every date; the dates stay
  // the top level, the groups under each).
  const offeredGroups = useMemo(() => byGroup(offered ?? [], (task) => task.group), [offered])
  const isGrouped = offeredGroups.length > 1
  // With tasks of only one group, each date's box has that group's heading too, but as a plain heading with its
  // tasks always shown, and the group's name is left out of each task's name (2026-12-19, the owner's request:
  // like the grouped layout, without the heading to open).
  const onlyGroup = offeredGroups.length === 1 && offeredGroups[0].name !== OTHER_TASKS ? offeredGroups[0].name : ''

  function toggle(key: string) {
    setPicked((current) => {
      const next = new Set(current)
      if (next.has(key)) {
        next.delete(key)
      } else {
        next.add(key)
      }
      return next
    })
  }

  // A tick for a task on a day, with a box for a note once ticked. Under a group's heading (groupName) the task's
  // name leaves out the group's.
  function renderPick(task: OfferedDay['tasks'][number], day: OfferedDay, groupName: string) {
    const key = pickKey(task.id, day.value)
    return (
      <div key={key} className="my-task-pick">
        <label>
          <input type="checkbox" checked={picked.has(key)} disabled={isSaving} onChange={() => toggle(key)} />
          {groupName ? nameUnderGroup(task.name, groupName) : task.name}
        </label>
        {picked.has(key) && (
          <textarea
            rows={2}
            maxLength={2000}
            placeholder="A note (optional)"
            aria-label={`A note for ${task.name} on ${day.label}`}
            value={notes[key] ?? ''}
            disabled={isSaving}
            onChange={(event) => setNotes((current) => ({ ...current, [key]: event.target.value }))}
          />
        )}
      </div>
    )
  }

  // A box for each date, with a tick per task free that day; when grouped, the day's tasks sit under a closed
  // heading for each group, with how many it has and how many are ticked; with one group, under its plain heading.
  function renderDays() {
    return (
      <div className="my-task-days">
        {days.map((day) => (
          <fieldset key={day.value} className="my-task-day">
            <legend>{dateHeading(day.value)}</legend>
            {isGrouped
              ? byGroup(day.tasks, (task) => task.group).map((group) => {
                  const tickedCount = group.items.filter((task) => picked.has(pickKey(task.id, day.value))).length
                  return (
                    <details key={group.name} className="my-task-group">
                      <summary>
                        <span className="my-task-group-name">{group.name}</span>
                        <span className="my-task-group-count">
                          {' '}({group.items.length === 1 ? '1 task' : `${group.items.length} tasks`}
                          {tickedCount > 0 && `, ${tickedCount} ticked`})
                        </span>
                      </summary>
                      {group.items.map((task) => renderPick(task, day, groupOf(task.group)))}
                    </details>
                  )
                })
              : onlyGroup
                ? (
                    <div className="my-task-group is-open">
                      <h3 className="my-task-group-heading">
                        <span className="my-task-group-name">{onlyGroup}</span>
                      </h3>
                      {day.tasks.map((task) => renderPick(task, day, onlyGroup))}
                    </div>
                  )
                : day.tasks.map((task) => renderPick(task, day, ''))}
          </fieldset>
        ))}
      </div>
    )
  }

  async function save() {
    const chosen = days.flatMap((day) =>
      day.tasks.filter((task) => picked.has(pickKey(task.id, day.value))).map((task) => ({ ...task, day })),
    )
    if (chosen.length === 0) {
      return
    }
    setIsSaving(true)
    setProblem('')
    let lists: TaskLists | null = null
    const added: string[] = []
    for (const choice of chosen) {
      try {
        lists = await requestScheduledTask(choice.id, choice.day.value, notes[pickKey(choice.id, choice.day.value)] ?? '')
        added.push(`${choice.name} on ${choice.day.label}`)
      } catch (error) {
        const left = chosen.length - added.length
        const words = (error as Error).message
        if (lists) {
          // Some went: show them on the list and say which did not.
          onSaved(
            lists,
            `You asked for ${added.join('; ')}. ${left === 1 ? 'The last one was' : `The other ${left} were`} not added: ${words}`,
          )
        } else {
          setProblem(words)
          setIsSaving(false)
        }
        return
      }
    }
    if (lists) {
      onSaved(
        lists,
        `You asked for ${added.join('; ')}. ${added.length === 1 ? 'It is' : 'They are'} not confirmed yet: your group leader has been emailed, and you will be told when they confirm.`,
      )
    }
  }

  return (
    <div className="my-task-add" role="group" aria-labelledby="my-task-add-heading">
      <h2 id="my-task-add-heading">Add a task</h2>
      {!offered && !problem && <p>Loading…</p>}
      {offered && days.length === 0 && (
        <p>
          {groups.length > 0
            ? `None of your groups (${groups.join(', ')}) has a task with a free date in the next two months. You are offered only the tasks of groups you belong to; if a task is missing, ask your group leader to add you to its group or to give the task a group.`
            : 'You are not in a group, so there are no tasks to ask for.'}
        </p>
      )}
      {days.length > 0 && (
        <>
          <p className="my-task-add-hint">Tick each task you would like to do (a box opens for a note to your group leader if you want one), then Save.</p>
          {renderDays()}
        </>
      )}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="my-task-add-buttons">
        <button type="button" className="primary-button" disabled={picked.size === 0 || isSaving} onClick={save}>
          {isSaving ? 'Saving…' : picked.size > 1 ? `Save the ${picked.size} tasks` : 'Save'}
        </button>
        <button type="button" className="secondary-button" disabled={isSaving} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

// The open Planning Center workflow cards assigned to the member (planning_center_workflows.py; the owner's request,
// 2026-12-18: "Can we add a workflow import?"), brought in by the Planning Center sync. Read only: a card is moved,
// snoozed or completed in Planning Center, which the link opens.
function WorkflowCards({ cards }: { cards: MemberWorkflowCard[] }) {
  return (
    <section className="my-workflow-cards">
      <h2>Planning Center workflow cards</h2>
      <p className="my-tasks-intro">
        Follow-ups assigned to you in Planning Center. Work them there; they are brought up to date here at each
        Planning Center sync.
      </p>
      <ul className="my-tasks-list">
        {cards.map((card) => (
          <li key={card.id} className="my-task">
            <div className="my-task-heading">
              <h3>{card.person_name}</h3>
              {card.due && <span className={`my-task-status${card.overdue ? '' : ' is-neutral'}`}>{card.due}</span>}
            </div>
            <p className="my-task-date">
              {card.workflow_name}
              {card.step_name && <span className="my-task-owner"> · step: {card.step_name}</span>}
            </p>
            {card.address && (
              <p className="my-task-text">
                <a href={card.address} target="_blank" rel="noopener noreferrer">
                  Open the workflow in Planning Center
                </a>
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

// My schedule (was My scheduled tasks until 2026-11-30; in the account icon's menu for a member of at least one group; the owner's request, 2026-11-27): the
// tasks an administrator gave this account on the Drupal Scheduled tasks page (scheduled_tasks.member_tasks), the
// coming ones soonest first with whether each is confirmed, and those of the last 60 days under Earlier. A member of a
// group can also ask for a task (Add a task) and take themselves off a coming one (Remove); their group leader is
// emailed either way, and the member is emailed when the leader confirms (member_task_requests.py).
function MyTasksPage({ onNavigate, offersPlanningCenter, onShowPlanSongs }: MyTasksPageProps) {
  const { user } = useContext(AccountContext)
  const [tasks, setTasks] = useState<TaskLists | null>(null)
  const [problem, setProblem] = useState('')
  const [message, setMessage] = useState('')
  const [isAdding, setIsAdding] = useState(false)
  const [isImporting, setIsImporting] = useState(false)
  // The person in a leader's section whose details are shown in a window, if any.
  const [pickedPerson, setPickedPerson] = useState<PickedPerson | null>(null)
  const closePerson = useCallback(() => setPickedPerson(null), [])

  // Import from Planning Center (planning_center_schedule.py; the owner's request, 2026-12-05): every coming item of
  // the member's Planning Center schedule is added, except those already here (by Planning Center's schedule id) and
  // the ones they declined. Running it again adds only what is new, and takes off coming items Planning Center no
  // longer lists (the owner's request, 2026-12-05).
  async function importFromPlanningCenter() {
    setIsImporting(true)
    setMessage('')
    setProblem('')
    try {
      const { added, skipped, declined, removed, upcoming, past, workflow_cards } = await importPlanningCenterSchedule()
      setTasks({ upcoming, past, workflow_cards })
      const parts = [
        added === 0 ? 'No new items' : `Imported ${added} new ${added === 1 ? 'item' : 'items'}`,
        ...(skipped > 0 ? [`skipped ${skipped} already in My schedule`] : []),
        ...(declined > 0 ? [`left out ${declined} you declined`] : []),
        ...(removed > 0 ? [`removed ${removed} no longer in your Planning Center schedule`] : []),
      ]
      setMessage(`${parts.join(', ')}.`)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsImporting(false)
    }
  }

  useEffect(() => {
    if (!user) {
      return
    }
    fetchMyScheduledTasks()
      .then((found) => {
        setTasks(found)
        setProblem('')
      })
      .catch((error: Error) => setProblem(error.message))
  }, [user])

  async function saveNote(task: MemberScheduledTask, html: string) {
    setTasks(await saveMyTaskNote(task.id, html))
    setProblem('')
    setMessage(`Your note on ${task.task_name} on ${dayLabel(task.on_date)} was saved.`)
  }

  async function remove(task: MemberScheduledTask) {
    try {
      setTasks(await withdrawScheduledTask(task.id))
      setProblem('')
      setMessage(`You are off ${task.task_name} on ${dayLabel(task.on_date)}. Your group leader has been emailed.`)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  // The coming tasks are a heading per date, soonest first, each date's tasks in one box with no group headings
  // (the owner's request, 2026-12-19); a date's tasks are kept together by group.
  // For a group or team leader, a date with something scheduled in a group they lead has that date's box even when
  // they have no task of their own on it, with a closed section per group they lead at its foot (the owner's
  // request, 2026-12-19).
  const upcomingDays = useMemo(() => {
    const found = new Map<string, MemberScheduledTask[]>()
    for (const task of tasks?.upcoming ?? []) {
      found.set(task.on_date, [...(found.get(task.on_date) ?? []), task])
    }
    const led = new Map<string, LedDay['groups']>()
    for (const day of tasks?.led_days ?? []) {
      if (day.groups.length > 0) {
        led.set(day.on_date, day.groups)
        if (!found.has(day.on_date)) {
          found.set(day.on_date, [])
        }
      }
    }
    return [...found.entries()]
      .sort(([first], [second]) => first.localeCompare(second))
      .map(([onDate, items]) => ({
        onDate,
        items: byGroup(items, (task) => task.group).flatMap((group) => group.items),
        led: led.get(onDate) ?? [],
      }))
  }, [tasks])

  // An item imported from Planning Center comes off the plan there too (the owner's request, 2026-12-19); it has no
  // note to edit.
  async function removePlanningCenterItem(task: MemberScheduledTask) {
    try {
      setTasks(await withdrawPlanningCenterItem(task.id))
      setProblem('')
      setMessage(`You are off ${task.task_name} on ${dayLabel(task.on_date)}, here and on the Planning Center plan.`)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  // Coming tasks under their date's heading, each one line with its note under it, then, for a leader, a closed
  // section for each group they lead with who is on each of its tasks that day.
  function renderList(shown: MemberScheduledTask[], led: LedDay['groups'], onDate: string) {
    return (
      <ul className="my-tasks-list is-brief is-boxed">
        {shown.map((task) =>
          task.source === 'planning_center' ? (
            <TaskItem key={`planning-center-${task.id}`} task={task} onRemove={removePlanningCenterItem} isBrief onShowPlanSongs={onShowPlanSongs} />
          ) : (
            <TaskItem key={task.id} task={task} onRemove={remove} onSaveNote={saveNote} isBrief onShowPlanSongs={onShowPlanSongs} />
          ),
        )}
        {led.map((group) => (
          <li key={`led-${group.id}`} className="my-task-led">
            <details>
              <summary>{group.name}</summary>
              <ul className="my-task-led-list">
                {group.tasks.map((task) => (
                  <LedTaskLine key={task.id} task={task} groupName={group.name} onDate={onDate} onPick={setPickedPerson} />
                ))}
              </ul>
            </details>
          </li>
        ))}
      </ul>
    )
  }

  if (!user) {
    return (
      <div className="welcome my-tasks">
        <h1>My schedule</h1>
        <p>
          The tasks you are scheduled for show here when you are logged in.{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('login')}>
            Log in
          </button>
        </p>
      </div>
    )
  }

  return (
    <div className="welcome my-tasks">
      <h1>My schedule</h1>
      <p className="my-tasks-intro">
        The tasks you are scheduled for, soonest first. Each says whether it is confirmed, and Edit lets you change
        the note on a coming one.
        {user.in_a_group && ' You can ask for tasks with Add a task, or take yourself off one with Remove; your group leader is emailed either way.'}
        {(tasks?.led_days ?? []).length > 0 && ' At the foot of each date, a closed section for each group you lead shows who is on each of its tasks that day.'}
        {user.planning_center && offersPlanningCenter && ' Import from Planning Center adds your coming Planning Center schedule; items already here are skipped, and ones no longer on it there are taken off. Remove on one of those takes you off the plan in Planning Center too; change anything else there.'}
      </p>
      {((user.in_a_group && !isAdding) || (user.planning_center && offersPlanningCenter)) && (
        <p className="my-tasks-buttons">
          {user.in_a_group && !isAdding && (
            <button
              type="button"
              className="primary-button"
              onClick={() => {
                setIsAdding(true)
                setMessage('')
              }}
            >
              Add a task
            </button>
          )}
          {user.planning_center && offersPlanningCenter && (
            <button
              type="button"
              className="secondary-button"
              disabled={isImporting}
              title="Adds the coming items of your Planning Center schedule. Items already here are skipped; ones no longer there are taken off."
              onClick={importFromPlanningCenter}
            >
              {isImporting ? 'Importing…' : 'Import from Planning Center'}
            </button>
          )}
        </p>
      )}
      {isAdding && (
        <AddTaskBox
          onSaved={(lists, words) => {
            setTasks(lists)
            setMessage(words)
            setIsAdding(false)
          }}
          onCancel={() => setIsAdding(false)}
        />
      )}
      {message && <p className="success" role="status">{message}</p>}
      {problem && <p className="error" role="alert">{problem}</p>}
      {!tasks && !problem && <p>Loading…</p>}
      {tasks && (
        <>
          {upcomingDays.length > 0 ? (
            upcomingDays.map((day) => (
              <section key={day.onDate} className="my-task-date">
                <h2 className="my-task-date-heading">{dateHeading(day.onDate)}</h2>
                {renderList(day.items, day.led, day.onDate)}
              </section>
            ))
          ) : (
            <p>You have no scheduled tasks coming up.</p>
          )}
          {(tasks.workflow_cards ?? []).length > 0 && <WorkflowCards cards={tasks.workflow_cards ?? []} />}
          {tasks.past.length > 0 && (
            <details className="my-tasks-past">
              <summary>Earlier ({tasks.past.length})</summary>
              <ul className="my-tasks-list">
                {tasks.past.map((task) => <TaskItem key={`${task.source ?? 'task'}-${task.id}`} task={task} onShowPlanSongs={onShowPlanSongs} />)}
              </ul>
            </details>
          )}
        </>
      )}
      {pickedPerson && <LedPersonWindow person={pickedPerson} onClose={closePerson} />}
    </div>
  )
}

export default MyTasksPage
