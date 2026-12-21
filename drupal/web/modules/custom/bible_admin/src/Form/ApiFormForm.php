<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\Component\Utility\Html;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Drupal\user\Entity\User;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\File\UploadedFile;

/**
 * Uploads a form template of the external API, or changes one (a new PDF is then optional). The Python tool
 * (ml-service/scripts/manage_api.py) checks everything again, including that the file is a PDF it can read.
 */
class ApiFormForm extends FormBase {

  private const ID_PATTERN = '/^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$/';

  private const ALL = 'all';

  /**
   * The site accounts offered as the people to email, as the ML service gave them (with drupal_uid).
   */
  protected array $notifyPeople = [];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_api_form';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $api_form_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $existing = NULL;
    if ($api_form_id !== NULL) {
      try {
        $existing = $this->manager->getApiForm($api_form_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the forms'), '#url' => Url::fromRoute('bible_admin.api_forms')]];
      }
      $form_state->set('api_form_id', $existing['id']);
    }

    $form['upload_file'] = [
      '#type' => 'file',
      '#title' => $existing === NULL ? $this->t('The PDF') : $this->t('A new PDF (optional)'),
      '#description' => $existing === NULL
        ? $this->t('A PDF of up to @size MB, without a password. If it has its own form fields (made in Acrobat, say), they are listed and only those fields are taken.', ['@size' => BibleManager::MAX_API_FORM_BYTES / 1048576])
        : $this->t('Leave this empty to keep the present PDF (@name, @count). A new one is used for the forms sent in from now on; those sent in already keep the PDF they were made with.', [
          '@name' => $existing['original_name'] ?: $existing['id'] . '.pdf',
          '@count' => $this->formatPlural((int) $existing['page_count'], '1 page', '@count pages'),
        ]),
      '#attributes' => ['accept' => '.pdf,application/pdf'],
    ];
    $form['id'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Id'),
      '#description' => $existing === NULL
        ? $this->t('How applications name the form: 3 to 50 lowercase letters, digits and hyphens, such as <em>prayer-request</em>. It cannot be changed later.')
        : $this->t('Applications name the form by this; it cannot be changed.'),
      '#default_value' => $existing['id'] ?? '',
      '#disabled' => $existing !== NULL,
      '#required' => $existing === NULL,
      '#maxlength' => 50,
    ];
    if ($existing !== NULL) {
      $earlier = $existing['old_link_names'] ?? [];
      $form['link_name'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Name in the form’s address'),
        '#description' => $this->t('The part of the download and Submit button addresses that names the form, such as <em>/forms/<strong>prayer-request</strong>/form.pdf</em>, and the name the downloaded PDF is saved under: 3 to 50 lowercase letters, digits and hyphens. When you change it, the old addresses keep working, so links already handed out and copies already downloaded still go to this form.')
          . ($earlier ? ' ' . $this->t('Earlier names that still work: @names.', ['@names' => implode(', ', $earlier)]) : ''),
        '#default_value' => $existing['link_name'] ?? $existing['id'],
        '#required' => TRUE,
        '#maxlength' => 50,
      ];
    }
    $form['title'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Title'),
      '#default_value' => $existing['title'] ?? '',
      '#required' => TRUE,
      '#maxlength' => 200,
    ];
    $form['description'] = [
      '#type' => 'textarea',
      '#title' => $this->t('Description (optional)'),
      '#description' => $this->t('Plain text, given to applications with the form.'),
      '#default_value' => $existing['description'] ?? '',
      '#rows' => 3,
    ];
    $form['is_accepting'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Taking forms'),
      '#description' => $this->t('Untick to stop new forms being sent in. It is then left out of the API’s list of forms, while those sent in already can still be fetched.'),
      '#default_value' => $existing['is_accepting'] ?? TRUE,
    ];
    $form['is_public'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Anyone may send it in from the PDF’s own Submit button'),
      '#description' => $this->t('For a PDF filled in by the public in Adobe Acrobat or Reader: its Submit button sends the form here with no API token. Only the PDF’s own fields are kept, so the PDF needs form fields. Set the Submit button’s action to <em>Submit a form</em>, with the address below, and choose PDF, XFDF, FDF or HTML. People must download the form from the download address below: each copy gets its own hidden id, and a form is taken only from such a copy, once, within the days set below of its download. To keep out junk, one address may send at most 5 forms in ten minutes and 20 a day, and empty forms and forms full of web addresses are refused.'),
      '#default_value' => $existing['is_public'] ?? FALSE,
    ];
    $form['download_days'] = [
      '#type' => 'number',
      '#title' => $this->t('Days a downloaded copy may be sent in'),
      '#description' => $this->t('Each copy downloaded gets its own hidden id, which can send in one form within this many days of the download (1 to 365).'),
      '#min' => 1,
      '#max' => 365,
      '#step' => 1,
      '#required' => TRUE,
      '#default_value' => $existing['download_days'] ?? 7,
      '#states' => ['visible' => [':input[name="is_public"]' => ['checked' => TRUE]]],
    ];
    try {
      $groups = $this->manager->apiFormGroupChoices();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addWarning($this->t('The groups could not be read: @reason', ['@reason' => $exception->getMessage()]));
      $groups = [];
    }
    $options = [self::ALL => $this->t('All')];
    foreach ($groups as $group) {
      $options['g' . (int) $group['id']] = $group['name'] . (($group['kind'] ?? 'group') === 'team' ? ' ' . $this->t('(team)') : '');
    }
    // A group chosen before and deleted since still counts (no one is in it), so it stays chosen until changed.
    foreach ($existing['group_ids'] ?? [] as $groupId) {
      if (!isset($options['g' . (int) $groupId])) {
        $options['g' . (int) $groupId] = $this->t('(a deleted group)');
      }
    }
    $form_state->set('group_options', $options);
    $chosen = array_map(fn ($groupId) => 'g' . (int) $groupId, $existing['group_ids'] ?? []);
    $form['group_ids'] = [
      '#type' => 'select',
      '#title' => $this->t('Who may download it'),
      '#description' => $this->t('<em>All</em> gives a copy to anyone. Choose groups to give it only to someone logged in on the site who is a member of one of them. Hold Ctrl (Cmd on a Mac) to choose several.'),
      '#options' => $options,
      '#multiple' => TRUE,
      '#size' => min(10, count($options)),
      '#default_value' => $chosen ?: [self::ALL],
      '#states' => ['visible' => [':input[name="is_public"]' => ['checked' => TRUE]]],
    ];
    try {
      $people = $this->notifyCandidates();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addWarning($this->t('The site users could not be read: @reason', ['@reason' => $exception->getMessage()]));
      $people = [];
    }
    $form_state->set('notify_candidates', $people);
    $form['notify_user_ids'] = [
      '#type' => 'select',
      '#title' => $this->t('Email these people when a form is sent in'),
      '#description' => $this->t('Any of the site’s users with an email address, such as the office staff; they need not be administrators. Each one gets an email for every form sent in, however it comes (the API, the PDF’s own Submit button or My forms), saying which form and when, with a link to it on <em>Forms sent in</em> for those who may use the admin site. The filled-in PDF is attached only encrypted with the person’s own encryption password, set under Account settings on the main site; without one they get the email without the PDF. Hold Ctrl (Cmd on a Mac) to choose several, or to take someone off.'),
      '#options' => $people,
      '#multiple' => TRUE,
      '#size' => max(3, min(12, count($people))),
      '#default_value' => $this->peopleChosenBefore($existing, $people),
    ];
    // Only while Planning Center is set up; without it the choice is left as it is.
    if (PlanningCenterAccess::isSetUp()) {
      try {
        $planningCenterForms = array_column($this->manager->apiFormPlanningCenterChoices(), 'name', 'id');
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        $planningCenterForms = NULL;
      }
      if ($planningCenterForms !== NULL) {
        $form['planning_center_form_id'] = [
          '#type' => 'select',
          '#title' => $this->t('Send the answers to a Planning Center form'),
          '#description' => $this->t('Each new form sent in is also sent to this form in Planning Center, for the person there who has the name and email address on it. When Planning Center has no such person, or more than one, or the form is closed there, nothing is sent and the email and <em>Forms sent in</em> say why; the form is always kept here and emailed as usual. No one is ever added to Planning Center.'),
          '#options' => ['' => $this->t('- None -')] + $planningCenterForms,
          '#default_value' => $existing['planning_center_form_id'] ?? '',
        ];
      }
    }
    if ($existing !== NULL) {
      $form['public_address'] = [
        '#type' => 'item',
        '#title' => $this->t('Address for the Submit button'),
        '#markup' => '<code>' . Html::escape($existing['public_submit_url']) . '</code>',
        '#description' => $existing['is_public']
          ? $this->t('Forms sent to it are listed with the others, sent in by “The public”.')
          : $this->t('It takes nothing until the box above is ticked and saved.'),
        '#states' => ['visible' => [':input[name="is_public"]' => ['checked' => TRUE]]],
      ];
      $form['public_download'] = [
        '#type' => 'item',
        '#title' => $this->t('Address to download the form'),
        '#markup' => '<a href="' . Html::escape($existing['public_download_url']) . '"><code>' . Html::escape($existing['public_download_url']) . '</code></a>',
        '#description' => $this->t('Link to this, not to the PDF itself: each download is stamped with its own hidden id, and forms sent from any other copy are refused. <em>Download the template</em> on the list gives the PDF as uploaded, with no id, so a copy from there cannot be sent in. A form kept to some groups downloads only for a member of one of them logged in on the public site.'),
        '#states' => ['visible' => [':input[name="is_public"]' => ['checked' => TRUE]]],
      ];
    }
    if ($existing !== NULL && $existing['fields']) {
      $form['fields'] = [
        '#type' => 'details',
        '#title' => $this->formatPlural(count($existing['fields']), 'Its 1 field', 'Its @count fields'),
        'table' => [
          '#type' => 'table',
          '#header' => [$this->t('Name'), $this->t('Kind'), $this->t('Choices')],
          '#rows' => array_map(fn ($field) => [
            ['data' => ['#plain_text' => $field['name']]],
            $field['type'],
            ['data' => ['#plain_text' => implode(', ', $field['options'] ?? [])]],
          ], $existing['fields']),
        ],
      ];
    }
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $existing === NULL ? $this->t('Upload the form') : $this->t('Save')];
    $form['actions']['cancel'] = ['#type' => 'link', '#title' => $this->t('Cancel'), '#url' => Url::fromRoute('bible_admin.api_forms'), '#attributes' => ['class' => ['button']]];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    $isNew = $form_state->get('api_form_id') === NULL;
    if ($isNew && !preg_match(self::ID_PATTERN, (string) $form_state->getValue('id'))) {
      $form_state->setErrorByName('id', $this->t('The id must be 3 to 50 lowercase letters, digits and hyphens, starting and ending with a letter or digit.'));
    }
    if (!$isNew && !preg_match(self::ID_PATTERN, (string) $form_state->getValue('link_name'))) {
      $form_state->setErrorByName('link_name', $this->t('The name in the address must be 3 to 50 lowercase letters, digits and hyphens, starting and ending with a letter or digit.'));
    }
    $groupIds = array_filter((array) $form_state->getValue('group_ids'));
    if ($form_state->getValue('is_public') && !$groupIds) {
      $form_state->setErrorByName('group_ids', $this->t('Choose All, or at least one group.'));
    }
    $file = $this->uploadedFile();
    if ($file === NULL) {
      if ($isNew) {
        $form_state->setErrorByName('upload_file', $this->t('Choose the PDF of the form.'));
      }
      return;
    }
    if (!$file->isValid()) {
      $form_state->setErrorByName('upload_file', $this->t('The file could not be uploaded: @reason', ['@reason' => $file->getErrorMessage()]));
    }
    elseif (strtolower($file->getClientOriginalExtension()) !== 'pdf') {
      $form_state->setErrorByName('upload_file', $this->t('The file must be a PDF.'));
    }
    elseif ($file->getSize() > BibleManager::MAX_API_FORM_BYTES) {
      $form_state->setErrorByName('upload_file', $this->t('The PDF is larger than @size MB.', ['@size' => BibleManager::MAX_API_FORM_BYTES / 1048576]));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $existingId = $form_state->get('api_form_id');
    try {
      $saved = $this->manager->saveApiForm(
        $existingId ?? (string) $form_state->getValue('id'),
        $existingId === NULL,
        (string) $form_state->getValue('title'),
        (string) $form_state->getValue('description'),
        (bool) $form_state->getValue('is_accepting'),
        (bool) $form_state->getValue('is_public'),
        (int) $form_state->getValue('download_days'),
        $this->chosenGroups($form_state),
        $this->chosenPeople($form_state),
        $this->uploadedFile(),
        $existingId === NULL ? NULL : (string) $form_state->getValue('link_name'),
        isset($form['planning_center_form_id']) ? (string) $form_state->getValue('planning_center_form_id') : NULL,
      );
    }
    catch (BibleManagerException $exception) {
      // Stay on the form, with what was typed, so it can be corrected (the file has to be chosen again).
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus(count($saved['fields'])
      ? $this->formatPlural(count($saved['fields']), 'Saved “@title”, with 1 field.', 'Saved “@title”, with @count fields.', ['@title' => $saved['title']])
      : $this->t('Saved “@title”. Its PDF has no form fields, so applications may send any field names.', ['@title' => $saved['title']]));
    // The emails link to the forms sent in; drush (which sends them) does not know the admin site's address.
    \Drupal::configFactory()->getEditable('bible_admin.api_forms')
      ->set('submissions_url', Url::fromRoute('bible_admin.api_submissions', [], ['absolute' => TRUE])->toString())
      ->save();
    $form_state->setRedirect('bible_admin.api_forms');
  }

  /**
   * The site's open accounts with an address: site user id => "Name (address)".
   */
  private function notifyCandidates(): array {
    $options = [];
    $this->notifyPeople = $this->manager->apiFormNotifyChoices();
    foreach ($this->notifyPeople as $person) {
      $label = ($person['name'] !== '' ? $person['name'] . ' (' . $person['email'] . ')' : $person['email']);
      if (empty($person['confirmed'])) {
        $label .= ' ' . $this->t('(address not confirmed)');
      }
      $options[(int) $person['id']] = $label;
    }
    return $options;
  }

  /**
   * The site users already chosen, and those standing for an older choice of Drupal users (notify_uids, before
   * 2026-12-17): the site account linked to that Drupal user, else the one with the same email address. Saving
   * the form keeps them in the new list and clears the old one.
   */
  private function peopleChosenBefore(?array $existing, array $people): array {
    $chosen = array_map('intval', $existing['notify_user_ids'] ?? []);
    $oldUids = array_map('intval', $existing['notify_uids'] ?? []);
    if ($oldUids) {
      $addresses = [];
      foreach (User::loadMultiple($oldUids) as $account) {
        if ($account->getEmail()) {
          $addresses[mb_strtolower($account->getEmail())] = (int) $account->id();
        }
      }
      foreach ($this->notifyPeople as $person) {
        if (in_array((int) ($person['drupal_uid'] ?? 0), $oldUids, TRUE) || isset($addresses[mb_strtolower($person['email'])])) {
          $chosen[] = (int) $person['id'];
        }
      }
    }
    return array_values(array_intersect(array_unique($chosen), array_keys($people)));
  }

  /**
   * The site user ids chosen to be emailed, only among those offered.
   */
  private function chosenPeople(FormStateInterface $form_state): array {
    $offered = array_keys($form_state->get('notify_candidates') ?? []);
    $userIds = array_values(array_intersect(array_map('intval', array_keys(array_filter((array) $form_state->getValue('notify_user_ids')))), $offered));
    sort($userIds);
    return $userIds;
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

  private function uploadedFile(): ?UploadedFile {
    $files = $this->getRequest()->files->get('files');
    $file = is_array($files) ? ($files['upload_file'] ?? NULL) : NULL;
    return $file instanceof UploadedFile ? $file : NULL;
  }

}
