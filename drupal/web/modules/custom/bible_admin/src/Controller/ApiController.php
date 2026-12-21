<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Controller;

use Drupal\bible_admin\EditLink;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\Form\ApiTokenForm;
use Drupal\Component\Utility\Html;
use Drupal\Core\Controller\ControllerBase;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Render\Markup;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\NotFoundHttpException;

/**
 * The pages of the external API (2026-12-16, the owner's request): API tokens (each user's own, everyone's for those
 * with "administer api tokens"), the form templates, and the forms sent in through the API. The API itself is in
 * ml-service/external_api; it is versioned (/api/v1/...), the forms are not.
 */
class ApiController extends ControllerBase {

  public function __construct(protected BibleManager $manager, protected DateFormatterInterface $dateFormatter) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('date.formatter'));
  }

  public function tokens(): array {
    $everyone = $this->currentUser()->hasPermission('administer api tokens');
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('A token lets another application use the external API in your name: give it to that application, which sends it with every request as <code>Authorization: Bearer <em>token</em></code>. The API is at the site’s address followed by <code>/api/v1</code>, for example <code>https://freestudy.bible/api/v1/forms</code>. A token works only while your account may use the API: if your role is taken away or your account is blocked, it stops within five minutes. Treat a token like a password, and revoke it when the application no longer needs it.'),
      ],
      'make' => $this->formBuilder()->getForm(ApiTokenForm::class),
    ];
    try {
      $tokens = $this->manager->listApiTokens($everyone);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $rows = [];
    foreach ($tokens as $token) {
      $row = [
        ['data' => ['#plain_text' => $token['name']]],
        ['data' => ['#markup' => '<code>' . Html::escape($token['token_start']) . '…</code>']],
      ];
      if ($everyone) {
        $row[] = ['data' => ['#plain_text' => $token['drupal_name']]];
      }
      $row[] = $this->date($token['created_at']);
      $row[] = $token['expires_at'] ? $this->date($token['expires_at']) : (string) $this->t('Never');
      $row[] = $token['last_used_at'] ? $this->date($token['last_used_at']) : (string) $this->t('Not yet');
      $row[] = match ($token['status']) {
        'revoked' => (string) $this->t('Revoked @when', ['@when' => $this->date($token['revoked_at'])]),
        'expired' => (string) $this->t('Expired'),
        default => (string) $this->t('Working'),
      };
      $row[] = $token['status'] === 'active'
        ? ['data' => ['#type' => 'link', '#title' => $this->t('Revoke'), '#url' => Url::fromRoute('bible_admin.api_token_revoke', ['token_id' => $token['id']])]]
        : '';
      $rows[] = $row;
    }
    $header = [$this->t('Name'), $this->t('Starts with')];
    if ($everyone) {
      $header[] = $this->t('Made by');
    }
    array_push($header, $this->t('Made'), $this->t('Stops working'), $this->t('Last used'), $this->t('Status'), $this->t('Operations'));
    $build['tokens'] = [
      '#type' => 'table',
      '#caption' => $everyone ? $this->t('Everyone’s tokens') : $this->t('Your tokens'),
      '#header' => $header,
      '#rows' => $rows,
      '#empty' => $this->t('There are no tokens yet.'),
    ];
    return $build;
  }

  public function forms(): array {
    $build = [
      '#cache' => ['max-age' => 0],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('PDF forms that other applications fill in through the external API (with an API token). An application fetches the PDF, sends in the data, and can fetch the filled-in form back. A PDF with its own form fields lists them, and only those fields are taken; a PDF without fields takes any field names, and its filled-in copy gets a page listing the data. A form marked <em>public</em> can also be sent in by anyone from its PDF’s own Submit button, with no token, from a copy downloaded from the site (Edit gives the addresses for the button and for downloading).'),
      ],
      'submissions' => [
        '#type' => 'link',
        '#title' => $this->t('See the forms sent in'),
        '#url' => Url::fromRoute('bible_admin.api_submissions'),
        '#attributes' => ['class' => ['button']],
      ],
    ];
    try {
      $forms = $this->manager->listApiForms();
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $rows = [];
    foreach ($forms as $form) {
      $rows[] = [
        ['data' => ['name' => EditLink::title((string) $form['title'], Url::fromRoute('bible_admin.api_form_edit', ['api_form_id' => $form['id']])) + ['#prefix' => '<strong>', '#suffix' => '</strong>'], 'id' => ['#type' => 'html_tag', '#tag' => 'code', '#value' => Html::escape((string) $form['id']), '#prefix' => '<br>']]],
        $this->formatPlural($form['page_count'], '1 page', '@count pages'),
        count($form['fields']) ? implode(', ', array_map(fn ($field) => $field['name'], $form['fields'])) : (string) $this->t('None (any names taken)'),
        $form['is_accepting'] ? (string) $this->t('Yes') : (string) $this->t('No'),
        ['data' => ['#plain_text' => !$form['is_public'] ? (string) $this->t('No') : (!empty($form['group_ids'])
          ? (string) $this->t('Yes, for @groups', ['@groups' => implode(', ', $form['groups'] ?: [(string) $this->t('(a deleted group)')])])
          : (string) $this->t('Yes'))]],
        ['data' => ['#type' => 'link', '#title' => (string) $form['submission_count'], '#url' => Url::fromRoute('bible_admin.api_submissions', [], ['query' => ['form' => $form['id']]])]],
        $this->date($form['updated_at']),
        ['data' => ['#type' => 'operations', '#links' => ($form['is_public'] && $form['is_accepting'] && count($form['fields']) ? [
          // The public download stamps each copy with its own hidden id, so a copy from it can be sent in with the
          // PDF's Submit button. The template itself has no id, and forms sent from it are refused.
          'fill' => ['title' => $this->t('Download a copy to fill in'), 'url' => Url::fromUri($form['public_download_url'])],
        ] : []) + [
          'download' => ['title' => $this->t('Download the template (its Submit button will not work)'), 'url' => Url::fromRoute('bible_admin.api_form_template', ['api_form_id' => $form['id']])],
          'upload_filled' => ['title' => $this->t('Upload a filled-in form'), 'url' => Url::fromRoute('bible_admin.api_form_upload_filled', ['api_form_id' => $form['id']])],
          'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.api_form_edit', ['api_form_id' => $form['id']])],
          'delete' => ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.api_form_delete', ['api_form_id' => $form['id']])],
        ]]],
      ];
    }
    $build['forms'] = [
      '#type' => 'table',
      '#caption' => $this->t('Form templates'),
      '#header' => [$this->t('Form'), $this->t('Pages'), $this->t('Fields'), $this->t('Taking forms'), $this->t('Public Submit button'), $this->t('Sent in'), $this->t('Changed'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('There are no form templates yet. Use Upload a form template.'),
    ];
    // Only while Planning Center is set up (its token saved; the owner's rule, 2026-12-19).
    if (PlanningCenterAccess::isSetUp()) {
      $build['planning_center'] = $this->planningCenterForms();
    }
    return $build;
  }

  /**
   * The church's Planning Center People forms, each offered or not on the members' My forms page
   * (planning_center_forms.py). The forms are made and changed in Planning Center; members' answers go straight there.
   */
  private function planningCenterForms(): array {
    $section = [
      'heading' => ['#type' => 'html_tag', '#tag' => 'h2', '#value' => $this->t('Planning Center forms')],
      'intro' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('The People forms made in Planning Center. Offer one to let members whose account is connected to Planning Center fill it in on <em>My forms</em> on the site; their answers go straight to Planning Center, which sends its own notifications and runs the form’s workflows, as when the form is filled in on Church Center. The site keeps only when each member sent which form, not the answers; those are read back from Planning Center.'),
      ],
    ];
    $section['sent'] = [
      '#type' => 'link',
      '#title' => $this->t('See the Planning Center forms sent in'),
      '#url' => Url::fromRoute('bible_admin.planning_center_sends'),
      '#attributes' => ['class' => ['button']],
    ];
    try {
      $list = $this->manager->listPlanningCenterForms();
    }
    catch (BibleManagerException $exception) {
      $section['problem'] = ['#type' => 'html_tag', '#tag' => 'p', '#value' => $this->t('Planning Center’s forms could not be read: @reason', ['@reason' => $exception->getMessage()])];
      return $section;
    }
    $rows = [];
    foreach ($list['forms'] as $form) {
      $offered = (string) $this->t('No');
      if ($form['is_offered']) {
        $offered = !empty($form['group_ids'])
          ? (string) $this->t('Yes, for @groups', ['@groups' => implode(', ', $form['groups'] ?: [(string) $this->t('(a deleted group)')])])
          : (string) $this->t('Yes, to every member');
      }
      $rows[] = [
        ['data' => [
          'name' => EditLink::title((string) $form['name'], Url::fromRoute('bible_admin.planning_center_form_edit', ['planning_center_form_id' => $form['id']])) + ['#prefix' => '<strong>', '#suffix' => '</strong>'],
          'description' => ['#markup' => $form['description'] !== '' ? '<br>' . Html::escape(mb_strimwidth($form['description'], 0, 160, '…')) : ''],
        ]],
        ['data' => ['#plain_text' => $offered]],
        ['data' => ['#type' => 'operations', '#links' => [
          'edit' => ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.planning_center_form_edit', ['planning_center_form_id' => $form['id']])],
        ]]],
      ];
    }
    $section['forms'] = [
      '#type' => 'table',
      '#header' => [$this->t('Form'), $this->t('On My forms'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('Planning Center has no forms in use.'),
    ];
    return $section;
  }

  /**
   * The Planning Center forms members sent from My forms, like the forms sent in: View (the answers read back from
   * Planning Center) and Delete (the site's record only). No editing: the answers live in Planning Center.
   */
  public function planningCenterSends(Request $request): array {
    $formId = (string) $request->query->get('form', '');
    $page = max(1, (int) $request->query->get('page', 1));
    $build = ['#cache' => ['max-age' => 0]];
    try {
      $answer = $this->manager->listPlanningCenterSends($formId === '' ? NULL : $formId, $page);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }
    $build['intro'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('Planning Center forms that members filled in on <em>My forms</em>. Their answers are in Planning Center; View reads them from there. Delete removes only this site’s record; the submission stays in Planning Center.'),
    ];
    $options = '<option value="">' . Html::escape((string) $this->t('All forms')) . '</option>';
    foreach ($answer['forms'] as $form) {
      $options .= '<option value="' . Html::escape($form['id']) . '"' . ($form['id'] === $formId ? ' selected' : '') . '>' . Html::escape($form['title']) . '</option>';
    }
    $build['filter'] = [
      '#type' => 'inline_template',
      '#template' => '<form method="get" class="form--inline clearfix"><div class="form-item"><label for="planning-center-sends-form">{{ label }}</label> <select id="planning-center-sends-form" name="form" class="form-select">{{ options }}</select></div> <input type="submit" class="button" value="{{ show }}"></form>',
      '#context' => ['label' => $this->t('Form'), 'options' => Markup::create($options), 'show' => $this->t('Show')],
    ];
    $rows = [];
    foreach ($answer['sends'] as $send) {
      $rows[] = [
        (string) $send['id'],
        ['data' => ['#plain_text' => $send['form_title']]],
        $this->date($send['submitted_at']),
        ['data' => ['#plain_text' => $send['submitted_by']]],
        ['data' => ['#type' => 'operations', '#links' => [
          'view' => ['title' => $this->t('View'), 'url' => Url::fromRoute('bible_admin.planning_center_send', ['send_id' => $send['id']])],
          'delete' => ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.planning_center_send_delete', ['send_id' => $send['id']])],
        ]]],
      ];
    }
    $build['count'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural((int) $answer['total'], '1 form sent in.', '@count forms sent in.'),
    ];
    $build['sends'] = [
      '#type' => 'table',
      '#header' => [$this->t('Number'), $this->t('Form'), $this->t('Sent in'), $this->t('Sent by'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('No Planning Center forms have been sent in from the site yet.'),
    ];
    $pages = (int) ceil($answer['total'] / max(1, $answer['per_page']));
    if ($pages > 1) {
      $links = [];
      foreach (['previous' => $page - 1, 'next' => $page + 1] as $key => $target) {
        if ($target >= 1 && $target <= $pages) {
          $query = ['page' => $target] + ($formId === '' ? [] : ['form' => $formId]);
          $links[$key] = [
            'title' => $key === 'previous' ? $this->t('‹ Newer') : $this->t('Older ›'),
            'url' => Url::fromRoute('bible_admin.planning_center_sends', [], ['query' => $query]),
          ];
        }
      }
      $build['pages'] = [
        '#theme' => 'links',
        '#links' => $links,
        '#heading' => ['text' => $this->t('Page @page of @pages', ['@page' => $page, '@pages' => $pages]), 'level' => 'p'],
        '#attributes' => ['class' => ['inline']],
      ];
    }
    $build['back'] = ['#type' => 'link', '#title' => $this->t('Back to Forms'), '#url' => Url::fromRoute('bible_admin.api_forms'), '#attributes' => ['class' => ['button']]];
    return $build;
  }

  public function planningCenterSend(string $send_id): array {
    try {
      $send = $this->manager->getPlanningCenterSend((int) $send_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['#cache' => ['max-age' => 0], 'back' => ['#type' => 'link', '#title' => $this->t('Back to the Planning Center forms sent in'), '#url' => Url::fromRoute('bible_admin.planning_center_sends'), '#attributes' => ['class' => ['button']]]];
    }
    $rows = [];
    foreach ($send['values'] as $value) {
      $rows[] = [
        ['data' => ['#plain_text' => $value['name']]],
        ['data' => ['#markup' => nl2br(Html::escape($value['value']), FALSE)]],
      ];
    }
    return [
      '#cache' => ['max-age' => 0],
      'details' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('<strong>@form</strong>, number @id, sent in @when by @who from <em>My forms</em>.', [
          '@form' => $send['form_title'],
          '@id' => $send['id'],
          '@when' => $this->date($send['submitted_at']),
          '@who' => $send['submitted_by'],
        ]),
      ],
      'problem' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Its answers could not be read from Planning Center: @reason', ['@reason' => $send['answers_problem']]),
        '#access' => $send['answers_problem'] !== '',
      ],
      'data' => [
        '#type' => 'table',
        '#header' => [$this->t('Question'), $this->t('Answer')],
        '#rows' => $rows,
        '#empty' => $this->t('No answers.'),
        '#access' => $send['answers_problem'] === '',
      ],
      'actions' => [
        '#type' => 'actions',
        'delete' => ['#type' => 'link', '#title' => $this->t('Delete'), '#url' => Url::fromRoute('bible_admin.planning_center_send_delete', ['send_id' => $send['id']]), '#attributes' => ['class' => ['button']]],
        'back' => ['#type' => 'link', '#title' => $this->t('Back to the Planning Center forms sent in'), '#url' => Url::fromRoute('bible_admin.planning_center_sends', [], ['query' => ['form' => $send['form_id']]]), '#attributes' => ['class' => ['button']]],
      ],
    ];
  }

  public function template(string $api_form_id): BinaryFileResponse {
    try {
      $path = $this->manager->apiFormTemplatePath($api_form_id);
    }
    catch (BibleManagerException) {
      throw new NotFoundHttpException();
    }
    if (!preg_match('/\.pdf$/', $path) || !is_file($path)) {
      throw new NotFoundHttpException();
    }
    $response = new BinaryFileResponse($path, 200, [
      'Content-Type' => 'application/pdf',
      'Cache-Control' => 'private, no-store',
      'X-Content-Type-Options' => 'nosniff',
    ], FALSE);
    $response->setContentDisposition('attachment', $api_form_id . '.pdf');
    return $response;
  }

  public function submissions(Request $request): array {
    $formId = (string) $request->query->get('form', '');
    $page = max(1, (int) $request->query->get('page', 1));
    $build = ['#cache' => ['max-age' => 0]];
    try {
      $forms = $this->manager->listApiForms();
      $answer = $this->manager->listApiSubmissions($formId === '' ? NULL : $formId, $page);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $build;
    }

    // A form to keep one template's (a GET, so the address can be kept and the pages linked). Every part of the
    // options is escaped above, so it is passed as markup.
    $options = '<option value="">' . Html::escape((string) $this->t('All forms')) . '</option>';
    foreach ($forms as $form) {
      $options .= '<option value="' . Html::escape($form['id']) . '"' . ($form['id'] === $formId ? ' selected' : '') . '>' . Html::escape($form['title']) . '</option>';
    }
    $build['filter'] = [
      '#type' => 'inline_template',
      '#template' => '<form method="get" class="form--inline clearfix"><div class="form-item"><label for="api-submissions-form">{{ label }}</label> <select id="api-submissions-form" name="form" class="form-select">{{ options }}</select></div> <input type="submit" class="button" value="{{ show }}"></form>',
      '#context' => ['label' => $this->t('Form'), 'options' => Markup::create($options), 'show' => $this->t('Show')],
    ];

    $rows = [];
    foreach ($answer['submissions'] as $submission) {
      $rows[] = [
        (string) $submission['id'],
        ['data' => ['#plain_text' => $submission['form_title']]],
        $this->date($submission['submitted_at']),
        ['data' => ['#plain_text' => $submission['submitted_by']]],
        ['data' => ['#type' => 'operations', '#links' => [
          'view' => ['title' => $this->t('View'), 'url' => Url::fromRoute('bible_admin.api_submission', ['submission_id' => $submission['id']])],
          'view_pdf' => ['title' => $this->t('View PDF'), 'url' => Url::fromRoute('bible_admin.api_submission_pdf', ['submission_id' => $submission['id']], ['query' => ['view' => 1], 'attributes' => ['target' => '_blank', 'rel' => 'noopener noreferrer']])],
          'pdf' => ['title' => $this->t('Download the filled-in PDF'), 'url' => Url::fromRoute('bible_admin.api_submission_pdf', ['submission_id' => $submission['id']])],
          'delete' => ['title' => $this->t('Delete'), 'url' => Url::fromRoute('bible_admin.api_submission_delete', ['submission_id' => $submission['id']])],
        ]]],
      ];
    }
    $build['count'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->formatPlural((int) $answer['total'], '1 form sent in.', '@count forms sent in.'),
    ];
    $build['submissions'] = [
      '#type' => 'table',
      '#header' => [$this->t('Number'), $this->t('Form'), $this->t('Sent in'), $this->t('Sent by'), $this->t('Operations')],
      '#rows' => $rows,
      '#empty' => $this->t('No forms have been sent in yet.'),
    ];
    $pages = (int) ceil($answer['total'] / max(1, $answer['per_page']));
    if ($pages > 1) {
      $links = [];
      foreach (['previous' => $page - 1, 'next' => $page + 1] as $key => $target) {
        if ($target >= 1 && $target <= $pages) {
          $query = ['page' => $target] + ($formId === '' ? [] : ['form' => $formId]);
          $links[$key] = [
            'title' => $key === 'previous' ? $this->t('‹ Newer') : $this->t('Older ›'),
            'url' => Url::fromRoute('bible_admin.api_submissions', [], ['query' => $query]),
          ];
        }
      }
      $build['pages'] = [
        '#theme' => 'links',
        '#links' => $links,
        '#heading' => ['text' => $this->t('Page @page of @pages', ['@page' => $page, '@pages' => $pages]), 'level' => 'p'],
        '#attributes' => ['class' => ['inline']],
      ];
    }
    return $build;
  }

  public function submission(string $submission_id): array {
    try {
      $submission = $this->manager->getApiSubmission((int) $submission_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['#cache' => ['max-age' => 0], 'back' => ['#type' => 'link', '#title' => $this->t('Back to the forms sent in'), '#url' => Url::fromRoute('bible_admin.api_submissions')]];
    }
    $rows = [];
    foreach ($submission['data'] as $name => $value) {
      $shown = is_bool($value) ? ($value ? (string) $this->t('Yes (ticked)') : (string) $this->t('No')) : (string) $value;
      $rows[] = [
        ['data' => ['#plain_text' => (string) $name]],
        ['data' => ['#markup' => nl2br(Html::escape($shown), FALSE)]],
      ];
    }
    return [
      '#cache' => ['max-age' => 0],
      'details' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('<strong>@form</strong>, number @id, sent in @when through the API token of @who.', [
          '@form' => $submission['form_title'],
          '@id' => $submission['id'],
          '@when' => $this->date($submission['submitted_at']),
          '@who' => $submission['submitted_by'],
        ]),
      ],
      // A form sent in again from its filled-in PDF replaces this one (public_forms.py; 2026-12-17).
      'updated' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Updated @when: sent in again by @who in place of the earlier answers.', [
          '@when' => $submission['updated_at'] ? $this->date($submission['updated_at']) : '',
          '@who' => $submission['updated_by'] ?? '',
        ]),
        '#access' => !empty($submission['updated_at']),
      ],
      // How its answers went on to the Planning Center form chosen on the form's Edit page.
      'planning_center' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->planningCenterLine($submission),
        '#access' => PlanningCenterAccess::isSetUp() && ($submission['planning_center_state'] ?? '') !== '',
      ],
      'data' => [
        '#type' => 'table',
        '#header' => [$this->t('Field'), $this->t('Value')],
        '#rows' => $rows,
      ],
      'actions' => [
        '#type' => 'actions',
        // View PDF opens the filled-in form in a new tab, in the browser's own viewer (the owner's request, 2026-12-18).
        'view' => ['#type' => 'link', '#title' => $this->t('View PDF'), '#url' => Url::fromRoute('bible_admin.api_submission_pdf', ['submission_id' => $submission['id']], ['query' => ['view' => 1]]), '#attributes' => ['class' => ['button', 'button--primary'], 'target' => '_blank', 'rel' => 'noopener noreferrer']],
        'pdf' => ['#type' => 'link', '#title' => $this->t('Download the filled-in PDF'), '#url' => Url::fromRoute('bible_admin.api_submission_pdf', ['submission_id' => $submission['id']]), '#attributes' => ['class' => ['button']]],
        'delete' => ['#type' => 'link', '#title' => $this->t('Delete'), '#url' => Url::fromRoute('bible_admin.api_submission_delete', ['submission_id' => $submission['id']]), '#attributes' => ['class' => ['button']]],
        'back' => ['#type' => 'link', '#title' => $this->t('Back to the forms sent in'), '#url' => Url::fromRoute('bible_admin.api_submissions', [], ['query' => ['form' => $submission['form_id']]]), '#attributes' => ['class' => ['button']]],
      ],
    ];
  }

  public function submissionPdf(string $submission_id, Request $request): Response {
    try {
      [$content, $fileName] = $this->manager->apiSubmissionPdf((int) $submission_id);
    }
    catch (BibleManagerException) {
      throw new NotFoundHttpException();
    }
    return new Response($content, 200, [
      'Content-Type' => 'application/pdf',
      // ?view=1 shows it in the browser (View PDF); otherwise it is downloaded.
      'Content-Disposition' => ($request->query->get('view') ? 'inline' : 'attachment') . '; filename="' . preg_replace('/[^a-z0-9.-]/', '', $fileName) . '"',
      'Cache-Control' => 'private, no-store',
      'X-Content-Type-Options' => 'nosniff',
    ]);
  }

  /**
   * Whether a form sent in reached Planning Center, when, or why not.
   */
  private function planningCenterLine(array $submission): string {
    $when = !empty($submission['planning_center_at']) ? $this->date($submission['planning_center_at']) : '';
    $line = match ($submission['planning_center_state'] ?? '') {
      'sent' => $this->t('Planning Center: sent @when.', ['@when' => $when]),
      'not_sent' => $this->t('Planning Center: not sent. @why', ['@why' => $submission['planning_center_note'] ?? '']),
      default => $this->t('Planning Center: not finished yet.'),
    };
    if (($submission['planning_center_state'] ?? '') === 'sent' && !empty($submission['updated_at'])) {
      return $line . ' ' . $this->t('It has the first answers; the update was not sent.');
    }
    return (string) $line;
  }

  private function date(?string $iso): string {
    $time = $iso ? strtotime($iso) : FALSE;
    return $time === FALSE ? '' : $this->dateFormatter->format($time, 'short');
  }

}
