/**
 * @file
 * The Voicemail page: the first time a new message is played it is marked heard (bible_admin.voicemail_heard).
 */
(function (Drupal, drupalSettings, once) {
  'use strict';

  Drupal.behaviors.bibleAdminVoicemail = {
    attach(context) {
      once('bible-admin-voicemail', 'audio[data-voicemail-new="new"]', context).forEach((player) => {
        player.addEventListener('play', async () => {
          if (player.dataset.voicemailNew !== 'new') {
            return;
          }
          player.dataset.voicemailNew = '';
          try {
            const settings = drupalSettings.bibleAdminVoicemail || {};
            const csrf = await fetch(settings.csrfUrl, { credentials: 'same-origin' }).then((response) => response.text());
            const response = await fetch(player.dataset.voicemailHeard, {
              method: 'POST',
              credentials: 'same-origin',
              headers: { 'X-CSRF-Token': csrf },
            });
            const answer = await response.json();
            const row = player.closest('tr');
            if (row && answer.heard) {
              row.classList.remove('is-new');
              const mark = row.querySelector('.bible-admin-voicemail-new');
              if (mark) {
                mark.remove();
              }
              const heard = row.querySelector('.bible-admin-voicemail-heard');
              if (heard) {
                heard.textContent = answer.heard;
              }
            }
          }
          catch (error) {
            player.dataset.voicemailNew = 'new';
          }
        }, { once: false });
      });
    },
  };
})(Drupal, drupalSettings, once);
