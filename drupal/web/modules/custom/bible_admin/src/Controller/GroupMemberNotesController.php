<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PersonPicture;
use Drupal\bible_admin\MemberNotes;
use Drupal\Component\Utility\Html;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;

/**
 * Notes on one member of a group (added 2026-12-03): the Notes box from the member list (a dialog), and the two
 * JSON answers js/member-notes.js uses to add and delete a note without leaving the box (the Call box too).
 */
class GroupMemberNotesController extends ControllerBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function view(string $group_id, string $member_id): array {
    $back = Url::fromRoute('bible_admin.group', ['group_id' => (int) $group_id]);
    try {
      $group = $this->manager->getGroup((int) $group_id);
      $member = NULL;
      foreach ($group['members'] as $each) {
        if ((int) $each['id'] === (int) $member_id) {
          $member = $each;
        }
      }
      if ($member === NULL) {
        throw new BibleManagerException((string) $this->t('That member is not in the group (they may have been removed).'));
      }
      $notes = $this->manager->groupMemberNotes((int) $group_id, (int) $member_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the group'), '#url' => $back]];
    }
    return [
      '#cache' => ['max-age' => 0],
      'notes' => MemberNotes::element((int) $group_id, (int) $member_id, $member['name'] ?: $member['email'], $notes),
      'actions' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['form-actions']],
        'close' => ['#type' => 'link', '#title' => $this->t('Close'), '#url' => $back, '#attributes' => ['class' => ['button', 'dialog-cancel']]],
      ],
    ];
  }

  /**
   * The notes on this group's members (2026-12-03, the owner's request: per group, from the group's page): one
   * section per member, by name, each note with when and who wrote it, newest first. Closed accounts are left out,
   * like every list but Site users.
   */
  public function all(string $group_id): array {
    $back = Url::fromRoute('bible_admin.group', ['group_id' => (int) $group_id]);
    $build = ['#cache' => ['max-age' => 0]];
    try {
      $group = $this->manager->getGroup((int) $group_id);
      $people = $this->manager->allGroupMemberNotes((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build + ['back' => ['#type' => 'link', '#title' => $this->t('Back to Groups'), '#url' => Url::fromRoute('bible_admin.groups')]];
    }
    $build['#title'] = $this->t('Member notes: @group', ['@group' => $group['name']]);
    $build['intro'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('The notes written on the members of this group (in the Notes box or the Call box of a member), by person. Closed accounts are not listed.'),
    ];
    if (!$people) {
      $build['none'] = ['#type' => 'html_tag', '#tag' => 'p', '#value' => $this->t('No notes yet.')];
    }
    $formatter = \Drupal::service('date.formatter');
    // Each person's picture at the start of their heading (2026-12-21); contacts have the outline.
    $pictures = PersonPicture::load($this->manager, array_column(array_filter($people, fn ($person) => !empty($person['is_account'])), 'user_id'));
    PersonPicture::attach($build);
    foreach ($people as $index => $person) {
      $name = $person['name'] !== '' ? $person['name'] : $person['email'];
      $title = ['#plain_text' => $name];
      if ($person['is_account'] && !empty($person['user_id'])) {
        $siteUser = Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $person['user_id']]);
        if ($siteUser->access()) {
          $title = ['#type' => 'link', '#title' => $name, '#url' => $siteUser];
        }
      }
      $rows = [];
      foreach ($person['notes'] as $note) {
        $rows[] = [
          ['data' => ['#plain_text' => $formatter->format(strtotime($note['created_at']), 'custom', 'D, M j, Y g:i A')], 'style' => 'white-space: nowrap; vertical-align: top;'],
          ['data' => ['#plain_text' => $note['written_by']], 'style' => 'vertical-align: top;'],
          // The note's own lines kept (escaped, then line breaks).
          ['data' => ['#markup' => nl2br(Html::escape($note['text']))], 'style' => 'vertical-align: top; overflow-wrap: anywhere;'],
        ];
      }
      $build['person_' . $index] = [
        '#type' => 'container',
        'heading' => [
          '#type' => 'html_tag',
          '#tag' => 'h2',
          '#attributes' => ['class' => ['bible-admin-person-name']],
          'picture' => PersonPicture::icon($pictures, $person['is_account'] ? (int) ($person['user_id'] ?? 0) ?: NULL : NULL, $name),
          'name' => $title,
          'details' => ['#plain_text' => ' (' . ($person['email'] !== '' && $person['email'] !== $name ? $person['email'] . ', ' : '') . ($person['is_account'] ? $this->t('site account') : $this->t('contact')) . ')'],
        ],
        'notes' => [
          '#type' => 'table',
          '#header' => [$this->t('When'), $this->t('By'), $this->t('Note')],
          '#rows' => $rows,
        ],
      ];
    }
    $build['back'] = ['#type' => 'link', '#title' => $this->t('Back to the group'), '#url' => $back];
    return $build;
  }

  public function add(Request $request, string $group_id, string $member_id): JsonResponse {
    $values = json_decode((string) $request->getContent(), TRUE) ?: [];
    try {
      $note = $this->manager->addGroupMemberNote((int) $group_id, (int) $member_id, (string) ($values['text'] ?? ''));
      $entry = MemberNotes::entry($note);
      $response = new JsonResponse(['note' => $note, 'html' => (string) \Drupal::service('renderer')->renderInIsolation($entry)]);
    }
    catch (BibleManagerException $exception) {
      $response = new JsonResponse(['error' => $exception->getMessage()], 400);
    }
    $response->headers->set('Cache-Control', 'no-store');
    return $response;
  }

  public function delete(string $group_id, string $member_id, string $note_id): JsonResponse {
    try {
      $response = new JsonResponse(['note' => $this->manager->deleteGroupMemberNote((int) $group_id, (int) $member_id, (int) $note_id)]);
    }
    catch (BibleManagerException $exception) {
      $response = new JsonResponse(['error' => $exception->getMessage()], 400);
    }
    $response->headers->set('Cache-Control', 'no-store');
    return $response;
  }

}
