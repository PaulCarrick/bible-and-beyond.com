/**
 * @file
 * The pictures at the start of the rows of admin lists of site users (PersonPicture.php). A click opens the larger
 * picture over the page: the person's Planning Center photo, else their head shot. Escape, the ×, or a click
 * outside closes it, and the focus goes back to the picture clicked.
 */
(function (Drupal, once) {
  'use strict';

  function openWindow(button) {
    const backdrop = document.createElement('div');
    backdrop.className = 'bible-admin-person-window-backdrop';
    const panel = document.createElement('div');
    panel.className = 'bible-admin-person-window';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 'bible-admin-person-window-title');
    const header = document.createElement('div');
    header.className = 'bible-admin-person-window-header';
    const heading = document.createElement('h2');
    heading.id = 'bible-admin-person-window-title';
    heading.textContent = button.dataset.name || Drupal.t('Picture');
    const closeButton = document.createElement('button');
    closeButton.type = 'button';
    closeButton.className = 'bible-admin-person-window-close';
    closeButton.textContent = '×';
    closeButton.setAttribute('aria-label', Drupal.t('Close'));
    header.append(heading, closeButton);
    const body = document.createElement('div');
    body.className = 'bible-admin-person-window-body';
    body.textContent = Drupal.t('Loading…');
    panel.append(header, body);
    backdrop.append(panel);
    document.body.append(backdrop);
    document.body.classList.add('bible-admin-person-window-open');
    closeButton.focus();

    function close() {
      document.removeEventListener('keydown', onKey);
      backdrop.remove();
      document.body.classList.remove('bible-admin-person-window-open');
      button.focus();
    }
    function onKey(event) {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
      }
      else if (event.key === 'Tab') {
        // Only the close button can take the focus in the window.
        event.preventDefault();
        closeButton.focus();
      }
    }
    document.addEventListener('keydown', onKey);
    closeButton.addEventListener('click', close);
    backdrop.addEventListener('click', (event) => {
      if (event.target === backdrop) {
        close();
      }
    });

    const image = new Image();
    image.alt = button.dataset.name || '';
    image.addEventListener('load', () => {
      if (backdrop.isConnected) {
        body.textContent = '';
        body.append(image);
      }
    });
    image.addEventListener('error', () => {
      if (backdrop.isConnected) {
        body.textContent = Drupal.t('There is no picture of this person, or it could not be fetched.');
      }
    });
    image.src = button.dataset.photoUrl;
  }

  Drupal.behaviors.bibleAdminPersonPictures = {
    attach(context) {
      once('bible-admin-person-picture', 'button.bible-admin-person-picture', context).forEach((button) => {
        button.addEventListener('click', (event) => {
          event.preventDefault();
          openWindow(button);
        });
      });
    },
  };
})(Drupal, once);
