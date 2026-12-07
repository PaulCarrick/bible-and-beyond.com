<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\Controller\LibraryListController;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;
use Symfony\Component\HttpFoundation\JsonResponse;

/**
 * Changes the details of a commentary, devotional or Other book: its name, its short name or author, its
 * translator, its source and its credit line, its audio book, and (for an uploaded one) its text, from a new file
 * read as on the Upload form. The published state stays as it is.
 *
 * The Python tool (ml-service/scripts/manage_library.py update) checks everything again.
 */
class LibraryEditForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_library_edit';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $collection = 'books', string $item_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    $about = LibraryListController::COLLECTIONS[$collection];
    $back = Url::fromRoute('bible_admin.library', ['collection' => $collection]);
    try {
      $item = $this->manager->getLibraryItem($about['kind'], $item_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the list'), '#url' => $back]];
    }
    $form_state->set('collection', $collection);
    $form_state->set('item_id', $item['id']);
    $isCommentary = $about['kind'] === 'commentary';

    $form['about'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('The @one %id (@status). Its details change here; its text stays as it is unless you choose a new file for it below.', [
        '@one' => $about['one'],
        '%id' => $item['id'],
        '@status' => $item['is_published'] ? $this->t('published') : $this->t('hidden'),
      ]) . ' ' . ($item['refreshable']
        ? $this->t('It is loaded from its source, so Refresh puts back the details from there.')
        : $this->t('Uploading its file again replaces these details with the ones typed on the Upload form.')),
    ];
    $form['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Name'),
      '#default_value' => $item['name'],
      '#required' => TRUE,
      '#maxlength' => 200,
    ];
    if ($isCommentary) {
      $form['short_name'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Short name'),
        '#description' => $this->t('Used on the tabs of the Commentaries window, such as Matthew Henry.'),
        '#default_value' => $item['short_name'],
        '#required' => TRUE,
        '#maxlength' => 40,
      ];
    }
    else {
      $form['author'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Author'),
        '#default_value' => $item['author'],
        '#required' => TRUE,
        '#maxlength' => 200,
      ];
      $form['translator'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Translator (optional)'),
        '#default_value' => $item['translator'],
        '#maxlength' => 200,
      ];
    }
    $form['source_name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Source'),
      '#description' => $this->t('Where the text comes from, such as Project Gutenberg. It is named in the credit.'),
      '#default_value' => $item['source_name'],
      '#required' => TRUE,
      '#maxlength' => 200,
    ];
    $form['source_url'] = [
      '#type' => 'url',
      '#title' => $this->t('Source address (optional)'),
      '#default_value' => $item['source_url'],
      '#maxlength' => 500,
    ];
    if ($isCommentary) {
      $form['license_url'] = [
        '#type' => 'url',
        '#title' => $this->t('License address'),
        '#description' => $this->t('Empty for the Public Domain Mark.'),
        '#default_value' => $item['license_url'],
        '#maxlength' => 500,
      ];
    }
    else {
      $form['credit'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Credit line (optional)'),
        '#description' => $this->t('Shown under the text instead of "... is in the public domain", for a text that is not an old public-domain edition. Empty for the usual line.'),
        '#default_value' => $item['credit'],
        '#maxlength' => 500,
      ];
      $form['keywords'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Keywords'),
        '#description' => $this->t('Words or phrases, separated by commas, that a visitor might search for and that are not in the text itself, for example "recovery, addiction, step 4". The search pages find it by them. A match lists it by its first chapter or reading. Empty for none.'),
        '#default_value' => $item['keywords'] ?? '',
        '#maxlength' => 500,
      ];
    }
    // The file its text was read from, and a new one to replace the text (2026-12-07, the owner's request). Not for
    // the texts loaded from their source: Refresh reloads those.
    $form_state->set('replaceable', !$item['refreshable']);
    if (!$item['refreshable']) {
      $form['#attributes']['class'][] = 'bible-admin-upload-progress-form';
      $form['#attached']['library'][] = 'bible_admin/upload_progress';
      $form['text_file'] = [
        '#type' => 'details',
        '#title' => $this->t('Text file'),
        '#open' => TRUE,
        'now' => [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => $this->currentFile($item['uploaded_file'] ?? NULL),
        ],
        'upload_file' => [
          '#type' => 'file',
          '#title' => $this->t('Replace the text with'),
          '#description' => $this->t('A PDF (.pdf), Word document (.docx), EPUB ebook (.epub) or a .txt or .tsv file in the Upload form\'s format, of up to @size MB. It is read as on the Upload form, with the details above, and replaces the whole text when you press Save; the @one keeps its published state, notes and audio book. Visitors\' notes on a chapter or verse that is no longer there stay on their My notes page.', [
            '@size' => (int) (BibleManager::MAX_DOCUMENT_BYTES / 1048576),
            '@one' => $about['one'],
          ]),
          '#attributes' => ['accept' => '.pdf,.docx,.epub,.txt,.tsv'],
        ],
      ];
      if ($isCommentary) {
        $form['text_file']['passage'] = [
          '#type' => 'textfield',
          '#title' => $this->t('Passage (PDF, Word or EPUB with no passage headings)'),
          '#description' => $this->t('The passage the whole document is about, such as John 3 or Romans 8:1-11, when its headings do not name passages.'),
          '#maxlength' => 100,
        ];
      }
      else {
        $form['text_file']['whole'] = [
          '#type' => 'checkbox',
          '#title' => $this->t('Keep a PDF, Word document or ebook as one chapter'),
          '#description' => $this->t('Its headings stay inside the chapter instead of starting new ones.'),
          '#default_value' => ($item['chapters'] ?? 0) === 1,
        ];
      }
      $form['text_file']['original_pages'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Preserve original pages (PDF only)'),
        '#description' => $this->t('Each page is also kept as a picture, which the reader can show in place of the text.'),
      ];
    }
    // The audio book of an Other book or a commentary (2026-12-03), played on the site beside its Read button.
    if (in_array($about['kind'], ['book', 'commentary'], TRUE)) {
      $form_state->set('has_audio', !empty($item['audio']));
      $form['#attributes']['class'][] = 'bible-admin-upload-progress-form';
      $form['#attached']['library'][] = 'bible_admin/upload_progress';
      $form['audio'] = [
        '#type' => 'details',
        '#title' => $this->t('Audio book'),
        '#open' => TRUE,
        'now' => [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => !empty($item['audio'])
            ? $this->t('It has one: @type, @size MB. The site shows "Play audio book" beside its Read button.', [
              '@type' => $item['audio']['media_type'] === 'audio/wav' ? 'WAV' : 'MP3',
              '@size' => number_format(((int) $item['audio']['size']) / 1048576, 1),
            ])
            : $this->t('None yet. Choose an MP3 or WAV to add one: the site then shows "Play audio book" beside its Read button.'),
        ],
        'audio_file' => [
          '#type' => 'file',
          '#title' => !empty($item['audio']) ? $this->t('Replace it with') : $this->t('Add an audio book'),
          '#description' => $this->t('An MP3 (.mp3) or WAV (.wav) of up to @size MB. It is saved when you press Save.', ['@size' => (int) (BibleManager::MAX_MUSIC_BYTES / 1048576)]),
          '#attributes' => ['accept' => '.mp3,.wav,audio/mpeg,audio/wav'],
        ],
        'remove_audio' => !empty($item['audio']) ? [
          '#type' => 'checkbox',
          '#title' => $this->t('Remove the audio book when I save'),
        ] : [],
      ];
    }
    // An Other resource or a devotional by chapter can be made one chapter (2026-12-05: PDFs imported without
    // "Keep as one chapter" had chapter names made of misread headings). It asks first (ChangeLibraryForm).
    if (($item['chapters'] ?? 0) > 1) {
      $form['chapters'] = [
        '#type' => 'details',
        '#title' => $this->t('Chapters'),
        '#open' => TRUE,
        'now' => [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => $this->t('It has @count chapters. If they were cut up wrongly (for example a PDF whose chapter names are misread headings), it can be made one chapter named after it, with all its text and, if it kept them, all its original pages.', ['@count' => $item['chapters']]),
        ],
        'whole' => [
          '#type' => 'link',
          '#title' => $this->t('Make it one chapter…'),
          '#url' => Url::fromRoute('bible_admin.library_change', ['collection' => $collection, 'action' => 'whole', 'item_id' => $item['id']]),
          '#attributes' => ['class' => ['button']],
        ],
      ];
    }
    $form['actions'] = [
      '#type' => 'actions',
      'submit' => ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'],
      'cancel' => [
        '#type' => 'link',
        '#title' => $this->t('Cancel'),
        '#url' => $back,
        '#attributes' => ['class' => ['button']],
      ],
    ];
    return $form;
  }

  /**
   * The line saying which file the text was last uploaded from.
   */
  private function currentFile(?array $file): string {
    if ($file === NULL) {
      return (string) $this->t('The name of the file its text came from was not recorded (it was uploaded before December 7, 2026). Choose a file below to replace the text.');
    }
    $when = $file['uploaded_at'] ? strtotime($file['uploaded_at']) : FALSE;
    return (string) $this->t('Its text was read from %name (@size MB)@when. The file itself is not kept.', [
      '%name' => $file['name'],
      '@size' => number_format(((int) $file['size']) / 1048576, 1),
      '@when' => $when ? ', ' . $this->t('uploaded @date', ['@date' => \Drupal::service('date.formatter')->format($when, 'medium')]) : '',
    ]);
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    $file = $this->uploadedFile('upload_file');
    if ($file === NULL || !$form_state->get('replaceable')) {
      return;
    }
    $extension = strtolower($file->getClientOriginalExtension());
    if (!$file->isValid()) {
      $form_state->setErrorByName('upload_file', $this->t('The file could not be uploaded: @reason', ['@reason' => $file->getErrorMessage()]));
    }
    elseif (in_array($extension, ['mobi', 'azw', 'azw3', 'kfx', 'prc'], TRUE)) {
      $form_state->setErrorByName('upload_file', $this->t('Kindle files (.mobi, .azw, .azw3, .kfx) cannot be read here. If the book is not locked, convert it to EPUB with the free Calibre app and upload the .epub.'));
    }
    elseif (!in_array($extension, ['txt', 'tsv', 'pdf', 'docx', 'epub'], TRUE)) {
      $form_state->setErrorByName('upload_file', $this->t('The file must be a .txt or .tsv file, a PDF (.pdf), a Word document (.docx) or an EPUB ebook (.epub). An old .doc file must be saved again as .docx.'));
    }
    elseif ($file->getSize() === 0) {
      $form_state->setErrorByName('upload_file', $this->t('The file is empty.'));
    }
    elseif ($file->getSize() > (in_array($extension, ['pdf', 'docx', 'epub'], TRUE) ? BibleManager::MAX_DOCUMENT_BYTES : BibleManager::MAX_UPLOAD_BYTES)) {
      $form_state->setErrorByName('upload_file', $this->t('The file is too large.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $collection = $form_state->get('collection');
    $about = LibraryListController::COLLECTIONS[$collection];
    $fields = $about['kind'] === 'commentary'
      ? ['name', 'short_name', 'source_name', 'source_url', 'license_url']
      : ['name', 'author', 'translator', 'source_name', 'source_url', 'credit', 'keywords'];
    $details = [];
    foreach ($fields as $field) {
      $details[$field] = trim((string) $form_state->getValue($field));
    }
    try {
      $item = $this->manager->updateLibraryItem($about['kind'], $form_state->get('item_id'), $details);
      // A new text file replaces the text, read with the details just saved; the published state stays.
      $text = $form_state->get('replaceable') ? $this->uploadedFile('upload_file') : NULL;
      $replaced = NULL;
      if ($text !== NULL) {
        $replaced = $this->manager->importLibraryUpload($text, [
          ...$details,
          'collection' => $collection,
          'kind' => $about['kind'],
          'id' => $item['id'],
          'devotional_kind' => (string) ($item['devotional_kind'] ?? ''),
          'passage' => trim((string) $form_state->getValue('passage')),
          'whole' => (bool) $form_state->getValue('whole'),
          'original_pages' => (bool) $form_state->getValue('original_pages'),
        ]);
      }
      // The audio book: a new file replaces it; the box takes it away.
      $audio = $this->uploadedFile('audio_file');
      if ($audio !== NULL) {
        $this->manager->setLibraryAudio($about['kind'], $form_state->get('item_id'), $audio);
      }
      elseif ($form_state->get('has_audio') && $form_state->getValue('remove_audio')) {
        $this->manager->removeLibraryAudio($about['kind'], $form_state->get('item_id'));
      }
    }
    catch (BibleManagerException $exception) {
      // Stay on the form, with what was typed, so it can be corrected.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($replaced !== NULL
      ? $this->t('Saved the details of “@name” and replaced its text with @file (@count entries).', ['@name' => $item['name'], '@file' => $text->getClientOriginalName(), '@count' => $replaced['count']])
      : $this->t('Saved the details of “@name”.', ['@name' => $item['name']]));
    // Sent by js/upload-progress.js: it goes to the list itself.
    if ($this->getRequest()->headers->get('X-Bible-Admin-Upload') === '1') {
      $form_state->setResponse(new JsonResponse(['redirect' => Url::fromRoute('bible_admin.library', ['collection' => $collection])->toString()]));
      return;
    }
    $form_state->setRedirect('bible_admin.library', ['collection' => $collection]);
  }

  private function uploadedFile(string $field): ?UploadedFile {
    $files = $this->getRequest()->files->get('files');
    $file = is_array($files) ? ($files[$field] ?? NULL) : NULL;
    return $file instanceof UploadedFile ? $file : NULL;
  }

}
