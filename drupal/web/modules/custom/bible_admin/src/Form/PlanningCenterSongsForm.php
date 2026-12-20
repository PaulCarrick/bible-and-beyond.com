<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Component\Utility\Html;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\Cookie;

/**
 * Planning Center Songs, under Contents (2026-12-19, the owner's request). Sync songs (also at the end of every
 * finished Planning Center sync) reads only the songs' names and what each arrangement has: Planning Center's
 * lyrics and chord chart text and the arrangement's files. A new song is added with all its arrangements, and a new
 * arrangement of a song already here is added; nothing else is changed, and nothing is deleted on either side.
 *
 * The page has one multi-select for each kind of material (Lyrics, Chord charts, Scores, Audio, Other attachments);
 * items may be chosen from any of them. "Download the chosen items" gives one zip: each item is taken from the
 * cache when it was downloaded before, else fetched from Planning Center and kept in the cache. A "Find songs" box
 * above the lists narrows all of them as you type (2026-12-19, the owner's request), in the browser.
 *
 * The files and links attached to the songs of recent and coming plans (an MP3, a YouTube or Spotify link; the
 * owner's request the same day, "just list them don't download them unless the admin requests it") are listed too:
 * the files in a "Files from plans" list downloaded like the others, the links as links opening in a new tab.
 */
class PlanningCenterSongsForm extends FormBase {

