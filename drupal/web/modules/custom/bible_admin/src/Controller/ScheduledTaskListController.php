<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\PersonPicture;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\Request;

/**
 * The scheduled tasks of the tasks this user may see: the coming ones by date, and the past ones (latest first)
 * folded away below, each with Edit and Remove. Also the Scheduled task report (report()), to print.
 */
class ScheduledTaskListController extends ControllerBase {

  /**
   * The small pictures of the people on the page (PersonPicture), by account id.
   */
  private array $pictures = [];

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
        '#value' => $this->t('Who does which task on which date. To schedule one, use Schedule beside the task on the <a href=":tasks">Tasks</a> page and choose the site user and one of its dates in the next two months. Schedule tasks fills a whole day at once, and the Scheduled Task Report lists them day by day, ready to print.', [
          ':tasks' => Url::fromRoute('bible_admin.tasks')->toString(),
        ]),
      ],
    ];
    // Only while Planning Center is set up (the owner's rule, 2026-12-19).
    if (PlanningCenterAccess::isSetUp()) {
      $build['intro_planning_center'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('When a task stands for a Planning Center team position, the people Planning Center has in that position on a date are listed too, scheduled by “Planning Center”. They are read only here: change them in Planning Center, which also sends their reminders.'),
      ];
    }
    try {
      $schedules = $this->manager->listScheduledTasks();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $showOwner = $this->currentUser()->hasPermission('administer signatures and tasks');
    $coming = array_values(array_filter($schedules, fn ($schedule) => !$schedule['past']));
    $past = array_reverse(array_values(array_filter($schedules, fn ($schedule) => $schedule['past'])));

    $build['#attached']['library'][] = 'bible_admin/sortable_table';
    $build['#attached']['library'][] = 'core/drupal.dialog.ajax';
    // Each person's picture at the start of their row (2026-12-21).
    $this->pictures = PersonPicture::load($this->manager, array_column($schedules, 'user_id'));
    PersonPicture::attach($build);
    // A box that filters both lists as you type (ListFilter; 2026-12-02, the owner's request); a match in Past
    // opens it.
    $build['filter'] = ListFilter::element((string) $this->t('Task, person or date contains'));
    $build['coming'] = $this->table($coming, $showOwner, $this->t('Nothing is scheduled from today on.'), 'ascending');
    if ($past) {
      $build['past'] = [
        '#type' => 'details',
        '#title' => $this->t('Past (@count)', ['@count' => count($past)]),
        '#open' => FALSE,
        'table' => $this->table($past, $showOwner, '', 'descending'),
      ];
    }
    return $build;
  }

  /**
   * The Scheduled task report (added 2026-11-23 at the owner's request, like their paper sign-up sheet): the
   * scheduled tasks from one date to another (today and four weeks on, to start), a section for each day with a
   * row per task: the task, the person, the note, their email and their phone. Only days with something
   * scheduled appear. Print prints only the report (css/scheduled-task-report.css).
   */
  public function report(Request $request): array {
    // Today in this user's time zone, as a plain date like the ones typed in the boxes.
    $zone = new \DateTimeZone($this->currentUser()->getTimeZone() ?: 'UTC');
    $today = $this->dateFrom((new \DateTimeImmutable('now', $zone))->format('Y-m-d'));
    $from = $this->dateFrom((string) $request->query->get('from', '')) ?? $today;
    $to = $this->dateFrom((string) $request->query->get('to', '')) ?? $from->modify('+27 days');
    if ($to->format('Y-m-d') < $from->format('Y-m-d')) {
      [$from, $to] = [$to, $from];
    }
    // The Group filter (2026-11-27, the owner's request): all groups, one group's tasks, or the tasks of no group.
    // The groups offered are this user's own, or everyone's for an administrator.
    $groupNames = [];
    try {
      foreach ($this->manager->signUpSheetGroups() as $group) {
        $groupNames[(string) $group['id']] = $group['name'];
      }
    }
    catch (BibleManagerException) {
    }
    $chosenGroup = (string) $request->query->get('group', '');
    if ($chosenGroup !== 'none' && !isset($groupNames[$chosenGroup])) {
      $chosenGroup = '';
    }
    $groupOptions = [['value' => '', 'label' => (string) $this->t('All groups'), 'selected' => $chosenGroup === '']];
    foreach ($groupNames as $id => $name) {
      $groupOptions[] = ['value' => $id, 'label' => $name, 'selected' => $chosenGroup === (string) $id];
    }
    $groupOptions[] = ['value' => 'none', 'label' => (string) $this->t('Tasks with no group'), 'selected' => $chosenGroup === 'none'];
    $build = [
      '#cache' => ['max-age' => 0],
      '#attached' => ['library' => ['bible_admin/scheduled_task_report']],
      'filters' => [
        '#type' => 'inline_template',
        '#template' => '<form method="get" class="scheduled-task-report-filters">'
          . '<label>{{ from_label }}<input type="date" name="from" value="{{ from }}"></label>'
          . '<label>{{ to_label }}<input type="date" name="to" value="{{ to }}"></label>'
          . '<label>{{ group_label }}<select name="group">{% for option in groups %}<option value="{{ option.value }}"{% if option.selected %} selected{% endif %}>{{ option.label }}</option>{% endfor %}</select></label>'
          . '<button type="submit" class="button">{{ show }}</button>'
          . '<button type="button" class="button button--primary" data-print-report>{{ print }}</button>'
          . '<a href="{{ back_url }}">{{ back }}</a>'
          . '</form>',
        '#context' => [
          'from_label' => $this->t('From'),
          'to_label' => $this->t('To'),
          'from' => $from->format('Y-m-d'),
          'to' => $to->format('Y-m-d'),
          'group_label' => $this->t('Group'),
          'groups' => $groupOptions,
          'show' => $this->t('Show'),
          'print' => $this->t('Print'),
          'back' => $this->t('Back to the scheduled tasks'),
          'back_url' => Url::fromRoute('bible_admin.scheduled_tasks')->toString(),
        ],
      ],
      'report' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['scheduled-task-report']],
        // Shown only when printing, since the page's own title is not printed.
        'title' => ['#type' => 'html_tag', '#tag' => 'h1', '#value' => $chosenGroup === ''
          ? $this->t('Scheduled Task Report')
          : $this->t('Scheduled Task Report: @group', ['@group' => $chosenGroup === 'none' ? $this->t('tasks with no group') : $groupNames[$chosenGroup]]), '#attributes' => ['class' => ['scheduled-task-report-title']]],
      ],
    ];
    try {
      $schedules = $this->manager->listScheduledTasks();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $days = [];
    foreach ($schedules as $schedule) {
      $groupOfTask = isset($schedule['group_id']) ? (string) $schedule['group_id'] : '';
      if ($chosenGroup === 'none' ? $groupOfTask !== '' : ($chosenGroup !== '' && $groupOfTask !== $chosenGroup)) {
        continue;
      }
      if ($schedule['on_date'] >= $from->format('Y-m-d') && $schedule['on_date'] <= $to->format('Y-m-d')) {
        $days[$schedule['on_date']][] = $schedule;
      }
    }
    ksort($days);
    if (!$days) {
      $build['report']['empty'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Nothing is scheduled from @from to @to.', ['@from' => $this->longDay($from->format('Y-m-d')), '@to' => $this->longDay($to->format('Y-m-d'))]),
      ];
      return $build;
    }
    // Each person's picture before their name (2026-12-21; not printed).
    $pictures = PersonPicture::load($this->manager, array_merge(...array_map(fn ($daySchedules) => array_column($daySchedules, 'user_id'), array_values($days))));
    PersonPicture::attach($build);
    foreach ($days as $day => $daySchedules) {
      usort($daySchedules, fn ($first, $second) => [mb_strtolower($first['task_name']), mb_strtolower($first['user_name'])] <=> [mb_strtolower($second['task_name']), mb_strtolower($second['user_name'])]);
      $rows = [];
      foreach ($daySchedules as $schedule) {
        $rows[] = [
          ['data' => ['#plain_text' => $schedule['task_name']]],
          ['data' => $this->reportName($pictures, $schedule)],
          ['data' => ['#plain_text' => $schedule['note_text']], 'class' => ['scheduled-task-report-notes']],
          ['data' => ['#plain_text' => $schedule['email']]],
          ['data' => ['#plain_text' => $schedule['phone']]],
          ['data' => ['#plain_text' => !empty($schedule['confirmed']) ? (string) $this->t('Yes') : (string) $this->t('No')]],
        ];
      }
      $build['report']['day_' . $day] = [
        '#type' => 'container',
        '#attributes' => ['class' => ['scheduled-task-report-day']],
        'heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->longDay($day)],
        'table' => [
          '#type' => 'table',
          '#header' => [$this->t('Task'), $this->t('Name'), $this->t('Notes'), $this->t('Email'), $this->t('Phone (Text)'), $this->t('Confirmed')],
          '#colgroups' => [[['class' => ['task']], ['class' => ['name']], ['class' => ['notes']], ['class' => ['email']], ['class' => ['phone']], ['class' => ['confirmed']]]],
          '#rows' => $rows,
        ],
      ];
    }
    return $build;
  }

  /**
   * A date typed in the report's From or To box (Y-m-d), or NULL when there is none or it is not a date.
   */
  /**
   * A name on the report: the person's picture, then their name linked to their Site users entry when allowed.
   */
  private function reportName(array $pictures, array $schedule): array {
    $name = $schedule['user_name'] !== '' ? $schedule['user_name'] : (string) $schedule['user_label'];
    return PersonPicture::nameWithPicture($pictures, (int) $schedule['user_id'], $name);
  }

  private function dateFrom(string $value): ?\DateTimeImmutable {
    $date = \DateTimeImmutable::createFromFormat('!Y-m-d', $value, new \DateTimeZone('UTC'));
    return $date !== FALSE && $date->format('Y-m-d') === $value ? $date : NULL;
  }

  /**
   * A day such as "Sunday, December 6, 2026" (a date with no time, so no time zone change).
   */
  /**
   * The Call action (CallPersonForm), opened in a dialog; NULL when the person has no phone or the user may not call.
   */
  private function callLink(Url $url, string $name): ?array {
    if (!$url->access()) {
      return NULL;
    }
    $url->setOption('attributes', [
      'class' => ['use-ajax'],
      'data-dialog-type' => 'modal',
      'data-dialog-options' => json_encode(['width' => 600, 'title' => (string) $this->t('Call @name', ['@name' => $name])]),
    ]);
    return ['title' => $this->t('Call'), 'url' => $url];
  }

  private function longDay(string $day): string {
    $date = \DateTimeImmutable::createFromFormat('!Y-m-d', $day, new \DateTimeZone('UTC'));
    return $date === FALSE ? $day : $date->format('l, F j, Y');
  }

  /**
   * One table of scheduled tasks. Date, Task and Site user sort by a click on their header (2026-11-23, the owner's
   * request; js/sortable-table.js); the rows come sorted by date ($dateOrder: the coming ones soonest first, the
   * past ones latest first), and the Date header says so.
   */
  private function table(array $schedules, bool $showOwner, $empty, string $dateOrder): array {
    $rows = [];
    // A Planning Center column (2026-12-18) when any of them stands for a Planning Center team position: whether the
    // person was put on that date's plan, is waiting for one, or could not be.
    $showPlanningCenter = PlanningCenterAccess::isSetUp() && (bool) array_filter($schedules, fn ($schedule) => !empty($schedule['planning_center']));
    foreach ($schedules as $schedule) {
      // A place imported from Planning Center (planning_center_places.py; 2026-12-21, the owner's request): shown
      // read only, with no Edit, Call or Remove, since it is changed in Planning Center.
      $fromPlanningCenter = ($schedule['source'] ?? 'site') === 'planning_center';
      $links = $fromPlanningCenter ? [] : [
        ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.scheduled_task_edit', ['schedule_id' => $schedule['id']])],
        ['title' => $this->t('Remove'), 'url' => Url::fromRoute('bible_admin.scheduled_task_remove', ['schedule_id' => $schedule['id']])],
      ];
      // Call the person it is scheduled for (a voice call, 2026-12-02), before Remove, when they have a phone.
      if (!$fromPlanningCenter && ($schedule['phone'] ?? '') !== ''
        && ($call = $this->callLink(Url::fromRoute('bible_admin.scheduled_task_call', ['schedule_id' => $schedule['id']]), (string) $schedule['user_label']))) {
        array_splice($links, 1, 0, [$call]);
      }
      $row = [
        PersonPicture::cell($this->pictures, (int) $schedule['user_id'], (string) $schedule['user_label']),
        ['data' => ['#plain_text' => $this->formatDay($schedule['on_date'])], 'data-sort-value' => $schedule['on_date']],
        // The task's name opens this scheduled task's Edit page (2026-12-21, the owner's rule: the first column that
        // is not a member link, on a line with Edit); a Planning Center place has no Edit, so it stays plain.
        [
          'data' => $fromPlanningCenter ? ['#plain_text' => $schedule['task_name']] : EditLink::title((string) $schedule['task_name'], Url::fromRoute('bible_admin.scheduled_task_edit', ['schedule_id' => $schedule['id']])),
          'data-sort-value' => (string) $schedule['task_name'],
        ],
        ['data' => PersonPicture::nameLink((int) $schedule['user_id'], (string) $schedule['user_label']), 'data-sort-value' => (string) $schedule['user_label']],
        ['data' => ['#plain_text' => !empty($schedule['confirmed']) ? (string) $this->t('Yes') : (string) $this->t('No')]],
      ];
      if ($showPlanningCenter) {
        $row[] = ['data' => ['#plain_text' => (string) ($schedule['planning_center'] ?? '—')]];
      }
      $row[] = ['data' => $fromPlanningCenter ? ['#plain_text' => (string) $this->t('Sent by Planning Center')] : $this->reminders($schedule)];
      if ($showOwner) {
        $row[] = ['data' => ['#plain_text' => $schedule['owner_name']]];
      }
      $row[] = ['data' => ['#plain_text' => $schedule['created_by_name']]];
      $row[] = ['data' => $links ? ['#type' => 'operations', '#links' => $links] : ['#plain_text' => '']];
      $rows[] = $row;
    }
    $header = [
      PersonPicture::header(),
      ['data' => $this->t('Date'), 'data-sort-default' => $dateOrder],
      $this->t('Task'),
      $this->t('Site user'),
      $this->t('Confirmed'),
    ];
    if ($showPlanningCenter) {
      $header[] = ['data' => $this->t('Planning Center'), 'data-no-sort' => ''];
    }
    $header[] = ['data' => $this->t('Reminders'), 'data-no-sort' => ''];
    if ($showOwner) {
      $header[] = ['data' => $this->t('Task owner'), 'data-no-sort' => ''];
    }
    $header[] = ['data' => $this->t('Scheduled by'), 'data-no-sort' => ''];
    $header[] = ['data' => $this->t('Operations'), 'data-no-sort' => ''];
    return [
      '#type' => 'table',
      '#header' => $header,
      '#rows' => $rows,
      '#empty' => $empty,
      '#attributes' => ['class' => ['bible-admin-sortable', ListFilter::TABLE_CLASS]],
    ];
  }

  /**
   * Each reminder the task sends: its day, and how it went (or nothing yet). "None" when the task sends none.
   */
  private function reminders(array $schedule): array {
    $items = [];
    foreach (['first' => $this->t('First'), 'second' => $this->t('Second')] as $which => $label) {
      if ($schedule[$which . '_notice_date'] === NULL) {
        continue;
      }
      $outcome = $schedule[$which . '_notice_result'] !== '' ? $schedule[$which . '_notice_result'] : $this->t('not sent yet');
      $items[] = $this->t('@which, @day: @outcome', [
        '@which' => $label,
        '@day' => $this->formatDay($schedule[$which . '_notice_date']),
        '@outcome' => $outcome,
      ]);
    }
    return $items ? ['#theme' => 'item_list', '#items' => $items] : ['#plain_text' => (string) $this->t('None')];
  }

  /**
   * A day such as "Sun, Nov 22, 2026" (a date with no time, so no time zone change).
   */
  private function formatDay(string $day): string {
    $date = \DateTimeImmutable::createFromFormat('!Y-m-d', $day, new \DateTimeZone('UTC'));
    return $date === FALSE ? $day : $date->format('D, M j, Y');
  }

}
