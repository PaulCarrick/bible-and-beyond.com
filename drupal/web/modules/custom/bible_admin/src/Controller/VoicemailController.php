<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

/**
 * The Voicemail page (added 2026-12-02 at the owner's request; voicemail.py): messages left by people who called
 * the site's voice number when no admin page answered. Each row plays its message (the audio is read from the
 * voicemail folder by Drupal itself, never public), marks it heard the first time it is played (js/voicemail.js),
 * and has Call back (the Call box, CallPersonForm) and Delete.
 */
class VoicemailController extends ControllerBase {

  public function __construct(protected BibleManager $manager, protected DateFormatterInterface $dateFormatter) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('date.formatter'));
  }

  public function list(): array {
    $build = ['#cache' => ['max-age' => 0]];
    try {
      $listing = $this->manager->listVoicemail();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $build['intro'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('When someone calls the site\'s number and no admin page answers (or none has Answer calls on), they can leave a message of up to three minutes. Playing a message marks it heard.'),
    ];
    // Who is emailed about each new message (VoicemailRecipientsForm; 2026-12-02).
    $build['recipients'] = $this->formBuilder()->getForm('\Drupal\bible_admin\Form\VoicemailRecipientsForm');
    $build['count'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural(count($listing['messages']), 'One message', '@count messages') . ($listing['new'] ? ', ' . $this->formatPlural((int) $listing['new'], 'one new', '@count new') : '') . '.',
    ];
    $canCall = $this->currentUser()->hasPermission('place voice calls');
    $rows = [];
    foreach ($listing['messages'] as $message) {
      $id = (int) $message['id'];
      $caller = $message['name'] !== '' ? $message['name'] . ' (' . $message['number'] . ')' : $message['number'];
      $player = $message['file_exists']
        ? [
          '#type' => 'html_tag',
          '#tag' => 'audio',
          '#value' => '',
          '#attributes' => [
            'controls' => 'controls',
            'preload' => 'none',
            'src' => Url::fromRoute('bible_admin.voicemail_audio', ['voicemail_id' => $id])->toString(),
            'data-voicemail-heard' => Url::fromRoute('bible_admin.voicemail_heard', ['voicemail_id' => $id])->toString(),
            'data-voicemail-new' => $message['heard_at'] ? '' : 'new',
          ],
        ]
        : ['#plain_text' => (string) $this->t('(the recording is missing)')];
      $actions = ['#type' => 'container', '#attributes' => ['class' => ['bible-admin-voicemail-actions']]];
      if ($canCall) {
        $actions['call'] = [
          '#type' => 'link',
          '#title' => $this->t('Call back'),
          '#url' => Url::fromRoute('bible_admin.voicemail_call', ['voicemail_id' => $id]),
          '#attributes' => [
            'class' => ['button', 'button--small', 'button--primary', 'use-ajax'],
            'data-dialog-type' => 'modal',
            'data-dialog-options' => json_encode(['width' => 600, 'title' => (string) $this->t('Call back @caller', ['@caller' => $caller])]),
          ],
        ];
      }
      $actions['delete'] = [
        '#type' => 'link',
        '#title' => $this->t('Delete'),
        '#url' => Url::fromRoute('bible_admin.voicemail_delete', ['voicemail_id' => $id]),
        '#attributes' => ['class' => ['button', 'button--small']],
      ];
      $rows[] = [
        'class' => $message['heard_at'] ? [] : ['is-new'],
        'data' => [
          ['data' => ['#markup' => $this->formatDate($message['received_at']) . ($message['heard_at'] ? '' : ' <strong class="bible-admin-voicemail-new">' . $this->t('New') . '</strong>')], 'data-sort-value' => $message['received_at']],
          ['data' => ['#plain_text' => $caller]],
          ['data' => ['#plain_text' => sprintf('%d:%02d', intdiv((int) $message['seconds'], 60), (int) $message['seconds'] % 60)], 'data-sort-value' => (string) $message['seconds']],
          ['data' => $player],
          ['data' => ['#plain_text' => $message['heard_at'] ? (string) $this->t('@when by @who', ['@when' => $this->formatDate($message['heard_at']), '@who' => $message['heard_by'] ?: $this->t('someone')]) : (string) $this->t('Not yet')], 'class' => ['bible-admin-voicemail-heard']],
          ['data' => $actions],
        ],
      ];
    }
    $build['table'] = [
      '#type' => 'table',
      '#attributes' => ['class' => ['bible-admin-voicemail', 'bible-admin-sortable']],
      '#header' => [
        ['data' => $this->t('Received'), 'data-sort-default' => 'descending'],
        $this->t('From'),
        $this->t('Length'),
        ['data' => $this->t('Message'), 'data-no-sort' => ''],
        ['data' => $this->t('Heard'), 'data-no-sort' => ''],
        ['data' => $this->t('Operations'), 'data-no-sort' => ''],
      ],
      '#rows' => $rows,
      '#empty' => $this->t('No messages.'),
    ];
    $build['#attached']['library'][] = 'bible_admin/voicemail';
    $build['#attached']['library'][] = 'bible_admin/sortable_table';
    $build['#attached']['library'][] = 'core/drupal.dialog.ajax';
    $build['#attached']['drupalSettings']['bibleAdminVoicemail'] = ['csrfUrl' => Url::fromRoute('system.csrftoken')->toString()];
    return $build;
  }

  /**
   * The recording, read from the voicemail folder (never public).
   */
  public function audio(string $voicemail_id): BinaryFileResponse {
    try {
      $message = $this->manager->getVoicemail((int) $voicemail_id);
    }
    catch (BibleManagerException $exception) {
      throw new NotFoundHttpException();
    }
    $path = (string) $message['file'];
    if (!preg_match('/\.mp3$/', $path) || !is_file($path)) {
      throw new NotFoundHttpException();
    }
    return new BinaryFileResponse($path, 200, [
      'Content-Type' => 'audio/mpeg',
      'Cache-Control' => 'private, no-store',
      'X-Content-Type-Options' => 'nosniff',
    ], FALSE);
  }

  public function heard(string $voicemail_id): JsonResponse {
    try {
      $message = $this->manager->markVoicemailHeard((int) $voicemail_id);
      return new JsonResponse(['heard' => (string) $this->t('@when by @who', ['@when' => $this->formatDate((string) $message['heard_at']), '@who' => $message['heard_by']])]);
    }
    catch (BibleManagerException $exception) {
      return new JsonResponse(['error' => $exception->getMessage()], 400);
    }
  }

  private function formatDate(string $iso): string {
    $time = strtotime($iso);
    return $time === FALSE ? '' : $this->dateFormatter->format($time, 'short');
  }

}
