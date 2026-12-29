import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { PersonOutline } from './AccountMenu'
import { fetchMyGroupMembers, fetchMyGroupsAndTeams, myGroupMemberPictureAddress } from './api'
import type { GroupOrTeam, GroupOrTeamMember } from './api'

interface OverlayProps {
  titleId: string
  title: string
  className: string
  // False while another window is open over this one, so Escape closes only the one on top.
  isOnTop?: boolean
  onClose: () => void
  children: ReactNode
}

// A window over the page, closed by ×, Escape or a click outside; the focus goes back to what opened it.
function Overlay({ titleId, title, className, isOnTop = true, onClose, children }: OverlayProps) {
  const closeButton = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const returnTo = document.activeElement as HTMLElement | null
    closeButton.current?.focus()
    return () => returnTo?.focus()
  }, [])

  useEffect(() => {
    if (!isOnTop) {
      return
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [isOnTop, onClose])

  return (
    <div className="led-person-backdrop" onClick={(event) => event.target === event.currentTarget && onClose()}>
      <div className={className} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="led-person-title">
          <h2 id={titleId}>{title}</h2>
          <button ref={closeButton} type="button" className="led-person-close" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}

// A member's full picture, over the list of members.
function PictureWindow({ group, member, onClose }: { group: GroupOrTeam; member: GroupOrTeamMember; onClose: () => void }) {
  const [hasFailed, setHasFailed] = useState(false)
  return (
    <Overlay titleId="my-group-picture-name" title={member.name} className="led-person-window" onClose={onClose}>
      {hasFailed ? (
        <p>There is no larger picture.</p>
      ) : (
        <img
          className="led-person-picture"
          src={myGroupMemberPictureAddress(group.id, member.id)}
          alt={`Picture of ${member.name}`}
          onError={() => setHasFailed(true)}
        />
      )}
    </Overlay>
  )
}

// The members of a group its leader opened. Everything but the picture is plain text, with no links (the owner's
// request).
function MembersWindow({ group, onClose }: { group: GroupOrTeam; onClose: () => void }) {
  const [members, setMembers] = useState<GroupOrTeamMember[] | null>(null)
  const [problem, setProblem] = useState('')
  const [pictured, setPictured] = useState<GroupOrTeamMember | null>(null)
  const closePicture = useCallback(() => setPictured(null), [])

  useEffect(() => {
    let isCurrent = true
    fetchMyGroupMembers(group.id)
      .then((found) => isCurrent && setMembers(found))
      .catch((error: Error) => isCurrent && setProblem(error.message))
    return () => {
      isCurrent = false
    }
  }, [group.id])

  return (
    <>
      <Overlay
        titleId="my-group-name"
        title={group.name}
        className="my-group-window"
        isOnTop={pictured === null}
        onClose={onClose}
      >
        {problem && <p className="error" role="alert">{problem}</p>}
        {!members && !problem && <p>Loading…</p>}
        {members?.length === 0 && <p>No one is in this {group.kind} yet.</p>}
        {members && members.length > 0 && (
          <div className="my-group-scroll" tabIndex={0} role="group" aria-label={`Members of ${group.name}`}>
            <table className="my-group-members">
              <thead>
                <tr>
                  <th scope="col">Icon</th>
                  <th scope="col">Name</th>
                  <th scope="col">Email Address</th>
                  <th scope="col">Phone</th>
                  <th scope="col">Birthday</th>
                  <th scope="col">Anniversary</th>
                </tr>
              </thead>
              <tbody>
                {members.map((member) => (
                  <tr key={member.id}>
                    <td>
                      <MemberIcon member={member} onOpen={() => setPictured(member)} />
                    </td>
                    <th scope="row">{member.name}</th>
                    <td data-label="Email">{member.email}</td>
                    <td data-label="Phone" className="is-short">{member.phone}</td>
                    <td data-label="Birthday" className="is-short">{member.birthday}</td>
                    <td data-label="Anniversary" className="is-short">{member.anniversary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Overlay>
      {pictured && <PictureWindow group={group} member={pictured} onClose={closePicture} />}
    </>
  )
}

// The small picture (or an outline), a button only when there may be a full picture to show.
function MemberIcon({ member, onOpen }: { member: GroupOrTeamMember; onOpen: () => void }) {
  const icon = member.picture ? <img src={member.picture} alt="" /> : <PersonOutline />
  if (!member.has_photo) {
    return <span className="my-group-picture">{icon}</span>
  }
  return (
    <button type="button" className="my-group-picture" aria-label={`Show the picture of ${member.name}`} onClick={onOpen}>
      {icon}
    </button>
  )
}

// My groups/teams, from the account menu (the owner's request, 2026-12-29): the groups and teams the member is in, as
// plain names; one they lead is a link that opens its members. The server gives the members to the group's leader only
// (groups_and_teams.py).
function MyGroupsPage() {
  const [groups, setGroups] = useState<GroupOrTeam[] | null>(null)
  const [problem, setProblem] = useState('')
  const [opened, setOpened] = useState<GroupOrTeam | null>(null)
  const closeMembers = useCallback(() => setOpened(null), [])

  useEffect(() => {
    let isCurrent = true
    fetchMyGroupsAndTeams()
      .then((found) => isCurrent && setGroups(found))
      .catch((error: Error) => isCurrent && setProblem(error.message))
    return () => {
      isCurrent = false
    }
  }, [])

  const sections = [
    { title: 'Groups', items: (groups ?? []).filter((group) => group.kind === 'group') },
    { title: 'Teams', items: (groups ?? []).filter((group) => group.kind === 'team') },
  ].filter((section) => section.items.length > 0)

  return (
    <section className="my-groups-page">
      <h1>My groups/teams</h1>
      {problem && <p className="error" role="alert">{problem}</p>}
      {!groups && !problem && <p>Loading…</p>}
      {groups?.length === 0 && <p>You are not in any groups or teams.</p>}
      {groups?.some((group) => group.is_leader) && <p>Click a group or team you lead to see its members.</p>}
      {sections.map((section) => (
        <section key={section.title}>
          <h2>{section.title}</h2>
          <ul className="my-groups-list">
            {section.items.map((group) => (
              <li key={group.id}>
                {group.is_leader ? (
                  <button type="button" className="link-button" onClick={() => setOpened(group)}>
                    {group.name}
                  </button>
                ) : (
                  group.name
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {opened && <MembersWindow group={opened} onClose={closeMembers} />}
    </section>
  )
}

export default MyGroupsPage
