<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\ListFilter;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * The questions members asked on the FAQ page ("Questions others have asked"), with Edit and Delete for each.
 */
class FaqAskedListController extends ControllerBase {

  public function __construct(
    private readonly BibleManager $manager,
    private readonly DateFormatterInterface $dateFormatter,
  ) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('date.formatter'));
  }

  public function build(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Each question a member asked with “Ask your own question” on the FAQ page is kept here with the AI’s answer, and the shown ones are listed for everyone under “Questions others have asked”, newest asked first. Who asked is not kept. Edit a question to change its words or its answer, or to hide it; an answer you change is kept and never replaced by the AI. Changes show on the site at once.'),
      ],
    ];

    try {
      $questions = $this->manager->listFaqAskedQuestions();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    $rows = [];
    foreach ($questions as $question) {
      $links = [
        ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.faq_asked_edit', ['question_id' => $question['id']])],
        ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.faq_asked_delete', ['question_id' => $question['id']])],
      ];
      $answer = $question['answer_edited_at'] === NULL
        ? ['#plain_text' => $question['preview']]
        : ['#markup' => $this->t('@preview <em>(changed by an administrator)</em>', ['@preview' => $question['preview']])];
      $rows[] = [
        ['data' => EditLink::title((string) $question['question'], Url::fromRoute('bible_admin.faq_asked_edit', ['question_id' => $question['id']])), 'data-sort-value' => (string) $question['question']],
        ['data' => $answer],
        ['data' => $question['is_shown'] ? $this->t('Shown') : $this->t('Hidden')],
        ['data' => $question['times_asked']],
        [
          'data' => $this->formatDate($question['last_asked_at']),
          'data-sort-value' => $question['last_asked_at'],
        ],
        ['data' => ['#type' => 'operations', '#links' => $links]],
      ];
    }

    $build['filter'] = ListFilter::element((string) $this->t('Question or answer contains'));
    $build['table'] = [
      '#type' => 'table',
      '#header' => [
        $this->t('Question'),
        $this->t('Beginning of the answer'),
        $this->t('Status'),
        $this->t('Times asked'),
        ['data' => $this->t('Last asked'), 'data-sort-default' => 'descending'],
        ['data' => $this->t('Operations'), 'data-no-sort' => 'true'],
      ],
      '#rows' => $rows,
      '#attributes' => ['class' => ['bible-admin-sortable', ListFilter::TABLE_CLASS]],
      '#attached' => ['library' => ['bible_admin/sortable_table']],
      '#empty' => $this->t('No member has asked a question yet.'),
    ];
    return $build;
  }

  private function formatDate(string $iso): string {
    $time = strtotime($iso);
    return $time === FALSE ? '' : $this->dateFormatter->format($time, 'short');
  }

}
