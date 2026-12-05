/**
 * @file
 * A spinner and a line of words under a form's buttons while the server works on a long request, such as
 * Import on the preview of a Bible, commentary, devotional or book (2026-12-05: an import of Nave's Topical
 * Bible seemed to do nothing for minutes). A submit button with `data-bible-admin-working="words"` shows
 * them when it is pressed, and every button of the form is turned off so it cannot be pressed twice. The
 * form is sent the ordinary way: the buttons are turned off only after the browser has taken the form's
 * values (a button turned off at once would leave its own value out, and Drupal would not know it was
 * pressed). Going Back to the page puts the buttons back.
 */
(function (Drupal, once) {
  function setUp(form) {
    const buttons = [...form.querySelectorAll('input[type="submit"], button[type="submit"]')];
    const status = document.createElement('div');
    status.className = 'bible-admin-upload-progress';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    status.hidden = true;
    const spinner = document.createElement('span');
    spinner.className = 'bible-admin-spinner';
    spinner.setAttribute('aria-hidden', 'true');
    const words = document.createElement('span');
    status.append(spinner, words);
    const actions = form.querySelector('.form-actions') || form;
    actions.after(status);

    form.addEventListener('submit', (event) => {
      const button = event.submitter;
      if (event.defaultPrevented || !button || !button.dataset.bibleAdminWorking) {
        return;
      }
      words.textContent = button.dataset.bibleAdminWorking;
      status.hidden = false;
      setTimeout(() => buttons.forEach((each) => { each.disabled = true; }), 0);
    });

    // A page brought back by the browser's Back button keeps its state: turn the buttons on again.
    window.addEventListener('pageshow', (event) => {
      if (event.persisted) {
        buttons.forEach((each) => { each.disabled = false; });
        status.hidden = true;
      }
    });
  }

  Drupal.behaviors.bibleAdminWorkingSpinner = {
    attach(context) {
      once('bible-admin-working', '[data-bible-admin-working]', context).forEach((button) => {
        const form = button.form;
        if (form && !form.dataset.bibleAdminWorkingSetUp) {
          form.dataset.bibleAdminWorkingSetUp = 'yes';
          setUp(form);
        }
      });
    },
  };
})(Drupal, once);
