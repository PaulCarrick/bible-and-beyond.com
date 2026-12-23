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
 * Sync with Planning Center (the Planning Center menu entry, under Site users until 2026-12-18; 2026-12-05, the owner's request). The Sync button, or the schedule set
 * with Schedule the sync (2026-12-18, SiteUserSyncScheduleForm), starts planning_center_sync.py in the background: everyone in Planning Center People without a site
 * account gets one (a random password; the phone not confirmed; no texts; OpenAI questions, Conversations,
 * maps, sharing lists and Login on), connected to Planning Center, with their schedule and group events imported.
 * The page shows how far it has got (it reloads itself while a sync runs) and who was left out, and why.
 */
class SiteUserSyncForm extends FormBase {

  /**
   * Seconds between reloads while a sync runs.
   */
  private const RELOAD_SECONDS = 15;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_planning_center_sync';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    $form['intro'] = [
      '#weight' => -20,
      '#markup' => '<p>' . $this->t('Sync goes through everyone in Planning Center People. Each active adult without an account on this site gets one: their name, their email address (or, without one or when another account already has it, their cell phone) and a random password, which they replace with Forgot password. When someone else already logs in with their only email address or phone, or they have neither, they log in with a username made of their name, such as TomTredwell; of two people who share one, a church member gets the email or phone login. Someone with neither an email address nor a cell phone cannot use Forgot password: set their password on Site users. Their phone is not marked confirmed, no texts are sent, and OpenAI questions, Conversations, maps, sharing lists and Login are on. Nobody is emailed. Each one is connected to Planning Center, and their schedule, group events, birthday, anniversary, address and membership are brought up to date (also for everyone already connected; only what changed is written). For accounts the sync made, their email address and phone follow Planning Center too. The email address of every account connected to Planning Center is marked confirmed. Inactive people and children are left out, and so is a record that matches another account exactly (the same name with the same email address or phone, or with neither).') . '</p><p>' . $this->t('Only what changed in Planning Center since the last sync is done: someone whose record, email addresses, phones and addresses are as they were is skipped, and schedules and group events are read for the whole church at once and imported again only for the people whose changed. New people in Planning Center are added, and an account connected to someone no longer there (deleted, or merged into another person) is disconnected, its coming schedule and events taken off (the account is kept). Once a week, and with Sync everyone in full, everyone is done whatever changed.') . '</p><p>' . $this->t('It runs in the background (Planning Center limits how fast the site may ask). You can leave this page; come back to see how it went. If it stops part way, Sync carries on from there.') . '</p>',
    ];

    try {
      $status = $this->manager->planningCenterSyncStatus();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $running = !empty($status['running']);
    $result = is_array($status['result'] ?? NULL) ? $status['result'] : [];
    $counts = is_array($result['counts'] ?? NULL) ? $result['counts'] : [];

    if ($running) {
      $form['#attached']['html_head'][] = [
        ['#tag' => 'meta', '#attributes' => ['http-equiv' => 'refresh', 'content' => (string) self::RELOAD_SECONDS]],
        'bible_admin_planning_center_sync_reload',
      ];
    }
    $form['state'] = [
      '#type' => 'item',
      '#weight' => -10,
      '#title' => $this->t('Now'),
      '#markup' => $this->stateText($status, $result, $running),
    ];

    $form['schedule'] = [
      '#type' => 'item',
      '#weight' => -5,
      '#title' => $this->t('Scheduled'),
      '#markup' => $this->scheduleText(is_array($status['schedule'] ?? NULL) ? $status['schedule'] : []),
    ];

    // The button above the results, which can be long.
    $form['actions'] = ['#type' => 'actions', '#weight' => 0];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Sync'),
      '#button_type' => 'primary',
      '#disabled' => $running,
    ];
    $form['actions']['full'] = [
      '#type' => 'submit',
      '#value' => $this->t('Sync everyone in full'),
      '#name' => 'full',
      '#disabled' => $running,
    ];
    $form['actions']['schedule'] = [
      '#type' => 'link',
      '#title' => !empty($status['schedule']) ? $this->t('Change the schedule') : $this->t('Schedule the sync'),
      '#url' => Url::fromRoute('bible_admin.site_user_planning_center_sync_schedule'),
      '#attributes' => ['class' => ['button']],
    ];
    $form['actions']['back'] = [
      '#type' => 'link',
      '#title' => $this->t('Back to Planning Center'),
      '#url' => Url::fromRoute('bible_admin.planning_center'),
      '#attributes' => ['class' => ['button']],
    ];

    if ($counts) {
      $number = fn(string $key): int => (int) ($counts[$key] ?? 0);
      $rows = [
        [$this->t('Already connected'), $number('had')],
        [$this->t('Unchanged since the last sync (skipped)'), !empty($result['full']) ? $this->t('none skipped: a full sync') : $number('unchanged')],
        [$this->t('No longer in Planning Center (disconnected)'), $number('deleted')],
        [$this->t('Existing accounts connected'), $number('connected')],
        [$this->t('Accounts made'), $number('created')],
        [$this->t('Of those, log in with a username: shared email or phone / neither'), $number('shared') . ' / ' . $number('username_only')],
        [$this->t('Email or phone logins moved to the church member who shares it'), $number('logins_moved')],
        [$this->t('Accounts given an email or phone login of their own'), $number('logins_given')],
        [$this->t('Left out: closed account'), $number('closed')],
        [$this->t('Left out: more than one account seems theirs'), $number('several')],
        [$this->t('Left out: matches another account exactly'), $number('same-name')],
        [$this->t('Left out: no email address, cell phone or name'), $number('no-address')],
        [$this->t('Skipped: inactive'), $number('inactive')],
        [$this->t('Skipped: children'), $number('child')],
        [$this->t('Schedule items added / removed'), $number('schedule_added') . ' / ' . $number('schedule_removed')],
        [$this->t('Group events added / removed'), $number('events_added') . ' / ' . $number('events_removed')],
        [$this->t('Birthdays / anniversaries / addresses changed'), $number('birthday_changed') . ' / ' . $number('anniversary_changed') . ' / ' . $number('address_changed')],
        [$this->t('Memberships changed'), $number('membership_changed')],
        [$this->t('Pictures added from Planning Center'), $number('pictures_added')],
        [$this->t('Groups made / members added'), $number('groups_created') . ' / ' . $number('group_members_added')],
        [$this->t('Teams made / members added'), $number('teams_created') . ' / ' . $number('team_members_added')],
        [$this->t('Workflow cards added / brought up to date / removed'), $number('workflow_cards_added') . ' / ' . $number('workflow_cards_updated') . ' / ' . $number('workflow_cards_removed')],
        [$this->t('Team sign-ups put on a plan / still waiting / taken off'), $number('signups_sent') . ' / ' . $number('signups_waiting') . ' / ' . $number('signups_removed')],
        [$this->t('Songs / arrangements added (Planning Center Songs)'), $number('songs_added') . ' / ' . $number('arrangements_added')],
        [$this->t('Tasks whose expected occurrences were set from the people needed'), $number('expected_updated')],
        [$this->t('Emails / phones changed (accounts the sync made)'), $number('email_changed') . ' / ' . $number('phone_changed')],
        [$this->t('Email addresses marked confirmed'), $number('emails_confirmed')],
        [$this->t('Imports that failed'), $number('import_failed')],
      ];
      $form['counts'] = [
        '#type' => 'table',
        '#weight' => 10,
        '#caption' => $running ? $this->t('So far') : $this->t('The last sync'),
        '#header' => [$this->t('What'), $this->t('How many')],
        '#rows' => $rows,
      ];
    }

    $problems = is_array($result['problems'] ?? NULL) ? $result['problems'] : [];
    if ($problems) {
      $reasons = [
        'closed' => $this->t('Their account on this site is closed.'),
        'several' => $this->t('More than one account on this site seems to be theirs.'),
        'same-name' => $this->t('Matches another account exactly: the same name with the same email address or cell phone, or with neither (likely in Planning Center twice).'),
        'no-address' => $this->t('No email address, cell phone or name in Planning Center.'),
        'deleted' => $this->t('No longer in Planning Center (deleted, or merged into another person): the account was disconnected and its coming schedule and events taken off. The account itself is kept.'),
        'gone-held' => $this->t('Connected to people no longer in Planning Center, too many at once to be sure it is right: nothing was changed. Check Planning Center, then run the sync again.'),
      ];
      $rows = [];
      foreach ($problems as $problem) {
        $reason = (string) ($problem['reason'] ?? '');
        $rows[] = [(string) ($problem['name'] ?? ''), (string) ($problem['person_id'] ?? ''), $reasons[$reason] ?? $reason];
      }
      $form['problems'] = [
        '#type' => 'details',
        '#weight' => 20,
        '#title' => $this->t('Not synced (@count)', ['@count' => count($problems)]),
        '#open' => FALSE,
        'table' => [
          '#type' => 'table',
          '#header' => [$this->t('Name in Planning Center'), $this->t('Planning Center ID'), $this->t('Why')],
          '#rows' => $rows,
        ],
      ];
    }
    return $form;
  }

  /**
   * One line: running (with how far), stopped part way, finished, or never run.
   */
  private function stateText(array $status, array $result, bool $running): string {
    $done = (int) ($result['done'] ?? 0);
    $total = (int) ($result['total'] ?? 0);
    $started = $this->when((string) ($status['started_at'] ?? ''));
    $finished = $this->when((string) ($status['finished_at'] ?? ''));
    $stopped = (string) ($result['stopped'] ?? '');
    if ($running) {
      return (string) $this->t('A sync is running (begun @started): @done of @total people in Planning Center so far. This page reloads by itself.', ['@started' => $started, '@done' => $done, '@total' => $total]);
    }
    if ($finished !== '') {
      return (string) $this->t('The last sync began @started and finished @finished.', ['@started' => $started, '@finished' => $finished]);
    }
    if ($started !== '') {
      return (string) $this->t('The last sync began @started and stopped after @done of @total people@why. Sync carries on from there.', [
        '@started' => $started,
        '@done' => $done,
        '@total' => $total,
        '@why' => $stopped !== '' ? ' (' . $stopped . ')' : '',
      ]);
    }
    return (string) $this->t('No sync has been run yet.');
  }

  /**
   * The schedule in words, when the next sync starts and how the last scheduled one went.
   */
  private function scheduleText(array $schedule): string {
    if (!$schedule) {
      return (string) $this->t('No schedule: the sync starts only when Sync is pressed.');
    }
    $text = (string) $this->t('@when. The next one starts @next.', [
      '@when' => $schedule['description'] ?? '',
      '@next' => $this->when((string) ($schedule['next_run_at'] ?? '')),
    ]);
    if (!empty($schedule['last_run_at'])) {
      $text .= ' ' . $this->t('Last time (@at): @result', [
        '@at' => $this->when((string) $schedule['last_run_at']),
        '@result' => (string) ($schedule['last_result'] ?? ''),
      ]);
    }
    return $text;
  }

  private function when(string $moment): string {
    $time = $moment !== '' ? strtotime($moment) : FALSE;
    return $time ? \Drupal::service('date.formatter')->format($time, 'medium') : '';
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $full = ($form_state->getTriggeringElement()['#name'] ?? '') === 'full';
      $this->manager->startPlanningCenterSync($full);
      $this->messenger()->addStatus($full ? $this->t('A full sync has started. It takes about half an hour; this page shows how it is going.') : $this->t('The sync has started. This page shows how it is going.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
  }

}
