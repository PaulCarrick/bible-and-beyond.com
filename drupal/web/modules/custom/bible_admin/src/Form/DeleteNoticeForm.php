<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\NoticeList;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Asks before taking a notice away from everyone who got it (2026-12-22). The route says whose notice it is.
 */
class DeleteNoticeForm extends ConfirmFormBase {

  protected ?array $notice = NULL;
  protected string $audience = 'all';
  protected ?int $targetId = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_notice';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $audience = 'all', ?string $notice_id = NULL, ?string $group_id = NULL, ?string $user_id = NULL): array {
    $this->audience = $audience;
    $this->targetId = $audience === 'all' ? NULL : (int) ($group_id ?? $user_id);
    try {
      $this->notice = $this->manager->getNotice((int) $notice_id, $this->audience, $this->targetId);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the notices'), '#url' => $this->getCancelUrl()]];
    }
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete the notice “@notice”?', ['@notice' => $this->notice['subject'] ?? '']);
  }

  public function getDescription() {
    $count = (int) ($this->notice['recipients'] ?? 0);
    return $this->audience === 'group'
      ? $this->formatPlural($count, 'It is taken away from the one account that has it, seen or not, and from the group’s Sent table. This cannot be undone.', 'It is taken away from all @count accounts that have it, seen or not, and from the group’s Sent table. This cannot be undone.')
      : $this->formatPlural($count, 'It is taken away from the one account that has it, seen or not. This cannot be undone.', 'It is taken away from all @count accounts that have it, seen or not. This cannot be undone.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return NoticeList::listUrl($this->audience, $this->targetId);
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $notice = $this->manager->deleteNotice((int) $this->notice['id'], $this->audience, $this->targetId);
      $this->messenger()->addStatus($this->t('Deleted the notice “@notice”.', ['@notice' => $notice['subject']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirectUrl($this->getCancelUrl());
  }

}
