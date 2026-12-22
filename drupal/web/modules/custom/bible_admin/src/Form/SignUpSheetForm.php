<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\Response;

/**
 * Sign-up sheet (added 2026-11-27 at the owner's request): a group's sign-up sheet for a period as a PDF, in the
 * layout of the owner's paper "After Church Fellowship Time" form (signup_sheet.py). The rows are the group's own
 * tasks (the Group chosen on each task) on each date they fall on: blank (each task's expected occurrences) or filled in from the scheduled tasks.
 * The title is the group's Description (else its name); the notes at the foot (the editor; left off when empty) are
 * kept for next time only when Save this note is ticked, for this report and group (report_notes).
 *
 * Pages (2026-12-22, the owner's requests): before the PDF is made the form says how many pages it will have and what
 * splits (checked by AJAX when a choice changes; only that box is replaced, never the notes editor), and Fit on one
 * page tightens the rows when that is enough.
 */
class SignUpSheetForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_sign_up_sheet';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $groups = $this->manager->signUpSheetGroups();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    if (!$groups) {
      $form['none'] = [
        '#markup' => '<p>' . $this->t('You have no groups yet. Make one on the <a href=":url">Groups</a> page, then choose it as the Group of its tasks.', [
          ':url' => Url::fromRoute('bible_admin.groups')->toString(),
        ]) . '</p>',
      ];
      return $form;
    }
    $byId = [];
    $options = [];
    $showLeader = count(array_unique(array_column($groups, 'owner_uid'))) > 1;
    foreach ($groups as $group) {
      $byId[(int) $group['id']] = $group;
      $options[(int) $group['id']] = $showLeader && $group['owner_name'] !== ''
        ? $this->t('@group (led by @leader)', ['@group' => $group['name'], '@leader' => $group['owner_name']])
        : $group['name'];
    }
    // The group: the one posted, else the one in the address (?group=, set when the Group list is changed), else the
    // first. Changing the group reloads the page rather than swapping the notes editor by AJAX: an editor swapped in
    // by AJAX did not send what was typed in it (found 2026-11-27, the owner's notes arrived empty).
    $groupId = (int) ($form_state->getValue('group_id') ?? $this->getRequest()->query->get('group') ?? array_key_first($byId));
    if (!isset($byId[$groupId])) {
      $groupId = (int) array_key_first($byId);
    }
    $group = $byId[$groupId];

    $form['intro'] = [
      '#markup' => '<p>' . $this->t('A sign-up sheet to print: one block for each date in the period on which any of the group’s tasks falls (by each task’s own recurrence), with a row for each place to fill. A task is on a group’s sheet when that group is chosen as its Group; set that, how many places it has (Expected occurrences) and its place in the list on the task’s Edit page.') . '</p>',
    ];
    $form['group_id'] = [
      '#type' => 'select',
      '#title' => $this->t('Group'),
      '#options' => $options,
      '#default_value' => $groupId,
      '#required' => TRUE,
      '#attributes' => [
        'onchange' => "window.location.href = window.location.pathname + '?group=' + encodeURIComponent(this.value);",
      ],
      '#description' => $this->t('Choosing another group reloads the page with that group’s title and saved notes.'),
    ];
    $today = new \DateTimeImmutable('today');
    $form['period'] = ['#type' => 'container', '#attributes' => ['class' => ['container-inline']]];
    $form['period']['start'] = [
      '#type' => 'date',
      '#title' => $this->t('From'),
      '#default_value' => $today->format('Y-m-d'),
      '#required' => TRUE,
    ];
    $form['period']['end'] = [
      '#type' => 'date',
      '#title' => $this->t('To'),
      '#default_value' => $today->modify('+1 month -1 day')->format('Y-m-d'),
      '#required' => TRUE,
    ];
    $form['filled'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Fill in the people scheduled'),
      '#default_value' => TRUE,
      '#description' => $this->t('Ticked: each date lists the people scheduled (with their notes, email and phone), then blank rows up to the number each task expects; someone not confirmed yet is marked so. Unticked: a blank sheet, each task with as many rows as it expects.'),
    ];
    // Hide emails and phones (2026-11-30, the owner's request): for a sheet others will see, without anyone's address
    // or number. Ticked to start (2026-12-02, the owner's request).
    $form['hide_contact'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Hide emails and phones'),
      '#default_value' => TRUE,
      '#description' => $this->t('Ticked: the sheet has no Email or Phone (Text) column, and Notes runs to the end of the line, so it can be put out where others will see it.'),
    ];

    // The shape of the page (2026-12-22, the owner's request).
    $form['orientation'] = [
      '#type' => 'radios',
      '#title' => $this->t('Page'),
      '#options' => ['landscape' => $this->t('Landscape'), 'portrait' => $this->t('Portrait')],
      '#default_value' => 'landscape',
      '#required' => TRUE,
      '#description' => $this->t('Landscape has wider columns to write in. Portrait has more dates on a page.'),
    ];
    $form['fit_one_page'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Fit on one page'),
      '#default_value' => FALSE,
      '#description' => $this->t('Ticked: the notes are left off, and the rows are put closer together when that is enough to get everything on one page. Unticked: a sheet that runs over says “More dates are on the next page” at the foot of the page before.'),
    ];

    // The title and the notes saved for this group.
    $form['group_box'] = ['#type' => 'container', '#attributes' => ['id' => 'sign-up-sheet-group']];
    $notesKey = 'notes';
    $form_state->set('notes_key', $notesKey);
    // The title is the group's Description (2026-11-27, the owner's request), else its name; set on the group.
    $form['group_box']['title'] = [
      '#type' => 'item',
      '#title' => $this->t('Title'),
      '#markup' => '<p>' . $this->t('@title', ['@title' => $group['title']]) . '</p>',
      '#description' => $this->t('The group’s Description (or its name when it has none). Change it on the group’s <a href=":url">Edit</a> page.', [
        ':url' => Url::fromRoute('bible_admin.group_edit', ['group_id' => $groupId])->toString(),
      ]),
    ];
    $form['group_box'][$notesKey] = GroupEditor::field(
      (string) $this->t('Notes'),
      (string) $group['sheet_notes_html'],
      6,
      FALSE,
      (string) $this->t('Shown at the foot of the sheet with no heading; leave empty for none. They are left off when Fit on one page is ticked, or when the sheet runs over with them and fits on one page without them.'),
    );
    // Saved only when asked (2026-11-27, the owner's request), for this report and group (report_notes).
    $form['group_box']['save_notes'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Save this note'),
      '#default_value' => FALSE,
      '#description' => $this->t('Ticked: these notes come up again next time you make this group’s sign-up sheet (an empty note clears the saved one). Unticked: they go on this PDF only. Other reports are not affected.'),
    ];

    $form['pages'] = ['#type' => 'container', '#attributes' => ['id' => 'sign-up-sheet-pages', 'aria-live' => 'polite']];
    // As the page opens, and after a sheet that could not be made; AJAX fills it in checkPages.
    if (!$this->getRequest()->isXmlHttpRequest() && (!$form_state->getUserInput() || $form_state->isRebuilding())) {
      $form['pages']['message'] = $this->pagesMessage($form_state->isRebuilding() ? $this->details($form_state) : [
        'group_id' => $groupId,
        'start' => $form['period']['start']['#default_value'],
        'end' => $form['period']['end']['#default_value'],
        'filled' => TRUE,
        'hide_contact' => TRUE,
        'orientation' => 'landscape',
        'fit_one_page' => FALSE,
        'notes' => ['html' => (string) $group['sheet_notes_html']],
      ]);
    }
    $check = [
      'callback' => '::checkPages',
      'wrapper' => 'sign-up-sheet-pages',
      'progress' => ['type' => 'throbber', 'message' => $this->t('Checking the pages…')],
    ];
    $form['period']['start']['#ajax'] = $form['period']['end']['#ajax'] = $check + ['event' => 'change', 'disable-refocus' => TRUE];
    foreach (['filled', 'hide_contact', 'orientation', 'fit_one_page'] as $choice) {
      $form[$choice]['#ajax'] = $check;
    }

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Make the PDF')];
    // For the notes, whose editor does not say when they change.
    $form['actions']['check'] = [
      '#type' => 'button',
      '#value' => $this->t('Check the pages again'),
      '#ajax' => $check,
      '#attributes' => ['title' => $this->t('After changing the notes: how many pages the sheet will have now.')],
    ];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Back to the scheduled tasks'),
      '#url' => Url::fromRoute('bible_admin.scheduled_tasks'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if ((string) $form_state->getValue('end') < (string) $form_state->getValue('start')) {
      $form_state->setErrorByName('end', $this->t('The last date comes before the first.'));
    }
  }

  /**
   * AJAX: the pages of the sheet as the form is now.
   */
  public function checkPages(array $form, FormStateInterface $form_state): array {
    // A date still being typed is said in the box, not as an error over the page.
    $this->messenger()->deleteByType('error');
    $form['pages']['message'] = $this->pagesMessage($this->details($form_state));
    return $form['pages'];
  }

  /**
   * How many pages the sheet will have, and a warning about what splits.
   */
  protected function pagesMessage(array $details): array {
    try {
      $sheet = $this->manager->signUpSheetPages($details);
    }
    catch (BibleManagerException $exception) {
      return ['#theme' => 'status_messages', '#message_list' => ['warning' => [$exception->getMessage()]]];
    }
    $pages = (int) $sheet['pages'];
    $count = $this->formatPlural($pages, 'The sheet will be 1 page.', 'The sheet will be @count pages.');
    $warnings = [];
    if ($sheet['too_long_for_one_page']) {
      $warnings[] = $sheet['portrait_fits']
        ? $this->t('It does not fit on one page in Landscape, but it does in Portrait.')
        : $this->t('It is too long to fit on one page and still be easy to write on. Choose a shorter period for one page.');
    }
    if ($sheet['split_dates']) {
      $warnings[] = $this->t('Split between two pages: @dates.', ['@dates' => implode('; ', $sheet['split_dates'])]);
    }
    if ($sheet['notes_left_out']) {
      $warnings[] = $details['fit_one_page']
        ? $this->t('The notes will be left off, because Fit on one page is ticked.')
        : $this->t('The notes will be left off, because the sheet fits on one page without them.');
    }
    elseif ($sheet['notes_alone']) {
      $warnings[] = $this->t('The notes will be on a page by themselves.');
    }
    elseif ($sheet['notes_split']) {
      $warnings[] = $this->t('The notes will be split between two pages.');
    }
    return [
      '#theme' => 'status_messages',
      '#message_list' => [$warnings ? 'warning' : 'status' => [implode(' ', [$count, ...$warnings])]],
      '#status_headings' => ['status' => $this->t('Pages'), 'warning' => $this->t('Pages')],
    ];
  }

  /**
   * The choices of the form, for signup_sheet.py.
   */
  protected function details(FormStateInterface $form_state): array {
    return [
      'group_id' => (int) $form_state->getValue('group_id'),
      'start' => (string) $form_state->getValue('start'),
      'end' => (string) $form_state->getValue('end'),
      'filled' => (bool) $form_state->getValue('filled'),
      'hide_contact' => (bool) $form_state->getValue('hide_contact'),
      'orientation' => (string) $form_state->getValue('orientation'),
      'fit_one_page' => (bool) $form_state->getValue('fit_one_page'),
      'notes' => GroupEditor::value($form_state->getValue((string) $form_state->get('notes_key'))),
      'save_notes' => (bool) $form_state->getValue('save_notes'),
    ];
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $sheet = $this->manager->makeSignUpSheet($this->details($form_state));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $pdf = base64_decode((string) $sheet['pdf'], TRUE);
    if ($pdf === FALSE) {
      $this->messenger()->addError($this->t('The sheet could not be made.'));
      $form_state->setRebuild();
      return;
    }
    $name = str_replace(['"', '\\'], '', (string) $sheet['file_name']);
    $response = new Response($pdf, 200, [
      'Content-Type' => 'application/pdf',
      'Content-Disposition' => 'attachment; filename="' . $name . '"; filename*=UTF-8\'\'' . rawurlencode($name),
      'Cache-Control' => 'private, no-store',
    ]);
    $form_state->setResponse($response);
  }

}
