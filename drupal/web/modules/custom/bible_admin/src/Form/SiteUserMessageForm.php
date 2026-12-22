<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\bible_admin\NoticeFields;
use Drupal\bible_admin\SavedCardChoice;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * A message to one member of the main site (added 2026-12-03 at the owner's request): "Message user" in an account's
 * Operations on Site users opens this box (a dialog; a page of its own without JavaScript) with the editor, Save and
 * Cancel. Save keeps the message (member_messages.py); the member sees it in a banner at the top of the Welcome page the
 * next time they open it while logged in, and on My messages. Nothing is emailed or texted.
 */
class SiteUserMessageForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_message';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $user_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $user = $this->manager->getSiteUser((int) $user_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Site users'), '#url' => Url::fromRoute('bible_admin.site_users')]];
    }
    $form_state->set('user_id', (int) $user['id']);
    $name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? ''));
    $form['to'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('To @name. They see it in a banner at the top of the Welcome page the next time they open it while logged in, and on My messages. It is not emailed or texted.', [
        '@name' => $name !== '' ? $name : (BibleManager::accountLabel($user)),
      ]),
    ];
    $form += NoticeFields::fields();
    $form['message'] = GroupEditor::field((string) $this->t('Message'), '', 8, TRUE);
    // One of the sender's card videos (2026-12-22, the owner's request), played under the words.
    $form['saved_video_box'] = SavedCardChoice::element($this->manager, $form_state, NULL, TRUE);
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.site_users'),
      '#attributes' => ['class' => ['button', 'dialog-cancel']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    NoticeFields::validate($form_state);
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $user = $this->manager->messageSiteUser((int) $form_state->get('user_id'), GroupEditor::value($form_state->getValue('message')) + SavedCardChoice::details($form_state), (string) $form_state->getValue('level'), NoticeFields::dates($form_state));
      $this->messenger()->addStatus($this->t('Saved. @who will see it when they open the site while logged in@dates.', [
        '@dates' => NoticeFields::describe($form_state),
        '@who' => trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? '')) ?: $this->t('The member'),
      ]));
      $form_state->setRedirect('bible_admin.site_users');
    }
    catch (BibleManagerException $exception) {
      // Stay on the form with the words, so nothing is lost.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
    }
  }

}
