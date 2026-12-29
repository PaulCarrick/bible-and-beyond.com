import { useContext, useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { AccountContext } from './AccountContext'
import { fetchConversationMembers, fetchMyGroups, saveConversationPost } from './api'
import type { MyGroup } from './api'
import EmailRecipients from './EmailRecipients'
import RichTextEditor from './RichTextEditor'
import type { RichTextEditorHandle } from './RichTextEditor'
import SendMeACopy from './SendMeACopy'
import type { ConversationBoard, ConversationPost } from './types'

interface ConversationPostFormProps {
  // The post being changed; none for a new post.
  post?: ConversationPost
  // The board a new post goes on (a changed post stays on its own).
  board?: ConversationBoard
  onSaved: (post: ConversationPost) => void
  onCancel: () => void
}

// The limits the server keeps (conversations.py).
const titleLimit = 200

// The Prayer Wall's one choice of who sees a request (the owner's request, 2026-11-16, in place of three
// checkboxes): Public, Post anonymously, Private, Add to the prayer list email, and, for each group the member is
// in, "Email <group>" and "Email <group> leader" (sent at once; the request becomes private).
type Sharing = 'public' | 'anonymous' | 'private' | 'prayer_list' | `group:${number}` | `leader:${number}`

function sharingOf(post?: ConversationPost): Sharing {
  if (post?.share_with && post.share_group_id) {
    return `${post.share_with}:${post.share_group_id}`
  }
  if (post?.is_private) {
    return 'private'
  }
  if (post?.email_to_prayer_list) {
    return 'prayer_list'
  }
  return post?.is_anonymous ? 'anonymous' : 'public'
}

// A title and the text of a post, in the editor shared with notes and the contact form. On the Prayer Wall it
// also has the choice of who sees it (Sharing), Public to start.
function ConversationPostForm({ post, board = 'conversations', onSaved, onCancel }: ConversationPostFormProps) {
  const isPrayer = (post?.board ?? board) === 'prayer'
  const hasEmail = Boolean(useContext(AccountContext).user?.email)
  const [title, setTitle] = useState(post?.title ?? '')
  const [sharing, setSharing] = useState<Sharing>(sharingOf(post))
  // The groups the member is in, for the "Email <group>" choices (empty when in none).
  const [groups, setGroups] = useState<MyGroup[]>([])
  // Teams are kinds of group: they are listed apart, under "Your teams" (2026-12-18).
  const plainGroups = groups.filter((group) => group.kind !== 'team')
  const teams = groups.filter((group) => group.kind === 'team')
  // "Send me a copy" of a request emailed to a group or its leader. One it was emailed to already is not emailed again.
  const [sendCopy, setSendCopy] = useState(false)
  const [sharingKind, sharingGroupId] = sharing.split(':')
  const sharingGroup = groups.find((group) => group.id === Number(sharingGroupId))
  const offersCopy = sharing !== sharingOf(post) && sharingGroup !== undefined && !sharingGroup.is_leader
  const [emailReplies, setEmailReplies] = useState(post?.email_replies ?? false)
  // Conversations, a new post: everyone (''), one member ('member:12', chosen by name, 2026-11-23) or one of the
  // member's groups ('group:3', 2026-12-04).
  const [sendTo, setSendTo] = useState('')
  const recipientId = sendTo.startsWith('member:') ? sendTo.slice(7) : ''
  const toGroupId = sendTo.startsWith('group:') ? Number(sendTo.slice(6)) : null
  // The group a new email goes to, and who of it was taken off the list (everyone is on it to start).
  const isNewShare = isPrayer && sharingKind === 'group' && sharing !== sharingOf(post)
  const emailedGroup = groups.find((group) => group.id === (isPrayer ? (isNewShare ? Number(sharingGroupId) : null) : toGroupId))
  const emailedMembers = (emailedGroup?.members ?? []).filter((member) => isPrayer || member.has_account)
  const [leftOutIds, setLeftOutIds] = useState<number[]>([])
  const emailedIds = emailedMembers.map((member) => member.id).filter((id) => !leftOutIds.includes(id))
  const chooseEmailed = (ids: number[]) =>
    setLeftOutIds(emailedMembers.map((member) => member.id).filter((id) => !ids.includes(id)))
  const [members, setMembers] = useState<{ id: number; name: string }[]>([])
  const [memberFilter, setMemberFilter] = useState('')
  const canChooseRecipient = !isPrayer && !post
  const [errorMessage, setErrorMessage] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const editorReference = useRef<RichTextEditorHandle>(null)
  const labelId = useId()

  useEffect(() => {
    if (!isPrayer && !canChooseRecipient) {
      return
    }
    const controller = new AbortController()
    fetchMyGroups(controller.signal)
      .then(setGroups)
      .catch(() => setGroups([]))
    return () => controller.abort()
  }, [isPrayer, canChooseRecipient])

  useEffect(() => {
    if (!canChooseRecipient) {
      return
    }
    const controller = new AbortController()
    fetchConversationMembers(controller.signal)
      .then(setMembers)
      .catch(() => setMembers([]))
    return () => controller.abort()
  }, [canChooseRecipient])

  const recipient = members.find((member) => String(member.id) === recipientId)
  const toGroup = groups.find((group) => group.id === toGroupId)
  const shownMembers = members.filter(
    (member) => String(member.id) === recipientId || member.name.toLowerCase().includes(memberFilter.trim().toLowerCase()),
  )

  // The editor is made when the form is; fill it with the post as it is.
  useEffect(() => {
    if (post) {
      editorReference.current?.setHtml(post.body)
    }
  }, [post])

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const editor = editorReference.current
    if (!editor || isSaving) {
      return
    }
    if (title.trim() === '') {
      setErrorMessage('Please give the post a title.')
      return
    }
    if (editor.isEmpty()) {
      setErrorMessage('Please write something in the post.')
      return
    }
    if (emailedMembers.length > 0 && emailedIds.length === 0) {
      setErrorMessage('Please choose at least one person to email.')
      return
    }
    setIsSaving(true)
    setErrorMessage('')
    try {
      const sharesWithGroup = isPrayer && (sharingKind === 'group' || sharingKind === 'leader')
      const saved = await saveConversationPost(post?.id ?? null, title.trim(), editor.getHtml(), post?.board ?? board, {
        isAnonymous: isPrayer && sharing === 'anonymous',
        isPrivate: isPrayer && (sharing === 'private' || sharesWithGroup),
        emailToPrayerList: isPrayer && sharing === 'prayer_list',
        emailReplies: !isPrayer && !recipientId && !post?.recipient && emailReplies,
        recipientId: canChooseRecipient && recipientId ? Number(recipientId) : null,
        toGroupId: canChooseRecipient && toGroupId ? toGroupId : null,
        shareWith: sharesWithGroup ? (sharingKind as 'group' | 'leader') : null,
        shareGroupId: sharesWithGroup ? Number(sharingGroupId) : null,
        sendCopy: sharesWithGroup && offersCopy && sendCopy,
        memberIds: emailedMembers.length > 0 ? emailedIds : null,
      })
      if (!post) {
        setTitle('')
        setSharing('public')
        setSendCopy(false)
        setLeftOutIds([])
        setEmailReplies(false)
        setSendTo('')
        setMemberFilter('')
        editor.clear()
      }
      onSaved(saved)
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Your post could not be saved.')
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <form className="contact-form conversation-form" onSubmit={handleSubmit}>
      <label className="contact-field">
        Title
        <input type="text" value={title} maxLength={titleLimit} required onChange={(event) => setTitle(event.target.value)} />
      </label>
      <span id={labelId} className="visually-hidden">
        {post ? `The text of your post ${post.title}` : 'The text of your post'}
      </span>
      <RichTextEditor ref={editorReference} placeholder="Write your post" labelledBy={labelId} />
      {canChooseRecipient && (members.length > 0 || groups.length > 0) && (
        <div className="prayer-options">
          {members.length > 10 && (
            <label className="contact-field">
              Find a member
              <input
                type="search"
                value={memberFilter}
                placeholder="Type part of a name"
                onChange={(event) => setMemberFilter(event.target.value)}
              />
            </label>
          )}
          <label className="contact-field">
            Send to
            <select value={sendTo} onChange={(event) => setSendTo(event.target.value)}>
              <option value="">Everyone (posted on Conversations)</option>
              {[
                { label: 'Your groups', list: plainGroups },
                { label: 'Your teams', list: teams },
              ].map(({ label, list }) =>
                list.length > 0 ? (
                  <optgroup key={label} label={label}>
                    {list.map((group) => (
                      <option key={group.id} value={`group:${group.id}`}>
                        {group.name} only
                      </option>
                    ))}
                  </optgroup>
                ) : null,
              )}
              {shownMembers.length > 0 && (
                <optgroup label="One member">
                  {shownMembers.map((member) => (
                    <option key={member.id} value={`member:${member.id}`}>
                      {member.name} only
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          {toGroup && (
            <small className="prayer-sharing-note">
              Only you and the members of {toGroup.name} will see it and its replies (and the site’s administrators). The
              members are told of it the way each chose on their account.
            </small>
          )}
          {toGroup && emailedMembers.length > 0 && (
            <EmailRecipients
              members={emailedMembers}
              selectedIds={emailedIds}
              onChange={chooseEmailed}
              note={`Someone left out can still read the post, as everyone in ${toGroup.name} can.`}
            />
          )}
          {recipient && (
            <small className="prayer-sharing-note">
              Only you and {recipient.name} will see it (and the site’s administrators). The first time you send to{' '}
              {recipient.name}, they are asked whether to accept posts from you; until they do, it waits.
            </small>
          )}
        </div>
      )}
      {post?.recipient && (
        <p className="prayer-sharing-note">Sent to {post.recipient.is_me ? 'you' : post.recipient.name} only.</p>
      )}
      {post?.to_group && <p className="prayer-sharing-note">Sent to {post.to_group.name} only.</p>}
      {/* Email me replies: not for an account with no email address (it logs in with its phone, 2026-11-17), nor a
          post to one member (each of the two is told of the other's replies). */}
      {!isPrayer && hasEmail && !recipientId && !post?.recipient && (
        <div className="prayer-options">
          <label className="inline-label">
            <input type="checkbox" checked={emailReplies} onChange={(event) => setEmailReplies(event.target.checked)} />
            Email me replies
            <small>Each new reply to this post is emailed to you (to a confirmed address). Every email has a link to stop them.</small>
          </label>
        </div>
      )}
      {isPrayer && (
        <div className="prayer-options">
          <label className="contact-field">
            Who sees this request
            <select value={sharing} onChange={(event) => setSharing(event.target.value as Sharing)}>
              <option value="public">Public</option>
              <option value="anonymous">Post anonymously</option>
              <option value="private">Private</option>
              <option value="prayer_list">Add to the prayer list email</option>
              {[
                { label: 'Your groups', list: plainGroups },
                { label: 'Your teams', list: teams },
              ].map(({ label, list }) =>
                list.length > 0 ? (
                  <optgroup key={label} label={label}>
                    {list.map((group) => [
                      <option key={`group-${group.id}`} value={`group:${group.id}`}>
                        Email {group.name}
                      </option>,
                      <option key={`leader-${group.id}`} value={`leader:${group.id}`}>
                        Email {group.name} leader
                      </option>,
                    ])}
                  </optgroup>
                ) : null,
              )}
            </select>
          </label>
          <small className="prayer-sharing-note">{sharingNote(sharing, groups)}</small>
          {emailedGroup && emailedMembers.length > 0 && (
            <EmailRecipients
              members={emailedMembers}
              selectedIds={emailedIds}
              onChange={chooseEmailed}
              note="The leader always gets a copy."
            />
          )}
          {offersCopy && <SendMeACopy isTicked={sendCopy} onChange={setSendCopy} />}
        </div>
      )}
      {/* The rule (the owner's words, 2026-11-22); "Check posts with AI" on Site settings enforces it. */}
      <p className="posting-rules">
        {isPrayer ? 'Requests' : 'Posts'} should not contain profanity, political messages or ads. By posting, you agree to our{' '}
        <a href="/posting-policy" target="_blank" rel="noopener">Posting policy</a>.
      </p>
      {errorMessage && (
        <p className="error" role="alert">
          {errorMessage}
        </p>
      )}
      <div className="note-actions">
        <button type="submit" className="primary-button" disabled={isSaving}>
          {isSaving ? 'Saving…' : post ? 'Save changes' : recipient ? `Send to ${recipient.name}` : toGroup ? `Send to ${toGroup.name}` : 'Post it'}
        </button>
        <button type="button" className="secondary-button" disabled={isSaving} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

// What each choice means, under the list.
function sharingNote(sharing: Sharing, groups: MyGroup[]): ReactNode {
  const [kind, groupId] = sharing.split(':')
  const groupName = groups.find((group) => group.id === Number(groupId))?.name ?? 'the group'
  switch (kind) {
    case 'anonymous':
      return 'Everyone can read it, but your name is not shown; it says “Anonymous”.'
    case 'private':
      return (
        <>
          Nobody else can see it on the Prayer Wall, but <strong>the site owner and administrators can read it</strong>,
          and it is sent to them in their weekly prayer list email. It is not emailed to anyone else.
        </>
      )
    case 'prayer_list':
      return 'Everyone can read it, and it goes in the next weekly email to everyone who signed up for the prayer list.'
    case 'group':
      return `Emailed now to ${groupName}, with your name; replies come to your email address. It is private on the Prayer Wall (the site owner and administrators can read it).`
    case 'leader':
      return `Emailed now to the leader of ${groupName} only, with your name; replies come to your email address. It is private on the Prayer Wall (the site owner and administrators can read it).`
    default:
      return 'Everyone can read it on the Prayer Wall, with your name.'
  }
}

export default ConversationPostForm
