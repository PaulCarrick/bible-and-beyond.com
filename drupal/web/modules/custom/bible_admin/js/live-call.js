/**
 * @file
 * Talk now in the Call box (CallPersonForm; added 2026-12-02 at the owner's request): a live phone call from this
 * browser through Telnyx's WebRTC kit (js/vendor/telnyx-webrtc-*.js, global TelnyxWebRTC).
 *
 * Talk now asks the admin site for a short-lived Telnyx login (bible_admin.live_call_token, POST with the CSRF
 * header), connects, and dials the person's number from the site's voice number. The browser asks for the
 * microphone. While the call is up: Mute / Unmute, Hang up, the state and the time. Closing the box or leaving the
 * page hangs up.
 */
(function ($, Drupal, drupalSettings, once) {
  'use strict';

  const STATES = {
    new: 'Calling…',
    requesting: 'Calling…',
    trying: 'Calling…',
    ringing: 'Ringing…',
    early: 'Ringing…',
    answering: 'Connecting…',
  };

  async function login(settings, who) {
    const csrf = await fetch(settings.csrfUrl, { credentials: 'same-origin' }).then((response) => response.text());
    const response = await fetch(settings.tokenUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ who }),
    });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok || !answer.token) {
      throw new Error(answer.error || Drupal.t('The site could not get a login for the call.'));
    }
    return answer;
  }

  function setUp(box) {
    const settings = drupalSettings.bibleAdminLiveCall || {};
    const talk = box.querySelector('[data-live-call-talk]');
    const mute = box.querySelector('[data-live-call-mute]');
    const hangup = box.querySelector('[data-live-call-hangup]');
    const status = box.querySelector('[data-live-call-status]');
    const audio = box.querySelector('[data-live-call-audio]');
    let client = null;
    let call = null;
    let timer = null;
    let startedAt = 0;
    let muted = false;

    function say(words, isProblem) {
      status.textContent = words;
      status.classList.toggle('is-problem', Boolean(isProblem));
    }

    function showButtons(inCall) {
      talk.hidden = inCall;
      mute.hidden = !inCall;
      hangup.hidden = !inCall;
    }

    function finish(words, isProblem) {
      clearInterval(timer);
      timer = null;
      if (client) {
        const old = client;
        client = null;
        try {
          old.disconnect();
        }
        catch (error) {
          // Already closed.
        }
      }
      call = null;
      muted = false;
      mute.textContent = Drupal.t('Mute');
      showButtons(false);
      talk.disabled = false;
      talk.textContent = Drupal.t('Call again');
      say(words, isProblem);
    }

    function endCall() {
      if (call) {
        try {
          call.hangup();
        }
        catch (error) {
          finish(Drupal.t('Call ended.'));
        }
      }
      else if (client) {
        finish(Drupal.t('Call ended.'));
      }
    }

    function clock() {
      const seconds = Math.floor((Date.now() - startedAt) / 1000);
      const minutes = Math.floor(seconds / 60);
      say(Drupal.t('Connected: @time', { '@time': `${minutes}:${String(seconds % 60).padStart(2, '0')}` }));
    }

    function onUpdate(updated) {
      call = updated;
      const state = String(updated.state || '').toLowerCase();
      if (state === 'active') {
        if (!timer) {
          startedAt = Date.now();
          timer = setInterval(clock, 1000);
        }
        clock();
        return;
      }
      if (state === 'hangup' || state === 'destroy' || state === 'purge') {
        const cause = updated.cause && updated.cause !== 'NORMAL_CLEARING' ? ` (${updated.cause.toLowerCase().replace(/_/g, ' ')})` : '';
        finish(Drupal.t('Call ended.') + cause);
        return;
      }
      if (STATES[state]) {
        say(Drupal.t(STATES[state]));
      }
    }

    talk.addEventListener('click', async () => {
      if (typeof TelnyxWebRTC === 'undefined') {
        say(Drupal.t('The calling kit did not load. Reload the page and try again.'), true);
        return;
      }
      talk.disabled = true;
      say(Drupal.t('Getting ready…'));
      let answer;
      try {
        answer = await login(settings, box.dataset.who || '');
      }
      catch (error) {
        talk.disabled = false;
        say(error.message, true);
        return;
      }
      client = new TelnyxWebRTC.TelnyxRTC({ login_token: answer.token });
      client.on('telnyx.ready', () => {
        showButtons(true);
        say(Drupal.t('Calling…'));
        call = client.newCall({
          destinationNumber: box.dataset.dial,
          callerNumber: answer.caller_number,
          audio: true,
          video: false,
          remoteElement: audio,
        });
      });
      client.on('telnyx.notification', (notification) => {
        if (notification.type === 'callUpdate' && notification.call) {
          onUpdate(notification.call);
        }
        else if (notification.type === 'userMediaError') {
          finish(Drupal.t('The browser could not use the microphone. Allow it for this site (the icon in the address bar) and try again.'), true);
        }
      });
      client.on('telnyx.error', (error) => {
        const words = (error && (error.message || (error.error && error.error.message))) || '';
        finish(Drupal.t('The call could not be made.') + (words ? ` (${words})` : ''), true);
      });
      client.on('telnyx.socket.close', () => {
        if (client) {
          finish(Drupal.t('Call ended.'));
        }
      });
      client.connect();
    });

    mute.addEventListener('click', () => {
      if (!call) {
        return;
      }
      if (muted) {
        call.unmuteAudio();
      }
      else {
        call.muteAudio();
      }
      muted = !muted;
      mute.textContent = muted ? Drupal.t('Unmute') : Drupal.t('Mute');
    });

    hangup.addEventListener('click', endCall);

    // Closing the box (its X, Cancel, Escape) or leaving the page hangs up.
    $(window).on('dialog:beforeclose', endCall);
    window.addEventListener('beforeunload', endCall);
  }

  Drupal.behaviors.bibleAdminLiveCall = {
    attach(context) {
      once('bible-admin-live-call', '[data-live-call]', context).forEach(setUp);
    },
  };
})(jQuery, Drupal, drupalSettings, once);
