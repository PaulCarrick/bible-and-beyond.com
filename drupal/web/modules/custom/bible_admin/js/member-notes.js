/**
 * @file
 * The notes box on a group member (MemberNotes.php; added 2026-12-03): Save note adds a dated note and Delete removes
 * one, each by a POST with Drupal's CSRF header, so the box (and a live call in the Call box) stays as it is.
 */
(function (Drupal, drupalSettings, once) {
  'use strict';

  let csrf = null;
  async function token() {
    if (csrf === null) {
      const settings = drupalSettings.bibleAdminMemberNotes || {};
      csrf = await fetch(settings.csrfUrl || '/session/token', { credentials: 'same-origin' }).then((response) => response.text());
    }
    return csrf;
  }

  async function post(url, body) {
    const response = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': await token() },
      body: JSON.stringify(body || {}),
    });
    let answer = {};
    try {
      answer = await response.json();
    }
    catch (error) {
      answer = {};
    }
    if (!response.ok || answer.error) {
      throw new Error(answer.error || Drupal.t('It could not be saved (the server answered @status).', { '@status': response.status }));
    }
    return answer;
  }

  Drupal.behaviors.bibleAdminMemberNotes = {
    attach() {
      // The whole page, not context: in the Notes box the box itself is the content a dialog inserts, and once()
      // looks only inside its context.
      once('bible-admin-member-notes', '[data-member-notes]').forEach((box) => {
        const text = box.querySelector('[data-member-notes-text]');
        const save = box.querySelector('[data-member-notes-save]');
        const status = box.querySelector('[data-member-notes-status]');
        const list = box.querySelector('[data-member-notes-list]');
        const empty = box.querySelector('[data-member-notes-empty]');

        function say(words, isProblem) {
          status.textContent = words;
          status.classList.toggle('is-problem', Boolean(isProblem));
        }

        async function saveNote() {
          if (text.value.trim() === '') {
            say(Drupal.t('Type the note first.'), true);
            text.focus();
            return;
          }
          save.disabled = true;
          say(Drupal.t('Saving…'));
          try {
            const answer = await post(box.dataset.addUrl, { text: text.value });
            list.insertAdjacentHTML('afterbegin', answer.html);
            empty.hidden = true;
            text.value = '';
            say(Drupal.t('Saved.'));
          }
          catch (problem) {
            say(problem.message, true);
          }
          finally {
            save.disabled = false;
            text.focus();
          }
        }

        save.addEventListener('click', saveNote);
        // Ctrl+Enter or Cmd+Enter saves; Enter alone makes a new line.
        text.addEventListener('keydown', (event) => {
          if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            saveNote();
          }
        });
        list.addEventListener('click', async (event) => {
          const button = event.target.closest('[data-member-notes-delete]');
          if (!button || !window.confirm(Drupal.t('Delete this note?'))) {
            return;
          }
          button.disabled = true;
          try {
            await post(box.dataset.deleteUrl.replace(/\/0\/delete$/, '/' + button.dataset.memberNotesDelete + '/delete'));
            button.closest('li').remove();
            empty.hidden = list.children.length > 0;
            say(Drupal.t('Deleted.'));
          }
          catch (problem) {
            button.disabled = false;
            say(problem.message, true);
          }
        });
      });
    },
  };
})(Drupal, drupalSettings, once);
