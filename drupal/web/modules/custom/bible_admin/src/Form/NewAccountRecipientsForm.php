<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Drupal\user\Entity\User;

/**
 * Who is emailed about each new site account (added 2026-12-03 at the owner's request, "like the voicemail
 * notifications": VoicemailRecipientsForm). At the top of the Site users page. Kept in Drupal's configuration
 * (bible_admin.new_accounts: notify_uids, and the page's own address for the emails); the ML service reads it, with
 * each person's current name and address, when an account is added by sign-up or on Site users
 * (new_account_emails.notify). Only active users who may administer site users are offered and emailed.
 */
class NewAccountRecipientsForm extends FormBase {

  public function getFormId(): string {
    return 'bible_admin_new_account_recipients';
  }

  /**
   * Active Drupal users who may administer site users: uid => "Name (address)".
   */
  private function candidates(): array {
    $options = [];
    $uids = \Drupal::entityQuery('user')->accessCheck(FALSE)->condition('status', 1)->condition('uid', 0, '>')->execute();
    foreach (User::loadMultiple($uids) as $account) {
      if ($account->hasPermission('administer site users') && $account->getEmail()) {
        $options[(int) $account->id()] = $account->getDisplayName() . ' (' . $account->getEmail() . ')';
      }
    }
    natcasesort($options);
    return $options;
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $options = $this->candidates();
    $chosen = array_values(array_intersect(
      array_map('intval', (array) $this->config('bible_admin.new_accounts')->get('notify_uids')),
      array_keys($options),
    ));
    $form['box'] = [
      '#type' => 'details',
      '#title' => $chosen
        ? $this->formatPlural(count($chosen), 'Email about new accounts: one person', 'Email about new accounts: @count people')
        : $this->t('Email about new accounts: no one'),
      '#open' => !$chosen,
    ];
    $form['box']['notify_uids'] = [
      '#type' => 'select',
      '#title' => $this->t('Who gets an email for each new account'),
      '#options' => $options,
      '#multiple' => TRUE,
      '#size' => max(3, min(10, count($options))),
      '#default_value' => $chosen,
      '#description' => $this->t('Hold Cmd (on a Mac) or Ctrl and click to choose more than one, or to take someone off. Only people who may manage site users are listed. The email gives the new account\'s name (and username, if it has one), whether the visitor set it up or an administrator added it, and a link to it here; never its email address or phone.'),
    ];
    $form['box']['actions'] = ['#type' => 'actions'];
    $form['box']['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $options = $this->candidates();
    $uids = array_values(array_intersect(array_map('intval', array_keys((array) $form_state->getValue('notify_uids'))), array_keys($options)));
    sort($uids);
    \Drupal::configFactory()->getEditable('bible_admin.new_accounts')
      ->set('notify_uids', $uids)
      ->set('page_url', Url::fromRoute('bible_admin.site_users', [], ['absolute' => TRUE])->toString())
      ->save();
    $names = array_map(fn ($uid) => preg_replace('/ \(.*\)$/', '', $options[$uid]), $uids);
    $this->messenger()->addStatus($uids
      ? $this->t('Saved. Each new account is emailed to @names.', ['@names' => implode(', ', $names)])
      : $this->t('Saved. No one is emailed about new accounts.'));
    $this->getLogger('bible_admin')->notice('@user set who is emailed about new site accounts (@count people).', [
      '@user' => $this->currentUser()->getAccountName(),
      '@count' => count($uids),
    ]);
  }

}
