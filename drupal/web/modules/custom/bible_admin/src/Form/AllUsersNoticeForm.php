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
 * A notice to all users (added 2026-12-21 at the owner's request): "Send a notice" on the All users line above the
 * groups opens this box (a dialog; a page of its own without JavaScript), like a group's Send a notice. Everyone with an
 * account that is not closed sees it in the banner at the top of the Welcome page and on My messages; nothing is emailed
 * or texted.
 */
class AllUsersNoticeForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_all_users_notice';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $count = $this->manager->countAllUsers();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Groups'), '#url' => Url::fromRoute('bible_admin.groups')]];
    }
    $form['to'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural($count,
        'To the one account on the site. They see it in a banner at the top of the Welcome page the next time they open it while logged in, and on My messages. It is not emailed or texted.',
        'To everyone with an account on the site (@count accounts). Each sees it in a banner at the top of the Welcome page the next time they open it while logged in, and on My messages. It is not emailed or texted.'),
    ];
    $form += NoticeFields::fields();
    $form['message'] = GroupEditor::field((string) $this->t('Notice'), '', 8, TRUE);
    // One of the sender's card videos (2026-12-22, the owner's request), played under the words.
    $form['saved_video_box'] = SavedCardChoice::element($this->manager, $form_state, NULL, TRUE);
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.groups'),
      '#attributes' => ['class' => ['button', 'dialog-cancel']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    NoticeFields::validate($form_state);
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $sent = $this->manager->messageAllUsers(GroupEditor::value($form_state->getValue('message')) + SavedCardChoice::details($form_state), (string) $form_state->getValue('level'), NoticeFields::dates($form_state));
      $this->messenger()->addStatus($this->formatPlural($sent,
        'Saved. One user will see the notice when they open the site while logged in@dates.',
        'Saved. @count users will see the notice when they open the site while logged in@dates.',
        ['@dates' => NoticeFields::describe($form_state)]));
      $form_state->setRedirect('bible_admin.groups');
    }
    catch (BibleManagerException $exception) {
      // Stay on the form with the words, so nothing is lost.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
    }
  }

}
