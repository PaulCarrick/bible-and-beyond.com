<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\PersonPicture;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\PlanningCenterAccess;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\TempStore\PrivateTempStoreFactory;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Adds an account to the main site, or changes one (its visitors' accounts, not Drupal users).
 *
 * The Python tool checks everything again (the address, the password rules, a clash with another
 * account); the checks here only give quicker messages.
 */
class SiteUserForm extends FormBase {

  /**
   * The same limits as setting up an account on the site (accounts.py).
   */
  private const PASSWORD_MINIMUM = 8;

  private const PASSWORD_MAXIMUM = 128;

  private const NAME_MAXIMUM = 100;

  private const PHONE_MAXIMUM = 40;

  public function __construct(
    protected BibleManager $manager,
    protected DateFormatterInterface $dateFormatter,
    protected PrivateTempStoreFactory $tempStore,
  ) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'), $container->get('date.formatter'), $container->get('tempstore.private'));
  }

  public function getFormId(): string {
    return 'bible_admin_site_user';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?int $user_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    // Shows the "Confirm password" box from the start (the admin theme hides it until the first box is typed in).
    $form['#attributes']['class'][] = 'site-user-form';
    $form['#attached']['library'][] = 'bible_admin/site_user_form';
    $user = NULL;
    if ($user_id !== NULL) {
      try {
        $user = $this->manager->getSiteUser((int) $user_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        $form['back'] = ['#type' => 'link', '#title' => $this->t('Back to the site users'), '#url' => Url::fromRoute('bible_admin.site_users')];
        return $form;
      }
      $form_state->set('user_id', (int) $user['id']);
      // The account's picture at the top (PersonPicture::portrait; not editable here).
      $form['picture'] = PersonPicture::portrait($this->manager, (int) $user['id'], trim(($user['first_name'] ?? '') . ' ' . ($user['last_name'] ?? '')));

      $facts = [$this->t('Set up: @date', ['@date' => $this->formatDate($user['created_at'])])];
      // When the person was added to Planning Center (2026-12-22, the owner's request): connected accounts only.
      if (PlanningCenterAccess::isSetUp() && !empty($user['planning_center']) && !empty($user['planning_center_created_at'])) {
        $facts[] = $this->t('Planning Center Setup Date: @date', ['@date' => $this->formatDate($user['planning_center_created_at'])]);
      }
      array_push(
        $facts,
        $user['last_login_at'] ? $this->t('Last login: @date', ['@date' => $this->formatDate($user['last_login_at'])]) : $this->t('Never logged in'),
        $this->formatPlural((int) $user['note_count'], 'One note', '@count notes'),
        $this->formatPlural((int) $user['subscription_count'], 'One daily devotional email', '@count daily devotional emails'),
      );
      if (!empty($user['shares_login'])) {
        $facts[] = $this->t('Shares its email address or phone with another account, so it logs in with its username, @username.', ['@username' => $user['username']]);
      }
      elseif ($user['email'] === '' && empty($user['login_phone'])) {
        $facts[] = $this->t('Logs in with its username only, @username. Forgot password cannot reach it: set its password here, or add an email address or cell phone.', ['@username' => $user['username']]);
      }
      $form['facts'] = ['#theme' => 'item_list', '#items' => $facts];
    }

    $form['email'] = [
      '#type' => 'email',
      '#title' => $this->t('Email address'),
      '#default_value' => $user['email'] ?? '',
      '#maxlength' => 254,
      '#description' => $this->t('The visitor logs in with it. It is kept in lower case. It may be left empty when a cell phone number is given below: the account then logs in with that number and is never emailed (no devotional or prayer list emails, no reply emails). It may also be left empty when there is a username. Two people may share an address or phone: the second logs in with a username.'),
    ];
    $form['first_name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('First name'),
      '#default_value' => $user['first_name'] ?? '',
      '#maxlength' => self::NAME_MAXIMUM,
    ];
    $form['last_name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Last name'),
      '#default_value' => $user['last_name'] ?? '',
      '#maxlength' => self::NAME_MAXIMUM,
      '#description' => $this->t('Visitors give their names when they set up an account; accounts set up before the names were asked for have none. Here they may be left empty.'),
    ];
    // The optional username the member may log in with (added 2026-12-01; they choose it on My account or, since
    // 2026-12-03, when signing up; on Add too since then).
    $form['username'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Username'),
      '#default_value' => $user['username'] ?? '',
      '#maxlength' => 30,
      '#description' => $this->t('Optional: the member may log in with it instead of their email address or phone number (members can choose their own when signing up or on My account). 3 to 30 letters, digits, dots, hyphens or underscores, with at least one letter. Empty for none, unless the account has no email address or phone, or shares them with another account: it then logs in with its username (when adding someone who shares them, one such as TomTredwell is made from the name if this is empty).'),
    ];
    $form['phone'] = [
      '#type' => 'tel',
      '#title' => $this->t('Phone'),
      '#default_value' => $user['phone'] ?? '',
      '#maxlength' => self::PHONE_MAXIMUM,
      '#description' => $this->t('Optional when there is an email address or a username; needed without them (a US or Canadian cell number, which the account then logs in with). A US number is kept as +1 (555) 123-4567. Changing it turns off this member\'s text messages unless Texts on is ticked below.'),
    ];
    // Texts (sms_opt_in, with Send via SMS; added 2026-11-22 at the owner's request). The member's own consent is
    // needed: the box says so, and turning it on sends the welcome text that tells them how to stop.
    $stopped = !empty($user['sms_stopped']) && empty($user['sms_opt_in']);
    $form['texts'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Texts on (they agreed to get text messages)'),
      '#default_value' => $user['sms_opt_in'] ?? FALSE,
      '#description' => $this->t('Sends this member their notices by text (as Send via SMS on their My account page does). Tick it only when they have told you they want texts: carriers require their consent. The phone must be a US or Canadian cell number. Turning it on texts them a welcome message saying how to stop (reply STOP).')
        . ($stopped ? ' ' . $this->t('<strong>They replied STOP to our texts.</strong> Turn them on again only if they asked; their carrier may still block them until they reply START.') : ''),
    ];
    $form['email_verified'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Email address confirmed'),
      '#default_value' => $user['email_verified'] ?? FALSE,
      '#description' => $this->t('The daily devotional emails are only sent to a confirmed address. A visitor confirms it by following the link we email them; tick this only if you know the address is theirs.'),
    ];
    // For an account that logs in with its phone (2026-11-17): like "Email address confirmed", for the number.
    $form['phone_verified'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Phone number confirmed'),
      '#default_value' => $user['phone_verified'] ?? FALSE,
      '#description' => $this->t('For an account that logs in with its phone number (one with no email address). Texts, such as the verse a day and group messages, go only to a confirmed number. A visitor confirms it by typing the code we text them; tick this only if you know the number is theirs.'),
      '#states' => ['visible' => [':input[name="email"]' => ['value' => '']]],
    ];
    if (!empty($user['login_phone']) && ($user['email'] ?? '') !== '') {
      // An account that has both: it logs in either way, so the box shows whatever the address.
      unset($form['phone_verified']['#states']);
    }
    $form['open_ai_queries'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Open AI queries'),
      '#default_value' => $user['open_ai_queries'] ?? FALSE,
      '#description' => $this->t('Lets this visitor ask their own questions of the AI on the FAQ page (when logged in). Off unless turned on here.'),
    ];
    $form['share_faq_questions'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Share my FAQ questions'),
      '#default_value' => $user === NULL || !empty($user['share_faq_questions']),
      '#description' => $this->t('The questions this visitor asks on the FAQ page are listed for everyone under "Questions others have asked" (without their name). On to start; the visitor can change it in Account settings.'),
      '#states' => ['visible' => [':input[name="open_ai_queries"]' => ['checked' => TRUE]]],
    ];
    $form['use_conversations'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Conversations'),
      '#default_value' => $user['use_conversations'] ?? FALSE,
      '#description' => $this->t('Lets this visitor read, write and search the members\' posts on the Conversations page (when logged in). Off unless turned on here.'),
    ];
    $form['use_maps'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Maps: own notes, pins and routes'),
      '#default_value' => $user['use_maps'] ?? FALSE,
      '#description' => $this->t('Lets this visitor add their own notes, pins and routes to the maps (when logged in), and share them with other members who have this ticked. Off unless turned on here.'),
    ];
    $form['share_lists'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Can share lists'),
      '#default_value' => $user['share_lists'] ?? FALSE,
      '#description' => $this->t('Lets this visitor share their lists (My lists) on the Public lists page under Members, where everyone who can use the site sees them. Turning it off hides their shared lists. Off unless turned on here.'),
    ];
    // Every new Conversations post and reply by email (added 2026-11-22 at the owner's request).
    $form['get_conversation_posts'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Get Conversation Posts'),
      '#default_value' => $user['get_conversation_posts'] ?? FALSE,
      '#description' => $this->t('Emails this visitor every new post and every new reply in Conversations (not the Prayer Wall), except their own. Needs a confirmed email address; each email has a link that turns it off. Off unless turned on here.'),
    ];
    $form['see_private_prayers'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Gets private prayer requests'),
      '#default_value' => $user['see_private_prayers'] ?? FALSE,
      '#description' => $this->t('When this visitor gets the weekly prayer list email, it also holds the week\'s private Prayer Wall requests.')
        . (PlanningCenterAccess::isSetUp() ? ' ' . $this->t('It is also needed to see the Prayer Chain\'s requests on the Prayer Wall, but is not enough alone: they must also be on the Prayer Chain in Planning Center, with this account connected to their profile there.') : '')
        . ' ' . $this->t('Off unless turned on here.'),
    ];
    // Login (added 2026-12-03): only administrators see it; the member never does. Unticked, the account cannot
    // log in (it is logged out everywhere), but still gets its emails and texts.
    $form['login'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Login'),
      '#default_value' => $user === NULL || !empty($user['login']),
      '#description' => $this->t('Untick to stop this account logging in: it is logged out everywhere, and it cannot log in or get a password reset link until this is ticked again. Its emails and texts still go and everything in it is kept. The member never sees this setting.'),
    ];
    // An account its owner closed on My account (added 2026-11-17): untick to reopen it.
    if ($user !== NULL) {
      $form['closed'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Account closed'),
        '#default_value' => !empty($user['closed']),
        '#description' => !empty($user['closed'])
          ? $this->t('Closed by its owner on @date (My account > Close my account). It cannot log in and gets no emails or texts; everything in it is kept. Untick to reopen it, or use Delete to remove it with everything in it.', ['@date' => $this->formatDate((string) $user['closed_at'])])
          : $this->t('A closed account cannot log in and gets no emails or texts; everything in it is kept. Members close their own on My account.'),
      ];
    }
    // Two-step login (added 2026-12-01): the member turns it on on My account; untick it when they cannot get the
    // link any more (a lost phone, an address that changed).
    if ($user !== NULL) {
      $form['two_step'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Two-step login'),
        '#default_value' => !empty($user['two_step']),
        '#description' => $this->t('After their password, a link by email or text finishes logging in. Members turn it on themselves on My account; untick it if they can no longer get the link (for example a lost phone). Turning it off also forgets the devices they asked to be remembered.'),
      ];
    }
    // Log in with Planning Center (added 2026-12-05): shown for an account connected to a Planning Center person;
    // untick to disconnect it (the member can connect again on My account). Nothing about Planning Center while its
    // token is not saved (the owner's rule, 2026-12-19); the details below are then typed here like anyone's.
    $hasPlanningCenter = PlanningCenterAccess::isSetUp();
    $connected = $hasPlanningCenter && !empty($user['planning_center']);
    if ($connected) {
      $form['planning_center'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Connected to Planning Center'),
        '#default_value' => TRUE,
        '#description' => $this->t('They can use Log in with Planning Center. Untick to disconnect it, for example if it was connected to the wrong Planning Center person; they can connect again on My account.'),
      ];
    }
    elseif ($user !== NULL && $hasPlanningCenter) {
      // Not connected: shown unticked and read only (the owner's request, 2026-12-05); connect it with Site users,
      // Find in Planning Center, Connect.
      $form['planning_center_status'] = [
        '#type' => 'checkbox',
        '#title' => $this->t('Connected to Planning Center'),
        '#default_value' => FALSE,
        '#disabled' => TRUE,
        '#description' => $this->t('Not connected. To connect it, use Find in Planning Center on Site users and choose Connect.'),
      ];
    }
    // Birthday, anniversary and address (planning_center_details.py; the owner's rule, 2026-12-05: read only when the
    // account is connected, as Planning Center keeps them and the Planning Center sync copies them in; typed here
    // otherwise).
    if ($user !== NULL) {
      $address = is_array($user['address'] ?? NULL) ? $user['address'] : [];
      $form['personal_details'] = [
        '#type' => 'details',
        '#title' => $connected ? $this->t('Birthday, anniversary, address and membership') : $this->t('Birthday, anniversary and address'),
        '#open' => TRUE,
      ];
      if ($connected) {
        $none = $this->t('None in Planning Center');
        $form['personal_details']['from_planning_center'] = [
          '#type' => 'item',
          '#description' => $this->t('From Planning Center, which keeps them; change them there. The Planning Center sync copies them in.'),
        ];
        foreach (['birthday' => $this->t('Birthday'), 'anniversary' => $this->t('Anniversary')] as $name => $label) {
          $form['personal_details'][$name . '_shown'] = [
            '#type' => 'item',
            '#title' => $label,
            '#markup' => ($user[$name] ?? '') !== '' ? $this->formatDay((string) $user[$name]) : $none,
          ];
        }
        $form['personal_details']['address_shown'] = [
          '#type' => 'item',
          '#title' => $this->t('Address'),
          '#plain_text' => ($user['address_line'] ?? '') !== '' ? (string) $user['address_line'] : (string) $none,
        ];
        // Membership in Planning Center (2026-12-16, the owner's request: on Site users only, never on My account).
        $form['personal_details']['membership_shown'] = [
          '#type' => 'item',
          '#title' => $this->t('Membership'),
          '#plain_text' => ($user['membership'] ?? '') !== '' ? (string) $user['membership'] : (string) $none,
        ];
      }
      else {
        $form['personal_details']['birthday'] = [
          '#type' => 'date',
          '#title' => $this->t('Birthday'),
          '#default_value' => (string) ($user['birthday'] ?? ''),
        ];
        $form['personal_details']['anniversary'] = [
          '#type' => 'date',
          '#title' => $this->t('Anniversary'),
          '#default_value' => (string) ($user['anniversary'] ?? ''),
        ];
        $labels = [
          'street_line_1' => $this->t('Street'),
          'street_line_2' => $this->t('Street, second line'),
          'city' => $this->t('City'),
          'state' => $this->t('State'),
          'zip' => $this->t('ZIP code'),
          'country_code' => $this->t('Country (two letters, such as US)'),
        ];
        foreach ($labels as $name => $label) {
          $form['personal_details']['address_' . $name] = [
            '#type' => 'textfield',
            '#title' => $label,
            '#maxlength' => 200,
            '#default_value' => (string) ($address[$name] ?? ''),
          ];
        }
      }
    }
    // The Drupal administrator account this site account belongs to (added 2026-11-26): the administrator's
    // saved verse cards (My cards) are offered on a group's Send a message. Without one chosen, a Drupal account
    // is matched to the site account with the same email address.
    if ($user !== NULL) {
      $administrators = [0 => (string) $this->t('- None: matched by email address -')];
      foreach (\Drupal::entityTypeManager()->getStorage('user')->loadByProperties(['status' => 1]) as $account) {
        if ($account->id()) {
          $administrators[(int) $account->id()] = $account->getDisplayName() . ($account->getEmail() ? ' (' . $account->getEmail() . ')' : '');
        }
      }
      $form['drupal_uid'] = [
        '#type' => 'select',
        '#title' => $this->t('Drupal administrator account'),
        '#options' => $administrators,
        '#default_value' => (int) ($user['drupal_uid'] ?? 0),
        '#description' => $this->t('The admin account of the same person, if they have one. Their saved verse cards (My cards on the site) can then be attached to a group\'s Send a message. With none chosen, an admin account is matched to the site account with the same email address. One site account for each admin account.'),
      ];
    }
    $form['password'] = [
      '#type' => 'password_confirm',
      '#title' => $user === NULL ? $this->t('Password') : $this->t('New password'),
      // The two boxes have their own labels (Password, Confirm password), so the heading above them is only
      // for screen readers.
      '#title_display' => 'invisible',
      '#required' => $user === NULL,
      '#size' => 30,
      '#description' => $user === NULL
        ? $this->t('@min to @max characters. It is not emailed to the visitor, so tell them privately.', ['@min' => self::PASSWORD_MINIMUM, '@max' => self::PASSWORD_MAXIMUM])
        : $this->t('Leave both empty to keep the present password. A new one (@min to @max characters) logs the visitor out on every device.', ['@min' => self::PASSWORD_MINIMUM, '@max' => self::PASSWORD_MAXIMUM]),
    ];

    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = [
      '#type' => 'submit',
      '#value' => $user === NULL ? $this->t('Add the account') : $this->t('Save'),
      '#button_type' => 'primary',
    ];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.site_users'),
      '#attributes' => ['class' => ['button']],
    ];
    if ($user_id === NULL) {
      $this->fillFromPlanningCenter($form, $form_state);
    }
    return $form;
  }

  /**
   * Add a site user opened by Import from Planning Center (?from=planning-center): the person found there fills
   * in the name, email and phone (SiteUserImportForm keeps them in this administrator's private temporary store
   * until the account is added, so the submitted form still knows which Planning Center person it is and connects
   * the account to them). Read once per form build; the messages show only when the page is first opened.
   */
  private function fillFromPlanningCenter(array &$form, FormStateInterface $form_state): void {
    if (!$form_state->has('planning_center')) {
      $person = [];
      if ($this->getRequest()->query->get('from') === 'planning-center') {
        $person = $this->tempStore->get(SiteUserImportForm::STORE)->get('person') ?: [];
      }
      $form_state->set('planning_center', $person);
      if ($person && $this->getRequest()->isMethod('GET')) {
        $this->messenger()->addStatus($this->t('Filled in from Planning Center: @name. Check the details, choose a password, then add the account. "Email address confirmed" is not ticked: tick it only if you know the address is theirs.', [
          '@name' => trim(($person['first_name'] ?? '') . ' ' . ($person['last_name'] ?? '')),
        ]));
        if ((int) ($person['matches'] ?? 1) > 1) {
          $this->messenger()->addWarning($this->t('Planning Center has @count records with this name that say the same; the details are theirs.', ['@count' => (int) $person['matches']]));
        }
        if (($person['email'] ?? '') === '') {
          $this->messenger()->addWarning($this->t('Planning Center has no email address for them, so the account will log in with the phone number, which must be a US or Canadian cell number.'));
        }
      }
    }
    $person = $form_state->get('planning_center');
    foreach (['email', 'first_name', 'last_name', 'phone'] as $field) {
      if (!empty($person[$field])) {
        $form[$field]['#default_value'] = $person[$field];
      }
    }
  }

  public function validateForm(array &$form, FormStateInterface $form_state): void {
    if (trim((string) $form_state->getValue('email')) === '' && trim((string) $form_state->getValue('phone')) === '' && trim((string) $form_state->getValue('username')) === '') {
      $form_state->setErrorByName('email', $this->t('Give an email address, a cell phone number or a username.'));
    }
    foreach (['first_name', 'last_name', 'phone'] as $field) {
      if (preg_match('/[\x00-\x1f\x7f]/', (string) $form_state->getValue($field))) {
        $form_state->setErrorByName($field, $this->t('This must be one line of plain text.'));
      }
    }
    $password = (string) $form_state->getValue('password');
    if ($password === '') {
      return;
    }
    $length = mb_strlen($password);
    if ($length < self::PASSWORD_MINIMUM || $length > self::PASSWORD_MAXIMUM) {
      $form_state->setErrorByName('password', $this->t('The password must be @min to @max characters.', ['@min' => self::PASSWORD_MINIMUM, '@max' => self::PASSWORD_MAXIMUM]));
    }
    if (str_contains($password, "\n") || str_contains($password, "\r")) {
      $form_state->setErrorByName('password', $this->t('The password cannot contain a line break.'));
    }
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $userId = $form_state->get('user_id');
    $email = trim((string) $form_state->getValue('email'));
    $password = (string) $form_state->getValue('password');
    $emailVerified = (bool) $form_state->getValue('email_verified');
    $openAiQueries = (bool) $form_state->getValue('open_ai_queries');
    $useConversations = (bool) $form_state->getValue('use_conversations');
    $seePrivatePrayers = (bool) $form_state->getValue('see_private_prayers');
    $useMaps = (bool) $form_state->getValue('use_maps');
    $shareLists = (bool) $form_state->getValue('share_lists');
    $getConversationPosts = (bool) $form_state->getValue('get_conversation_posts');
    $texts = (bool) $form_state->getValue('texts');
    $profile = [
      'first_name' => trim((string) $form_state->getValue('first_name')),
      'last_name' => trim((string) $form_state->getValue('last_name')),
      'phone' => trim((string) $form_state->getValue('phone')),
    ];
    $profile['username'] = trim((string) $form_state->getValue('username'));
    // Filled in by Import from Planning Center: connect the new account to that person.
    $imported = $form_state->get('planning_center') ?: [];
    if ($userId === NULL && !empty($imported['id'])) {
      $profile['planning_center_person_id'] = (string) $imported['id'];
    }
    try {
      if ($userId === NULL) {
        $user = $this->manager->createSiteUser($email, $password, $emailVerified, $openAiQueries, $useConversations, $seePrivatePrayers, $profile, $useMaps, (bool) $form_state->getValue('phone_verified'), $shareLists, $getConversationPosts, $texts, (bool) $form_state->getValue('login'), (bool) $form_state->getValue('share_faq_questions'));
        $this->messenger()->addStatus($this->t('Added the account @email.', ['@email' => BibleManager::accountLabel($user)]));
        if (!empty($user['shares_login'])) {
          $this->messenger()->addStatus($this->t('Another account has that email address or phone, so this one logs in with the username @username.', ['@username' => $user['username']]));
        }
        if (!empty($profile['planning_center_person_id'])) {
          $this->tempStore->get(SiteUserImportForm::STORE)->delete('person');
          $this->messenger()->addStatus(!empty($user['planning_center_connected'])
            ? $this->t('It is connected to their Planning Center person, so they can use Log in with Planning Center.')
            : $this->t('It could not be connected to their Planning Center person (the Planning Center token is needed for that); they can connect it themselves on My account.'));
          if (!empty($user['planning_center_picture'])) {
            $this->messenger()->addStatus($this->t('Their Planning Center photo is now the account\'s picture.'));
          }
        }
        elseif (($user['planning_center_auto'] ?? '') === 'connected') {
          // Found by its full name and email address in Planning Center (planning_center_auto_connect.py).
          $this->messenger()->addStatus($this->t('It was connected to Planning Center: one person there has this full name and email address.'));
        }
      }
      else {
        if (isset($form['planning_center']) && !$form_state->getValue('planning_center')) {
          $this->manager->disconnectSiteUserFromPlanningCenter((int) $userId);
        }
        $user = $this->manager->updateSiteUser((int) $userId, $email, $password, $emailVerified, $openAiQueries, $useConversations, $seePrivatePrayers, $profile, $useMaps, (bool) $form_state->getValue('closed'), (bool) $form_state->getValue('phone_verified'), $shareLists, $getConversationPosts, $texts, (int) $form_state->getValue('drupal_uid'), (bool) $form_state->getValue('two_step'), (bool) $form_state->getValue('login'), (bool) $form_state->getValue('share_faq_questions'));
        if (isset($form['personal_details']['birthday'])) {
          // Not connected to Planning Center: the birthday, anniversary and address typed here.
          $address = [];
          foreach (['street_line_1', 'street_line_2', 'city', 'state', 'zip', 'country_code'] as $name) {
            $address[$name] = trim((string) $form_state->getValue('address_' . $name));
          }
          $this->manager->saveSiteUserDetails((int) $userId, [
            'birthday' => (string) $form_state->getValue('birthday'),
            'anniversary' => (string) $form_state->getValue('anniversary'),
            'address' => $address,
          ]);
        }
        $this->messenger()->addStatus($password === ''
          ? $this->t('Saved @email.', ['@email' => BibleManager::accountLabel($user)])
          : $this->t('Saved @email with the new password; it has been logged out everywhere.', ['@email' => BibleManager::accountLabel($user)]));
      }
    }
    catch (BibleManagerException $exception) {
      // Stay on the form, with what was typed, so it can be corrected.
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $form_state->setRedirect('bible_admin.site_users');
  }

  /**
   * A calendar day (YYYY-MM-DD) as words, such as May 4, 1961 (read at noon UTC, so no time zone moves it).
   */
  private function formatDay(string $day): string {
    $time = strtotime($day . ' 12:00:00 UTC');
    return $time === FALSE ? $day : $this->dateFormatter->format($time, 'custom', 'F j, Y', 'UTC');
  }

  private function formatDate(string $iso): string {
    $time = strtotime($iso);
    return $time === FALSE ? '' : $this->dateFormatter->format($time, 'short');
  }

}
