<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Core\StringTranslation\StringTranslationTrait;
use Drupal\Core\Url;

/**
 * The notes box for one member of one group (added 2026-12-03 at the owner's request: "add a note for a specific user
 * that persists ... while we are talking"). Shown in the Call box of a group member and in the Notes box from the
 * member list. A note is saved with js/member-notes.js (a POST to GroupMemberNotesController::add), so the box and a
 * live call in it stay as they are; the entries are listed newest first with when and who.
 */
class MemberNotes {

  use StringTranslationTrait;

  /**
   * The render array: a heading, a box for the note, Save note, and the notes so far.
   */
  public static function element(int $groupId, int $memberId, string $name, array $notes): array {
    $self = new static();
    $parameters = ['group_id' => $groupId, 'member_id' => $memberId];
    $entries = [];
    foreach ($notes as $note) {
      $entries[] = self::entry($note);
    }
    return [
      '#type' => 'container',
      '#attributes' => [
        'class' => ['bible-admin-member-notes'],
        'data-member-notes' => '',
        'data-add-url' => Url::fromRoute('bible_admin.group_member_note_add', $parameters)->toString(),
        'data-delete-url' => Url::fromRoute('bible_admin.group_member_note_delete', $parameters + ['note_id' => 0])->toString(),
      ],
      'heading' => ['#type' => 'html_tag', '#tag' => 'h3', '#value' => $self->t('Notes on @name in this group', ['@name' => $name])],
      'text' => [
        '#type' => 'html_tag',
        '#tag' => 'textarea',
        '#value' => '',
        '#attributes' => [
          'rows' => 4,
          'maxlength' => 5000,
          'class' => ['form-textarea', 'form-element'],
          'data-member-notes-text' => '',
          'aria-label' => (string) $self->t('New note'),
          'placeholder' => (string) $self->t('Type a note; Save note adds it with today\'s date. Only this group\'s leaders and the site\'s administrators see it.'),
        ],
      ],
      'buttons' => [
        '#type' => 'container',
        '#attributes' => ['class' => ['bible-admin-member-notes-buttons']],
        'save' => ['#type' => 'html_tag', '#tag' => 'button', '#value' => $self->t('Save note'), '#attributes' => ['type' => 'button', 'class' => ['button', 'button--small'], 'data-member-notes-save' => '']],
        'status' => ['#type' => 'html_tag', '#tag' => 'span', '#value' => '', '#attributes' => ['class' => ['bible-admin-member-notes-status'], 'data-member-notes-status' => '', 'role' => 'status', 'aria-live' => 'polite']],
      ],
      'list' => [
        '#type' => 'html_tag',
        '#tag' => 'ol',
        '#attributes' => ['class' => ['bible-admin-member-notes-list'], 'data-member-notes-list' => ''],
        'entries' => $entries,
      ],
      'empty' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $self->t('No notes yet.'),
        '#attributes' => ['class' => ['bible-admin-member-notes-empty'], 'data-member-notes-empty' => ''] + ($notes ? ['hidden' => 'hidden'] : []),
      ],
      '#attached' => [
        'library' => ['bible_admin/member_notes'],
        'drupalSettings' => ['bibleAdminMemberNotes' => ['csrfUrl' => Url::fromRoute('system.csrftoken')->toString()]],
      ],
    ];
  }

  /**
   * One note: when, who, the words (lines kept) and Delete.
   */
  public static function entry(array $note): array {
    $self = new static();
    $when = \Drupal::service('date.formatter')->format(strtotime($note['created_at']), 'custom', 'D, M j, Y g:i A');
    return [
      '#type' => 'html_tag',
      '#tag' => 'li',
      '#attributes' => ['data-note-id' => (string) $note['id']],
      'meta' => [
        '#type' => 'html_tag',
        '#tag' => 'div',
        '#attributes' => ['class' => ['bible-admin-member-note-meta']],
        'when' => ['#type' => 'html_tag', '#tag' => 'strong', '#value' => $when],
        'who' => ['#plain_text' => $note['written_by'] !== '' ? ' · ' . $note['written_by'] : ''],
        'delete' => ['#type' => 'html_tag', '#tag' => 'button', '#value' => $self->t('Delete'), '#attributes' => ['type' => 'button', 'class' => ['link'], 'data-member-notes-delete' => (string) $note['id']]],
      ],
      'text' => ['#type' => 'html_tag', '#tag' => 'div', '#attributes' => ['class' => ['bible-admin-member-note-text']], 'words' => ['#plain_text' => $note['text']]],
    ];
  }

}
