import type { ReactNode } from 'react'
import type { View } from './views'

interface PrivacyPageProps {
  onNavigate: (view: View) => void
  // The site's name as this domain shows it (Site settings, or domainTitle.ts).
  siteTitle: string
}

// What is sent to each outside service and when. Keep it true when a service is added or removed
// (see "Privacy page" in CLAUDE.md).
const outsideServices: { service: string; whatIsSent: ReactNode; when: string }[] = [
  {
    service: 'Google Gemini (AI)',
    whatIsSent:
      'The words of the question or search (for the help chat, your question and the chat so far, with the Help page; for the church finder, only the city or ZIP code you type, which Gemini also looks up with Google Search), or of a post or reply being checked: never your name or email address',
    when:
      'When you open an FAQ answer, ask your own question, ask the help chat, use Find a church or use an AI search, and, when the site checks posts, when you post or reply in Conversations or on the Prayer Wall',
  },
  {
    service: 'Google reCAPTCHA',
    whatIsSent: 'Information about your browser and device, so Google can tell people from spam robots',
    when: 'On the Contact page only',
  },
  {
    service: 'Google Ads (Google Tag Manager)',
    whatIsSent: 'Which pages you visit, with Google’s cookies',
    when: 'On every page of the site',
  },
  {
    service: 'Google Analytics',
    whatIsSent:
      'Which pages you visit (without the rest of the address, so no links from our emails or search words), whether you came from one of our ads, and that the church finder showed a list (never the place you typed), with Google’s cookies',
    when: 'On every page of freestudy.bible',
  },
  {
    service: 'API.Bible',
    whatIsSent:
      'A report that a licensed Bible passage was shown, with a random number kept in your browser that does not identify you',
    when: 'When you view the NIV, NASB or The Message (their licence requires it)',
  },
  {
    service: 'Internet Archive',
    whatIsSent: 'Your search words, sent by our server, not by your browser',
    when: 'When you choose “Search the Internet Archive”',
  },
  {
    service: 'Telnyx (text messages)',
    whatIsSent: 'Your cell number and a short text (a devotional title, prayer request titles, a reply to your post, your verse a day, or a verse card someone sends you), and with picture messages the address of the picture',
    when: 'Only if you ticked “Send via SMS”; never otherwise',
  },
  {
    service: 'Telnyx (phone calls)',
    whatIsSent: 'Your phone number, and the words of a message read to you by a computer voice; the sound of a call with one of our administrators; a voicemail you leave on our number',
    when: 'When our administrators call you, or you call our number',
  },
  {
    service: 'Planning Center (Log in with Planning Center)',
    whatIsSent:
      'Nothing from this site but a request to sign you in. You sign in on Planning Center’s own page, and it tells us which person you are in the church’s Planning Center (a number), and your name and email address there, which we do not keep. We keep only that number, on your account, to know it is you next time',
    when: 'Only when you choose Log in with Planning Center, or Connect Planning Center on Account settings',
  },
  {
    service: 'Planning Center (forms such as a request for assistance)',
    whatIsSent: 'The answers on the form, put with the record the church already has of you there. If it has none, nothing is sent',
    when: 'When you send in a form the church has set to go to its Planning Center',
  },
  {
    service: 'Our email provider',
    whatIsSent: 'Your email address and the message',
    when: 'Contact messages, account emails, daily devotionals, the verse a day, the prayer list, replies you asked to be emailed, and verse cards someone sends you',
  },
]

