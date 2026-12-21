<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The songs of the Christian music section, with Publish or Hide, Edit and Delete for each.
 */
class MusicListController extends ControllerBase {

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function build(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('The songs of the Christian music section: an MP3 or WAV (sound) or MP4 (video) file each, with its title, author and words. A new song is hidden until you publish it; the section appears on the site once a song is published. Only upload recordings that are in the public domain or that you have permission to publish. The files are kept in the music folder set on the Site settings screen. <strong>Add a Spotify item</strong> adds a song, album or playlist on Spotify instead of a file: the site shows Spotify\'s own player for it (full songs for visitors signed in to Spotify in their browser, 30-second previews for others).'),
      ],
      // Several files at once, each a new song named after its file (js/bulk-upload.js).
      'bulk' => BulkUploadController::area('music'),
    ];

    try {
      $songs = $this->manager->listMusic();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    $rows = [];
    foreach ($songs as $song) {
      $change = fn (string $action) => Url::fromRoute('bible_admin.music_change', ['action' => $action, 'song_id' => $song['id']]);
      $links = [
        $song['is_published']
          ? ['title' => $this->t('Hide'), 'url' => $change('unpublish')]
          : ['title' => $this->t('Publish'), 'url' => $change('publish')],
        ['title' => $this->t('Edit'), 'url' => Url::fromRoute($song['kind'] === 'spotify' ? 'bible_admin.music_spotify_edit' : 'bible_admin.music_edit', ['song_id' => $song['id']])],
        ['title' => $this->t('Delete'), 'url' => $change('delete')],
      ];
      if ($song['words_kind'] !== NULL) {
        // Before Delete, so it is not mistaken for deleting the song.
        array_splice($links, 2, 0, [[
          'title' => $song['words_kind'] === 'pdf' ? $this->t('Remove the PDF') : $this->t('Remove the picture'),
          'url' => $change('remove-words'),
        ]]);
      }
      $status = $song['is_published'] ? $this->t('Published') : $this->t('Hidden');
      if (!$song['file_present']) {
        $status = $this->t('@status. The file is missing from the music folder.', ['@status' => $status]);
      }
      if ($song['words_kind'] !== NULL && !$song['words_file_present']) {
        $status = $this->t('@status. The words file is missing from the music folder.', ['@status' => $status]);
      }
      $rows[] = [
        ['data' => EditLink::title((string) $song['title'], Url::fromRoute($song['kind'] === 'spotify' ? 'bible_admin.music_spotify_edit' : 'bible_admin.music_edit', ['song_id' => $song['id']]), 'Link: /music?song=' . $song['id'])],
        ['data' => ['#plain_text' => $song['author']]],
        ['data' => ['#plain_text' => match ($song['kind']) {
          'video' => $this->t('Video (MP4)'),
          'spotify' => $this->t('Spotify'),
          default => ($song['media_type'] ?? '') === 'audio/wav' ? $this->t('Sound (WAV)') : $this->t('Sound (MP3)'),
        }]],
        ['data' => ['#plain_text' => $song['kind'] === 'spotify' ? '—' : number_format($song['file_size'] / 1048576, 1) . ' MB']],
        ['data' => ['#plain_text' => match (TRUE) {
          $song['words_kind'] === 'pdf' => $this->t('PDF'),
          $song['words_kind'] === 'image' => $this->t('Picture'),
          $song['lyrics'] !== '' => $this->t('Typed'),
          default => $this->t('None'),
        }]],
        ['data' => ['#plain_text' => (string) $status]],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }

    // A box that filters the list as you type (ListFilter; 2026-12-02, the owner's request).
    $build['filter'] = ListFilter::element((string) $this->t('Title, author or id contains'));
    $build['table'] = [
      '#type' => 'table',
      '#header' => [
        $this->t('Title'),
        $this->t('Author'),
        $this->t('Kind'),
        $this->t('Size'),
        $this->t('Words'),
        $this->t('Status'),
        ['data' => $this->t('Operations'), 'data-no-sort' => 'true'],
      ],
      '#rows' => $rows,
      // Click a header to sort by it (js/sortable-table.js): again to reverse, a third time to clear.
      '#attributes' => ['class' => ['bible-admin-sortable', ListFilter::TABLE_CLASS]],
      '#attached' => ['library' => ['bible_admin/sortable_table']],
      '#empty' => $this->t('There are no songs yet. Use "Upload a song" to add one.'),
    ];
    return $build;
  }

}
