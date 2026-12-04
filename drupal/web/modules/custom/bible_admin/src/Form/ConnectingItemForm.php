<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Form;

use Drupal\bible_admin\BibleManager;
use Drupal\bible_admin\BibleManagerException;
use Drupal\bible_admin\GroupEditor;
use Drupal\Core\Form\FormBase;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Url;
use Symfony\Component\DependencyInjection\ContainerInterface;

/**
 * Adds a connection to the Connect page or changes one: a name, a description in the editor, a link (http or https;
 * the ML service checks it) and whether visitors see it.
 */
class ConnectingItemForm extends FormBase {

  public function __construct(protected BibleManager $manager) {}

  public static function create(ContainerInterface $container): static {
    return new static($container->get('bible_admin.manager'));
  }

  public function getFormId(): string {
    return 'bible_admin_connecting_item';
  }

  public function buildForm(array $form, FormStateInterface $form_state, ?string $item_id = NULL): array {
    $form['#cache'] = ['max-age' => 0];
    $item = NULL;
    if ($item_id !== NULL) {
      try {
        $item = $this->manager->getConnectingItem((int) $item_id);
      }
      catch (BibleManagerException $exception) {
        $this->messenger()->addError($exception->getMessage());
        return ['back' => ['#type' => 'link', '#title' => $this->t('Back to Connecting'), '#url' => Url::fromRoute('bible_admin.connecting')]];
      }
      $form_state->set('item_id', (int) $item['id']);
    }
    $form['name'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Name'),
      '#default_value' => $item['name'] ?? '',
      '#maxlength' => 200,
      '#required' => TRUE,
      '#description' => $this->t('Such as “Celebrate Recovery” or “988 Suicide and Crisis Lifeline”.'),
    ];
    $form['description'] = GroupEditor::field(
      (string) $this->t('Description'),
      (string) ($item['description_html'] ?? ''),
      6,
      FALSE,
      (string) $this->t('What it is and how it can help, shown under the name. Optional.'),
    );
    $form['address'] = [
      '#type' => 'textfield',
      '#title' => $this->t('Link'),
      '#default_value' => $item['address'] ?? '',
      '#maxlength' => 2000,
      '#required' => TRUE,
      '#placeholder' => 'https://www.celebraterecovery.com',
      '#description' => $this->t('The web address visitors go to (it opens in a new tab). Only addresses starting with https:// or http://.'),
    ];
    $form['is_shown'] = [
      '#type' => 'checkbox',
      '#title' => $this->t('Show it on the site'),
      '#default_value' => $item['is_shown'] ?? TRUE,
      '#description' => $this->t('Clear it to keep the connection here without showing it to visitors.'),
    ];
    $form['actions'] = ['#type' => 'actions'];
    $form['actions']['submit'] = ['#type' => 'submit', '#value' => $item === NULL ? $this->t('Add the connection') : $this->t('Save')];
    $form['actions']['cancel'] = [
      '#type' => 'link',
      '#title' => $this->t('Cancel'),
      '#url' => Url::fromRoute('bible_admin.connecting'),
      '#attributes' => ['class' => ['button']],
    ];
    return $form;
  }

  public function submitForm(array &$form, FormStateInterface $form_state): void {
    $itemId = $form_state->get('item_id');
    try {
      $item = $this->manager->saveConnectingItem(
        $itemId === NULL ? NULL : (int) $itemId,
        (string) $form_state->getValue('name'),
        GroupEditor::value($form_state->getValue('description')),
        trim((string) $form_state->getValue('address')),
        (bool) $form_state->getValue('is_shown'),
      );
    }
    catch (BibleManagerException $exception) {
      $this->messenger()->addError($exception->getMessage());
      $form_state->setRebuild();
      return;
    }
    $this->messenger()->addStatus($itemId === NULL
      ? $this->t('Added “@name” at the foot of the list.', ['@name' => $item['name']])
      : $this->t('Saved “@name”.', ['@name' => $item['name']]));
    $form_state->setRedirect('bible_admin.connecting');
  }

}
