<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * "Generate tasks" from the Teams page's Planning Center section (added 2026-12-19 at the owner's request): asks
 * first, then makes a task for each Planning Center team position that no task stands for yet, every Sunday from
 * today with both notices off (Planning Center sends its own reminders), the team as its group
 * (admin_tasks.generate_team_tasks). A position that already has a task is left alone, so it can be pressed again.
 */
class GenerateTeamTasksForm extends ConfirmFormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_generate_team_tasks';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $user = $this->currentUser();
    if (!$user->hasPermission('lead groups') && !$user->hasPermission('administer groups')) {
      $this->messenger()->addError($this->t('Only team leaders can generate tasks for team positions.'));
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the tasks'), '#url' => Url::fromRoute('bible_admin.tasks')]];
    }
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Generate a task for each Planning Center team position?');
  }

  public function getDescription() {
    $which = $this->currentUser()->hasPermission('administer groups')
      ? $this->t('every team from Planning Center')
      : $this->t('the Planning Center teams you lead');
    return $this->t('For each position of @which that no task stands for yet, a task is made, named after the team and the position, every Sunday from today. Its first and second notices are turned off, since Planning Center sends its own reminders. Its group is the team, and sign-ups for it go to the Planning Center plan. Positions that already have a task, and positions made on this site, are left alone. The new tasks are yours; change or delete them on the Tasks page.', ['@which' => $which]);
  }

  public function getConfirmText() {
    return $this->t('Generate tasks');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.teams');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $answer = $this->manager->generateTeamTasks();
      $created = count($answer['created']);
      $this->messenger()->addStatus($created === 0
        ? $this->t('No tasks were needed: every Planning Center team position already has one (@skipped in all).', ['@skipped' => (int) $answer['skipped']])
        : $this->formatPlural($created, 'Made 1 task, every Sunday with no notices.', 'Made @count tasks, every Sunday with no notices.')
          . ' ' . $this->formatPlural((int) $answer['skipped'], '1 position already had a task.', '@count positions already had a task.'));
      if (!empty($answer['left_out'])) {
        $this->messenger()->addWarning($this->formatPlural((int) $answer['left_out'],
          '1 position got no task: you have reached the most tasks one person can keep. Delete some on the Tasks page and press Generate tasks again.',
          '@count positions got no task: you have reached the most tasks one person can keep. Delete some on the Tasks page and press Generate tasks again.'));
      }
      $form_state->setRedirect('bible_admin.tasks');
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRedirect('bible_admin.teams');
    }
  }

}
