<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PersonPicture;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Find in Planning Center (Site users; added 2026-12-05 at the owner's request): the lookup of Import from Planning
 * Center, only shown. Everyone in Planning Center People with the full name typed, else everyone with its last
 * name, with their email address and phone and whether they have an account on the site. Nothing is imported or
 * saved, and nothing is kept once the page is left.
 */
class SiteUserFindForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_find';
  }

  public function buildForm(array $form, FormStateInterface $form_state): array {
    $form['#cache'] = ['max-age' => 0];
    $form['intro'] = [
      '#markup' => '<p>' . $this->t('Type a full name to see who Planning Center People has by that name, with their email address and phone; when no one has it, everyone with that last name is shown. A single word shows everyone whose first or last name it is. Nothing is imported: use Import from Planning Center for that.') . '</p>',
    ];
    $form['full_name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Full name, or a first or last name'),
      '#required' => TRUE,
      '#maxlength' => 200,
      '#attributes' => ['autocomplete' => 'off'],
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $this->t('Find'),
      '#button_type' => 'primary',
    ];
    $form['actions']['back'] = [
      '#type' => 'link',
      '#title' => $this->t('Back to the site users'),
      '#url' => Url::fromRoute('bible_admin.site_users'),
      '#attributes' => ['class' => ['button']],
    ];

    $found = $form_state->get('found');
    if ($found) {
      $label = (string) $form_state->get('searched');
      $people = $found['people'] ?? [];
      $last = $people[0]['last_name'] ?? '';
      $rows = [];
      // The picture of the site account each one has, at the start of its row, and the name linked to it
      // (2026-12-21); the outline when there is no account.
      $pictures = PersonPicture::load($this->manager, array_column($people, 'existing_user_id'));
      PersonPicture::attach($form);
      foreach ($people as $each) {
        $personId = (string) ($each['id'] ?? '');
        $connectedTo = (string) ($each['existing_connected_to'] ?? '');
        // Account on this site says whether there is one and whether it is connected; its Edit and Connect are in
        // the operations pull-down, as on the other admin pages (the owner's request, 2026-12-05).
        $links = [];
        if (empty($each['existing_user_id'])) {
          $account = $this->t('No');
        }
        else {
          $userId = (int) $each['existing_user_id'];
          $links['edit'] = ['title' => $this->t('Edit'), 'url' => Url::fromRoute('bible_admin.site_user_edit', ['user_id' => $userId])];
          if ($connectedTo !== '' && $connectedTo === $personId) {
            $account = $this->t('Yes, connected');
          }
          elseif ($connectedTo !== '') {
            $account = $this->t('Yes, connected to another person');
          }
          else {
            $account = $this->t('Yes, not connected');
            if (ctype_digit($personId)) {
              $links['connect'] = [
                'title' => $this->t('Connect'),
                'url' => Url::fromRoute('bible_admin.site_user_planning_center_connect', ['user_id' => $userId, 'person_id' => $personId]),
              ];
            }
          }
        }
        $personName = trim(($each['first_name'] ?? '') . ' ' . ($each['last_name'] ?? '')) ?: (string) ($each['name'] ?? '');
        $existing = !empty($each['existing_user_id']) ? (int) $each['existing_user_id'] : NULL;
        $rows[] = [
          PersonPicture::cell($pictures, $existing, $personName),
          ['data' => $existing && $personName !== '' ? PersonPicture::nameLink($existing, $personName) : ['#plain_text' => $personName]],
          ['data' => ['#plain_text' => ($each['email'] ?? '') ?: '—']],
          ['data' => ['#plain_text' => ($each['phone'] ?? '') ?: '—']],
          (string) (int) ($each['matches'] ?? 1),
          ['data' => ['#plain_text' => $personId ?: '—']],
          ['data' => ['#plain_text' => (string) $account]],
          ['data' => $links ? ['#type' => 'operations', '#links' => $links] : ['#plain_text' => '']],
        ];
      }
      $form['results'] = [
        '#type' => 'table',
        '#caption' => !empty($found['one_name'])
          ? ((int) ($found['total'] ?? 0) > count($people)
            ? $this->t('@total people in Planning Center People have the first or last name “@name”; the first @count are shown. Type a full name to narrow it.', ['@total' => (int) $found['total'], '@count' => count($people), '@name' => $label])
            : $this->formatPlural(count($people), 'One person in Planning Center People has the first or last name “@name”.', '@count people in Planning Center People have the first or last name “@name”.', ['@name' => $label]))
          : (!empty($found['exact'])
          ? $this->formatPlural(count($people), 'One person in Planning Center People is named “@name”.', '@count people in Planning Center People are named “@name”.', ['@name' => $label])
          : $this->formatPlural(count($people), 'No one is named “@name”; one person has the last name @last.', 'No one is named “@name”; @count people have the last name @last.', ['@name' => $label, '@last' => $last])),
        '#header' => [PersonPicture::header(), $this->t('Name'), $this->t('Email'), $this->t('Phone'), $this->t('Records'), $this->t('Planning Center ID'), $this->t('Account on this site'), $this->t('Operations')],
        '#rows' => $rows,
        '#weight' => 50,
      ];
      $form['records_note'] = [
        '#markup' => '<p>' . $this->t('Records: how many Planning Center records say the same (the same names, email address and phone). Planning Center ID: the number in the person\'s address in Planning Center People (…/people/AC<em>number</em>). <em>Connect</em> (under Operations) links the site account with this person\'s email address or phone to them, so it can import its Planning Center schedule on My schedule (and log in with Planning Center once that is set up).') . '</p>',
        '#weight' => 51,
      ];
    }
    return $form;
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if (preg_match('/[\x00-\x1f\x7f]/', (string) $form_state->getValue('full_name'))) {
      $form_state->setErrorByName('full_name', $this->t('This must be one line of plain text.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $name = trim((string) $form_state->getValue('full_name'));
    $form_state->set('found', NULL);
    try {
      $form_state->set('found', $this->manager->findPlanningCenterPeople($name));
      $form_state->set('searched', preg_replace('/\s+/', ' ', $name));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    // Shown once: a rebuilt form is otherwise kept in Drupal's form cache for hours, with these people's details.
    $form_state->disableCache();
    $form_state->setRebuild();
  }

}
