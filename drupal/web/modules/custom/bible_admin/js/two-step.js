/**
 * @file
 * Two-step login (TwoStepController::wait): asks every few seconds whether the link was confirmed, and goes on
 * once it has (the server has then logged this browser in).
 */
(function (Drupal, drupalSettings, once) {
  'use strict';

  Drupal.behaviors.bibleAdminTwoStep = {
    attach(context) {
      const settings = drupalSettings.bibleAdminTwoStep;
      if (!settings || !once('bible-admin-two-step', 'body', context).length) {
        return;
      }
      const status = document.querySelector('.bible-admin-two-step-status');
      const timer = window.setInterval(async () => {
        let answer;
        try {
          const response = await fetch(settings.statusUrl, { credentials: 'same-origin', cache: 'no-store' });
          answer = await response.json();
        }
        catch (error) {
          // A dropped connection: ask again next time.
          return;
        }
        if (answer.state === 'done') {
          window.clearInterval(timer);
          window.location.href = answer.redirect;
        }
        else if (answer.state === 'expired') {
          window.clearInterval(timer);
          if (status) {
            status.textContent = answer.message;
          }
        }
      }, 3000);
    },
  };
})(Drupal, drupalSettings, once);
