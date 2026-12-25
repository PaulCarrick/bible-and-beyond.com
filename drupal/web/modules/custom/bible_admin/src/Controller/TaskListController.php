<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The tasks this user may see (their own, or everyone's with an Owner column): how often each comes round and its
 * next date, with Edit and Delete.
 */
class TaskListController extends ControllerBase {

  public function __construct(
    private readonly BibleManager $manager,
    private readonly DateFormatterInterface $dateFormatter,
  ) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('date.formatter'));
  }

  public function build(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('A task comes round weekly, monthly on a day, or monthly on a weekday (such as the first Sunday), every few weeks or months or once a year, and has the words of a first and a second notification. Only you see your tasks. Each notification is emailed to the site user the days before you set, at 8:00 AM your time. Use Schedule beside a task to give it to a site user on one of its next dates; the Scheduled tasks page lists them.'),
      ],
    ];
    try {
      $tasks = $this->manager->listTasks();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    // The tasks of a team ticked "Hide from tasks" (Change the team; 2026-12-25) are left out, and counted.
    $shown = array_filter($tasks, fn (array $task) => empty($task['is_team_hidden']));
    $hiddenCount = count($tasks) - count($shown);
    $tasks = $shown;
    if ($hiddenCount) {
      $build['hidden'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->formatPlural($hiddenCount, '1 task is not listed because its team is hidden from tasks. To bring it back, untick “Hide from tasks” on that team’s Change the team page.', '@count tasks are not listed because their teams are hidden from tasks. To bring them back, untick “Hide from tasks” on each team’s Change the team page.'),
      ];
    }
    // A box that filters the list as you type, and headers that sort it (2026-12-19, the owner's request: "search for
    // a specific team or position"; a generated task's name is "Team (service type) – Position", so the name and the
    // Group column find both).
    $build['filter'] = ListFilter::element((string) $this->t('Name, group, owner or description contains'));
    $build['#attached']['library'][] = 'bible_admin/sortable_table';
    $showOwner = $this->currentUser()->hasPermission('administer signatures and tasks');
    // The group of each task (2026-11-27): its name, from the groups this user may see.
    $groupNames = [];
    try {
      foreach ($this->manager->signUpSheetGroups() as $group) {
        $groupNames[(int) $group['id']] = $group['name'];
      }
    }
    catch (BibleManagerException) {
    }

    $rows = [];
    foreach ($tasks as $task) {
      $links = [
        ['title' => $this->t('Schedule'), 'url' => Url::fromRoute('bible_admin.task_schedule', ['task_id' => $task['id']])],
        ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.task_edit', ['task_id' => $task['id']])],
        ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.task_delete', ['task_id' => $task['id']])],
      ];
      $row = [['data' => EditLink::title((string) $task['name'], Url::fromRoute('bible_admin.task_edit', ['task_id' => $task['id']])), 'data-sort-value' => (string) $task['name']]];
      if ($showOwner) {
        $row[] = ['data' => ['#plain_text' => $task['owner_name']]];
      }
      $row[] = ['data' => ['#plain_text' => empty($task['group_id']) ? (string) $this->t('None') : ($groupNames[(int) $task['group_id']] ?? (string) $this->t('Another leader’s group'))]];
      $row[] = ['data' => ['#plain_text' => $task['how_often']]];
      $row[] = ['data' => ['#plain_text' => $this->formatDay($task['next_date'])], 'data-sort-value' => $task['next_date']];
      $row[] = ['data' => ['#plain_text' => $task['preview']]];
      $row[] = ['data' => ['#type' => 'operations', '#links' => $links]];
      $rows[] = $row;
    }

    $header = [$this->t('Name')];
    if ($showOwner) {
      $header[] = $this->t('Owner');
    }
    $header[] = $this->t('Group');
    $header[] = ['data' => $this->t('How often'), 'data-no-sort' => ''];
    $header[] = $this->t('Next');
    $header[] = ['data' => $this->t('Description'), 'data-no-sort' => ''];
    $header[] = ['data' => $this->t('Operations'), 'data-no-sort' => ''];
    $build['table'] = [
      '#type' => 'table',
      '#header' => $header,
      '#rows' => $rows,
      '#empty' => $this->t('There are no tasks yet.'),
      '#attributes' => ['class' => ['bible-admin-sortable', ListFilter::TABLE_CLASS]],
    ];
    return $build;
  }

  /**
   * A day such as "Thu, Nov 19, 2026" (the date has no time, so no time zone change).
   */
  private function formatDay(string $day): string {
    $date = \DateTimeImmutable::createFromFormat('!Y-m-d', $day, new \DateTimeZone('UTC'));
    return $date === FALSE ? $day : $this->dateFormatter->format($date->getTimestamp(), 'custom', 'D, M j, Y', 'UTC');
  }

}
