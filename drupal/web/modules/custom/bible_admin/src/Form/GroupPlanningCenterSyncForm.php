<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Sync Group (2026-12-18, the owner's request: first one Sync Groups button for every group, then "move to each group
 * as Sync Group AND TO ONLY APPLY TO THAT GROUP ... on both sides"): this group and its Planning Center group only,
 * both ways, only adding (planning_center_groups.sync_one_group). Planning Center to the site: the members there are
 * added to the group here, making the site accounts of those who have none. The site to Planning Center: each member
 * here whose account is connected to a Planning Center person not in the group there is added to it. No other group,
 * here or in Planning Center, is touched; nobody is taken off; no person or group in Planning Center is changed. It
 * runs in the background; the page shows how it is going and reloads itself.
 */
class GroupPlanningCenterSyncForm extends FormBase {

  private const RELOAD_SECONDS = 15;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_group_planning_center_sync';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $group_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $groupId = (int) $group_id;
    $form_state->set('group_id', $groupId);
    try {
      $group = $this->manager->getGroup($groupId);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form['#title'] = $this->t('Sync “@name” with Planning Center', ['@name' => $group['name']]);
    $tied = !empty($group['planning_center_group_id']) || !empty($group['linked_planning_center_group_id']);
    $form['intro'] = [
      '#weight' => -20,
      '#theme' => 'item_list',
      '#title' => $this->t('What Sync Group does (for this group only)'),
      '#items' => [
        $this->t('From Planning Center to this site: each member of its Planning Center group is added to this group here. A member with no account on this site gets one, connected to Planning Center, as the Planning Center sync makes them (nobody is emailed); inactive people, children and people with no email address or cell phone free are left out and listed. When this group was made from a Planning Center group, its name follows Planning Center.'),
        $this->t('From this site to Planning Center: each member of this group whose account is connected to Planning Center, and who is not in its Planning Center group, is added to that group in Planning Center as a member. That is the only change made in Planning Center: no person, group or other membership there is changed or removed. Contacts and accounts not connected to Planning Center are listed, not added. Someone who came from Planning Center and has since left the group there is not put back.'),
        $this->t('Only this group and its Planning Center group: no other group, here or in Planning Center, is changed. Nobody is taken off either one.'),
        $this->t('It runs in the background: you can leave this page and come back to see how it went.'),
      ],
    ];

    if (!$tied) {
      $this->messenger()->addWarning($this->t('This group is not tied to a Planning Center group. Link one on Change the group first.'));
    }
    try {
      $status = $this->manager->planningCenterGroupSyncStatus($groupId);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $state = (string) ($status['state'] ?? 'none');
    $running = $state === 'running';
    $otherRunning = !empty($status['other_running']);
    if ($running) {
      $form['#attached']['html_head'][] = [
        ['#tag' => 'meta', '#attributes' => ['http-equiv' => 'refresh', 'content' => (string) self::RELOAD_SECONDS]],
        'bible_admin_planning_center_group_sync_reload',
      ];
    }
    $form['state'] = [
      '#type' => 'item',
      '#weight' => -10,
      '#title' => $this->t('Now'),
      '#plain_text' => $otherRunning
        ? (string) $this->t('Another group is being synced with Planning Center now; press Sync Group once it has finished.')
        : $this->stateText($status, $state),
    ];

    $form['actions'] = ['#type' => 'actions', '#weight' => 0];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Sync Group'),
      '#button_type' => 'primary',
      '#disabled' => $running || $otherRunning || !$tied,
    ];
    $form['actions']['back'] = [
      '#type' => 'link',
      '#title' => $this->t('Back to the group'),
      '#url' => Url::fromRoute('bible_admin.group', ['group_id' => $groupId]),
      '#attributes' => ['class' => ['button']],
    ];

    $result = is_array($status['result'] ?? NULL) ? $status['result'] : [];
    $counts = is_array($result['counts'] ?? NULL) ? $result['counts'] : [];
    if ($counts) {
      $number = fn(string $key): int => (int) ($counts[$key] ?? 0);
      $form['counts'] = [
        '#type' => 'table',
        '#weight' => 10,
        '#caption' => $this->t('The last Sync Group of this group'),
        '#header' => [$this->t('What'), $this->t('How many')],
        '#rows' => [
          [$this->t('Renamed to follow Planning Center'), $number('groups_renamed') ? $this->t('Yes') : $this->t('No')],
          [$this->t('Members added to this group'), $number('members_added')],
          [$this->t('Site accounts made / connected for them'), $number('accounts_created') . ' / ' . $number('accounts_connected')],
          [$this->t('People in the Planning Center group with no site account (not added here)'), $number('not_connected')],
          [$this->t('Members added to the group in Planning Center'), $number('added_to_planning_center')],
          [$this->t('Left out of Planning Center: contacts or accounts not connected'), $number('not_in_planning_center')],
          [$this->t('Not put back: they left the group in Planning Center'), $number('left_in_planning_center')],
          [$this->t('Refused by Planning Center'), $number('not_added_to_planning_center')],
        ],
      ];
    }
    $problems = is_array($result['problems'] ?? NULL) ? $result['problems'] : [];
    if ($problems) {
      $rows = [];
      foreach ($problems as $problem) {
        $rows[] = [(string) ($problem['name'] ?? ''), (string) ($problem['reason'] ?? '')];
      }
      $form['problems'] = [
        '#type' => 'table',
        '#weight' => 20,
        '#caption' => $this->t('Left out or not done (@count)', ['@count' => count($rows)]),
        '#header' => [$this->t('Person'), $this->t('Why')],
        '#rows' => $rows,
      ];
    }
    return $form;
  }

  private function stateText(array $status, string $state): string {
    $by = (string) ($status['started_by'] ?? '');
    return match ($state) {
      'running' => (string) $this->t('Syncing this group (started @when by @who). This page reloads itself every @seconds seconds.', [
        '@when' => $this->when($status['started_at'] ?? ''), '@who' => $by, '@seconds' => self::RELOAD_SECONDS,
      ]),
      'finished' => (string) $this->t('Finished @when (started by @who). @summary', [
        '@when' => $this->when($status['finished_at'] ?? ''), '@who' => $by, '@summary' => (string) ($status['summary'] ?? ''),
      ]),
      'failed' => (string) $this->t('Did not finish (@when): @error', [
        '@when' => $this->when($status['finished_at'] ?? ($status['started_at'] ?? '')), '@error' => (string) ($status['error'] ?? ''),
      ]),
      default => (string) $this->t('This group has not been synced with this button yet.'),
    };
  }

  private function when($iso): string {
    $time = is_string($iso) ? strtotime($iso) : FALSE;
    return $time ? \Drupal::service('date.formatter')->format($time, 'medium') : '';
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    try {
      $this->manager->startPlanningCenterGroupSync($groupId);
      $this->messenger()->addStatus($this->t('Sync Group has started. This page shows how it goes.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.group_planning_center_sync', ['group_id' => $groupId]);
  }

}
