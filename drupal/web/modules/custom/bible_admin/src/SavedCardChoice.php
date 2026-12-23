<?php

declare(strict_types=1);

namespace Drupal\bible_admin;

use Drupal\Component\Utility\Unicode;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;

/**
 * "Add one of your verse cards" (added 2026-11-26 at the owner's request) on a group's Send a message, a scheduled
 * message and Email a member: the saved verse cards (My cards on the site; saved_cards.py) of the site account of the
 * person sending (linked to their admin account on Site users, else the one with their email address), newest first,
 * as a table of radios with each card's picture, "No card" to start. Their card videos (My videos there;
 * card_videos.py; 2026-12-22) follow in the same table, and are all a notice offers. Its value is the form's
 * "saved_card": a card's number, or "video-" and a video's.
 */
final class SavedCardChoice {

  /**
   * The choice, in a details element. $kept: the card already on a scheduled message being changed (kept even when it
   * belongs to whoever set it up rather than to the person changing it), or its video as "video-" and its number.
   * $onlyVideos: for a notice.
   */
  public static function element(BibleManager $manager, FormStateInterface $form_state, int|string|NULL $kept = NULL, bool $onlyVideos = FALSE): array {
    $chosen = (string) ($form_state->getValue('saved_card') ?? ($kept ? (string) $kept : 'none'));
    $element = [
      '#type' => 'details',
      '#title' => $onlyVideos ? t('Add one of your videos') : t('Add one of your verse cards or videos'),
      '#open' => $chosen !== 'none',
    ];
    try {
      $found = $form_state->get('saved_cards') ?? $manager->adminSavedCards();
      $form_state->set('saved_cards', $found);
    }
    catch (BibleManagerException $exception) {
      $element['problem'] = ['#markup' => t('Your verse cards could not be read: @problem', ['@problem' => $exception->getMessage()])];
      return $element;
    }
    $account = $found['account'] ?? NULL;
    $options = ['none' => ['picture' => '', 'card' => $onlyVideos ? t('No video') : t('No card or video')]];
    if ($account === NULL) {
      $element['none'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => t('Your admin account is not linked to an account on the site, so it has no verse cards. Give your site account the same email address as this admin account, or choose this admin account under <em>Drupal administrator account</em> on your Site users entry.'),
      ];
    }
    else {
      $name = $account['name'] . ($account['email'] ? ' (' . $account['email'] . ')' : '');
      $edit = Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $account['id']]);
      $element['account'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        'label' => ['#markup' => t('On My cards of your site account:') . ' '],
        'name' => $edit->access() ? ['#type' => 'link', '#title' => $name, '#url' => $edit] : ['#plain_text' => $name],
      ];
      if ($onlyVideos) {
        $found['cards'] = [];
      }
      if (empty($found['cards']) && empty($found['videos'])) {
        $element['empty'] = [
          '#type' => 'html_tag',
          '#tag' => 'p',
          '#value' => $onlyVideos ? t('You have no videos yet. Make one on the site: Video with music, beside each card on My cards.') : t('You have no cards yet. Make one on the site (Verse of the day > Make your own card); every card you download or send there is kept on My cards.'),
        ];
      }
      foreach ($found['cards'] ?? [] as $card) {
        // A card with only the member's own message has no caption: it is named by the start of its words.
        $name = $card['caption'] !== '' ? $card['caption'] : Unicode::truncate((string) $card['words'], 40, TRUE, TRUE);
        $options[(string) $card['id']] = self::option($card, trim($card['words'] . ' ' . $card['caption']), $name);
      }
      foreach ($found['videos'] ?? [] as $video) {
        $name = (string) t('Video: @title', ['@title' => $video['title']]) . ($video['song'] !== '' ? ' · ' . $video['song'] : '');
        $options['video-' . $video['id']] = self::option($video, $name, $name);
      }
    }
    if ($kept && !isset($options[(string) $kept])) {
      $options[(string) $kept] = ['picture' => '', 'card' => str_starts_with((string) $kept, 'video-') ? t('The video chosen when this was set up (not one of yours)') : t('The card chosen when this was set up (not one of yours)')];
    }
    if (count($options) === 1) {
      return $element;
    }
    $element['saved_card'] = [
      '#type' => 'tableselect',
      '#header' => ['picture' => $onlyVideos ? t('Video') : t('Card'), 'card' => t('Verse')],
      '#options' => $options,
      '#multiple' => FALSE,
      '#default_value' => isset($options[$chosen]) ? $chosen : 'none',
      '#parents' => ['saved_card'],
    ];
    $element['hint'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $onlyVideos ? t('The video plays under the words of the notice. It is kept for a month after the notice takes effect; the notice then stays without it.') : t('The card is shown in the email and attached to it as a picture to save (and sent as a picture text to members who get texts, for a group message). A video is shown as its picture with a play mark; a click opens a page of the site that plays it, for anyone who has the link. It is kept for a month after the message goes out.'),
    ];
    return $element;
  }

  /**
   * One row of the table.
   */
  private static function option(array $item, string $alternative, string $name): array {
    return [
      'picture' => [
        'data' => [
          '#type' => 'html_tag',
          '#tag' => 'img',
          '#attributes' => [
            'src' => $item['thumbnail'],
            'alt' => $alternative,
            'width' => 96,
            'style' => 'height:auto;display:block;border-radius:6px;',
          ],
        ],
      ],
      'card' => $name . ' · ' . date('M j, Y', strtotime((string) $item['created_at'])),
    ];
  }

  /**
   * What was chosen, for the Python tools: saved_card and saved_video, each a number or NULL.
   */
  public static function details(FormStateInterface $form_state): array {
    $value = (string) ($form_state->getValue('saved_card') ?? 'none');
    $video = str_starts_with($value, 'video-') ? substr($value, 6) : '';
    return [
      'saved_card' => ctype_digit($value) ? (int) $value : NULL,
      'saved_video' => ctype_digit($video) ? (int) $video : NULL,
    ];
  }

}
