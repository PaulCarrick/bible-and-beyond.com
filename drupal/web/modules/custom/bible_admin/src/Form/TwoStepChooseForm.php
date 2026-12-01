<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;

/**
 * Two-step login, after a right password (TwoStepLogin): where to send the link, and "Remember this device".
 */
class TwoStepChooseForm extends FormBase {

  public function getFormId(): string {
    return 'bible_admin_two_step_choose';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache']['max-age'] = 0;
    $current = TwoStepLogin::current($this->getRequest());
    if ($current === NULL) {
      $form['expired'] = [
        '#markup' => '<p>' . $this->t('This login has expired. Please <a href=":login">log in again</a>.', [
          ':login' => Url::fromRoute('user.login')->toString(),
        ]) . '</p>',
      ];
      return $form;
    }
    [, , $account] = $current;
    $ways = TwoStepLogin::ways($account);
    if ($ways === []) {
      $form['none'] = [
        '#markup' => '<p>' . $this->t('Your account has no email address or cell phone number to send a login link to. Please ask an administrator to add one.') . '</p>',
      ];
      return $form;
    }
    $form['way'] = [
      '#type' => 'radios',
      '#title' => $this->t('Where should we send your login link?'),
      '#options' => array_map(
        fn ($way, $details) => ($way === 'email' ? $this->t('Email to @to', ['@to' => $details[1]]) : $this->t('Text message to @to', ['@to' => $details[1]])),
        array_keys($ways),
        $ways,
      ),
      '#default_value' => 0,
      '#required' => TRUE,
    ];
    $form['way']['#options'] = array_combine(array_keys($ways), $form['way']['#options']);
    $form['way']['#default_value'] = array_key_first($ways);
    $form['remember'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Remember this device'),
      '#description' => $this->t('Then this device will not ask for a link again for a year. Do not tick it on a shared or public computer.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Send the link'),
      '#button_type' => 'primary',
    ];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('user.login'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $shown = TwoStepLogin::send($this->getRequest(), (string) $form_state->getValue('way'), (bool) $form_state->getValue('remember'));
    }
    catch (BibleManagerException $problem) {
      $this->messenger()->addError($problem->getMessage());
      return;
    }
    $this->getRequest()->getSession()->set(TwoStepLogin::SESSION_KEY . '_sent_to', $shown);
    $form_state->setRedirect('bible_admin.two_step_wait');
  }

}
