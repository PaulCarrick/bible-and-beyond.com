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
 * form in this administrator's private temporary store, never in the address. When no one has the name but exactly
 * one person has its last name (a misspelt first name, such as "Pual Carrick"), it shows that person and asks
 * whether they are the right one (added 2026-12-05 at the owner's request).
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
    $suggestion = $form_state->get('suggestion');
    if ($suggestion) {
      $details = array_filter([$suggestion['email'] ?? '', $suggestion['phone'] ?? '']);
      $name = trim(($suggestion['first_name'] ?? '') . ' ' . ($suggestion['last_name'] ?? '')) ?: ($suggestion['name'] ?? '');
      $form['suggestion'] = [
        '#type' => 'fieldset',
        '#title' => $this->t('Is this the right person?'),
        'words' => [
          '#markup' => '<p>' . $this->t('No one has exactly that name, but one person in Planning Center People has the last name %last:', ['%last' => $suggestion['last_name'] ?? '']) . '</p>'
            . '<p><strong>' . htmlspecialchars($name) . '</strong>' . ($details ? ' (' . htmlspecialchars(implode(', ', $details)) . ')' : '') . '</p>',
        ],
      ];
      if ((int) ($suggestion['matches'] ?? 1) > 1) {
        $form['suggestion']['duplicates'] = ['#markup' => '<p>' . $this->t('(Planning Center has @count records for them that say the same.)', ['@count' => (int) $suggestion['matches']]) . '</p>'];
      }
      $existing = $form_state->get('suggestion_user_id');
      if ($existing) {
        $form['suggestion']['existing'] = [
          '#markup' => '<p>' . $this->t('They already have an account on the site (it has the same email address or phone): @link.', [
            '@link' => Link::fromTextAndUrl($this->t('edit that account'), Url::fromRoute('bible_admin.site_user_edit', ['user_id' => (int) $existing]))->toString(),
          ]) . '</p>',
        ];
      }
      else {
        $form['suggestion']['yes'] = [
          '#type' => 'submit',
          '#value' => $this->t('Yes, use @name', ['@name' => $name]),
          '#submit' => ['::useSuggestion'],
          '#limit_validation_errors' => [],
          '#button_type' => 'primary',
        ];
      }
      $form['suggestion']['no'] = [
        '#type' => 'submit',
        '#value' => $this->t('No'),
        '#submit' => ['::forgetSuggestion'],
        '#limit_validation_errors' => [],
      ];
    }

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
    $form_state->set('suggestion', NULL);
    $form_state->set('suggestion_user_id', NULL);
    try {
      $found = $this->manager->lookUpPlanningCenterPerson(trim((string) $form_state->getValue('full_name')));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    if (empty($found['person']) && !empty($found['suggestion'])) {
      // No one has the name typed, but one person has its last name: ask (buildForm shows them).
      $this->messenger()->addWarning((string) ($found['message'] ?? ''));
      $form_state->set('suggestion', $found['suggestion']);
      $form_state->set('suggestion_user_id', $found['existing_user_id'] ?? NULL);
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
    $this->openAddForm($found['person'], $form_state);
  }

  /**
   * "Yes, use ...": the person suggested by last name is the one.
   */
  public function useSuggestion(array &$form, FormStateInterface $form_state): void {
    $suggestion = $form_state->get('suggestion');
    if (!$suggestion || $form_state->get('suggestion_user_id')) {
      $form_state->setRebuild();
      return;
    }
    unset($suggestion['name']);
    $this->openAddForm($suggestion, $form_state);
  }

  public function forgetSuggestion(array &$form, FormStateInterface $form_state): void {
    $form_state->set('suggestion', NULL);
    $form_state->set('suggestion_user_id', NULL);
    $form_state->setRebuild();
  }

  private function openAddForm(array $person, FormStateInterface $form_state): void {
    $this->tempStore->get(self::STORE)->set('person', $person);
    $form_state->setRedirect('bible_admin.site_user_add', [], ['query' => ['from' => 'planning-center']]);
  }

}
