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
 * A voice call to one person (added 2026-12-02 at the owner's request; voice.py). The Call action on Site users,
 * Scheduled tasks and a group's members opens it, in a dialog like Email a member (a page of its own without
 * JavaScript). The site rings the person's phone (any US or Canadian phone on their account, whether or not they
 * chose texts) and a computer voice reads what is typed here, after "This is a message from <you> at <site>";
 * they can press 1 to hear it again.
 *
 * One form for three routes: bible_admin.site_user_call (user_id), bible_admin.scheduled_task_call (schedule_id:
 * the person the task is scheduled for) and bible_admin.group_member_call (group_id, member_id). Each route checks
 * who may open it.
 */
class CallPersonForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_call_person';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $user_id = '', string $schedule_id = '', string $group_id = '', string $member_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      [$who, $back] = $this->whoAndBack($user_id, $schedule_id, $group_id, $member_id);
      $target = $this->manager->callTarget($who);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back'), '#url' => Url::fromRoute('system.admin')]];
    }
    $form_state->set('who', $who);
    $form_state->set('back', [$back->getRouteName(), $back->getRouteParameters()]);
    $form_state->set('name', $target['name']);

    if ($target['reason'] !== '') {
      $form['reason'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('@name cannot be called: @reason', ['@name' => $target['name'], '@reason' => $target['reason']]),
      ];
      $form['actions'] = ['#type' => 'actions'];
      $form['actions']['cancel'] = [
        '#type' => 'link',
        '#title' => $this->t('Close'),
        '#url' => $back,
        '#attributes' => ['class' => ['button', 'dialog-cancel']],
      ];
      return $form;
    }

    $form['to'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('The site will ring @name at @number and read your words aloud with a computer voice, after “This is a message from @you at the site.” They can press 1 to hear it again.', [
        '@name' => $target['name'],
        '@number' => $target['number'],
        '@you' => $this->currentUser()->getDisplayName(),
      ]),
    ];
    $form['words'] = [
      '#type' => 'textarea',
      '#title' => $this->t('What to say'),
      '#rows' => 5,
      '#maxlength' => 2000,
      '#required' => TRUE,
      '#description' => $this->t('Plain words, as you would say them; up to 2,000 characters. If voicemail answers, the start may be lost under its greeting, so say who to contact near the end.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Call now'),
      '#button_type' => 'primary',
    ];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => $back,
      '#attributes' => ['class' => ['button', 'dialog-cancel']],
    ];
    return $form;
  }

  /**
   * The person to call and the page to go back to, from the route's parameters.
   */
  private function whoAndBack(string $userId, string $scheduleId, string $groupId, string $memberId): array {
    if ($memberId !== '') {
      return [['group' => (int) $groupId, 'member' => (int) $memberId], Url::fromRoute('bible_admin.group', ['group_id' => (int) $groupId])];
    }
    if ($scheduleId !== '') {
      $schedule = $this->manager->getScheduledTask((int) $scheduleId);
      return [['user' => (int) $schedule['user_id']], Url::fromRoute('bible_admin.scheduled_tasks')];
    }
    return [['user' => (int) $userId], Url::fromRoute('bible_admin.site_users')];
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    [$route, $parameters] = $form_state->get('back');
    try {
      $call = $this->manager->callPerson($form_state->get('who'), trim((string) $form_state->getValue('words')));
      $this->messenger()->addStatus($this->t('Calling @name at @number now. The phone rings for about 30 seconds.', [
        '@name' => $call['name'],
        '@number' => $call['number'],
      ]));
      $form_state->setRedirect($route, $parameters);
    }
    catch (BibleManagerException $exception) {
      // Keep the words, so nothing typed is lost.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
    }
  }

}
