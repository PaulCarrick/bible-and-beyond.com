<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\bible_admin\NoticeFields;
use Drupal\bible_admin\NoticeList;
use Drupal\bible_admin\SavedCardChoice;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Changes a notice after it was sent (2026-12-22, the owner's request: "a way to edit all fields in a notice including
 * the dates", "with a full text editor"): the level, both dates and the words, in the editor they were written in, for
 * everyone who got it (member_messages.update_notice). Someone who has seen it finds the new version on My messages;
 * the banner does not show it to them again. The route says whose notice it is: all users, a group's or an account's.
 */
class NoticeForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_notice';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $audience = 'all', ?string $notice_id = NULL, ?string $group_id = NULL, ?string $user_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $targetId = $audience === 'all' ? NULL : (int) ($group_id ?? $user_id);
    $listUrl = NoticeList::listUrl($audience, $targetId);
    try {
      $notice = $this->manager->getNotice((int) $notice_id, $audience, $targetId);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the notices'), '#url' => $listUrl]];
    }
    $form_state->set('audience', $audience)->set('target_id', $targetId)->set('notice', $notice);
    $form['to'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural((int) $notice['recipients'],
        'The change applies to the one account that has this notice. If they have already seen it, the new version is on their My messages page and is not shown in the banner again.',
        'The change applies to all @count accounts that have this notice. Those who have already seen it (@seen) find the new version on their My messages page; it is not shown to them in the banner again.',
        ['@seen' => $notice['seen']]),
    ];
    $form += NoticeFields::fields($notice);
    $form['message'] = GroupEditor::field((string) $this->t('Notice'), $notice['html'], 8, TRUE);
    // One of the sender's card videos (2026-12-22, the owner's request), played under the words.
    $form['saved_video_box'] = SavedCardChoice::element($this->manager, $form_state, isset($notice['saved_video_id']) ? 'video-' . $notice['saved_video_id'] : NULL, TRUE);
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['cancel'] = ['#type' => 'link', '#title' => $this->t('Cancel'), '#url' => $listUrl, '#attributes' => ['class' => ['button']]];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    NoticeFields::validate($form_state, $form_state->get('notice'));
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $audience = $form_state->get('audience');
    $targetId = $form_state->get('target_id');
    try {
      $notice = $this->manager->updateNotice(
        (int) $form_state->get('notice')['id'],
        $audience,
        $targetId,
        GroupEditor::value($form_state->getValue('message')) + SavedCardChoice::details($form_state),
        (string) $form_state->getValue('level'),
        NoticeFields::dates($form_state),
      );
      $this->messenger()->addStatus($this->t('Saved. Everyone who got the notice “@notice” has the new version.', ['@notice' => $notice['subject']]));
      $form_state->setRedirectUrl(NoticeList::listUrl($audience, $targetId));
    }
    catch (BibleManagerException $exception) {
      // Stay on the form with the words, so nothing is lost.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
    }
  }

}
