<?php

declare(strict_types=1);

namespace Drupal\bible_admin\Routing;

use Drupal\bible_admin\TwoStepLogin;
use Drupal\Core\Routing\RouteSubscriberBase;
use Symfony\Component\Routing\RouteCollection;

/**
 * Two-step login (TwoStepLogin) would be skipped by two of Drupal's own routes, so they are closed while it is on:
 * the JSON login (POST /user/login?_format=json), which logs in with a password alone, and "Reset your password"
 * (/user/password, and its JSON form), whose emailed one-time link logs in with the email alone (found in the
 * security review of 2026-12-01; the server cannot send Drupal's emails today, but that may change). Nothing on this
 * site uses them. The one-time login links themselves (user.reset) stay, so `drush user:login` on the server still
 * gets a locked-out administrator in; and an administrator can set a new password on a user's account page.
 */
class TwoStepRouteSubscriber extends RouteSubscriberBase {

  protected function alterRoutes(RouteCollection $collection): void {
    if (TwoStepLogin::isOff()) {
      return;
    }
    foreach (['user.login.http', 'user.pass', 'user.pass.http'] as $name) {
      $route = $collection->get($name);
      if ($route !== NULL) {
        $route->setRequirements(['_access' => 'FALSE']);
      }
    }
  }

}
