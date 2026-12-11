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
 * Asks before deleting one of the questions others have asked, with its answer.
 */
class DeleteFaqAskedQuestionForm extends ConfirmFormBase {

  protected ?array $question = NULL;

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_faq_asked_question';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $question_id = NULL): array {
    try {
      $this->question = $this->manager->getFaqAskedQuestion((int) $question_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the asked questions'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('question_id', (int) $this->question['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete the question “@question”?', ['@question' => $this->question['question'] ?? '']);
  }

  public function getDescription() {
    return $this->t('The question and its answer are taken off the FAQ page and deleted. If a member asks it again, it is kept again with a new answer. To keep it but not list it, edit it and untick “Show it” instead.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.faq_asked');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->deleteFaqAskedQuestion((int) $form_state->get('question_id'));
      $this->messenger()->addStatus($this->t('Deleted the question.'));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.faq_asked');
  }

}
