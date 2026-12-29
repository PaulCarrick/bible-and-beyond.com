import type { GroupMember } from './api'

interface EmailRecipientsProps {
  members: GroupMember[]
  selectedIds: number[]
  onChange: (selectedIds: number[]) => void
  note: string
}

// "Send the email to" (the owner's request, 2026-12-29), wherever a member's post is emailed to a whole group:
// everyone selected to start, by name only (never an address).
function EmailRecipients({ members, selectedIds, onChange, note }: EmailRecipientsProps) {
  return (
    <label className="contact-field">
      Send the email to
      <select
        multiple
        required
        size={Math.min(8, Math.max(2, members.length))}
        value={selectedIds.map(String)}
        onChange={(event) => onChange(Array.from(event.target.selectedOptions, (option) => Number(option.value)))}
      >
        {members.map((member) => (
          <option key={member.id} value={member.id}>
            {member.name}
          </option>
        ))}
      </select>
      <small className="prayer-sharing-note">
        Everyone is selected to start. To leave someone out on a computer, hold Ctrl (Command on a Mac) and click their
        name. {note}
      </small>
    </label>
  )
}

export default EmailRecipients
