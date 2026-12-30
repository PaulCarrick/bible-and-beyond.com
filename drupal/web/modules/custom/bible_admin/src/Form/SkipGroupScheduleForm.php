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
 * "Skip sends" of a group's repeating scheduled email (added 2026-12-30 at the owner's request: "let's add a count
 * to skip, an integer"): its next sends are skipped, as many as typed, and it then goes on as usual
 * (group_schedules.skip_sends). 0 skips none, which also undoes an earlier skip.
 */
class SkipGroupScheduleForm extends FormBase {

  /**
   * The most sends skipped at once (group_schedules.MAX_SKIPPED).
   */
  private const MOST_SKIPPED = 52;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_skip_group_schedule';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = '', string $schedule_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    $groupPage = Url::fromRoute('bible_admin.group', ['group_id' => $group_id]);
    $back = ['back' => ['#type' => 'link', '#title' => $this->t('Back to the group'), '#url' => $groupPage]];
    try {
      $schedule = $this->manager->getGroupSchedule((int) $group_id, (int) $schedule_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $back;
    }
    if ($schedule['repeat'] === 'once') {
      $this->messenger()->addWarning($this->t('This email goes only once, so there is nothing to skip: remove it, or change its date.'));
      return $back;
    }
    // One that repeats but has no next time was stopped (found 2026-12-30: this page then failed).
    if ($schedule['next_run_local'] === NULL) {
      $this->messenger()->addWarning($this->t('This email is stopped and is not sending anything, so there is nothing to skip.'));
      return $back;
    }
    $form_state->set('group_id', (int) $group_id);
    $form_state->set('schedule_id', (int) $schedule_id);
    $what = match ($schedule['kind']) {
      'verse' => $this->t('The verse card'),
      'picture' => $this->t('The picture message “@subject”', ['@subject' => $schedule['subject']]),
      default => $this->t('The message “@subject”', ['@subject' => $schedule['subject']]),
    };
    $next = $schedule['skipping']
      ? $this->formatPlural($schedule['skipping'], 'It is skipping 1 send now, so the next one goes on @next.', 'It is skipping @count sends now, so the next one goes on @next.', ['@next' => $schedule['next_run_local']])
      : $this->t('The next one goes on @next.', ['@next' => $schedule['next_run_local']]);
    $form['about'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('@what goes: @when.', ['@what' => $what, '@when' => $schedule['description']]) . ' ' . $next,
    ];
    $form['count'] = [
      '#type' => 'number',
      '#title' => $this->t('How many to skip'),
      '#min' => 0,
      '#max' => self::MOST_SKIPPED,
      '#step' => 1,
      '#required' => TRUE,
      '#default_value' => $schedule['skipping'] ?: 1,
      '#description' => $this->t('Counted from @first. After those it goes on as usual, with nothing to change back. 0 skips none.', ['@first' => $schedule['unskipped_run_local']]),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['cancel'] = ['#type' => 'link', '#title' => $this->t('Cancel'), '#url' => $groupPage, '#attributes' => ['class' => ['button']]];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    $count = (int) $form_state->getValue('count');
    try {
      $schedule = $this->manager->skipGroupSchedule($groupId, (int) $form_state->get('schedule_id'), $count);
      $this->messenger()->addStatus($count === 0
        ? $this->t('None will be skipped. The next one goes on @next.', ['@next' => $schedule['next_run_local']])
        : $this->formatPlural($count, 'The next send will be skipped. The one after it goes on @next.', 'The next @count sends will be skipped. The one after them goes on @next.', ['@next' => $schedule['next_run_local']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
