/**
 * @file
 * Answer calls (added 2026-12-02 at the owner's request): calls to the site's voice number ring in the admin pages
 * of whoever turned this on (it is remembered in this browser). The switch sits at the foot of every admin page
 * for those who may place voice calls (bible_admin_page_attachments).
 *
 * When it is on, the page logs in to Telnyx with the site's telephony credential (a short-lived token from
 * bible_admin.live_call_token, asked with "listen") and waits. A caller hears "please hold" (voice.py) while every
 * listening page rings for up to 25 seconds; the first to press Answer talks to them, and if none does the caller
 * hears that no one is available. Mute and Hang up during the call; leaving the page during a call asks first.
 */
(function (Drupal, drupalSettings, once) {
  'use strict';

  const STORAGE_KEY = 'bibleAdminAnswerCalls';

  // localStorage.bibleAdminCallDebug = 'on' writes the call events to the browser's console (for finding problems).
  function debug(...words) {
    if (localStorage.getItem('bibleAdminCallDebug') === 'on') {
      // eslint-disable-next-line no-console
      console.log('[Answer calls]', ...words);
    }
  }

  async function post(settings, url, body) {
    const csrf = await fetch(settings.csrfUrl, { credentials: 'same-origin' }).then((response) => response.text());
    const response = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify(body),
    });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(answer.error || Drupal.t('The site did not answer.'));
    }
    return answer;
  }

  // The caller's number: the site's transfer puts it in the display name (the SIP caller is the site's own number).
  function callerNumber(incoming) {
    const options = incoming.options || {};
    const named = String(options.remoteCallerName || '');
    return /^\+?\d{7,15}$/.test(named) ? named : (options.remoteCallerNumber || options.callerNumber || '');
  }

  function formatNumber(number) {
    const digits = String(number || '').replace(/\D/g, '').replace(/^1(?=\d{10}$)/, '');
    return digits.length === 10 ? `+1 (${digits.slice(0, 3)}) ${digits.slice(3, 6)}-${digits.slice(6)}` : String(number || Drupal.t('an unknown number'));
  }

  // A soft two-tone ring, made in the browser (no sound file). Browsers may keep it silent until the page has been
  // clicked; the panel and the tab title show the call either way.
  function ringer() {
    let context = null;
    let timer = null;
    function burst() {
      try {
        context = context || new (window.AudioContext || window.webkitAudioContext)();
        [0, 0.45].forEach((offset) => {
          const tone = context.createOscillator();
          const volume = context.createGain();
          tone.frequency.value = offset ? 480 : 440;
          volume.gain.setValueAtTime(0.12, context.currentTime + offset);
          volume.gain.setValueAtTime(0, context.currentTime + offset + 0.4);
          tone.connect(volume).connect(context.destination);
          tone.start(context.currentTime + offset);
          tone.stop(context.currentTime + offset + 0.4);
        });
      }
      catch (error) {
        // No sound: the panel still shows the call.
      }
    }
    return {
      start() {
        if (!timer) {
          burst();
          timer = setInterval(burst, 3000);
        }
      },
      stop() {
        clearInterval(timer);
        timer = null;
      },
    };
  }

  function setUp(body) {
    const settings = drupalSettings.bibleAdminIncoming || {};
    const panel = document.createElement('div');
    panel.className = 'bible-admin-incoming';
    panel.innerHTML = `
      <button type="button" class="bible-admin-incoming-switch" data-switch aria-pressed="false"></button>
      <div class="bible-admin-incoming-call" data-call hidden>
        <p class="bible-admin-incoming-who" data-who role="status" aria-live="assertive"></p>
        <div class="bible-admin-incoming-buttons">
          <button type="button" class="button button--primary" data-answer>${Drupal.t('Answer')}</button>
          <button type="button" class="button" data-mute hidden>${Drupal.t('Mute')}</button>
          <button type="button" class="button button--danger" data-hangup>${Drupal.t('Decline')}</button>
        </div>
      </div>
      <audio data-audio autoplay></audio>`;
    body.appendChild(panel);

    const toggle = panel.querySelector('[data-switch]');
    const callBox = panel.querySelector('[data-call]');
    const who = panel.querySelector('[data-who]');
    const answerButton = panel.querySelector('[data-answer]');
    const muteButton = panel.querySelector('[data-mute]');
    const hangupButton = panel.querySelector('[data-hangup]');
    const audio = panel.querySelector('[data-audio]');
    const ring = ringer();
    const pageTitle = document.title;
    let client = null;
    let call = null;
    let callerLabel = '';
    let titleTimer = null;
    let clockTimer = null;
    let startedAt = 0;
    let muted = false;
    let retry = null;

    function showSwitch(state, words) {
      toggle.dataset.state = state;
      toggle.setAttribute('aria-pressed', state === 'off' ? 'false' : 'true');
      toggle.textContent = words;
    }

    function flashTitle(on) {
      clearInterval(titleTimer);
      document.title = pageTitle;
      if (on) {
        titleTimer = setInterval(() => {
          document.title = document.title === pageTitle ? `📞 ${Drupal.t('Incoming call')}` : pageTitle;
        }, 1000);
      }
    }

    function clearCall() {
      ring.stop();
      flashTitle(false);
      clearInterval(clockTimer);
      clockTimer = null;
      call = null;
      muted = false;
      callBox.hidden = true;
      panel.classList.remove('is-ringing', 'is-active');
    }

    function disconnect() {
      clearTimeout(retry);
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
    }

    async function listen() {
      disconnect();
      showSwitch('connecting', Drupal.t('📞 Answer calls: connecting…'));
      let answer;
      try {
        answer = await post(settings, settings.tokenUrl, { listen: true });
      }
      catch (error) {
        showSwitch('problem', Drupal.t('📞 Answer calls: not connected (@problem). Click to turn it off; it tries again on the next page.', { '@problem': error.message }));
        return;
      }
      if (typeof TelnyxWebRTC === 'undefined' || localStorage.getItem(STORAGE_KEY) !== 'on') {
        return;
      }
      client = new TelnyxWebRTC.TelnyxRTC({ login_token: answer.token });
      client.on('telnyx.ready', () => {
        debug('ready');
        showSwitch('on', Drupal.t('📞 Answer calls: on'));
      });
      client.on('telnyx.error', (error) => {
        debug('error', error);
        showSwitch('problem', Drupal.t('📞 Answer calls: connection lost, trying again…'));
        retry = setTimeout(listen, 15000);
      });
      client.on('telnyx.socket.close', () => {
        if (client && localStorage.getItem(STORAGE_KEY) === 'on' && !call) {
          showSwitch('problem', Drupal.t('📞 Answer calls: connection lost, trying again…'));
          retry = setTimeout(listen, 15000);
        }
      });
      client.on('telnyx.notification', (notification) => {
        debug('notification', notification.type, notification.call && notification.call.state, notification.call && notification.call.direction);
        if (notification.type === 'callUpdate' && notification.call) {
          onUpdate(notification.call);
        }
        else if (notification.type === 'userMediaError') {
          who.textContent = Drupal.t('The browser could not use the microphone. Allow it for this site (the icon in the address bar).');
        }
      });
      client.connect();
    }

    async function ringing(incoming) {
      const number = callerNumber(incoming);
      callerLabel = formatNumber(number);
      who.textContent = Drupal.t('Incoming call from @caller', { '@caller': callerLabel });
      answerButton.hidden = false;
      muteButton.hidden = true;
      hangupButton.textContent = Drupal.t('Decline');
      callBox.hidden = false;
      panel.classList.add('is-ringing');
      ring.start();
      flashTitle(true);
      if ('Notification' in window && Notification.permission === 'granted' && document.hidden) {
        try {
          new Notification(Drupal.t('Incoming call'), { body: callerLabel, tag: 'bible-admin-incoming' });
        }
        catch (error) {
          // Notifications are optional.
        }
      }
      try {
        const answer = await post(settings, settings.incomingUrl, { number });
        if (answer.name && call && call.id === incoming.id) {
          callerLabel = `${answer.name} (${callerLabel})`;
          who.textContent = Drupal.t('Incoming call from @caller', { '@caller': callerLabel });
        }
      }
      catch (error) {
        // The number alone will do.
      }
    }

    function onUpdate(updated) {
      const state = String(updated.state || '').toLowerCase();
      // A new call's first update comes before its direction is known ("new"): only a ringing inbound call is
      // taken up, and updates of other calls are ignored (found 2026-12-02: the "new" update was taken for the call
      // and the real ring ignored).
      if (!call) {
        if (state === 'ringing' && updated.direction === 'inbound') {
          call = updated;
          ringing(updated);
        }
        return;
      }
      if (updated !== call && updated.id !== call.id) {
        return;
      }
      call = updated;
      if (state === 'active') {
        ring.stop();
        flashTitle(false);
        panel.classList.remove('is-ringing');
        panel.classList.add('is-active');
        answerButton.hidden = true;
        muteButton.hidden = false;
        hangupButton.textContent = Drupal.t('Hang up');
        if (!clockTimer) {
          startedAt = Date.now();
          clockTimer = setInterval(() => {
            const seconds = Math.floor((Date.now() - startedAt) / 1000);
            who.textContent = Drupal.t('On a call with @caller: @time', {
              '@caller': callerLabel,
              '@time': `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`,
            });
          }, 1000);
        }
        return;
      }
      if (state === 'hangup' || state === 'destroy' || state === 'purge') {
        clearCall();
      }
    }

    toggle.addEventListener('click', () => {
      if (toggle.dataset.state !== 'off') {
        localStorage.removeItem(STORAGE_KEY);
        disconnect();
        clearCall();
        showSwitch('off', Drupal.t('📞 Answer calls: off'));
        return;
      }
      localStorage.setItem(STORAGE_KEY, 'on');
      if ('Notification' in window && Notification.permission === 'default') {
        Notification.requestPermission().catch(() => {});
      }
      listen();
    });

    answerButton.addEventListener('click', () => {
      if (!call) {
        return;
      }
      ring.stop();
      flashTitle(false);
      who.textContent = Drupal.t('Connecting…');
      call.answer({ remoteElement: audio });
      post(settings, settings.incomingUrl, {
        number: callerNumber(call),
        answered: true,
      }).catch(() => {});
    });

    muteButton.addEventListener('click', () => {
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
      muteButton.textContent = muted ? Drupal.t('Unmute') : Drupal.t('Mute');
    });

    hangupButton.addEventListener('click', () => {
      if (call) {
        try {
          call.hangup();
        }
        catch (error) {
          clearCall();
        }
      }
    });

    // Leaving the page ends a call, so ask first.
    window.addEventListener('beforeunload', (event) => {
      if (call && panel.classList.contains('is-active')) {
        event.preventDefault();
        event.returnValue = '';
      }
    });

    if (localStorage.getItem(STORAGE_KEY) === 'on') {
      listen();
    }
    else {
      showSwitch('off', Drupal.t('📞 Answer calls: off'));
    }
  }

  Drupal.behaviors.bibleAdminIncomingCalls = {
    attach(context) {
      once('bible-admin-incoming', 'body', context).forEach(setUp);
    },
  };
})(Drupal, drupalSettings, once);
