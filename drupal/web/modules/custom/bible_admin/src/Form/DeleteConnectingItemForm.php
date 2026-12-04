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
 * Asks before taking a place off the Connecting page.
 */
class DeleteConnectingItemForm extends ConfirmFormBase {

  private ?array $item = NULL;

  public function __construct(private readonly BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_delete_connecting_item';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $item_id = NULL): array {
    try {
      $this->item = $this->manager->getConnectingItem((int) $item_id);
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Connecting'), '#url' => $this->getCancelUrl()]];
    }
    $form_state->set('item_id', (int) $this->item['id']);
    $form = parent::buildForm($form, $form_state);
    $form['#cache'] = ['max-age' => 0];
    return $form;
  }

  public function getQuestion() {
    return $this->t('Delete “@name” from the Connecting page?', ['@name' => $this->item['name'] ?? '']);
  }

  public function getDescription() {
    return $this->t('Its name, description and link are deleted. To keep it without showing it, Edit it and clear “Show it on the site” instead.');
  }

  public function getConfirmText() {
    return $this->t('Delete');
  }

  public function getCancelUrl(): Url {
    return Url::fromRoute('bible_admin.connecting');
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    try {
      $item = $this->manager->deleteConnectingItem((int) $form_state->get('item_id'));
      $this->messenger()->addStatus($this->t('Deleted “@name”.', ['@name' => $item['name']]));
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
    }
    $form_state->setRedirect('bible_admin.connecting');
  }

}
