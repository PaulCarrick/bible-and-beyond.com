<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Component\Utility\Xss;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Offers a Planning Center People form on the members' My forms page, to everyone or to members of some groups
 * (ml-service/planning_center_forms.py, which checks everything again, including that the site can fill in every
 * question the form requires).
 */
class PlanningCenterFormForm extends FormBase {

  private const ALL = 'all';

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_planning_center_form';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $planning_center_form_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $back = ['#type' => 'link', '#title' => $this->t('Back to the forms'), '#url' => Url::fromRoute('bible_admin.api_forms')];
    try {
      $existing = $this->manager->getPlanningCenterForm((string) $planning_center_form_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => $back];
    }
    $form_state->set('planning_center_form_id', $existing['id']);

    $form['about'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('<strong>@name</strong>, from Planning Center. Change its questions there; the site reads them each time a member opens the form.', ['@name' => $existing['name']]),
    ];
    if (($existing['description_html'] ?? '') !== '') {
      // Planning Center keeps descriptions as HTML; the ML service has cleaned it, and Drupal filters it again.
      $form['description'] = [
        '#type' => 'container',
        'text' => ['#markup' => Xss::filterAdmin($existing['description_html'])],
      ];
    }
    $rows = [];
    foreach ($existing['fields'] as $field) {
      $rows[] = [
        $field['label'] !== '' ? $field['label'] : $this->t('(no label)'),
        str_replace('_', ' ', $field['type']),
        $field['conditional'] ? $this->t('Only when shown') : ($field['required'] ? $this->t('Yes') : $this->t('No')),
        $field['supported'] ? $this->t('Yes') : $this->t('No, left out'),
      ];
    }
    $form['fields'] = [
      '#type' => 'table',
      '#caption' => $this->t('Its questions'),
      '#header' => [$this->t('Question'), $this->t('Kind'), $this->t('Required'), $this->t('Filled in on the site')],
      '#rows' => $rows,
      '#empty' => $this->t('It has no questions.'),
    ];
    foreach ($existing['problems'] as $problem) {
      $this->messenger()->addWarning($problem);
    }

    $form['is_offered'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Offer it on My forms'),
      '#description' => $this->t('Members fill it in on the site, and their answers go straight to Planning Center, as the member’s Planning Center person. Only members whose account is connected to Planning Center see it, so a form never makes a new person in Planning Center.'),
      '#default_value' => $existing['is_offered'],
      '#disabled' => !empty($existing['problems']) && !$existing['is_offered'],
    ];
    $options = [self::ALL => $this->t('All')];
    foreach ($existing['group_choices'] as $group) {
      $options['g' . (int) $group['id']] = $group['name'] . (($group['kind'] ?? 'group') === 'team' ? ' ' . $this->t('(team)') : '');
    }
    foreach ($existing['group_ids'] as $groupId) {
      if (!isset($options['g' . (int) $groupId])) {
        $options['g' . (int) $groupId] = $this->t('(a deleted group)');
      }
    }
    $form_state->set('group_options', $options);
    $chosen = array_map(fn ($groupId) => 'g' . (int) $groupId, $existing['group_ids']);
    $form['group_ids'] = [
      '#type' => 'select',
      '#title' => $this->t('Who may fill it in'),
      '#description' => $this->t('<em>All</em> offers it to every member logged in on the site. Choose groups to offer it only to their members. Hold Ctrl (Cmd on a Mac) to choose several.'),
      '#options' => $options,
      '#multiple' => TRUE,
      '#size' => min(10, count($options)),
      '#default_value' => $chosen ?: [self::ALL],
      '#states' => ['visible' => [':input[name="is_offered"]' => ['checked' => TRUE]]],
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.api_forms'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if ($form_state->getValue('is_offered') && !array_filter((array) $form_state->getValue('group_ids'))) {
      $form_state->setErrorByName('group_ids', $this->t('Choose All, or at least one group.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $saved = $this->manager->savePlanningCenterForm(
        (string) $form_state->get('planning_center_form_id'),
        (bool) $form_state->getValue('is_offered'),
        $this->chosenGroups($form_state),
      );
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($saved['is_offered']
      ? $this->t('“@name” is offered on My forms.', ['@name' => $saved['name']])
      : $this->t('“@name” is not offered on My forms.', ['@name' => $saved['name']]));
    $form_state->setRedirect('bible_admin.api_forms');
  }

  /**
   * The group ids chosen, or none (everyone) when All is among them.
   */
  private function chosenGroups(FormStateInterface $form_state): array {
    $keys = array_keys(array_filter((array) $form_state->getValue('group_ids')));
    if (!$keys || in_array(self::ALL, $keys, TRUE)) {
      return [];
    }
    $options = $form_state->get('group_options') ?? [];
    $groupIds = array_map(fn ($key) => (int) substr((string) $key, 1), array_filter($keys, fn ($key) => isset($options[$key]) && str_starts_with((string) $key, 'g')));
    sort($groupIds);
    return array_values(array_unique($groupIds));
  }

}
