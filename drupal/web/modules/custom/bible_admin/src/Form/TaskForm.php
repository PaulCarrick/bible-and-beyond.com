<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\bible_admin\SendMeACopy;
use Drupal\bible_admin\SignatureTaskOwners;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Adds a task (belonging to the user adding it) or changes one: a name, a formatted description, how often it
 * comes round (weekly every few weeks on weekdays, monthly on a day, or monthly on the first ... last of weekdays,
 * every few months or once a year, from a start date) and the words of
 * its first and second notifications (formatted, in the group emails' editor), each with how many days before a
 * scheduled date it is emailed to the site user (scheduled_tasks.send_due, at 8:00 AM in the owner's time zone).
 */
class TaskForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_task';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $task_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $task = NULL;
    if ($task_id !== NULL) {
      try {
        $task = $this->manager->getTask((int) $task_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the tasks'), '#url' => Url::fromRoute('bible_admin.tasks')]];
      }
      $form_state->set('task_id', (int) $task['id']);
    }
    $form['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Name'),
      '#default_value' => $task['name'] ?? '',
      '#maxlength' => 200,
      '#required' => TRUE,
    ];
    $form['description'] = GroupEditor::field((string) $this->t('Description'), (string) ($task['description_html'] ?? ''), 5, FALSE);

    // How often (the owner's request, 2026-11-19: "the first .. of the ...", "It's not just the month"): weekly every
    // few weeks on weekdays, monthly on a day, or monthly on the first ... last of weekdays, every few months or once
    // a year, from a start date (admin_tasks.py).
    $form['recurrence'] = [
      '#type' => 'fieldset',
      '#title' => $this->t('How often'),
    ];
    $repeat = $task['repeat'] ?? 'weekly';
    $every = (int) ($task['interval_count'] ?? 1);
    $form['recurrence']['repeat'] = [
      '#type' => 'radios',
      '#title' => $this->t('Comes round'),
      '#title_display' => 'invisible',
      '#options' => [
        'weekly' => $this->t('Weekly'),
        'monthly_day' => $this->t('Monthly, on a day of the month (such as the 15th)'),
        'monthly_weekday' => $this->t('Monthly, on a weekday (such as the first Sunday)'),
      ],
      '#default_value' => $repeat,
      '#required' => TRUE,
    ];
    $weekly = [':input[name="repeat"]' => ['value' => 'weekly']];
    $monthly = [':input[name="repeat"]' => [['value' => 'monthly_day'], ['value' => 'monthly_weekday']]];
    $onWeekdays = [':input[name="repeat"]' => [['value' => 'weekly'], ['value' => 'monthly_weekday']]];
    $byWeekday = [':input[name="repeat"]' => ['value' => 'monthly_weekday']];
    $byDay = [':input[name="repeat"]' => ['value' => 'monthly_day']];
    $weeksApart = [1 => $this->t('Every week')];
    foreach (range(2, 8) as $weeks) {
      $weeksApart[$weeks] = $this->t('Every @count weeks', ['@count' => $weeks]);
    }
    $form['recurrence']['weeks_apart'] = [
      '#type' => 'select',
      '#title' => $this->t('How many weeks apart'),
      '#options' => $weeksApart,
      '#default_value' => $repeat === 'weekly' ? $every : 1,
      '#states' => ['visible' => $weekly],
    ];
    $form['recurrence']['months_apart'] = [
      '#type' => 'select',
      '#title' => $this->t('How many months apart'),
      '#options' => [
        1 => $this->t('Every month'),
        2 => $this->t('Every 2 months'),
        3 => $this->t('Every 3 months (quarterly)'),
        4 => $this->t('Every 4 months'),
        6 => $this->t('Every 6 months'),
        12 => $this->t('Once a year'),
      ],
      '#default_value' => $repeat === 'weekly' ? 1 : $every,
      '#states' => ['visible' => $monthly],
    ];
    $form['recurrence']['weeks_of_month'] = [
      '#type' => 'checkboxes',
      '#title' => $this->t('Which'),
      '#options' => [
        1 => $this->t('First'),
        2 => $this->t('Second'),
        3 => $this->t('Third'),
        4 => $this->t('Fourth'),
        5 => $this->t('Last'),
      ],
      '#default_value' => $task['weeks_of_month'] ?? [],
      '#description' => $this->t('One or more: the first and third Sunday, for example.'),
      '#states' => ['visible' => $byWeekday],
    ];
    // The keys are 1 (Monday) to 7 (Sunday): a checkbox whose key is 0 cannot be told from one left empty.
    $form['recurrence']['weekdays'] = [
      '#type' => 'checkboxes',
      '#title' => $this->t('Day of the week'),
      '#options' => [
        1 => $this->t('Monday'),
        2 => $this->t('Tuesday'),
        3 => $this->t('Wednesday'),
        4 => $this->t('Thursday'),
        5 => $this->t('Friday'),
        6 => $this->t('Saturday'),
        7 => $this->t('Sunday'),
      ],
      '#default_value' => array_map(fn ($weekday) => (int) $weekday + 1, $task['weekdays'] ?? []),
      '#description' => $this->t('One or more.'),
      '#states' => ['visible' => $onWeekdays],
    ];
    $form['recurrence']['day_of_month'] = [
      '#type' => 'number',
      '#title' => $this->t('Day of the month'),
      '#min' => 1,
      '#max' => 31,
      '#default_value' => $task['day_of_month'] ?? NULL,
      '#description' => $this->t('1 to 31. The 29th, 30th and 31st mean the last day in shorter months.'),
      '#states' => ['visible' => $byDay, 'required' => $byDay],
    ];
    $form['recurrence']['first_date'] = [
      '#type' => 'date',
      '#title' => $this->t('Starting'),
      '#default_value' => $task['first_date'] ?? (new \DateTimeImmutable('now', new \DateTimeZone($this->currentUser()->getTimeZone() ?: 'UTC')))->format('Y-m-d'),
      '#required' => TRUE,
      '#description' => $this->t('No date comes before this one. Every few weeks or months counts from its week or month, and a task once a year comes in its month.'),
    ];

    // "Send notice" for each notification (2026-12-19, the owner's request): ticked (to start), the notice needs its
    // words and its days before; unticked, both are kept but greyed out and nothing is sent, so a notice can be
    // stopped for a while (js/task-notices.js makes them read only: disabled fields would not be sent, and lost).
    $form['#attached']['library'][] = 'bible_admin/task_notices';
    foreach (['first' => $this->t('First notification'), 'second' => $this->t('Second notification')] as $which => $title) {
      $form[$which . '_notice'] = [
        '#type' => 'container',
        '#attributes' => ['class' => ['bible-admin-task-notice']],
      ];
      $form[$which . '_notice'][$which . '_notice_on'] = [
        '#type' => 'checkbox',
        '#title' => $which === 'first' ? $this->t('Send the first notice') : $this->t('Send the second notice'),
        '#default_value' => $task === NULL ? TRUE : (bool) ($task[$which . '_notice_on'] ?? FALSE),
        '#attributes' => ['class' => ['bible-admin-task-notice-on']],
        '#description' => $this->t('Ticked: the notification and its days before are needed, and it is sent. Unticked: it is not sent, and its words and days are kept (greyed out) for when you tick it again.'),
      ];
      $form[$which . '_notice']['words'] = [
        '#type' => 'container',
        '#attributes' => ['class' => ['bible-admin-task-notice-words']],
      ];
      $form[$which . '_notice']['words'][$which . '_notification'] = GroupEditor::field((string) $title, (string) ($task[$which . '_notification_html'] ?? ''), 4, FALSE, (string) $this->t('[FIRST_NAME], [LAST_NAME] and [FULL_NAME] are replaced with the site user’s name (“friend” when the account has no name).'));
      $form[$which . '_notice']['words'][$which . '_notice_days'] = [
        '#type' => 'number',
        '#title' => $this->t('Days before'),
        '#min' => 0,
        '#max' => 90,
        '#default_value' => $task[$which . '_notice_days'] ?? NULL,
        '#field_suffix' => $this->t('days before the scheduled date'),
        '#description' => $which === 'first'
          ? $this->t('The first notification is sent to the site user (by email, text or both, as they chose on My account) this many days before each date the task is scheduled for them, at 8:00 AM your time.')
          : $this->t('Fewer days than the first (1 for the day before, 0 for the day itself).'),
      ];
      // "Send the sign-up sheet" (2026-11-30, the owner's request): the day's sheet attached to this reminder.
      $form[$which . '_notice'][$which . '_notice_sheet'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Send the sign-up sheet'),
        '#default_value' => (bool) ($task[$which . '_notice_sheet'] ?? FALSE),
        '#description' => $this->t('Ticked: this reminder’s email carries the sign-up sheet of the task’s group for the scheduled day, as a PDF, filled in, with emails and phones hidden and the group’s saved notes. Needs the task’s group. A text cannot carry it, so people who get texts only do not get it.'),
      ];
    }

    // An administrator chooses whose it is (2026-11-23): a signature or task is only ever used with its owner's.
    if ($this->currentUser()->hasPermission('administer signatures and tasks')) {
      $currentOwner = (int) ($task['owner_uid'] ?? $this->currentUser()->id());
      $form['owner_uid'] = [
        '#type' => 'select',
        '#title' => $this->t('Owner'),
        '#options' => SignatureTaskOwners::options($currentOwner),
        '#default_value' => $currentOwner,
        '#required' => TRUE,
        '#description' => $this->t('Whose task this is: its reminders go out in their name, replies go to their address, and they choose its signature. Moving it keeps its scheduled dates; a signature that is not the new owner’s is dropped.'),
      ];
    }

    // The signature at the foot of the reminder emails (2026-11-23, the owner's request): one of the task owner's
    // signatures, or none. Texts never carry it.
    $ownerUid = $task === NULL ? (int) $this->currentUser()->id() : (int) $task['owner_uid'];
    $signatures = [];
    try {
      foreach ($this->manager->listLeaderSignatures(['owner_uid' => $ownerUid]) as $signature) {
        $signatures[(int) $signature['id']] = $signature['name'];
      }
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addWarning($exception->getMessage());
    }
    $form['signature_id'] = [
      '#type' => 'select',
      '#title' => $this->t('Signature'),
      '#options' => ['' => $this->t('- No signature -')] + $signatures,
      '#default_value' => isset($task['signature_id'], $signatures[(int) $task['signature_id']]) ? (int) $task['signature_id'] : '',
      '#description' => $signatures
        ? $this->t('Added at the foot of the reminder emails (not texts).')
        : ($ownerUid === (int) $this->currentUser()->id()
          ? $this->t('You have no signatures yet. Add one on the <a href=":url">Signatures</a> page, then choose it here.', [':url' => Url::fromRoute('bible_admin.signatures')->toString()])
          : $this->t('The task’s owner has no signatures yet.')),
    ];

    // "Add the “Sent by …” line" (2026-11-23, the owner's request): ticked to start; untick it for a message that
    // should end with your own words (and signature).
    $form['show_sent_by'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Add the “Sent by …” line at the foot'),
      '#default_value' => (bool) ($task['show_sent_by'] ?? TRUE),
      '#description' => $this->t('Such as “A reminder of “Coffee” on Sunday, November 29, from Paul through the site.” Untick to leave it out of this task’s reminder emails.'),
    ];

    $form['send_copy'] = SendMeACopy::element(SendMeACopy::isTicked($task), $this->t('One copy of each reminder that goes for a date, however many people it goes to.'));

    // The sign-up sheet (Scheduled tasks; 2026-11-27, the owner's request).
    $form['sheet'] = [
      '#type' => 'details',
      '#title' => $this->t('Group and sign-up sheet'),
      '#open' => TRUE,
    ];
    // The group the task belongs to (2026-11-27, the owner's request): only that group's sign-up sheet lists it,
    // and only its members can ask for it on My scheduled tasks. Your own groups, or everyone's for an administrator.
    $groupOptions = [];
    try {
      foreach ($this->manager->signUpSheetGroups() as $group) {
        // A team ticked "Hide from tasks" (2026-12-25) is left out, unless it is this task's own.
        if (!empty($group['hide_from_tasks']) && (int) $group['id'] !== (int) ($task['group_id'] ?? 0)) {
          continue;
        }
        // A team (2026-12-18) is offered too, marked, so a task can belong to it.
        $groupOptions[(int) $group['id']] = $group['name'] . (($group['kind'] ?? 'group') === 'team' ? ' ' . $this->t('(team)') : '');
      }
    }
    catch (BibleManagerException) {
    }
    if (!empty($task['group_id']) && !isset($groupOptions[(int) $task['group_id']])) {
      $groupOptions[(int) $task['group_id']] = $this->t('The group chosen before');
    }
    $form['sheet']['group_id'] = [
      '#type' => 'select',
      '#title' => $this->t('Group'),
      '#options' => ['' => $this->t('- No group -')] + $groupOptions,
      '#default_value' => !empty($task['group_id']) ? (int) $task['group_id'] : '',
      '#description' => $groupOptions
        ? $this->t('The group this task is for. Only that group’s sign-up sheet lists it, and only its members can ask for it on My scheduled tasks. With no group it is on no sheet and offered to no one.')
        : $this->t('You have no groups yet. Make one on the <a href=":url">Groups</a> page, then choose it here.', [':url' => Url::fromRoute('bible_admin.groups')->toString()]),
    ];
    // A Planning Center team and position (2026-12-18, the owner's request): when a person is scheduled for the
    // task, on the site or by a member on My schedule, they are put on that date's Planning Center plan in that
    // position, and taken off it again when the task is removed here. Two selects: the team, then one select of
    // positions for each team, shown by #states for the team chosen, so no AJAX is needed. Members choose nothing:
    // the task carries it. Shown only when Planning Center is set up (the owner's rule, 2026-12-19) and some team is
    // tied to it.
    $currentPosition = !empty($task['team_position_id']) ? (int) $task['team_position_id'] : NULL;
    $teams = [];
    $positionsByTeam = [];
    try {
      if (!PlanningCenterAccess::isSetUp()) {
        throw new BibleManagerException('Planning Center is not set up.');
      }
      $choices = $this->manager->taskTeamPositions();
      // A team ticked "Hide from tasks" is left out here too, unless this task stands for one of its positions.
      $ownTeam = array_column($choices, 'team_id', 'id')[$currentPosition ?? 0] ?? NULL;
      foreach ($choices as $position) {
        if (!empty($position['hide_from_tasks']) && $position['team_id'] !== $ownTeam) {
          continue;
        }
        $teamKey = (string) $position['team_id'];
        $teams[$teamKey] = $position['team'];
        $positionsByTeam[$teamKey][(int) $position['id']] = $position['position'];
      }
    }
    catch (BibleManagerException) {
    }
    $currentTeam = '';
    foreach ($positionsByTeam as $teamKey => $positions) {
      if ($currentPosition !== NULL && isset($positions[$currentPosition])) {
        $currentTeam = $teamKey;
      }
    }
    if ($currentPosition !== NULL && $currentTeam === '') {
      $currentTeam = 'before';
      $teams['before'] = $this->t('The team chosen before');
      $positionsByTeam['before'] = [$currentPosition => $this->t('The position chosen before')];
    }
    $form['sheet']['expected_occurrences'] = [
      '#type' => 'number',
      '#title' => $this->t('Expected occurrences'),
      '#min' => 1,
      '#max' => 20,
      '#step' => 1,
      '#required' => TRUE,
      '#default_value' => (int) ($task['expected_occurrences'] ?? 1),
      '#description' => $this->t('How many people the task needs on each of its dates (2 for “Baked Goods 1” and “Baked Goods 2”). A blank sign-up sheet has that many rows for it, numbered when more than one, and members cannot ask for a date that already has that many.')
        . (PlanningCenterAccess::isSetUp() ? ' ' . $this->t('For a task that stands for a Planning Center position, each sync, and its team’s Sync Team, sets it to the most people the coming plans need in that position, unless “Don’t sync with Planning Center” is ticked.') : ''),
    ];
    if ($teams) {
      // "Don't sync with Planning Center" (2026-12-22, the owner's request): a number changed here is not replaced by
      // the syncs. js/expected-occurrences.js ticks it as the number is changed; the server does so too when saving.
      $form['#attached']['library'][] = 'bible_admin/expected_occurrences';
      // The number the form opened with, so only a change made here locks it (not one a sync makes meanwhile).
      $form['sheet']['expected_occurrences_shown'] = [
        '#type' => 'hidden',
        '#default_value' => (int) ($task['expected_occurrences'] ?? 1),
      ];
      $form['sheet']['expected_occurrences_locked'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Don’t sync with Planning Center'),
        '#default_value' => (bool) ($task['expected_occurrences_locked'] ?? FALSE),
        '#description' => $this->t('Ticked by itself when you change the number above. While it is ticked, no sync changes the number, and members can sign up until it is reached, even when Planning Center’s own places are filled. Untick it to let the next sync set the number again.'),
        '#states' => ['invisible' => [':input[name="planning_center_team"]' => ['value' => '']]],
      ];
    }
    $form['sheet']['sheet_order'] = [
      '#type' => 'number',
      '#title' => $this->t('Order on the sign-up sheet'),
      '#min' => 0,
      '#max' => 999,
      '#step' => 1,
      '#default_value' => (int) ($task['sheet_order'] ?? 0),
      '#description' => $this->t('Where the task comes within each date on the sheet: lowest first (1, 2, 3 …); tasks with the same number go by name.'),
    ];
    $form['sheet']['hide_from_sign_up_sheet'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Hide from sign-up sheet'),
      '#default_value' => (bool) ($task['hide_from_sign_up_sheet'] ?? FALSE),
      '#description' => $this->t('While it is ticked, the task is on none of its group’s sign-up sheets, those sent with reminders and Message a day included. Members can still sign up for it on My schedule, and its reminders still go.'),
    ];

    if ($teams) {
      $form['sheet']['planning_center_team'] = [
        '#type' => 'select',
        '#title' => $this->t('Planning Center team'),
        '#options' => ['' => $this->t('- None -')] + $teams,
        '#default_value' => $currentTeam,
        '#description' => $this->t('Optional. When someone is scheduled for this task, here or by a member on My schedule, they are put on the first Planning Center plan of that date in this team and the position below, as confirmed and with no email from Planning Center. When there is no plan yet, it is tried again at each scheduled sync. Removing the scheduled task takes them off the plan again (only if this site put them there). Members choose nothing: the task carries it.'),
      ];
      foreach ($positionsByTeam as $teamKey => $positions) {
        $form['sheet']['planning_center_position_' . $teamKey] = [
          '#type' => 'select',
          '#title' => $this->t('Position'),
          '#options' => ['' => $this->t('- Choose a position -')] + $positions,
          '#default_value' => $teamKey === $currentTeam && $currentPosition !== NULL ? $currentPosition : '',
          '#states' => ['visible' => [':input[name="planning_center_team"]' => ['value' => (string) $teamKey]]],
        ];
      }
    }

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $task === NULL ? $this->t('Add the task') : $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.tasks'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    // #states only shows the fields in the browser; the fields of the chosen repeat are checked here.
    $repeat = $form_state->getValue('repeat');
    if (in_array($repeat, ['weekly', 'monthly_weekday'], TRUE) && !$this->checked($form_state->getValue('weekdays'))) {
      $form_state->setErrorByName('weekdays', $this->t('Choose the day of the week.'));
    }
    if ($repeat === 'monthly_weekday' && !$this->checked($form_state->getValue('weeks_of_month'))) {
      $form_state->setErrorByName('weeks_of_month', $this->t('Choose which one in the month: the first, second, third, fourth or last.'));
    }
    if ($repeat === 'monthly_day' && (string) $form_state->getValue('day_of_month') === '') {
      $form_state->setErrorByName('day_of_month', $this->t('Choose a day of the month from 1 to 31.'));
    }
    foreach (['first', 'second'] as $which) {
      if (!$form_state->getValue($which . '_notice_on')) {
        continue;
      }
      $words = GroupEditor::value($form_state->getValue($which . '_notification'));
      $text = html_entity_decode(strip_tags((string) ($words['html'] ?? $words['text'] ?? '')), ENT_QUOTES | ENT_HTML5);
      if (preg_replace('/[\s\x{00A0}]+/u', '', $text) === '') {
        $form_state->setErrorByName($which . '_notification', $this->t('Write the @which notification, or untick Send the @which notice.', ['@which' => $which]));
      }
      if ((string) $form_state->getValue($which . '_notice_days') === '') {
        $form_state->setErrorByName($which . '_notice_days', $this->t('Give the days before for the @which notice, or untick Send the @which notice.', ['@which' => $which]));
      }
    }
    $team = (string) $form_state->getValue('planning_center_team');
    if ($team !== '' && (string) $form_state->getValue('planning_center_position_' . $team) === '') {
      $form_state->setErrorByName('planning_center_position_' . $team, $this->t('Choose the position in the Planning Center team, or set the team to None.'));
    }
  }

  /**
   * The team position chosen: the position select of the team chosen, or NULL for none.
   */
  private function chosenTeamPosition(FormStateInterface $form_state): ?int {
    $team = (string) $form_state->getValue('planning_center_team');
    if ($team === '') {
      return NULL;
    }
    $position = (string) $form_state->getValue('planning_center_position_' . $team);
    return $position === '' ? NULL : (int) $position;
  }

  /**
   * The keys of the ticked boxes of a checkboxes element.
   */
  private function checked(mixed $value): array {
    return array_values(array_map('intval', array_keys(array_filter((array) $value))));
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $taskId = $form_state->get('task_id');
    $repeat = (string) $form_state->getValue('repeat');
    try {
      $task = $this->manager->saveTask($taskId === NULL ? NULL : (int) $taskId, [
        'name' => (string) $form_state->getValue('name'),
        'description' => GroupEditor::value($form_state->getValue('description')),
        'repeat' => $repeat,
        'interval_count' => (int) $form_state->getValue($repeat === 'weekly' ? 'weeks_apart' : 'months_apart'),
        // The boxes are 1 (Monday) to 7 (Sunday); the ML service counts 0 (Monday) to 6 (Sunday).
        'weekdays' => array_map(fn ($day) => $day - 1, $this->checked($form_state->getValue('weekdays'))),
        'weeks_of_month' => $this->checked($form_state->getValue('weeks_of_month')),
        'first_date' => (string) $form_state->getValue('first_date'),
        'day_of_month' => $repeat === 'monthly_day' ? (int) $form_state->getValue('day_of_month') : NULL,
        'first_notification' => GroupEditor::value($form_state->getValue('first_notification')),
        'second_notification' => GroupEditor::value($form_state->getValue('second_notification')),
        'first_notice_days' => $this->days($form_state->getValue('first_notice_days')),
        'second_notice_days' => $this->days($form_state->getValue('second_notice_days')),
        'signature_id' => (string) $form_state->getValue('signature_id'),
        'owner_uid' => $form_state->getValue('owner_uid') ? (int) $form_state->getValue('owner_uid') : NULL,
        'show_sent_by' => (bool) $form_state->getValue('show_sent_by'),
        'send_copy' => (bool) $form_state->getValue('send_copy'),
        'first_notice_on' => (bool) $form_state->getValue('first_notice_on'),
        'second_notice_on' => (bool) $form_state->getValue('second_notice_on'),
        'first_notice_sheet' => (bool) $form_state->getValue('first_notice_sheet'),
        'second_notice_sheet' => (bool) $form_state->getValue('second_notice_sheet'),
        'expected_occurrences' => (int) $form_state->getValue('expected_occurrences'),
        'sheet_order' => (int) $form_state->getValue('sheet_order'),
        'hide_from_sign_up_sheet' => (bool) $form_state->getValue('hide_from_sign_up_sheet'),
        'group_id' => $form_state->getValue('group_id') !== '' ? (int) $form_state->getValue('group_id') : NULL,
      ] + (isset($form['sheet']['planning_center_team']) ? [
        'team_position_id' => $this->chosenTeamPosition($form_state),
        'expected_occurrences_shown' => (int) $form_state->getValue('expected_occurrences_shown'),
        'expected_occurrences_locked' => (bool) $form_state->getValue('expected_occurrences_locked'),
      ] : []));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($taskId === NULL
      ? $this->t('Added the task “@name”: @how_often.', ['@name' => $task['name'], '@how_often' => $task['how_often']])
      : $this->t('Saved “@name”.', ['@name' => $task['name']]));
    $form_state->setRedirect('bible_admin.tasks');
  }

  /**
   * A days-before box: a whole number, or NULL when left empty.
   */
  private function days(mixed $value): ?int {
    return $value === NULL || $value === '' ? NULL : (int) $value;
  }

}
