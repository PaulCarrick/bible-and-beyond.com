<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Link;
use Drupal\Core\TempStore\PrivateTempStoreFactory;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Import from Planning Center (Site users; added 2026-12-05 at the owner's request): looks a person up in Planning
 * Center People by full name and, when exactly one is found (or several whose records say the same) with an email
 * address or phone, opens Add a site user filled in with their name, email and phone. Nothing is saved here: the
 * administrator checks the details, sets a password and adds the account as usual. The details travel to the Add
 * form in this administrator's private temporary store, never in the address.
 */
class SiteUserImportForm extends FormBase {

  public const STORE = 'bible_admin_planning_center_import';

  public function __construct(
    protected BibleManager $manager,
    protected PrivateTempStoreFactory $tempStore,
  ) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('tempstore.private'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_import';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['intro'] = [
      '#markup' => '<p>' . $this->t('Type the person\'s full name as Planning Center People has it. When exactly one person has that name, and they have an email address or phone number there, Add a site user opens with their name, email and phone filled in; check them, set a password and add the account. Nothing is saved until then.') . '</p>',
    ];
    $form['full_name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Full name'),
      '#required' => TRUE,
      '#maxlength' => 200,
      '#attributes' => ['autocomplete' => 'off'],
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Look up in Planning Center'),
      '#button_type' => 'primary',
    ];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.site_users'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if (preg_match('/[\x00-\x1f\x7f]/', (string) $form_state->getValue('full_name'))) {
      $form_state->setErrorByName('full_name', $this->t('This must be one line of plain text.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $found = $this->manager->lookUpPlanningCenterPerson(trim((string) $form_state->getValue('full_name')));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    if (!empty($found['existing_user_id'])) {
      $this->messenger()->addError($this->t('This person already has an account on the site (it has the same email address or phone): @link.', [
        '@link' => Link::fromTextAndUrl($this->t('edit that account'), Url::fromRoute('bible_admin.site_user_edit', ['user_id' => (int) $found['existing_user_id']]))->toString(),
      ]));
      $form_state->setRebuild();
      return;
    }
    $this->tempStore->get(self::STORE)->set('person', $found['person']);
    $form_state->setRedirect('bible_admin.site_user_add', [], ['query' => ['from' => 'planning-center']]);
  }

}
