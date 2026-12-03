<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\MemberNotes;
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
