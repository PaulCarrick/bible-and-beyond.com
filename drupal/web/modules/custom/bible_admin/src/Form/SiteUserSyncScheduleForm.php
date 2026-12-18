<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Datetime\TimeZoneFormHelper;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Schedule the Planning Center sync (2026-12-18, the owner's request: "add a scheduled sync button to the sync page
 * ... a period (daily, weekly, monthly) ... the day of the week or the day of the month ... a time", its days chosen
 * as a task's are on the Tasks page). The five-minute job starts the sync in the background at each time
 * (planning_center_sync_schedule.py). One schedule at most; saving replaces it, Remove takes it away.
 */
class SiteUserSyncScheduleForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_planning_center_sync_schedule';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $schedule = $this->manager->planningCenterSyncStatus()['schedule'] ?? NULL;
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $schedule = is_array($schedule) ? $schedule : [];
    $form_state->set('has_schedule', (bool) $schedule);

    $form['intro'] = [
      '#markup' => '<p>' . $this->t('At each time below the sync starts by itself in the background, just as if Sync had been pressed. If a sync is still running then, that time is skipped. Sync on the previous page still works at any time.') . '</p>'
        . ($schedule ? '<p>' . $this->t('Now: @when.', ['@when' => $schedule['description'] ?? '']) . '</p>' : ''),
    ];

    // How often: as a task's on the Tasks page (TaskForm), with every day as well.
    $form['recurrence'] = [
      '#type' => 'fieldset',
      '#title' => $this->t('How often'),
    ];
    $repeat = $schedule['repeat'] ?? 'weekly';
    $every = (int) ($schedule['interval_count'] ?? 1);
    $form['recurrence']['repeat'] = [
      '#type' => 'radios',
      '#title' => $this->t('Runs'),
      '#title_display' => 'invisible',
      '#options' => [
        'daily' => $this->t('Daily'),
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
      '#default_value' => in_array($repeat, ['monthly_day', 'monthly_weekday'], TRUE) ? $every : 1,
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
      '#default_value' => $schedule['weeks_of_month'] ?? [],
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
      '#default_value' => array_map(fn ($weekday) => (int) $weekday + 1, $schedule['weekdays'] ?? []),
      '#description' => $this->t('One or more.'),
      '#states' => ['visible' => $onWeekdays],
    ];
    $form['recurrence']['day_of_month'] = [
      '#type' => 'number',
      '#title' => $this->t('Day of the month'),
      '#min' => 1,
      '#max' => 31,
      '#default_value' => $schedule['day_of_month'] ?? NULL,
      '#description' => $this->t('1 to 31. The 29th, 30th and 31st mean the last day in shorter months.'),
      '#states' => ['visible' => $byDay, 'required' => $byDay],
    ];
    $zone = $this->currentUser()->getTimeZone() ?: $this->config('system.date')->get('timezone.default');
    $form['recurrence']['first_date'] = [
      '#type' => 'date',
      '#title' => $this->t('Starting'),
      '#default_value' => $schedule['first_date'] ?? (new \DateTimeImmutable('now', new \DateTimeZone($zone ?: 'UTC')))->format('Y-m-d'),
      '#required' => TRUE,
      '#description' => $this->t('No sync is started before this date. Every few weeks or months counts from its week or month.'),
    ];
    $form['recurrence']['run_time'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Time'),
      '#attributes' => ['type' => 'time'],
      '#size' => 8,
      '#default_value' => $schedule['run_time'] ?? '02:00',
      '#required' => TRUE,
      '#description' => $this->t('A quiet time is best, such as the early morning: the sync takes a while and shares Planning Center’s limit with the site’s pages.'),
    ];
    $form['recurrence']['timezone'] = [
      '#type' => 'select',
      '#title' => $this->t('Time zone'),
      '#options' => TimeZoneFormHelper::getOptionsListByRegion(),
      '#default_value' => $schedule['timezone'] ?? $zone,
      '#required' => TRUE,
    ];

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Save the schedule'),
      '#button_type' => 'primary',
    ];
    if ($schedule) {
      $form['actions']['remove'] = [
        '#type' => 'submit',
        '#value' => $this->t('Remove the schedule'),
        '#submit' => ['::removeSchedule'],
        '#limit_validation_errors' => [],
      ];
    }
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.site_user_planning_center_sync'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if (($form_state->getTriggeringElement()['#submit'][0] ?? '') === '::removeSchedule') {
      return;
    }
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
  }

  /**
   * The keys of the ticked boxes of a checkboxes element.
   */
  private function checked(mixed $value): array {
    return array_values(array_map('intval', array_keys(array_filter((array) $value))));
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $repeat = (string) $form_state->getValue('repeat');
    try {
      $schedule = $this->manager->savePlanningCenterSyncSchedule([
        'repeat' => $repeat,
        'interval_count' => (int) $form_state->getValue($repeat === 'weekly' ? 'weeks_apart' : 'months_apart'),
        // The boxes are 1 (Monday) to 7 (Sunday); the ML service counts 0 (Monday) to 6 (Sunday).
        'weekdays' => array_map(fn ($day) => $day - 1, $this->checked($form_state->getValue('weekdays'))),
        'weeks_of_month' => $this->checked($form_state->getValue('weeks_of_month')),
        'day_of_month' => $repeat === 'monthly_day' ? (int) $form_state->getValue('day_of_month') : NULL,
        'first_date' => (string) $form_state->getValue('first_date'),
        'run_time' => (string) $form_state->getValue('run_time'),
        'timezone' => (string) $form_state->getValue('timezone'),
      ]);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $next = strtotime((string) ($schedule['next_run_at'] ?? ''));
    $this->messenger()->addStatus($this->t('The sync is scheduled: @when. The next one starts @next.', [
      '@when' => $schedule['description'] ?? '',
      '@next' => $next ? \Drupal::service('date.formatter')->format($next, 'medium') : '',
    ]));
    $form_state->setRedirect('bible_admin.site_user_planning_center_sync');
  }

  /**
   * Remove the schedule.
   */
  public function removeSchedule(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->removePlanningCenterSyncSchedule();
      $this->messenger()->addStatus($this->t('The schedule was removed. The sync now starts only when Sync is pressed.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.site_user_planning_center_sync');
  }

}
