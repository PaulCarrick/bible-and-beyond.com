<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;
use Symfony\Component\HttpFoundation\JsonResponse;

/**
 * Uploads a song of the Christian music section, or changes one (a new file is then optional).
 *
 * The Python tool (ml-service/scripts/manage_music.py) checks everything again, including that the file
 * really is an MP3, WAV or MP4; the checks here only give quicker messages.
 */
class MusicForm extends FormBase {

  private const ID_PATTERN = '/^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$/';

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_music';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $song_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    // A spinner and the percent sent while the file goes up, with the buttons turned off (js/upload-progress.js).
    $form['#attributes']['class'][] = 'bible-admin-upload-progress-form';
    $form['#attached']['library'][] = 'bible_admin/upload_progress';
    // The button stays off until the form would be accepted, so a long upload is never refused at its end for
    // a bad id or a missing title (js/music-form-check.js, 2026-11-30).
    $form['#attributes']['class'][] = 'bible-admin-music-form';
    $form['#attached']['library'][] = 'bible_admin/music_form_check';
    $song = NULL;
    if ($song_id !== NULL) {
      try {
        $song = $this->manager->getMusic($song_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the songs'), '#url' => Url::fromRoute('bible_admin.music')]];
      }
      $form_state->set('song_id', $song['id']);
    }
    // The largest file the server takes: the module's own limit, or PHP's when that is lower.
    $limit = min(BibleManager::MAX_MUSIC_BYTES, $this->phpUploadLimit());
    // The songs already there (for a new one), so the page can say an id replaces one or is a Spotify item's.
    $existing = [];
    if ($song === NULL) {
      try {
        foreach ($this->manager->listMusic() as $each) {
          $existing[$each['id']] = ['title' => $each['title'], 'spotify' => $each['kind'] === 'spotify'];
        }
      }
      catch (BibleManagerException) {
        $existing = [];
      }
    }
    $form['#attached']['drupalSettings']['bibleAdminMusicForm'] = [
      'isNew' => $song === NULL,
      'maxBytes' => $limit,
      'documentMaxBytes' => min(BibleManager::MAX_DOCUMENT_BYTES, $this->phpUploadLimit()),
      'songs' => (object) $existing,
    ];

    $form['upload_file'] = [
      '#type' => 'file',
      '#title' => $song === NULL ? $this->t('The song file') : $this->t('Replace it with'),
      '#description' => ($song === NULL
        ? $this->t('An MP3 or WAV (sound) or MP4 (video) file of up to @size MB. A WAV is about ten times the size of an MP3 and slower to load on a phone, so an MP3 is better when you have one.', ['@size' => (int) ($limit / 1048576)])
        : $this->t('An MP3, WAV or MP4 of up to @limit MB. It replaces the present file when you press Save; the song keeps its id, details, words, published state and place in playlists. Leave this empty to keep the present file.', [
          '@limit' => (int) ($limit / 1048576),
        ])),
      '#attributes' => ['accept' => '.mp3,.wav,.mp4,audio/mpeg,audio/wav,audio/x-wav,video/mp4'],
    ];
    // On Edit, the present file in a box of its own with the field to replace it (2026-12-07, the owner's request:
    // the optional field at the top was easy to miss).
    if ($song !== NULL) {
      $field = $form['upload_file'];
      unset($form['upload_file']);
      $form['song_file'] = [
        '#type' => 'details',
        '#title' => $this->t('Song file'),
        '#open' => TRUE,
        'now' => [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => ($song['file_present'] ?? TRUE)
            ? $this->t('It has a file: @kind, @size MB.', [
              '@kind' => $song['kind'] === 'video' ? 'MP4 (video)' : ($song['media_type'] === 'audio/wav' ? 'WAV (sound)' : 'MP3 (sound)'),
              '@size' => number_format($song['file_size'] / 1048576, 1),
            ])
            : $this->t('Its file is missing from the music folder. Choose one below to put it back.'),
        ],
        'upload_file' => $field,
      ];
    }
    if ($song === NULL) {
      $form['id'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Id'),
        '#description' => $this->t('3 to 50 lowercase letters, digits and hyphens, such as amazing-grace. It names the song in the site\'s addresses and its file. Uploading again with the same id replaces that song.'),
        '#required' => TRUE,
        '#maxlength' => 50,
        '#size' => 30,
      ];
    }
    $form['title'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Title'),
      '#default_value' => $song['title'] ?? '',
      '#required' => TRUE,
      '#maxlength' => 200,
    ];
    $form['author'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Author'),
      '#description' => $this->t('Who wrote it, and who sings or plays it if you wish, for example "John Newton (words), piano by …". Optional.'),
      '#default_value' => $song['author'] ?? '',
      '#maxlength' => 200,
    ];
    $form['keywords'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Keywords'),
      '#description' => $this->t('Words or phrases, separated by commas, that a visitor might search for and that are not in the text itself, for example "recovery, addiction, step 4". The search pages find it by them. Optional.'),
      '#default_value' => $song['keywords'] ?? '',
      '#maxlength' => 500,
    ];
    // In the admin's editor (2026-12-08, the owner's request), like the other formatted boxes; words imported from
    // a document open in it with their formatting.
    $form['lyrics'] = GroupEditor::field(
      (string) $this->t('Words'),
      (string) (($song['lyrics_html'] ?? '') ?: ($song['lyrics'] ?? '')),
      16,
      FALSE,
      (string) $this->t('Shown under the player as written here: a new paragraph (Enter) for each verse, and Shift+Enter for a new line within it. Searched by the search page; a words file below is shown under them. Optional (for example for music without words).'),
    );
    $form['words_document'] = [
      '#type' => 'file',
      '#title' => $this->t('Words from a PDF, Word document or ebook (optional)'),
      '#description' => !empty($song['lyrics_html'])
        ? $this->t('The words above came from a document; change them in the editor, or choose another document to replace them.')
        : $this->t('A PDF (.pdf), Word document (.docx) or EPUB ebook (.epub) of up to @size MB: its text replaces the words above, and the music page shows it with its formatting (headings, bold, italic, lists, pictures). A scanned PDF is read by text recognition.', ['@size' => (int) (BibleManager::MAX_DOCUMENT_BYTES / 1048576)]),
      '#attributes' => ['accept' => '.pdf,.docx,.epub'],
    ];
    $hasWordsFile = !empty($song['words_kind']);
    if ($hasWordsFile) {
      // The PDF or picture in use, with a way to take it away, before the field that replaces it (2026-11-21).
      $kind = $song['words_kind'] === 'pdf' ? 'PDF' : $this->t('picture');
      $form['current_words'] = [
        '#type' => 'fieldset',
        '#title' => $this->t('The words as a @kind', ['@kind' => $kind]),
      ];
      $form['current_words']['about'] = [
        '#type' => 'item',
        '#markup' => $this->t('This song has a @kind of its words; the music page shows it below the typed words. It is also listed as “Remove the @kind” in the song’s menu on the music list.', ['@kind' => $kind]),
      ];
      $form['current_words']['remove_words'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Remove this @kind when I save', ['@kind' => $kind]),
        '#parents' => ['remove_words'],
      ];
    }
    $form['words_file'] = [
      '#type' => 'file',
      '#title' => $hasWordsFile ? $this->t('A new words file (optional)') : $this->t('The words as a PDF or picture (optional)'),
      '#description' => ($hasWordsFile
        ? $this->t('Leave this empty to keep the one above, or choose another to replace it.')
        : $this->t('For example a scan of the hymnal page: a PDF, PNG, JPEG, WebP or GIF of up to 1 GB. The music page shows it below the words typed above.')),
      '#attributes' => ['accept' => '.pdf,.png,.jpg,.jpeg,.webp,.gif,application/pdf,image/png,image/jpeg,image/webp,image/gif'],
      // A "Paste a picture" box under the field (js/paste-picture.js).
      '#attached' => ['library' => ['bible_admin/paste_picture']],
    ];

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $song === NULL ? $this->t('Upload the song') : $this->t('Save')];
    // A link drawn as a button (the admin theme's "button" class), so it sits beside the other button.
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.music'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    $isNew = $form_state->get('song_id') === NULL;
    $file = $this->uploadedFile();
    if ($file === NULL) {
      if ($isNew) {
        $form_state->setErrorByName('upload_file', $this->t('Choose an MP3, WAV or MP4 file to upload. (A file larger than the server allows also arrives empty.)'));
      }
    }
    elseif (!$file->isValid()) {
      $form_state->setErrorByName('upload_file', $this->t('The file could not be uploaded: @reason', ['@reason' => $file->getErrorMessage()]));
    }
    elseif (!in_array(strtolower($file->getClientOriginalExtension()), ['mp3', 'wav', 'mp4'], TRUE)) {
      $form_state->setErrorByName('upload_file', $this->t('The file must be an MP3 (.mp3), a WAV (.wav) or an MP4 (.mp4).'));
    }
    elseif ($file->getSize() > BibleManager::MAX_MUSIC_BYTES) {
      $form_state->setErrorByName('upload_file', $this->t('The file is larger than @size MB.', ['@size' => (int) (BibleManager::MAX_MUSIC_BYTES / 1048576)]));
    }
    $words = $this->uploadedFile('words_file');
    if ($words !== NULL) {
      if (!$words->isValid()) {
        $form_state->setErrorByName('words_file', $this->t('The words file could not be uploaded: @reason', ['@reason' => $words->getErrorMessage()]));
      }
      elseif (!in_array(strtolower($words->getClientOriginalExtension()), ['pdf', 'png', 'jpg', 'jpeg', 'webp', 'gif'], TRUE)) {
        $form_state->setErrorByName('words_file', $this->t('The words file must be a PDF or a picture (.png, .jpg, .webp or .gif).'));
      }
      elseif ($words->getSize() > BibleManager::MAX_DOCUMENT_BYTES) {
        $form_state->setErrorByName('words_file', $this->t('The words file is larger than 1 GB.'));
      }
    }
    $document = $this->uploadedFile('words_document');
    if ($document !== NULL) {
      if (!$document->isValid()) {
        $form_state->setErrorByName('words_document', $this->t('The document could not be uploaded: @reason', ['@reason' => $document->getErrorMessage()]));
      }
      elseif (!in_array(strtolower($document->getClientOriginalExtension()), ['pdf', 'docx', 'epub'], TRUE)) {
        $form_state->setErrorByName('words_document', $this->t('The document must be a PDF (.pdf), a Word document (.docx) or an EPUB ebook (.epub).'));
      }
      elseif ($document->getSize() > BibleManager::MAX_DOCUMENT_BYTES) {
        $form_state->setErrorByName('words_document', $this->t('The document is larger than @size MB.', ['@size' => (int) (BibleManager::MAX_DOCUMENT_BYTES / 1048576)]));
      }
    }
    if ($isNew && !preg_match(self::ID_PATTERN, strtolower(trim((string) $form_state->getValue('id'))))) {
      $form_state->setErrorByName('id', $this->t('The id must be 3 to 50 lowercase letters, digits and hyphens.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $songId = $form_state->get('song_id') ?? strtolower(trim((string) $form_state->getValue('id')));
    $details = [
      'title' => trim((string) $form_state->getValue('title')),
      'author' => trim((string) $form_state->getValue('author')),
      'keywords' => trim((string) $form_state->getValue('keywords')),
    ] + self::words($form_state->getValue('lyrics'));
    try {
      $song = $this->manager->saveMusic(
        $songId,
        $details,
        $this->uploadedFile(),
        $this->uploadedFile('words_file'),
        (bool) $form_state->getValue('remove_words'),
        $this->uploadedFile('words_document'),
      );
    }
    catch (BibleManagerException $exception) {
      // Stay on the form, with what was typed, so it can be corrected (the file has to be chosen again).
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($song['is_published']
      ? $this->t('Saved “@title”.', ['@title' => $song['title']])
      : $this->t('Saved “@title”. It is hidden until you publish it.', ['@title' => $song['title']]));
    // Sent by js/upload-progress.js: it goes to the list itself, so the message above is shown there (a
    // redirect would be followed inside the request and its page, with the message, never seen).
    if ($this->getRequest()->headers->get('X-Bible-Admin-Upload') === '1') {
      $form_state->setResponse(new JsonResponse(['redirect' => Url::fromRoute('bible_admin.music')->toString()]));
      return;
    }
    $form_state->setRedirect('bible_admin.music');
  }

  /**
   * The words for the tool: lyrics_html from the editor, or lyrics from the plain box.
   */
  public static function words(mixed $value): array {
    $words = GroupEditor::value($value);
    return isset($words['html']) ? ['lyrics_html' => $words['html']] : ['lyrics' => $words['text']];
  }

  private function uploadedFile(string $field = 'upload_file'): ?UploadedFile {
    $files = $this->getRequest()->files->get('files');
    $file = is_array($files) ? ($files[$field] ?? NULL) : NULL;
    return $file instanceof UploadedFile ? $file : NULL;
  }

  /**
   * PHP's own upload limit on this server (upload_max_filesize), in bytes.
   */
  private function phpUploadLimit(): int {
    $value = trim((string) ini_get('upload_max_filesize'));
    $number = (int) $value;
    return match (strtoupper(substr($value, -1))) {
      'G' => $number * 1073741824,
      'M' => $number * 1048576,
      'K' => $number * 1024,
      default => $number,
    };
  }

}
