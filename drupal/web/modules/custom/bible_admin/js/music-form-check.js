/**
 * @file
 * Checks the song form in the browser before anything is sent (added 2026-11-30 at the owner's request, after
 * a five-minute upload was refused at the end for a bad id and the file was lost). The Upload / Save button
 * stays off until the form would be accepted, and a list under it says what is still needed. The same rules
 * as MusicForm::validateForm and music.py: the song file (needed for a new song) an MP3, WAV or MP4 no larger
 * than the server takes; the id 3 to 50 lowercase letters, digits and hyphens and not a Spotify item's; a
 * title; a words file a PDF or picture and a document a PDF, Word document or ebook, each within its size. An
 * id already used by a song is allowed (it replaces that song), and the form says so.
 *
 * The server still checks everything again; this only saves the wait.
 */
((Drupal, drupalSettings, once) => {
  const ID_PATTERN = /^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$/;

  function extensionOf(file) {
    const dot = file.name.lastIndexOf('.');
    return dot < 0 ? '' : file.name.slice(dot + 1).toLowerCase();
  }

  function megabytes(bytes) {
    return Math.floor(bytes / 1048576);
  }

  function setUp(form) {
    const settings = drupalSettings.bibleAdminMusicForm || {};
    const songs = settings.songs || {};
    const field = (name) => form.querySelector(`[name="${name}"]`);
    const fileInput = (name) => form.querySelector(`input[type="file"][name^="files[${name}]"]`);
    const submit = form.querySelector('.form-actions input[type="submit"], .form-actions button[type="submit"]');
    if (!submit) {
      return;
    }

    const list = document.createElement('div');
    list.className = 'bible-admin-form-check';
    list.setAttribute('aria-live', 'polite');
    (form.querySelector('.form-actions') || form).after(list);

    // A line under the id: what a song already using it is, or why the id cannot be used.
    const idInput = field('id');
    const idNote = document.createElement('div');
    idNote.className = 'bible-admin-form-check-note';
    if (idInput) {
      idInput.closest('.js-form-item, .form-item')?.append(idNote);
    }
    let idTouched = false;

    function chosen(name) {
      const input = fileInput(name);
      return input && input.files && input.files.length > 0 ? input.files[0] : null;
    }

    function problems() {
      const found = [];
      const song = chosen('upload_file');
      if (!song) {
        if (settings.isNew) {
          found.push(Drupal.t('Choose the song file (an MP3, WAV or MP4).'));
        }
      }
      else if (!['mp3', 'wav', 'mp4'].includes(extensionOf(song))) {
        found.push(Drupal.t('The song file must be an MP3 (.mp3), a WAV (.wav) or an MP4 (.mp4).'));
      }
      else if (settings.maxBytes && song.size > settings.maxBytes) {
        found.push(Drupal.t('The song file is @size MB; the most the site takes is @limit MB.', {
          '@size': megabytes(song.size),
          '@limit': megabytes(settings.maxBytes),
        }));
      }
      else if (song.size === 0) {
        found.push(Drupal.t('The song file is empty.'));
      }

      idNote.textContent = '';
      idNote.classList.remove('is-problem');
      if (idInput) {
        const id = idInput.value.trim().toLowerCase();
        if (id === '') {
          found.push(Drupal.t('Type an id, such as amazing-grace.'));
        }
        else if (!ID_PATTERN.test(id)) {
          const problem = Drupal.t('The id must be 3 to 50 lowercase letters, digits and hyphens (no spaces), starting and ending with a letter or digit, such as amazing-grace.');
          found.push(problem);
          if (idTouched) {
            idNote.textContent = problem;
            idNote.classList.add('is-problem');
          }
        }
        else if (songs[id] && songs[id].spotify) {
          const problem = Drupal.t('The id @id is a Spotify item (“@title”). Use another id.', { '@id': id, '@title': songs[id].title });
          found.push(problem);
          idNote.textContent = problem;
          idNote.classList.add('is-problem');
        }
        else if (songs[id]) {
          idNote.textContent = Drupal.t('A song already has this id (“@title”): uploading replaces it, keeping it published or hidden as it is.', { '@title': songs[id].title });
        }
      }

      const title = field('title');
      if (title && title.value.trim() === '') {
        found.push(Drupal.t('Type a title.'));
      }

      const words = chosen('words_file');
      if (words) {
        if (!['pdf', 'png', 'jpg', 'jpeg', 'webp', 'gif'].includes(extensionOf(words))) {
          found.push(Drupal.t('The words file must be a PDF or a picture (.png, .jpg, .webp or .gif).'));
        }
        else if (settings.documentMaxBytes && words.size > settings.documentMaxBytes) {
          found.push(Drupal.t('The words file is larger than @limit MB.', { '@limit': megabytes(settings.documentMaxBytes) }));
        }
      }
      const wordsDocument = chosen('words_document');
      if (wordsDocument) {
        if (!['pdf', 'docx', 'epub'].includes(extensionOf(wordsDocument))) {
          found.push(Drupal.t('The words document must be a PDF (.pdf), a Word document (.docx) or an EPUB ebook (.epub).'));
        }
        else if (settings.documentMaxBytes && wordsDocument.size > settings.documentMaxBytes) {
          found.push(Drupal.t('The words document is larger than @limit MB.', { '@limit': megabytes(settings.documentMaxBytes) }));
        }
      }
      return found;
    }

    function check() {
      const found = problems();
      list.replaceChildren();
      if (found.length > 0) {
        const heading = document.createElement('p');
        heading.textContent = settings.isNew
          ? Drupal.t('Before you can upload:')
          : Drupal.t('Before you can save:');
        const items = document.createElement('ul');
        found.forEach((text) => {
          const item = document.createElement('li');
          item.textContent = text;
          items.append(item);
        });
        list.append(heading, items);
      }
      // Not while an upload is under way (js/upload-progress.js has the buttons off then).
      if (!form.classList.contains('is-uploading')) {
        submit.disabled = found.length > 0;
      }
      return found.length === 0;
    }

    form.addEventListener('input', (event) => {
      if (event.target === idInput) {
        idTouched = true;
      }
      check();
    });
    form.addEventListener('change', check);
    idInput?.addEventListener('blur', () => {
      idTouched = true;
      check();
    });
    // After a lost connection js/upload-progress.js turns the buttons on again: check once more.
    form.addEventListener('bible-admin-upload-ready', check);
    // Enter in a box, or anything else that submits: not while something is wrong. Capture, so it runs before
    // the upload script starts sending.
    form.addEventListener('submit', (event) => {
      idTouched = true;
      if (!check()) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    check();
  }

  Drupal.behaviors.bibleAdminMusicFormCheck = {
    attach(context) {
      once('bible-admin-music-form-check', 'form.bible-admin-music-form', context).forEach(setUp);
    },
  };
})(Drupal, drupalSettings, once);
