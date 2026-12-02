<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Drupal\user\Entity\User;

/**
 * Who is emailed about each new voicemail (added 2026-12-02 at the owner's request: "a multi-select box with the
 * names of the administrators to email (this should persist) ... a save button to commit the list"). At the top of
 * the Voicemail page. The choice is kept in Drupal's configuration (bible_admin.voicemail: notify_uids, and the
 * page's own address for the emails); the ML service reads it, with each person's current name and address, when a
 * message arrives (voicemail.notify). Only active users who may listen to voicemail are offered, and only they are
 * emailed.
 */
class VoicemailRecipientsForm extends FormBase {

  public function getFormId(): string {
    return 'bible_admin_voicemail_recipients';
  }

  /**
   * Active Drupal users who may listen to voicemail: uid => "Name (address)".
   */
  private function candidates(): array {
    $options = [];
    $uids = \Drupal::entityQuery('user')->accessCheck(FALSE)->condition('status', 1)->condition('uid', 0, '>')->execute();
    foreach (User::loadMultiple($uids) as $account) {
      if ($account->hasPermission('listen to voicemail') && $account->getEmail()) {
        $options[(int) $account->id()] = $account->getDisplayName() . ' (' . $account->getEmail() . ')';
      }
    }
    natcasesort($options);
    return $options;
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $options = $this->candidates();
    $chosen = array_values(array_intersect(
      array_map('intval', (array) $this->config('bible_admin.voicemail')->get('notify_uids')),
      array_keys($options),
    ));
    $form['box'] = [
      '#type' => 'details',
      '#title' => $chosen
        ? $this->formatPlural(count($chosen), 'Email about new messages: one person', 'Email about new messages: @count people')
        : $this->t('Email about new messages: no one'),
      '#open' => !$chosen,
    ];
    $form['box']['notify_uids'] = [
      '#type' => 'select',
      '#title' => $this->t('Who gets an email for each new voicemail'),
      '#options' => $options,
      '#multiple' => TRUE,
      '#size' => max(3, min(10, count($options))),
      '#default_value' => $chosen,
      '#description' => $this->t('Hold Cmd (on a Mac) or Ctrl and click to choose more than one, or to take someone off. Only people who may listen to voicemail are listed. The email says who called and how long the message is, with a link to this page; the recording itself is not sent.'),
    ];
    $form['box']['actions'] = ['#type' => 'actions'];
    $form['box']['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $options = $this->candidates();
    $uids = array_values(array_intersect(array_map('intval', array_keys((array) $form_state->getValue('notify_uids'))), array_keys($options)));
    sort($uids);
    \Drupal::configFactory()->getEditable('bible_admin.voicemail')
      ->set('notify_uids', $uids)
      ->set('page_url', Url::fromRoute('bible_admin.voicemail', [], ['absolute' => TRUE])->toString())
      ->save();
    $names = array_map(fn ($uid) => preg_replace('/ \(.*\)$/', '', $options[$uid]), $uids);
    $this->messenger()->addStatus($uids
      ? $this->t('Saved. Each new voicemail is emailed to @names.', ['@names' => implode(', ', $names)])
      : $this->t('Saved. No one is emailed about new voicemail.'));
    $this->getLogger('bible_admin')->notice('@user set who is emailed about new voicemail (@count people).', [
      '@user' => $this->currentUser()->getAccountName(),
      '@count' => count($uids),
    ]);
  }

}
