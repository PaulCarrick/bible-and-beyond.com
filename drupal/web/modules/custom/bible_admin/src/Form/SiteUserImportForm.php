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
 * form in this administrator's private temporary store, never in the address. When no one has the name, it lists
 * everyone with its last name (a misspelt first name, such as "Pual Carrick") and asks which, if any, is the right
 * one (added 2026-12-05 at the owner's request).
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
    $suggestions = $form_state->get('suggestions') ?: [];
    if ($suggestions) {
      $options = [];
      $disabled = [];
      foreach ($suggestions as $index => $each) {
        $name = trim(($each['first_name'] ?? '') . ' ' . ($each['last_name'] ?? '')) ?: ($each['name'] ?? '');
        $details = array_filter([$each['email'] ?? '', $each['phone'] ?? '']);
        $label = '<strong>' . htmlspecialchars($name) . '</strong>' . ($details ? ' (' . htmlspecialchars(implode(', ', $details)) . ')' : '');
        if ((int) ($each['matches'] ?? 1) > 1) {
          $label .= ' ' . $this->t('(@count records that say the same)', ['@count' => (int) $each['matches']]);
        }
        if (!empty($each['existing_user_id'])) {
          $label .= ' ' . $this->t('Already has an account on the site: @link.', [
            '@link' => Link::fromTextAndUrl($this->t('edit it'), Url::fromRoute('bible_admin.site_user_edit', ['user_id' => (int) $each['existing_user_id']]))->toString(),
          ]);
          $disabled[] = $index;
        }
        elseif (empty($each['can_import'])) {
          $label .= ' ' . $this->t('No email address or phone in Planning Center, so nothing to import.');
          $disabled[] = $index;
        }
        $options[$index] = $label;
      }
      $last = $suggestions[0]['last_name'] ?? '';
      $form['suggestion'] = [
        '#type' => 'fieldset',
        '#title' => count($suggestions) === 1 ? $this->t('Is this the right person?') : $this->t('Is one of these the right person?'),
        'words' => [
          '#markup' => '<p>' . $this->formatPlural(count($suggestions), 'No one has exactly that name, but one person in Planning Center People has the last name %last:', 'No one has exactly that name, but @count people in Planning Center People have the last name %last:', ['%last' => $last]) . '</p>',
        ],
        'choice' => [
          '#type' => 'radios',
          '#title' => $this->t('People named @last', ['@last' => $last]),
          '#title_display' => 'invisible',
          '#options' => $options,
        ],
      ];
      foreach ($disabled as $index) {
        $form['suggestion']['choice'][$index]['#disabled'] = TRUE;
      }
      if (count($disabled) < count($suggestions)) {
        $form['suggestion']['yes'] = [
          '#type' => 'submit',
          '#value' => $this->t('Use the person chosen'),
          '#submit' => ['::useSuggestion'],
          '#limit_validation_errors' => [['choice']],
          '#button_type' => 'primary',
        ];
      }
      $form['suggestion']['no'] = [
        '#type' => 'submit',
        '#value' => $this->t('None of them'),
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
      '#url' => Url::fromRoute('bible_admin.planning_center'),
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
    $form_state->set('suggestions', NULL);
    try {
      $found = $this->manager->lookUpPlanningCenterPerson(trim((string) $form_state->getValue('full_name')));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    if (empty($found['person']) && !empty($found['suggestions'])) {
      // No one has the name typed, but some people have its last name: ask which (buildForm lists them).
      $this->messenger()->addWarning((string) ($found['message'] ?? ''));
      $form_state->set('suggestions', array_values($found['suggestions']));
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
   * "Use the person chosen": one of the people with that last name is the one.
   */
  public function useSuggestion(array &$form, FormStateInterface $form_state): void {
    $suggestions = $form_state->get('suggestions') ?: [];
    $choice = $form_state->getValue('choice');
    $person = ($choice === NULL || $choice === '') ? NULL : ($suggestions[(int) $choice] ?? NULL);
    if (!$person || !empty($person['existing_user_id']) || empty($person['can_import'])) {
      $this->messenger()->addError($this->t('Choose one of the people listed, or None of them.'));
      $form_state->setRebuild();
      return;
    }
    $this->openAddForm(array_intersect_key($person, array_flip(['id', 'first_name', 'last_name', 'email', 'phone', 'matches'])), $form_state);
  }

  public function forgetSuggestion(array &$form, FormStateInterface $form_state): void {
    $form_state->set('suggestions', NULL);
    $form_state->setRebuild();
  }

  private function openAddForm(array $person, FormStateInterface $form_state): void {
    $this->tempStore->get(self::STORE)->set('person', $person);
    $form_state->setRedirect('bible_admin.site_user_add', [], ['query' => ['from' => 'planning-center']]);
  }

}
