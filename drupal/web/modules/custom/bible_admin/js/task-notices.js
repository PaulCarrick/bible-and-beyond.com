/**
 * @file
 * "Send notice" on the task form (2026-12-19, the owner's request): while a notice's box is unticked, its words and
 * its days before are greyed out and read only, but keep their values. They are made read only rather than disabled,
 * since a browser does not send a disabled field, and the words and days would then be lost when the task is saved.
 */
(function (Drupal, once) {
  'use strict';

  const READ_ONLY_REASON = 'bible-admin-notice-off';

  /**
   * The CKEditor 5 editors inside a part of the page (Drupal keeps them by the id on their textarea).
   */
  function editorsIn(part) {
    const instances = Drupal.CKEditor5Instances;
    if (!instances) {
      return [];
    }
    return Array.from(part.querySelectorAll('[data-ckeditor5-id]'))
      .map((textarea) => instances.get(textarea.getAttribute('data-ckeditor5-id')))
      .filter(Boolean);
  }

  function show(checkbox, words) {
    const isOff = !checkbox.checked;
    words.classList.toggle('is-off', isOff);
    words.setAttribute('aria-disabled', isOff ? 'true' : 'false');
    words.querySelectorAll('input, textarea').forEach((field) => {
      field.readOnly = isOff;
    });
    editorsIn(words).forEach((editor) => {
      if (isOff) {
        editor.enableReadOnlyMode(READ_ONLY_REASON);
      }
      else {
        editor.disableReadOnlyMode(READ_ONLY_REASON);
      }
    });
  }

  Drupal.behaviors.bibleAdminTaskNotices = {
    attach(context) {
      once('bible-admin-task-notice', '.bible-admin-task-notice', context).forEach((notice) => {
        const checkbox = notice.querySelector('.bible-admin-task-notice-on');
        const words = notice.querySelector('.bible-admin-task-notice-words');
        if (!checkbox || !words) {
          return;
        }
        checkbox.addEventListener('change', () => show(checkbox, words));
        show(checkbox, words);
        // The editors are made after this behavior may run: look again once they are there.
        window.setTimeout(() => show(checkbox, words), 500);
        window.setTimeout(() => show(checkbox, words), 2000);
      });
    },
  };
}(Drupal, once));