  /**
   * Seconds between reloads while Sync songs runs.
   */
  private const RELOAD_SECONDS = 5;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_planning_center_songs';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    $form['intro'] = [
      '#markup' => '<p>' . $this->t('The songs in Planning Center and what each arrangement has: its lyrics and chord chart, and its files (scores, lead and vocal sheets, chord charts, audio and other attachments). Sync songs adds new songs with all their arrangements, and new arrangements of songs already here. It changes and deletes nothing, here or in Planning Center. It also runs at the end of each Planning Center sync. It also lists the files and links attached to the songs of the last few and the next few plans, without downloading them.') . '</p><p>' . $this->t('Choose items from one list or from several (hold Ctrl, or Cmd on a Mac, to choose more than one), then download them: one item comes as its own file, several as one zip. Each item is fetched from Planning Center the first time and kept, so the next download of it comes from here. Lyrics are for projection under the church\'s CCLI licence.') . '</p>',
    ];

    try {
      $songs = $this->manager->planningCenterSongs();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $sync = is_array($songs['sync'] ?? NULL) ? $songs['sync'] : [];
    $running = ($sync['state'] ?? '') === 'running';
    $request = $this->getRequest();
    if ($running) {
      // Reloads with ?sync=watching, so the page that sees it finish can say so.
      $form['#attached']['html_head'][] = [
        ['#tag' => 'meta', '#attributes' => [
          'http-equiv' => 'refresh',
          'content' => self::RELOAD_SECONDS . ';url=' . $request->getPathInfo() . '?sync=watching',
        ]],
        'bible_admin_planning_center_songs_reload',
      ];
    }
    elseif ($request->query->get('sync') === 'watching' && in_array($sync['state'] ?? '', ['finished', 'failed'], TRUE)) {
      $finishedAt = strtotime((string) ($sync['finished_at'] ?? '')) ?: 0;
      if (time() - $finishedAt < 300) {
        if (($sync['state'] ?? '') === 'finished') {
          $this->messenger()->addStatus($this->t('Sync songs is done: @summary', ['@summary' => (string) ($sync['summary'] ?? '')]));
        }
        else {
          $this->messenger()->addError($this->t('Sync songs did not finish: @error', ['@error' => (string) ($sync['error'] ?? '')]));
        }
      }
    }

    $form['state'] = [
      '#type' => 'item',
      '#title' => $this->t('Sync songs'),
      '#markup' => $this->stateText($sync),
    ];
    $form['sync'] = ['#type' => 'actions'];
    $form['sync']['start'] = [
      '#type' => 'submit',
      '#value' => $this->t('Sync songs'),
      '#name' => 'sync',
      '#disabled' => $running,
      '#limit_validation_errors' => [],
      '#submit' => ['::startSync'],
    ];

    $problems = is_array($sync['problems'] ?? NULL) ? $sync['problems'] : [];
    if ($problems) {
      $form['problems'] = [
        '#type' => 'details',
        '#title' => $this->t('Not synced (@count)', ['@count' => count($problems)]),
        '#open' => FALSE,
        'list' => ['#theme' => 'item_list', '#items' => array_map(
          fn($problem): string => is_array($problem) ? ((string) ($problem['song'] ?? '') . ': ' . (string) ($problem['reason'] ?? '')) : (string) $problem,
          $problems,
        )],
      ];
    }

    $form['counts'] = [
      '#markup' => '<p>' . $this->t('@songs songs and @arrangements arrangements from Planning Center.', [
        '@songs' => (int) ($songs['songs'] ?? 0),
        '@arrangements' => (int) ($songs['arrangements'] ?? 0),
      ]) . '</p>',
    ];

    $lists = is_array($songs['lists'] ?? NULL) ? $songs['lists'] : [];
    $any = FALSE;
    // Narrows every list as you type (js/planning-center-songs.js); chosen items stay. Not sent with the form.
    $form['find'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Find songs'),
      '#description' => $this->t('Type part of a song, arrangement or file name; each list keeps only what has every word. Items you have chosen stay.'),
      '#size' => 40,
      '#attributes' => ['data-song-filter' => '', 'autocomplete' => 'off', 'placeholder' => $this->t('Song, arrangement or file')],
      '#field_suffix' => '<span data-song-filter-count aria-live="polite"></span>',
    ];
    $form['#attached']['library'][] = 'bible_admin/planning_center_songs';
    $form['lists'] = ['#tree' => TRUE];
    foreach ($lists as $kind => $list) {
      $items = is_array($list['items'] ?? NULL) ? $list['items'] : [];
      if (!$items) {
        continue;
      }
      $any = TRUE;
      $options = [];
      foreach ($items as $item) {
        $label = (string) ($item['label'] ?? '');
        $options[(string) $item['id']] = !empty($item['cached']) ? $this->t('@label (kept here)', ['@label' => $label]) : $label;
      }
      $form['lists'][$kind] = [
        '#type' => 'select',
        '#title' => $this->t('@name (@count)', ['@name' => (string) ($list['name'] ?? $kind), '@count' => count($options)]),
        '#options' => $options,
        '#multiple' => TRUE,
        '#size' => min(12, max(4, count($options))),
        '#attributes' => ['style' => 'width: 100%; max-width: 60rem;', 'data-song-list' => ''],
      ];
    }

    // Files on the songs of plans, chosen and downloaded like the others ("p" and a number).
    $planFiles = is_array($songs['plan_files'] ?? NULL) ? $songs['plan_files'] : [];
    if ($planFiles) {
      $any = TRUE;
      $options = [];
      foreach ($planFiles as $item) {
        $label = (string) ($item['label'] ?? '');
        $options[(string) $item['id']] = !empty($item['cached']) ? $this->t('@label (kept here)', ['@label' => $label]) : $label;
      }
      $form['lists']['plan_files'] = [
        '#type' => 'select',
        '#title' => $this->t('Files from plans (@count)', ['@count' => count($options)]),
        '#description' => $this->t('Files attached to the songs of plans, such as an MP3. Each is fetched from Planning Center only when you download it.'),
        '#options' => $options,
        '#multiple' => TRUE,
        '#size' => min(12, max(4, count($options))),
        '#attributes' => ['style' => 'width: 100%; max-width: 60rem;', 'data-song-list' => ''],
      ];
    }

    // Links on the songs' arrangements and on the songs of plans (a Spotify track, a YouTube video, a web page):
    // shown as links only.
    $linkSections = [
      'song_links' => $this->t('Links on songs'),
      'plan_links' => $this->t('Links from plans'),
    ];
    foreach ($linkSections as $section => $sectionTitle) {
      $links = is_array($songs[$section] ?? NULL) ? $songs[$section] : [];
      if (!$links) {
        continue;
      }
      $items = [];
      foreach ($links as $link) {
        $url = (string) ($link['url'] ?? '');
        if (!preg_match('#^https?://#i', $url)) {
          continue;
        }
        $items[] = [
          '#type' => 'html_tag',
          '#tag' => 'a',
          '#value' => Html::escape((string) ($link['label'] ?? $url)),
          '#attributes' => ['href' => $url, 'target' => '_blank', 'rel' => 'noopener noreferrer'],
          '#wrapper_attributes' => ['data-song-link' => ''],
        ];
      }
      if ($items) {
        $form[$section] = [
          '#type' => 'details',
          '#title' => $this->t('@title (@count)', ['@title' => $sectionTitle, '@count' => count($items)]),
          '#open' => TRUE,
          // A box about as tall as the lists above, scrolling like them.
          'list' => [
            '#theme' => 'item_list',
            '#items' => $items,
            '#attributes' => [
              'data-song-links' => '',
              'style' => 'max-height: 18rem; overflow-y: auto; max-width: 60rem; margin: 0; padding: 0.4rem 0.6rem 0.4rem 1.8rem; border: 1px solid #919297; border-radius: 4px;',
            ],
          ],
        ];
      }
    }

    if (!$any) {
      $form['none'] = [
        '#markup' => '<p>' . $this->t('No songs yet. Press Sync songs to bring in the songs from Planning Center.') . '</p>',
      ];
      return $form;
    }

    // Set by js/planning-center-songs.js for each download and sent back as a cookie with the file, so the page knows
    // the download has come and reloads with nothing chosen. Browsers must not put old choices back on a reload.
    $form['download_token'] = [
      '#type' => 'hidden',
      '#default_value' => '',
      '#attributes' => ['data-song-download-token' => ''],
    ];
    $form['#attributes']['autocomplete'] = 'off';
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['download'] = [
      '#type' => 'submit',
      '#value' => $this->t('Download the chosen items'),
      '#name' => 'download',
      '#button_type' => 'primary',
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if (($form_state->getTriggeringElement()['#name'] ?? '') !== 'download') {
      return;
    }
    if (!$this->chosen($form_state)) {
      $form_state->setErrorByName('lists', $this->t('Choose at least one item to download.'));
    }
  }

  public function startSync(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->startPlanningCenterSongSync();
      $this->messenger()->addStatus($this->t('Sync songs has started. This page shows how far it has got and says when it is done.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $result = $this->manager->downloadPlanningCenterSongItems($this->chosen($form_state));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $path = (string) ($result['path'] ?? '');
    $keep = !empty($result['keep']);
    if ($path === '' || !is_file($path) || (!$keep && !preg_match('/\.zip$/', $path))) {
      $this->messenger()->addError($this->t('The download could not be made.'));
      $form_state->setRebuild();
      return;
    }
    // Items that could not be fetched are named on the next page shown (the page reloads after the download).
    foreach (array_slice(is_array($result['problems'] ?? NULL) ? $result['problems'] : [], 0, 10) as $problem) {
      $this->messenger()->addWarning($this->t('Not downloaded: @label (@reason)', [
        '@label' => (string) ($problem['label'] ?? ''),
        '@reason' => (string) ($problem['reason'] ?? ''),
      ]));
    }
    $contentType = (string) ($result['content_type'] ?? '');
    if (!preg_match('#^[\w.+-]+/[\w.+-]+(; charset=utf-8)?$#', $contentType)) {
      $contentType = $keep ? 'application/octet-stream' : 'application/zip';
    }
    $response = new BinaryFileResponse($path, 200, [
      'Content-Type' => $contentType,
      'Cache-Control' => 'private, no-store',
      'X-Content-Type-Options' => 'nosniff',
    ], FALSE);
    $name = (string) ($result['name'] ?? '') ?: 'planning-center-songs.zip';
    $plain = preg_replace('/[^\x20-\x7e]/', '_', $name);
    $plain = str_replace(['%', '/', '\\', '"'], '_', $plain);
    $response->setContentDisposition('attachment', $name, $plain);
    // A file kept in the cache (one item) must stay there; a zip made for this download goes once sent.
    $response->deleteFileAfterSend(!$keep);
    $token = (string) $form_state->getValue('download_token');
    if (preg_match('/^[A-Za-z0-9]{8,40}$/', $token)) {
      $response->headers->setCookie(Cookie::create('bible_admin_song_download', $token, time() + 120, '/', NULL, NULL, FALSE, FALSE, Cookie::SAMESITE_STRICT));
    }
    $form_state->setResponse($response);
  }

  /**
   * The ids chosen in all the lists together.
   */
  private function chosen(FormStateInterface $form_state): array {
    $ids = [];
    foreach ((array) $form_state->getValue('lists', []) as $values) {
      foreach ((array) $values as $id) {
        $id = (string) $id;
        if (preg_match('/^p?[0-9]{1,9}$/', $id)) {
          $ids[$id] = $id;
        }
      }
    }
    return array_values($ids);
  }

  /**
   * How Sync songs is going, or how it last went, in one sentence.
   */
  private function stateText(array $sync): string {
    $state = (string) ($sync['state'] ?? 'none');
    $started = $this->when((string) ($sync['started_at'] ?? ''));
    $finished = $this->when((string) ($sync['finished_at'] ?? ''));
    return match ($state) {
      'running' => (string) $this->t('Running (begun @started). @progress This page reloads by itself.', [
        '@started' => $started,
        '@progress' => $this->progressText(is_array($sync['progress'] ?? NULL) ? $sync['progress'] : []),
      ]),
      'finished' => (string) $this->t('The last one finished @finished: @summary', ['@finished' => $finished, '@summary' => (string) ($sync['summary'] ?? '')]),
      'failed' => (string) $this->t('The last one, begun @started, did not finish: @error', ['@started' => $started, '@error' => (string) ($sync['error'] ?? '')]),
      default => (string) $this->t('Not run yet from this page (the Planning Center sync also brings in new songs).'),
    };
  }

  /**
   * How far a running sync has got: "Syncing song 120 of 734." and so on.
   */
  private function progressText(array $progress): string {
    $values = ['@done' => (int) ($progress['done'] ?? 0), '@total' => (int) ($progress['total'] ?? 0)];
    return match ((string) ($progress['step'] ?? '')) {
      'songs' => (string) $this->t('Syncing song @done of @total.', $values),
      'arrangements' => (string) $this->t('Reading the files and links of arrangement @done of @total.', $values),
      'plans' => (string) $this->t('Reading the files on plans: service type @done of @total.', $values),
      default => (string) $this->t('Starting.'),
    };
  }

  private function when(string $iso): string {
    if ($iso === '' || ($time = strtotime($iso)) === FALSE) {
      return '';
    }
    return \Drupal::service('date.formatter')->format($time, 'custom', 'D, M j, Y g:i A');
  }

}
