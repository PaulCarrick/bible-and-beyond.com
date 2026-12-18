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
 * Sync Groups (2026-12-18, the owner's request; it replaced "Import from Planning Center"): a two-way sync of the
 * groups with Planning Center Groups that only ever adds (planning_center_groups.py). Planning Center to the site:
 * each group becomes a group here (and site groups linked to one are synced too) with its members, making the site
 * accounts of those who have none. The site to Planning Center: each member here whose account is connected to a
 * Planning Center person not in the group there is added to it. Nothing is taken off either side; no person or group
 * in Planning Center is changed. It runs in the background; the page shows how it is going and reloads itself.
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

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    $form['intro'] = [
      '#weight' => -20,
      '#theme' => 'item_list',
      '#title' => $this->t('What Sync Groups does'),
      '#items' => [
        $this->t('From Planning Center to this site: each group in Planning Center Groups (not archived) becomes a group here (a group made from it before, or one here with the same name, is used instead of making another; its name follows Planning Center). Groups made here and linked to a Planning Center group on Change the group are synced with it too. Each member there is added to the group here. A member with no account on this site gets one, connected to Planning Center, as the Planning Center sync makes them (nobody is emailed); inactive people, children and people with no email address or cell phone free are left out and listed.'),
        $this->t('From this site to Planning Center: each member of those groups whose account is connected to Planning Center, and who is not in the group there, is added to it in Planning Center as a member. That is the only change made in Planning Center: no person, group or other membership there is changed or removed. Contacts and accounts not connected to Planning Center are listed, not added. Someone who came from Planning Center and has since left the group there is not put back.'),
        $this->t('Nobody is taken off a group on either side, and groups made here that are not linked to Planning Center are left alone.'),
        $this->t('The Planning Center sync does the first part (from Planning Center to this site) at the end of each finished pass; only this button adds people in Planning Center.'),
        $this->t('Groups it makes are led by you; choose another leader with Change the group. It runs in the background: you can leave this page and come back to see how it went.'),
      ],
    ];

    try {
      $status = $this->manager->planningCenterGroupSyncStatus();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $state = (string) ($status['state'] ?? 'none');
    $running = $state === 'running';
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
      '#plain_text' => $this->stateText($status, $state),
    ];

    $form['actions'] = ['#type' => 'actions', '#weight' => 0];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Sync Groups'),
      '#button_type' => 'primary',
      '#disabled' => $running,
    ];
    $form['actions']['back'] = [
      '#type' => 'link',
      '#title' => $this->t('Back to Groups'),
      '#url' => Url::fromRoute('bible_admin.groups'),
      '#attributes' => ['class' => ['button']],
    ];

    $result = is_array($status['result'] ?? NULL) ? $status['result'] : [];
    $counts = is_array($result['counts'] ?? NULL) ? $result['counts'] : [];
    if ($counts) {
      $number = fn(string $key): int => (int) ($counts[$key] ?? 0);
      $form['counts'] = [
        '#type' => 'table',
        '#weight' => 10,
        '#caption' => $this->t('The last Sync Groups'),
        '#header' => [$this->t('What'), $this->t('How many')],
        '#rows' => [
          [$this->t('Groups in Planning Center'), $number('groups')],
          [$this->t('Groups made here / matched by name / renamed'), $number('groups_created') . ' / ' . $number('groups_matched') . ' / ' . $number('groups_renamed')],
          [$this->t('Groups made here and linked to a Planning Center group'), $number('linked_groups')],
          [$this->t('Members added to groups here'), $number('members_added')],
          [$this->t('Site accounts made / connected for them'), $number('accounts_created') . ' / ' . $number('accounts_connected')],
          [$this->t('People in Planning Center groups with no site account (not added here)'), $number('not_connected')],
          [$this->t('Members added to groups in Planning Center'), $number('added_to_planning_center')],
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
        $rows[] = [(string) ($problem['group'] ?? ''), (string) ($problem['name'] ?? ''), (string) ($problem['reason'] ?? '')];
      }
      $form['problems'] = [
        '#type' => 'table',
        '#weight' => 20,
        '#caption' => $this->t('Left out or not done (@count)', ['@count' => count($rows)]),
        '#header' => [$this->t('Group'), $this->t('Person'), $this->t('Why')],
        '#rows' => $rows,
      ];
    }
    return $form;
  }

  private function stateText(array $status, string $state): string {
    $by = (string) ($status['started_by'] ?? '');
    return match ($state) {
      'running' => (string) $this->t('Syncing the groups (started @when by @who). This page reloads itself every @seconds seconds.', [
        '@when' => $this->when($status['started_at'] ?? ''), '@who' => $by, '@seconds' => self::RELOAD_SECONDS,
      ]),
      'finished' => (string) $this->t('Finished @when (started by @who). @summary', [
        '@when' => $this->when($status['finished_at'] ?? ''), '@who' => $by, '@summary' => (string) ($status['summary'] ?? ''),
      ]),
      'failed' => (string) $this->t('Did not finish (@when): @error', [
        '@when' => $this->when($status['finished_at'] ?? ($status['started_at'] ?? '')), '@error' => (string) ($status['error'] ?? ''),
      ]),
      default => (string) $this->t('The groups have not been synced with this button yet.'),
    };
  }

  private function when($iso): string {
    $time = is_string($iso) ? strtotime($iso) : FALSE;
    return $time ? \Drupal::service('date.formatter')->format($time, 'medium') : '';
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->startPlanningCenterGroupSync();
      $this->messenger()->addStatus($this->t('Sync Groups has started. This page shows how it goes.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.group_planning_center_sync');
  }

}
