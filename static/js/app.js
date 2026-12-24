/* QuoteClick — shared interactions (flash, password toggle, copy, search, delete, WhatsApp). */
(function () {
  'use strict';

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.content : '';

  // ---------------------------------------------------------------- Flash messages / toasts
  function dismissFlash(el) {
    if (!el || el.classList.contains('is-leaving')) return;
    el.classList.add('is-leaving');
    window.setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 280);
  }

  document.querySelectorAll('[data-flash]').forEach(function (el) {
    window.setTimeout(function () { dismissFlash(el); }, 7000);
  });

  function showToast(message, type) {
    var stack = document.getElementById('flashStack');
    if (!stack) {
      stack = document.createElement('div');
      stack.className = 'flash-stack';
      stack.id = 'flashStack';
      stack.setAttribute('aria-live', 'polite');
      document.body.appendChild(stack);
    }
    var tone = type || 'success';
    var item = document.createElement('div');
    item.className = 'flash flash-' + tone;
    item.setAttribute('data-flash', '');
    item.setAttribute('role', tone === 'error' ? 'alert' : 'status');
    var icon = document.createElement('span');
    icon.className = 'flash-icon';
    icon.textContent = tone === 'success' ? '✓' : tone === 'error' ? '!' : 'i';
    var text = document.createElement('p');
    text.textContent = message;
    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'flash-close';
    close.setAttribute('data-dismiss-flash', '');
    close.setAttribute('aria-label', 'סגירת ההודעה');
    close.textContent = '×';
    item.appendChild(icon);
    item.appendChild(text);
    item.appendChild(close);
    stack.appendChild(item);
    window.setTimeout(function () { dismissFlash(item); }, 4200);
  }
  window.qcToast = showToast;

  document.addEventListener('click', function (event) {
    var closer = event.target.closest('[data-dismiss-flash]');
    if (closer) dismissFlash(closer.closest('[data-flash]'));
  });

  // ---------------------------------------------------------------- Password visibility
  document.querySelectorAll('[data-toggle-password]').forEach(function (button) {
    button.addEventListener('click', function () {
      var input = document.getElementById(button.dataset.target);
      if (!input) return;
      var show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      button.textContent = show ? 'הסתרה' : 'הצגה';
      button.setAttribute('aria-label', show ? 'הסתרת הסיסמה' : 'הצגת הסיסמה');
    });
  });

  // ---------------------------------------------------------------- Copy to clipboard
  async function copyText(text, input) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (error) { /* fall through to legacy copy */ }
    try {
      input.focus();
      input.select();
      input.setSelectionRange(0, text.length);
      return document.execCommand('copy');
    } catch (error) {
      return false;
    }
  }

  document.querySelectorAll('[data-copy-target]').forEach(function (button) {
    button.addEventListener('click', async function () {
      var input = document.getElementById(button.dataset.copyTarget);
      if (!input) return;
      var ok = await copyText(input.value, input);
      var label = button.querySelector('[data-copy-text]');
      var original = label ? label.textContent : button.textContent;
      if (label) label.textContent = ok ? 'הועתק!' : 'העתיקו ידנית';
      else button.textContent = ok ? 'הועתק!' : 'העתיקו ידנית';
      showToast(
        ok
          ? 'הקישור הועתק ללוח. אפשר לשלוח אותו בוואטסאפ או להדביק בכל מקום.'
          : 'לא הצלחנו להעתיק אוטומטית. סמנו את הקישור והעתיקו אותו ידנית.',
        ok ? 'success' : 'info'
      );
      window.setTimeout(function () {
        if (label) label.textContent = original;
        else button.textContent = original;
      }, 2200);
    });
  });

  // ---------------------------------------------------------------- Dashboard live search
  var searchInput = document.querySelector('[data-quote-search]');
  if (searchInput) {
    var rows = Array.prototype.slice.call(document.querySelectorAll('[data-quote-row]'));
    var emptyMessage = document.querySelector('[data-search-empty]');
    searchInput.addEventListener('input', function () {
      var query = searchInput.value.trim().toLowerCase();
      var visible = 0;
      rows.forEach(function (row) {
        var haystack = (row.dataset.search || '').toLowerCase();
        var match = !query || haystack.indexOf(query) !== -1;
        row.hidden = !match;
        if (match) visible += 1;
      });
      if (emptyMessage) emptyMessage.hidden = visible !== 0 || rows.length === 0;
    });
  }

  // ---------------------------------------------------------------- Delete confirmation dialog
  var deleteDialog = document.getElementById('deleteDialog');
  var deleteForm = document.getElementById('deleteConfirmForm');
  var deleteLabel = document.getElementById('deleteTargetLabel');

  function openDeleteDialog(action, label) {
    if (!deleteDialog || !deleteForm) return;
    deleteForm.setAttribute('action', action || '');
    if (deleteLabel) deleteLabel.textContent = label || '';
    if (typeof deleteDialog.showModal === 'function') {
      if (!deleteDialog.open) deleteDialog.showModal();
    } else if (window.confirm('למחוק את ההצעה ' + (label || '') + '?')) {
      deleteForm.submit();
    }
  }

  document.addEventListener('click', function (event) {
    var trigger = event.target.closest('[data-delete-action]');
    if (trigger) {
      event.preventDefault();
      openDeleteDialog(trigger.dataset.deleteAction, trigger.dataset.deleteLabel);
      return;
    }
    if (event.target.closest('[data-delete-cancel]') && deleteDialog) {
      deleteDialog.close();
    }
  });

  if (deleteDialog) {
    deleteDialog.addEventListener('click', function (event) {
      if (event.target === deleteDialog) deleteDialog.close();
    });
    deleteDialog.addEventListener('close', function () {
      if (deleteForm) deleteForm.setAttribute('action', '');
    });
  }

  document.querySelectorAll('form[data-confirm-delete]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      openDeleteDialog(form.getAttribute('action'), form.dataset.deleteLabel);
    });
  });

  // ---------------------------------------------------------------- WhatsApp send → mark quote as sent
  document.querySelectorAll('[data-whatsapp-send]').forEach(function (link) {
    link.addEventListener('click', function () {
      var url = link.dataset.markSentUrl;
      if (!url) return;
      fetch(url, {
        method: 'POST',
        headers: { 'X-CSRF-Token': csrfToken, 'Accept': 'application/json' },
        credentials: 'same-origin',
        keepalive: true
      })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
          if (!data || !data.ok) return;
          var badge = document.querySelector('[data-quote-status]');
          if (badge) {
            badge.className = 'status-badge status-' + data.status;
            badge.textContent = data.status === 'signed' ? 'נחתמה' : data.status === 'sent' ? 'נשלחה' : 'טיוטה';
          }
        })
        .catch(function () { /* sending WhatsApp must never be blocked by analytics call */ });
    });
  });

  // ---------------------------------------------------------------- Print & back helpers
  document.querySelectorAll('[data-print-trigger]').forEach(function (button) {
    button.addEventListener('click', function () { window.print(); });
  });

  document.querySelectorAll('[data-go-back]').forEach(function (button) {
    button.addEventListener('click', function () {
      if (window.history.length > 1) window.history.back();
      else window.location.href = button.dataset.fallback || '/';
    });
  });

  // ---------------------------------------------------------------- Remove red error state while typing
  document.addEventListener('input', function (event) {
    var field = event.target;
    if (field && field.classList && field.classList.contains('is-invalid')) {
      field.classList.remove('is-invalid');
    }
  });
})();
