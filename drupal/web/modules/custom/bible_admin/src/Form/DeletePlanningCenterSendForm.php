<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\ConfirmFormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Asks before deleting the site's record of a Planning Center form a member sent from My forms. The submission
 * itself stays in Planning Center: nothing is sent there.
 */
class DeletePlanningCenterSendForm extends ConfirmFormBase {

  protected ?array $send = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_planning_center_send';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $send_id = NULL): array {
    try {
      $this->send = $this->manager->getPlanningCenterSend((int) $send_id, FALSE);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the Planning Center forms sent in'), '#url' => $this->getCancelUrl(), '#attributes' => ['class' => ['button']]]];
    }
    $form_state->set('send_id', (int) $this->send['id']);
    $form_state->set('planning_center_form_id', $this->send['form_id']);
    $form = parent::buildForm($form, $form_state);
    // ConfirmFormBase's Cancel is a link; show it as a button like the other admin forms.
    $form['actions']['cancel']['#attributes']['class'][] = 'button';
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete form number @id (“@title”, sent by @who)?', [
      '@id' => $this->send['id'] ?? '',
      '@title' => $this->send['form_title'] ?? '',
      '@who' => $this->send['submitted_by'] ?? '',
    ]);
  }

  public function getDescription() {
    return $this->t('This removes it from this site’s list, and from the member’s <em>Forms you sent in</em>. The submission stays in Planning Center. This cannot be undone.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.planning_center_sends');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->deletePlanningCenterSend((int) $form_state->get('send_id'));
      $this->messenger()->addStatus($this->t('Deleted form number @id from this site. It is still in Planning Center.', ['@id' => $form_state->get('send_id')]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.planning_center_sends', [], ['query' => ['form' => $form_state->get('planning_center_form_id')]]);
  }

}
