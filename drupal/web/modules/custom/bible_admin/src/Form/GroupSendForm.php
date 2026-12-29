<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\bible_admin\SavedCardChoice;
use Drupal\bible_admin\SendItTo;
use Drupal\bible_admin\SendMeACopy;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Sends to the members of a group (groups.py): everyone who can get its messages, unless some are taken off the
 * "Send it to" list for this one message (2026-12-29, the owner's request):
 * - message: a subject and words, by email and text as each member chose; with, if chosen, one of the sender's own
 *   saved verse cards (My cards on the site; 2026-11-26), shown in the email, attached to it and sent as a picture
 *   text;
 * - verse: a random well-known verse card, shown first ("Pick another verse" for another), sent as shown;
 * - picture: the leader's words over a random verse a day picture, made and shown first, sent as shown.
 */
class GroupSendForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_group_send';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $group_id = '', string $kind = 'message'): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $group = $this->manager->getGroup((int) $group_id);
      // The verse card is chosen as soon as the page opens.
      if ($kind === 'verse' && !$form_state->get('preview')) {
        $form_state->set('preview', $this->manager->previewGroupVerse());
      }
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the groups'), '#url' => Url::fromRoute('bible_admin.groups')]];
    }
    $form_state->set('group_id', (int) $group['id']);
    $form_state->set('kind', $kind);
    $recipients = SendItTo::recipients($group);
    $preview = $form_state->get('preview');

    $form['intro'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => match ($kind) {
        'verse' => $this->t('A Bible verse chosen at random from about 1,500 of the best-known, written over one of the verse a day pictures. It goes in the email (the verse a link to it on the site) and as a picture text to those who get texts. Not the one you want? Pick another.'),
        'picture' => $this->t('Your own words written over one of the verse a day pictures, chosen at random. Make the picture to see it before sending; make another for a different picture.'),
        default => $this->t('By email, and by text to members who chose texts. Texts are short, so a long message is cut there (the email has it all). You can add one of your own verse cards (made on the site with Make your own card) below.'),
      },
    ];

    $form['member_ids'] = SendItTo::element($group, $this->t('This is for this message only: the group stays as it is.'));

    if ($kind !== 'verse') {
      $form['subject'] = [
        '#type' => 'textfield',
        '#title' => $this->t('Subject'),
        '#maxlength' => 200,
        '#required' => TRUE,
        '#default_value' => $form_state->getValue('subject', ''),
      ];
      if ($kind === 'picture') {
        // Plain words: they are written onto the picture, where formatting cannot show.
        $form['text'] = [
          '#type' => 'textarea',
          '#title' => $this->t('Words for the picture'),
          '#rows' => 3,
          '#maxlength' => 400,
          '#required' => TRUE,
          '#default_value' => $form_state->getValue('text', ''),
          '#description' => $this->t('Up to 400 characters; the fewer the words, the larger they are written.'),
        ];
      }
      else {
        // The editor (GroupEditor; 2026-11-17): the email keeps its formatting, texts get the words.
        $typed = $form_state->getValue('text', '');
        $form['text'] = GroupEditor::field((string) $this->t('Message'), is_array($typed) ? (string) ($typed['value'] ?? '') : (string) $typed, 8, TRUE);
      }
    }

    if ($kind === 'message') {
      $form['saved_card_box'] = SavedCardChoice::element($this->manager, $form_state);
    }

    if ($preview) {
      $form['preview'] = [
        '#type' => 'html_tag',
        '#tag' => 'img',
        '#attributes' => [
          'src' => $preview['image'],
          'alt' => $preview['words'] . (isset($preview['caption']) ? ' ' . $preview['caption'] : ''),
          'width' => 360,
          'style' => 'height:auto;display:block;border-radius:8px;margin:1em 0;',
        ],
      ];
    }

    // The signature after the words (2026-11-26, the owner's request), as on scheduled emails: one of the group
    // leader's signatures, or none.
    $signatures = [];
    try {
      foreach ($this->manager->listLeaderSignatures($group) as $signature) {
        $signatures[(int) $signature['id']] = $signature['name'];
      }
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form['signature_id'] = [
      '#type' => 'select',
      '#title' => $this->t('Signature'),
      '#options' => ['' => $this->t('- No signature -')] + $signatures,
      '#default_value' => $form_state->getValue('signature_id', ''),
      '#description' => $signatures
        ? $this->t('Added after your words, before the “Sent by …” line.')
        : ((int) $group['owner_uid'] === (int) $this->currentUser()->id()
          ? $this->t('You have no signatures yet. Add one on the <a href=":url">Signatures</a> page.', [':url' => Url::fromRoute('bible_admin.signatures')->toString()])
          : $this->t('The group leader has no signatures yet.')),
    ];

    // "Add the “Sent by …” line" (2026-11-23, the owner's request): ticked to start; untick it for a message that
    // should end with your own words (and signature).
    $form['show_sent_by'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Add the “Sent by …” line at the foot'),
      '#default_value' => TRUE,
      '#description' => $this->t('Such as “Sent by @name to the group “@group” through the site.” Untick to leave it out. Each member’s stop links stay either way.', ['@name' => $group['owner_name'] ?: $this->t('the leader'), '@group' => $group['name']]),
    ];

    // The leader gets a copy of every email to the group already.
    if (!SendMeACopy::isLeader($group)) {
      $form['send_copy'] = SendMeACopy::element();
    }

    $form['actions'] = ['#type' => 'actions'];
    if ($kind === 'verse') {
      $form['actions']['another'] = [
        '#type' => 'submit',
        '#value' => $this->t('Pick another verse'),
        '#submit' => ['::makePreview'],
        '#limit_validation_errors' => [],
      ];
    }
    if ($kind === 'picture') {
      $form['actions']['make'] = [
        '#type' => 'submit',
        '#value' => $preview ? $this->t('Make another picture') : $this->t('Make the picture'),
        '#submit' => ['::makePreview'],
        '#limit_validation_errors' => [['text'], ['subject']],
      ];
    }
    if ($kind !== 'picture' || $preview) {
      $form['actions']['submit'] = [
        '#type' => 'submit',
        '#button_type' => 'primary',
        '#value' => $this->t('Send to the people selected'),
        '#disabled' => !$recipients,
      ];
    }
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.group', ['group_id' => $group['id']]),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  /**
   * Another verse card, or the picture made (again) from the words typed.
   */
  public function makePreview(array &$form, FormStateInterface $form_state): void {
    try {
      $form_state->set('preview', $form_state->get('kind') === 'verse'
        ? $this->manager->previewGroupVerse()
        : $this->manager->previewGroupPicture((string) $form_state->getValue('text')));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRebuild();
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    $trigger = $form_state->getTriggeringElement();
    if (($trigger['#submit'] ?? NULL) !== NULL) {
      return;
    }
    $preview = $form_state->get('preview');
    if ($form_state->get('kind') === 'picture' && (!$preview || trim((string) $preview['words']) !== trim((string) $form_state->getValue('text')))) {
      $form_state->setErrorByName('text', $this->t('The words have changed since the picture was made: make the picture again to see it before sending.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $groupId = (int) $form_state->get('group_id');
    $kind = (string) $form_state->get('kind');
    $preview = $form_state->get('preview') ?? [];
    $details = match ($kind) {
      'verse' => ['card' => $preview['card'] ?? '', 'verse' => $preview['verse'] ?? []],
      'picture' => ['subject' => (string) $form_state->getValue('subject'), 'text' => (string) $form_state->getValue('text'), 'card' => $preview['card'] ?? ''],
      default => ['subject' => (string) $form_state->getValue('subject')] + GroupEditor::value($form_state->getValue('text')),
    };
    if ($kind === 'message') {
      $details += SavedCardChoice::details($form_state);
    }
    $details['member_ids'] = array_map('intval', array_values((array) $form_state->getValue('member_ids')));
    $details['show_sent_by'] = (bool) $form_state->getValue('show_sent_by');
    $details['signature_id'] = (string) $form_state->getValue('signature_id');
    if ($form_state->getValue('send_copy')) {
      $details['send_copy'] = TRUE;
    }
    try {
      $counts = $this->manager->sendToGroup($groupId, $kind, $details);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($this->t('Sent: @emailed emailed, @texted texted.', ['@emailed' => $counts['emailed'], '@texted' => $counts['texted']]));
    SendMeACopy::report($counts);
    if ($counts['skipped']) {
      $this->messenger()->addWarning($this->formatPlural($counts['skipped'],
        'One member was skipped: they have not confirmed their email address on the site yet, or they stopped the group\'s messages.',
        '@count members were skipped: they have not confirmed their email address on the site yet, or they stopped the group\'s messages.'));
    }
    if ($counts['failed']) {
      $this->messenger()->addError($this->formatPlural($counts['failed'],
        'One could not be sent (the details are in the log). Nothing is tried again by itself.',
        '@count could not be sent (the details are in the log). Nothing is tried again by itself.'));
    }
    $form_state->setRedirect('bible_admin.group', ['group_id' => $groupId]);
  }

}
