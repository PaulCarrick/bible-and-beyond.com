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
 * Asks before hiding or showing a Bible from outside the site (YouVersion, API.Bible) on the public site.
 */
class ChangeOutsideBibleForm extends ConfirmFormBase {

  protected string $action = '';

  protected string $code = '';

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_change_outside';
  }

  public function buildForm(array $form, FormStateInterface $form_state, string $action = '', string $code = ''): array {
    $this->action = $action;
    $this->code = $code;
    return parent::buildForm($form, $form_state);
  }

  public function getQuestion() {
    return $this->action === 'hide'
      ? $this->t('Hide @code on the site?', ['@code' => $this->code])
      : $this->t('Show @code on the site again?', ['@code' => $this->code]);
  }

  public function getDescription() {
    return $this->action === 'hide'
      ? $this->t('It leaves every Bible list on the public site: the reader, the search page, the card maker, the verse windows, the Verse of the day and the verse a day (members who chose it get the site’s own Bible instead). Nothing is deleted, and you can show it again.')
      : $this->t('It appears again in the Bible lists on the public site.');
  }

  public function getConfirmText() {
    return $this->action === 'hide' ? $this->t('Hide') : $this->t('Show');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.list');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $this->manager->setOutsideBibleHidden($this->code, $this->action === 'hide');
      $this->messenger()->addStatus($this->action === 'hide'
        ? $this->t('@code is now hidden on the site.', ['@code' => $this->code])
        : $this->t('@code is shown on the site again.', ['@code' => $this->code]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.list');
  }

}
