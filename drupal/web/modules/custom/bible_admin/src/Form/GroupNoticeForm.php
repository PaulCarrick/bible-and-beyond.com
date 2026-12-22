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
 * A notice to a whole group (added 2026-12-03 at the owner's request): "Send a notice" on the group's page opens this
 * box (a dialog; a page of its own without JavaScript), like Message user on Site users: a level, the dates it shows
 * between (NoticeFields), the editor, Save and Cancel. Each member with a site account who has not stopped the group's
 * messages sees it in the banner at the top of the Welcome page and on My messages. Contacts (no account) get nothing;
 * nothing is emailed or texted.
 */
class GroupNoticeForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_group_notice';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = ''): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $group = $this->manager->getGroup((int) $group_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Groups'), '#url' => Url::fromRoute('bible_admin.groups')]];
    }
    $form_state->set('group_id', (int) $group['id']);
    $accounts = count(array_filter($group['members'], fn ($member) => $member['is_account'] && !$member['stopped'] && empty($member['closed'])));
    $contacts = count(array_filter($group['members'], fn ($member) => !$member['is_account']));
    $form['to'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural($accounts,
        'To the one member of “@group” with a site account. They see it in a banner at the top of the Welcome page the next time they open it while logged in, and on My messages. It is not emailed or texted.',
        'To the @count members of “@group” with a site account. Each sees it in a banner at the top of the Welcome page the next time they open it while logged in, and on My messages. It is not emailed or texted.',
        ['@group' => $group['name']]) . ($contacts ? ' ' . $this->formatPlural($contacts, 'One member is a contact without an account and will not get it.', '@count members are contacts without an account and will not get it.') : ''),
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
      '#url' => Url::fromRoute('bible_admin.group', ['group_id' => (int) $group['id']]),
      '#attributes' => ['class' => ['button', 'dialog-cancel']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    NoticeFields::validate($form_state);
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    try {
      $counts = $this->manager->sendGroupNotice($groupId, GroupEditor::value($form_state->getValue('message')) + SavedCardChoice::details($form_state), (string) $form_state->getValue('level'), NoticeFields::dates($form_state));
      $this->messenger()->addStatus($this->formatPlural((int) $counts['sent'],
        'Saved. One member will see the notice when they open the site while logged in@dates.',
        'Saved. @count members will see the notice when they open the site while logged in@dates.',
        ['@dates' => NoticeFields::describe($form_state)]));
      $left = (int) $counts['contacts'] + (int) $counts['skipped'];
      if ($left > 0) {
        $this->messenger()->addWarning($this->formatPlural($left,
          'One member did not get it (a contact without an account, a closed account, or they stopped the group\'s messages).',
          '@count members did not get it (contacts without an account, closed accounts, or they stopped the group\'s messages).'));
      }
      $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
    }
  }

}
