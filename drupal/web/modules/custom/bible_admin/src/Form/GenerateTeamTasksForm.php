<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;

/**
 * "Generate tasks" on a team's own Change the team page (added 2026-12-19 at the owner's request, for that team
 * only): asks first, then makes a task for each of the team's Planning Center positions that no task stands for yet,
 * every Sunday from today with both notices off (Planning Center sends its own reminders), the team as its group
 * (admin_tasks.generate_team_tasks). A position that already has a task is left alone, so it can be pressed again.
 */
class GenerateTeamTasksForm extends ConfirmFormBase {

  /**
   * The team, as getGroup gives it.
   */
  protected array $team = [];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_generate_team_tasks';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $group_id = NULL): array {
    // Only while Planning Center is set up (its token saved; the owner's rule, 2026-12-19).
    if (!PlanningCenterAccess::isSetUp()) {
      throw new AccessDeniedHttpException();
    }
    try {
      $this->team = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the teams'), '#url' => Url::fromRoute('bible_admin.teams')]];
    }
    $form_state->set('group_id', (int) $this->team['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Generate a task for each Planning Center position of the team “@team”?', ['@team' => $this->team['name'] ?? '']);
  }

  public function getDescription() {
    return $this->t('Only this team is changed. For each of its Planning Center positions that no task stands for yet, a task is made, named after the team and the position, every Sunday from today. Its first and second notices are turned off, since Planning Center sends its own reminders. Its group is the team, and sign-ups for it go to the Planning Center plan. Positions that already have a task, and positions made on this site, are left alone. The new tasks are yours; change or delete them on the Tasks page.');
  }

  public function getConfirmText() {
    return $this->t('Generate tasks');
  }

  public function getCancelUrl(): Url {
    return empty($this->team['id']) ? Url::fromRoute('bible_admin.teams') : Url::fromRoute('bible_admin.group_edit', ['group_id' => $this->team['id']]);
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $groupId = (int) $form_state->get('group_id');
      $answer = $this->manager->generateTeamTasks($groupId);
      $created = count($answer['created']);
      $this->messenger()->addStatus($created === 0
        ? $this->t('No tasks were needed: every Planning Center position of this team already has one (@skipped in all).', ['@skipped' => (int) $answer['skipped']])
        : $this->formatPlural($created, 'Made 1 task, every Sunday with no notices.', 'Made @count tasks, every Sunday with no notices.')
          . ' ' . $this->formatPlural((int) $answer['skipped'], '1 position already had a task.', '@count positions already had a task.')
          . (!empty($answer['expected_updated']) ? ' ' . $this->formatPlural((int) $answer['expected_updated'],
            '1 of them expects as many people as Planning Center\'s coming plans need.',
            '@count of them expect as many people as Planning Center\'s coming plans need.') : ''));
      if (!empty($answer['left_out'])) {
        $this->messenger()->addWarning($this->formatPlural((int) $answer['left_out'],
          '1 position got no task: you have reached the most tasks one person can keep. Delete some on the Tasks page and press Generate tasks again.',
          '@count positions got no task: you have reached the most tasks one person can keep. Delete some on the Tasks page and press Generate tasks again.'));
      }
      $form_state->setRedirect('bible_admin.tasks');
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRedirect('bible_admin.group_edit', ['group_id' => (int) $form_state->get('group_id')]);
    }
  }

}
