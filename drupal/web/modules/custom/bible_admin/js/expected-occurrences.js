/**
 * @file
 * "Don't sync with Planning Center" on the task form (2026-12-22, the owner's request): ticked by itself as soon as
 * Expected occurrences is changed, so it shows that the syncs will leave the number alone.
 */
(function (Drupal, once) {
  'use strict';

  Drupal.behaviors.bibleAdminExpectedOccurrences = {
    attach(context) {
      once('bible-admin-expected-occurrences', 'input[name="expected_occurrences"]', context).forEach((number) => {
        const checkbox = number.form.querySelector('input[name="expected_occurrences_locked"]');
        if (!checkbox) {
          return;
        }
        number.addEventListener('input', () => {
          checkbox.checked = true;
        });
      });
    },
  };
}(Drupal, once));
