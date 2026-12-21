<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PersonPicture;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * One appointment (added 2026-12-05 at the owner's request): its details and everyone invited. An administrator can
 * record a person's answer (someone who replied "yes" to the email instead of pressing Confirm), take people off and
 * invite more members. People added get their invitation as usual; with "Tell people about these changes" the
 * organizer hears of the answers recorded and of anyone taken off, and those taken off are told. A cancelled or past
 * appointment is shown only.
 */
class AppointmentForm extends FormBase {

  private const ANSWERS = ['waiting', 'confirmed', 'declined'];

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_appointment';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $appointment_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $back = ['#type' => 'link', '#title' => $this->t('Back to the appointments'), '#url' => Url::fromRoute('bible_admin.appointments'), '#attributes' => ['class' => ['button']]];
    try {
      $appointment = $this->manager->getAppointment((int) $appointment_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form['back'] = $back;
      return $form;
    }
    $form_state->set('appointment_id', (int) $appointment['id']);
    $form_state->set('invitations', array_column($appointment['invitations'], NULL, 'id'));
    $form['#title'] = $appointment['title'];
    $canChange = empty($appointment['cancelled']) && empty($appointment['is_past']);

    $facts = [
      $this->t('When: @when (@length)', ['@when' => $appointment['when'], '@length' => $appointment['length']]),
      $this->t('Made by: @name', ['@name' => $appointment['organizer']]),
      $this->t('Reminder: @reminder', ['@reminder' => $appointment['reminder']]),
    ];
    if (!empty($appointment['files'])) {
      $facts[] = $this->t('Attachments: @files', ['@files' => implode(', ', $appointment['files'])]);
    }
    if (!empty($appointment['cancelled'])) {
      $facts[] = $this->t('This appointment was cancelled, so it cannot be changed.');
    }
    elseif (!empty($appointment['is_past'])) {
      $facts[] = $this->t('This appointment has already happened, so it cannot be changed.');
    }
    $form['facts'] = ['#theme' => 'item_list', '#items' => array_map(fn ($fact) => ['#plain_text' => (string) $fact], $facts)];
    if (trim((string) ($appointment['note_text'] ?? '')) !== '') {
      $form['note'] = [
        '#type' => 'details',
        '#title' => $this->t('Note'),
        'text' => ['#markup' => '<p>' . nl2br(htmlspecialchars((string) $appointment['note_text'])) . '</p>'],
      ];
    }

    $answerLabels = [
      'waiting' => $this->t('Not answered'),
      'confirmed' => $this->t('Confirmed'),
      'declined' => $this->t('Declined'),
    ];
    $form['people'] = [
      '#type' => 'table',
      '#caption' => $this->t('Who is invited'),
      '#header' => [PersonPicture::header(), $this->t('Name'), $this->t('Required'), $this->t('How the invitation reached them'), $this->t('Answer'), $this->t('Take off')],
      '#empty' => $this->t('No one is invited.'),
    ];
    // Each person's picture at the start of their row, and their name linked to Site users (2026-12-21).
    $pictures = PersonPicture::load($this->manager, array_column($appointment['invitations'], 'user_id'));
    PersonPicture::attach($form);
    foreach ($appointment['invitations'] as $invitation) {
      $id = (int) $invitation['id'];
      $name = $invitation['name'] . (!empty($invitation['group']) ? ' (' . $invitation['group'] . ')' : '') . (!empty($invitation['closed']) ? ' ' . $this->t('(account closed)') : '');
      $form['people'][$id]['picture'] = PersonPicture::icon($pictures, (int) ($invitation['user_id'] ?? 0) ?: NULL, (string) $invitation['name']);
      $form['people'][$id]['name'] = !empty($invitation['user_id'])
        ? ['link' => PersonPicture::nameLink((int) $invitation['user_id'], (string) $invitation['name']), 'more' => ['#plain_text' => substr($name, strlen((string) $invitation['name']))]]
        : ['#plain_text' => $name];
      $form['people'][$id]['required'] = ['#plain_text' => !empty($invitation['required']) ? (string) $this->t('Required') : (string) $this->t('Optional')];
      $form['people'][$id]['notice'] = ['#plain_text' => (string) ($invitation['notice'] ?? '') ?: '—'];
      $form['people'][$id]['answer'] = [
        '#type' => 'select',
        '#title' => $this->t('Answer of @name', ['@name' => $invitation['name']]),
        '#title_display' => 'invisible',
        '#options' => $answerLabels,
        '#default_value' => $invitation['status'],
        '#disabled' => !$canChange,
        '#description' => !empty($invitation['answered_by']) ? $this->t('Recorded by @name', ['@name' => $invitation['answered_by']]) : '',
      ];
      $form['people'][$id]['remove'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Take @name off', ['@name' => $invitation['name']]),
        '#title_display' => 'invisible',
        '#disabled' => !$canChange,
      ];
    }

    if (!$canChange) {
      $form['back'] = $back;
      return $form;
    }

    $people = [];
    foreach ($appointment['can_invite'] as $person) {
      $people[(int) $person['id']] = $person['name'];
    }
    $form['add'] = [
      '#type' => 'details',
      '#title' => $this->t('Invite more people'),
      '#open' => FALSE,
    ];
    $form['add']['add_people'] = [
      '#type' => 'select',
      '#title' => $this->t('Members to invite'),
      '#options' => $people,
      '#multiple' => TRUE,
      '#size' => min(12, max(4, count($people))),
      '#description' => $people
        ? $this->t('Hold Ctrl (Cmd on a Mac) to choose several. They get the invitation the way they chose (email, text or both). Whether they are busy then is not checked.')
        : $this->t('Every member with an account and a name is invited already.'),
    ];
    $form['add']['add_required'] = [
      '#type' => 'radios',
      '#title' => $this->t('Those added are'),
      '#options' => ['1' => $this->t('Required'), '0' => $this->t('Optional')],
      '#default_value' => '1',
    ];
    $form['tell'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Tell people about these changes'),
      '#default_value' => TRUE,
      '#description' => $this->t('The organizer hears of each answer you record (saying an administrator recorded it) and of anyone taken off, and those taken off are told. People you add always get their invitation.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save'), '#button_type' => 'primary'];
    $form['actions']['back'] = $back;
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $invitations = $form_state->get('invitations') ?: [];
    $changes = ['answers' => [], 'remove' => [], 'add' => []];
    foreach ((array) $form_state->getValue('people') as $id => $row) {
      if (!isset($invitations[$id])) {
        continue;
      }
      if (!empty($row['remove'])) {
        $changes['remove'][] = (int) $id;
      }
      elseif (in_array($row['answer'] ?? '', self::ANSWERS, TRUE) && $row['answer'] !== $invitations[$id]['status']) {
        $changes['answers'][(string) $id] = $row['answer'];
      }
    }
    $required = (string) $form_state->getValue('add_required') !== '0';
    foreach (array_filter((array) $form_state->getValue('add_people')) as $userId) {
      $changes['add'][] = ['user_id' => (int) $userId, 'required' => $required];
    }
    if (!$changes['answers'] && !$changes['remove'] && !$changes['add']) {
      $this->messenger()->addStatus($this->t('Nothing was changed.'));
      return;
    }
    try {
      $result = $this->manager->changeAppointment((int) $form_state->get('appointment_id'), $changes, (bool) $form_state->getValue('tell'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $done = [];
    if ($result['answered'] || $changes['answers']) {
      $done[] = $this->formatPlural(count($changes['answers']), 'One answer recorded', '@count answers recorded');
    }
    if ($result['removed']) {
      $done[] = $this->formatPlural((int) $result['removed'], 'one person taken off', '@count people taken off');
    }
    if ($result['added']) {
      $done[] = $this->formatPlural((int) $result['added'], 'one person invited', '@count people invited');
    }
    $told = $result['told'] ?? [];
    $this->messenger()->addStatus(implode(', ', array_map('strval', $done)) . '.');
    if (!empty($told)) {
      $this->messenger()->addStatus($this->t('Told: @invited invitations sent, @organizer messages to the organizer, @removed to those taken off.', [
        '@invited' => (int) ($told['invited'] ?? 0),
        '@organizer' => (int) ($told['organizer'] ?? 0),
        '@removed' => (int) ($told['removed'] ?? 0),
      ]));
    }
  }

}
