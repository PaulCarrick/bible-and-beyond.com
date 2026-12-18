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
 * Add a site account to groups (added 2026-12-03 at the owner's request): the link in the email about a new account
 * (new_account_emails.py) opens it, and it is "Add to groups" in the account's Operations on Site users. It lists
 * the groups this user may manage (their own, or all with "administer groups"), the ones the account is in already
 * shown and not offered again. Members never choose a group themselves.
 */
class SiteUserGroupsForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user_groups';
  }

  /**
   * " (team)" after a team's name (teams are groups with positions, 2026-12-18), so the two can be told apart.
   */
  private function teamMark(array $group): string {
    return ($group['kind'] ?? 'group') === 'team' ? ' ' . $this->t('(team)') : '';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $user_id = NULL): array {
    try {
      $user = $this->manager->getSiteUser((int) $user_id);
      $groups = $this->manager->listGroups();
      $in = $this->manager->siteUserGroupIds((int) $user_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return $form;
    }
    $form_state->set('user_id', (int) $user_id);
    $name = trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? '')) ?: (string) $this->t('This account');
    $username = ($user['username'] ?? '') !== '' ? ' (' . $user['username'] . ')' : '';
    $form['who'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $this->t('<strong>@name@username</strong>, @login. They get each group\'s messages the way they chose on My account, once their email address or phone is confirmed.', [
        '@name' => $name,
        '@username' => $username,
        '@login' => $user['email'] !== '' ? $user['email'] : ($user['phone'] ?? ''),
      ]),
    ];
    $already = [];
    $options = [];
    foreach ($groups as $group) {
      if (in_array((int) $group['id'], $in, TRUE)) {
        $already[] = $group['name'] . $this->teamMark($group);
      }
      else {
        $options[(int) $group['id']] = $group['name'] . $this->teamMark($group);
      }
    }
    if ($already) {
      $form['already'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Already in: @groups.', ['@groups' => implode(', ', $already)]),
      ];
    }
    if (!$options) {
      $form['none'] = [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $groups ? $this->t('They are in every group you lead.') : $this->t('You do not lead any groups yet.'),
      ];
      return $form;
    }
    $form['group_ids'] = [
      '#type' => 'checkboxes',
      '#title' => $this->t('Add them to'),
      '#options' => $options,
      '#required' => TRUE,
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $this->t('Add to the groups'), '#button_type' => 'primary'];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $userId = (int) $form_state->get('user_id');
    $added = [];
    foreach (array_filter((array) $form_state->getValue('group_ids')) as $groupId) {
      try {
        if ($this->manager->addGroupAccounts((int) $groupId, [$userId])) {
          $added[] = $form['group_ids']['#options'][$groupId];
        }
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
      }
    }
    if ($added) {
      $this->messenger()->addStatus($this->t('Added to @groups.', ['@groups' => implode(', ', $added)]));
    }
    $back = Url::fromRoute('bible_admin.site_users');
    $form_state->setRedirectUrl($back->access() ? $back : Url::fromRoute('bible_admin.groups'));
  }

}
