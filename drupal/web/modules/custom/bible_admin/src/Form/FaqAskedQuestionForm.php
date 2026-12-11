<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Changes one of the questions others have asked: its words, its answer and whether it is shown on the FAQ page.
 *
 * The answer is Markdown, as the AI writes it (the FAQ page draws it as text, never as HTML), so it is a plain box.
 */
class FaqAskedQuestionForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_faq_asked_question';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $question_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    try {
      $question = $this->manager->getFaqAskedQuestion((int) $question_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to the asked questions'), '#url' => Url::fromRoute('bible_admin.faq_asked')]];
    }
    $form_state->set('question_id', (int) $question['id']);

    $form['asked'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural($question['times_asked'], 'Asked once.', 'Asked @count times.'),
    ];
    $form['question'] = [
      '#type' => 'textarea',
      '#title' => $this->t('Question'),
      '#default_value' => $question['question'],
      '#rows' => 3,
      '#maxlength' => 1500,
      '#required' => TRUE,
      '#description' => $this->t('As it is listed on the FAQ page. Take out anything personal a member wrote.'),
    ];
    $form['answer'] = [
      '#type' => 'textarea',
      '#title' => $this->t('Answer'),
      '#default_value' => $question['answer'],
      '#rows' => 20,
      '#required' => TRUE,
      '#description' => $this->t('Written as the AI writes it: a blank line between paragraphs, ## before a heading, **bold**, *italic*, and - or 1. at the start of a list line. Scripture references such as John 3:16 become links. Once you change the answer, it is kept and the AI never replaces it.'),
    ];
    $form['is_shown'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Show it under “Questions others have asked”'),
      '#default_value' => $question['is_shown'],
    ];

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.faq_asked'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->updateFaqAskedQuestion(
        (int) $form_state->get('question_id'),
        (string) $form_state->getValue('question'),
        (string) $form_state->getValue('answer'),
        (bool) $form_state->getValue('is_shown'),
      );
    }
    catch (BibleManagerException $exception) {
      // Stay on the form, with what was written, so it can be corrected.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($this->t('Saved the question.'));
    $form_state->setRedirect('bible_admin.faq_asked');
  }

}
