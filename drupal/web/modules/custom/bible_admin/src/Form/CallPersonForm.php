<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\MemberNotes;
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
 * Talk now (added the same day): when a Telnyx Credential connection is set on Site settings, the box first offers
 * a live call from this browser (js/live-call.js with Telnyx's WebRTC kit; the login comes from
 * CallController::token). The computer-voice message stays below it.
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

  public function buildForm(array $form, FormStateInterface $form_state, string $user_id = '', string $schedule_id = '', string $group_id = '', string $member_id = '', string $voicemail_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      [$who, $back] = $this->whoAndBack($user_id, $schedule_id, $group_id, $member_id, $voicemail_id);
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

    // Talk now (2026-12-02): a live call from this browser, when the Credential connection is set (js/live-call.js).
    if (!empty($target['can_talk'])) {
      $label = isset($who['voicemail']) ? 'the caller of voicemail ' . $who['voicemail'] : (isset($who['member']) ? 'member ' . $who['member'] . ' of group ' . $who['group'] : 'site account ' . $who['user']);
      $form['live'] = [
        '#type' => 'container',
        '#attributes' => [
          'class' => ['bible-admin-live-call'],
          'data-live-call' => '',
          'data-dial' => $target['dial'],
          'data-who' => $label,
        ],
        'heading' => ['#type' => 'html_tag', '#tag' => 'h3', '#value' => $this->t('Talk to them yourself')],
        'intro' => [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => $this->t('Rings @name at @number from the site\'s number, and you talk through this computer\'s microphone and speakers (a headset is best). Your browser asks once to use the microphone. Keep this box open during the call: closing it hangs up.', [
            '@name' => $target['name'],
            '@number' => $target['number'],
          ]),
        ],
        'buttons' => [
          '#type' => 'container',
          '#attributes' => ['class' => ['bible-admin-live-call-buttons']],
          'talk' => ['#type' => 'html_tag', '#tag' => 'button', '#value' => $this->t('Talk now'), '#attributes' => ['type' => 'button', 'class' => ['button', 'button--primary'], 'data-live-call-talk' => '']],
          'mute' => ['#type' => 'html_tag', '#tag' => 'button', '#value' => $this->t('Mute'), '#attributes' => ['type' => 'button', 'class' => ['button'], 'data-live-call-mute' => '', 'hidden' => 'hidden']],
          'hangup' => ['#type' => 'html_tag', '#tag' => 'button', '#value' => $this->t('Hang up'), '#attributes' => ['type' => 'button', 'class' => ['button', 'button--danger'], 'data-live-call-hangup' => '', 'hidden' => 'hidden']],
        ],
        'status' => ['#type' => 'html_tag', '#tag' => 'p', '#value' => '', '#attributes' => ['class' => ['bible-admin-live-call-status'], 'data-live-call-status' => '', 'role' => 'status', 'aria-live' => 'polite']],
        'audio' => ['#type' => 'html_tag', '#tag' => 'audio', '#value' => '', '#attributes' => ['data-live-call-audio' => '', 'autoplay' => 'autoplay']],
      ];
      $form['#attached']['library'][] = 'bible_admin/live_call';
      $form['#attached']['drupalSettings']['bibleAdminLiveCall'] = [
        'tokenUrl' => Url::fromRoute('bible_admin.live_call_token')->toString(),
        'csrfUrl' => Url::fromRoute('system.csrftoken')->toString(),
      ];
    }

    // Notes on a group member (2026-12-03, the owner's request: to write notes while talking). Saved without leaving
    // the box (js/member-notes.js), so a live call goes on.
    if (isset($who['member'])) {
      try {
        $form['notes'] = MemberNotes::element((int) $who['group'], (int) $who['member'], $target['name'], $this->manager->groupMemberNotes((int) $who['group'], (int) $who['member']));
      }
      catch (BibleManagerException $exception) {
        $form['notes'] = ['#type' => 'html_tag', '#tag' => 'p', '#value' => $exception->getMessage()];
      }
    }

    if (empty($target['can_read'])) {
      $form['actions'] = ['#type' => 'actions'];
      $form['actions']['cancel'] = [
        '#type' => 'link',
        '#title' => $this->t('Close'),
        '#url' => $back,
        '#attributes' => ['class' => ['button', 'dialog-cancel']],
      ];
      return $form;
    }

    if (!empty($target['can_talk'])) {
      $form['read_heading'] = ['#type' => 'html_tag', '#tag' => 'h3', '#value' => $this->t('Or have the computer read a message')];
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
      '#value' => !empty($target['can_talk']) ? $this->t('Call and read it') : $this->t('Call now'),
      '#button_type' => !empty($target['can_talk']) ? '' : 'primary',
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
  private function whoAndBack(string $userId, string $scheduleId, string $groupId, string $memberId, string $voicemailId = ''): array {
    if ($voicemailId !== '') {
      return [['voicemail' => (int) $voicemailId], Url::fromRoute('bible_admin.voicemail')];
    }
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