// The site's privacy and security statement (added 2026-11-15 at the owner's request; "Privacy" under About).
function PrivacyPage({ onNavigate, siteTitle }: PrivacyPageProps) {
  return (
    <div className="welcome privacy-page">
      <h1>Privacy and security</h1>
      <p className="privacy-updated">Last updated: December 29, 2026</p>
      <p>
        {siteTitle} is a non-commercial website. This page explains what we collect, who can see it, and what
        we send to other services.
      </p>

      <h2>Our promise</h2>
      <p>
        <strong>
          We do not sell your personal information, and we do not share or disclose it on purpose, except as
          described on this page or when the law requires it.
        </strong>
      </p>

      <h2>You do not need an account</h2>
      <p>You can read, search and listen without an account or any personal information.</p>

      <h2>What we keep if you set up an account</h2>
      <ul>
        <li>
          <strong>Your email address and password.</strong> We never store your password itself, only a scrambled
          version of it that cannot be turned back into the password. If you set up your account with a phone number
          instead of an email address, we keep that number to log you in, and text it only a code to confirm it, a
          password reset link you ask for, and the texts you choose.
        </li>
        <li>
          <strong>Your encryption password</strong>, if the site&rsquo;s administrators chose you to be emailed about
          forms sent in and you set one in Account settings. Unlike your login password, it has to be kept so that it
          can be used: the filled-in form attached to those emails is encrypted with it. It is stored encrypted, never
          shown or sent to anyone, and it must differ from the password you log in with. Remove it in Account settings
          and the emails come without the form.
        </li>
        <li>
          <strong>Your first name, last name and phone number,</strong> if you choose to give them. All three are
          optional. We keep whether you want your messages by email, by text or both, and as pictures; if you ask for
          text messages, we also keep when you agreed to them and whether you replied STOP.
        </li>
        <li>
          <strong>Your picture,</strong> if you add one on Account settings: a small square copy of the photo (any
          location or camera details in the file are dropped). It is shown only to you, in the account icon; it is
          deleted when you remove it or when your account is deleted.
        </li>
        <li>
          <strong>Your own pictures for verse cards,</strong> if you add any in Make your own card: a copy of each (any
          location or camera details in the file are dropped), shown only to you. Each is deleted when you remove it or
          when your account is deleted. A card you make with one shows it to whoever you give or send the card to, and
          cards you already made keep it until you delete them from My cards.
        </li>
        <li>
          <strong>Your own songs for card videos,</strong> if you add any: the sound of each and its name, heard only by
          you and by whoever you give a video made with one. Each is deleted when you remove it or when your account is
          deleted. The videos you make are kept on our server for a month (or a month after one is last sent in an
          email, text or notice), then deleted. Each has an address that cannot be guessed: only you see it until you send it,
          and then anyone who has the link can play the video.
        </li>
        <li>
          <strong>Picture messages,</strong> if you ask for them: each picture (a verse or a devotional&rsquo;s opening
          words over a photograph; nothing about you) is kept on our server for seven days at an address that cannot be
          guessed, so that the text message service can fetch it, and then deleted.
        </li>
        <li>
          <strong>Groups.</strong> A church leader who looks after a group of people (a deacon, say) can add you to their
          group on our administration pages, by your email address. If you have an account here, they see your name,
          address and phone and how you chose to get messages, and their messages reach you that way. If you do not,
          we keep the name, address and phone they typed, and send you their messages by email only. We keep what was
          sent and how many it reached, not to whom. Each of you gets your own copy, addressed to the leader: your
          address is never shown to the others in the group. The leader of a group or team can also open a list of its
          members on this site, with each one&rsquo;s name, picture, email address, phone, birthday and anniversary (the
          month and day, never the year); nobody else in the group can. Every group email has a link to stop that group&rsquo;s
          messages, and replies go to the leader. The leader can also be reminded by email of your birthday (the month and
          day, never the year), if your account has one. A leader can also schedule messages to go on a date or every week or
          month. If you choose to email a prayer request to your group or its leader, it goes to them with your name
          and your email address (so they can reply), and is private on the Prayer Wall.
        </li>
        <li>
          <strong>Your notes, playlists, lists, cards and daily-email choices.</strong> Notes, playlists, the lists of
          search results you save and the verse cards you make (My cards) are private to you. If you also have an
          administrator account, a card of yours can be added to the group messages you send from it.
        </li>
        <li>
          <strong>Messages to you.</strong> When the site&rsquo;s administrators send you a message, it is kept with your
          account, with who sent it and when you first saw it; you see them in the banner and on My messages. They are
          not emailed or texted. Notices of your own appointments and scheduled tasks for the day show there too; only
          which of them you have seen is kept, for a day or two.
        </li>
        <li>
          <strong>Forms you send in.</strong> A form you fill in on My forms, or download there while
          logged in and send in with its Submit button, is kept with your account (its answers encrypted), so you can
          see it on My forms; the church&rsquo;s administrators see it too, and so do the people the church chose to
          receive that form, who may fill in the office&rsquo;s part of it. The church may also have a form&rsquo;s
          answers sent on to its own Planning Center, on the record it already has of you there. A note
          that it came in (never your answers) is emailed or texted to you the way you chose.
        </li>
        <li>
          <strong>Tasks you are scheduled for.</strong> If the site&rsquo;s administrators schedule you for a task on a
          date (and whether it is confirmed), they keep that with your account; you see your own on My schedule,
          and the people who set the tasks see them. When you ask for a task or take yourself off one there, your
          group leader is emailed with your name, email address and phone number, so they can reply.
        </li>
        <li>
          <strong>Appointments.</strong> When you make an appointment on the Appointments page, its title, time, note
          and reminder, who you invited and each person&rsquo;s answer are kept with your account. Everyone invited
          sees the title, time, note, who made it and the names (never the addresses) of the others invited and their
          answers; only the one who made it sees how each invitation reached them. Members you can invite are listed by
          name only. While someone makes an appointment, the form tells them if a person they chose already has another
          appointment at that time or a scheduled task that day, but never what it is. Invitations, answers, new times and reminders go by email or text, the way each person chose. A
          link in them answers without a login, so anyone who has the message can use it. The Add to Google Calendar and Outlook.com links
          send the appointment's title, time and organizer's name to Google or Microsoft only when you click one. Files attached to an appointment are kept on the site's server (not in a database) for the organizer and the
          people invited, sent with the emailed invitations, and deleted a month after the appointment. Appointments over
          a month old drop off the page but are kept until the account is deleted.
        </li>
        <li>
          <strong>Your notes, pins and routes on the maps,</strong> if an administrator has let your account add them:
          the words you write and the places on the map they mark. They are private to you, except any you share: the
          members you choose by their email address see that one, with your name.
        </li>
        <li>
          <strong>One login cookie</strong> that keeps you logged in. It is needed for the site to work, lasts 30
          days, and is removed when you log out.
        </li>
        <li>
          <strong>If you turn on two-step login:</strong> while you log in, a cookie for that login (15 minutes); and,
          if you tick <em>Remember this device</em>, a cookie that lets that browser skip the link for a year. We keep
          only a scrambled copy of each, and forget remembered browsers when you change your password or turn two-step
          login off.
        </li>
        <li>
          <strong>If you call our phone number</strong> and no one answers, you can leave a voicemail. We keep the
          recording and your number on our server until an administrator deletes it; Telnyx's copy is deleted as soon
          as we have it. Only the site's administrators can listen to it. Calls are not recorded otherwise.
        </li>
      </ul>

      <h2>What other people can see</h2>
      <ul>
        <li>
          <strong>Conversations and Prayer Wall posts and replies are public.</strong> Anyone who visits the site
          can read them, including people without an account, and your first and last name are shown with each
          post. We ask search engines not to list those pages, but we cannot promise every search engine will
          follow that request. Please do not post anything you want to keep private.
        </li>
        <li>
          <strong>A Conversations post sent to one member</strong> is seen only by you, that member and the site
          owner and administrators. The first time you send to someone, they are told your name and asked whether to
          accept posts from you (by email or text, as they chose); nothing you wrote is shown to them until they
          accept. We keep their answer, and they can change it on their My account page. <strong>A post sent to one of
          your groups</strong> is seen only by you, the group&rsquo;s members with an account and the site owner and
          administrators; its members are told of it by email or text, as each chose.
        </li>
        <li>
          <strong>A question you ask on the FAQ page</strong> (Ask your own question) is kept with its answer and listed
          for everyone under &ldquo;Questions others have asked&rdquo;. Your name and account are not kept with it, but
          the words are shown as you wrote them, so leave out personal details. The site&rsquo;s administrators can
          change, hide or delete a question. Untick &ldquo;Share my FAQ questions&rdquo; in Account settings to keep the
          questions you ask from then on off the list (they are answered, but not kept).
        </li>
        <li>
          <strong>A verse card you send</strong> (Make your own card, on Verse of the day) shows the person who gets it
          your name, and replies go to your email address. When you send it to someone on the site, you see only their
          name, never their address or number. An address you type is used for that one email and is not kept, unless you
          send the card later: then it is kept encrypted until a week after the card goes, or until you cancel it.
        </li>
        <li>
          <strong>On the Prayer Wall you can choose.</strong> A request posted <em>anonymously</em> shows
          &ldquo;Anonymous&rdquo; instead of your name. A <em>private</em> request is seen only by you and the site owner
          and administrators, and is emailed only to them. A request you choose to <em>email to the prayer list</em> is sent,
          with your name unless it is anonymous, to everyone who signed up for the weekly prayer list email.
        </li>
        <li>
          <strong>Prayer Chain requests.</strong> A request sent to the church&rsquo;s Prayer Chain through its Planning
          Center is shown on the Prayer Wall, with the name on the profile it was filed under, only to logged-in members of that Prayer
          Chain whom an administrator has allowed. This site reads it from Planning Center each time and does not store it.
        </li>
        <li>
          <strong>The site administrators</strong> can see account details, and can read and remove posts, so
          they can run and protect the site. Their pages show how many notes, pins and routes you have on the maps,
          not what they say.
        </li>
      </ul>

      <h2>What we send to other services</h2>
      <div className="privacy-table-wrapper">
        <table className="privacy-table">
          <thead>
            <tr>
              <th scope="col">Service</th>
              <th scope="col">What is sent</th>
              <th scope="col">When</th>
            </tr>
          </thead>
          <tbody>
            {outsideServices.map((entry) => (
              <tr key={entry.service}>
                <th scope="row">{entry.service}</th>
                <td data-label="What is sent">{entry.whatIsSent}</td>
                <td data-label="When">{entry.when}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        These companies handle what they receive under their own privacy policies. Google’s is at{' '}
        <a href="https://policies.google.com/privacy" target="_blank" rel="noopener noreferrer">
          policies.google.com/privacy
        </a>
        .
      </p>
      <p>
        <strong>About AI queries:</strong> we never put your name or email address in an AI request, and we do not
        log what you typed. We keep a copy of AI answers so we do not have to ask again, but the search itself is
        stored only as a scrambled code, not as words. The church finder works the same way: the city or ZIP code you
        type is sent to Gemini, its answer is kept for a month under a scrambled code of the place, and the place is
        never logged. Please do not type personal details (such as your street address) into a question. When
        the site checks posts, each new or changed post or reply (but never a private prayer request or a post sent to one member or a group) is sent to
        Gemini only to be checked for profanity, political messages and ads; we keep nothing of that check. The
        rules for posts are in our{' '}
        <button type="button" className="link-button" onClick={() => onNavigate('postingPolicy')}>
          Posting policy
        </button>
        .
      </p>

      <h2>Security</h2>
      <ul>
        <li>The whole site uses an encrypted connection (HTTPS).</li>
        <li>Passwords are stored only in scrambled form, and login cookies cannot be read by scripts on the page.</li>
        <li>
          Email addresses and phone numbers are stored encrypted (AES-256), so a copy of the database alone does not
          reveal them; the keys are kept apart from the database and its backups.
        </li>
        <li>Limits on requests slow down anyone trying to guess passwords or flood the site with spam.</li>
        <li>Backups are kept privately by the site owner.</li>
      </ul>
      <p>No website can promise perfect security, but we work to protect what you trust us with.</p>

      <h2>Your choices</h2>
      <ul>
        <li>You can stop devotional, verse a day, prayer list, reply or group emails with the link at the bottom of any email.</li>
        <li>
          You can stop text messages by replying STOP to any text, or by unticking <em>Send via SMS</em> on your My account page. Your
          mobile carrier may charge for texts you receive. The{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('smsTerms')}>
            Text message terms
          </button>{' '}
          say what is sent and how often.
        </li>
        <li>
          You can close your account yourself at the foot of the My account page: it can no longer log in, and after one
          email saying it was closed we send you nothing more. What you stored is kept until you ask us to delete it. To
          delete your account and everything stored with it, to reopen it, or to ask what we hold about you, use the{' '}
          <button type="button" className="link-button" onClick={() => onNavigate('contact')}>
            Contact
          </button>{' '}
          page.
        </li>
        <li>
          You can block or delete cookies in your browser. The site still works without them, but you will not be
          able to log in.
        </li>
      </ul>

      <h2>Children</h2>
      <p>This site is not meant for children under 13, and we do not knowingly collect their information.</p>

      <h2>Changes</h2>
      <p>If we change this page, we will update the date at the top.</p>
    </div>
  )
}

export default PrivacyPage
