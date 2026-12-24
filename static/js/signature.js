/* QuoteClick — on-screen digital signature pad (owner preview + public quote). */
(function () {
  'use strict';

  var dialog = document.getElementById('signatureDialog');
  if (!dialog) return;

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.content : '';
  var endpoint = dialog.dataset.endpoint || '';
  var redirectUrl = dialog.dataset.redirect || '';
  var sourceQuoteId = dialog.dataset.sourceQuoteId || '';

  var canvas = document.getElementById('sigCanvas');
  var nameInput = document.getElementById('sigName');
  var confirmBtn = document.getElementById('sigConfirmBtn');
  var clearBtn = dialog.querySelector('[data-sig-clear]');
  var errorBox = document.getElementById('sigError');
  var hint = document.getElementById('sigHint');

  if (!canvas || !nameInput || !confirmBtn) return;

  var ctx = canvas.getContext('2d');
  var strokes = [];
  var currentStroke = null;
  var activePointer = null;
  var saving = false;
  var lastSize = { width: 0, height: 0 };

  // ------------------------------------------------------------------ Error helpers
  function showError(message) {
    if (!errorBox) return;
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    if (!errorBox) return;
    errorBox.hidden = true;
    errorBox.textContent = '';
  }

  // ------------------------------------------------------------------ Canvas sizing & drawing
  // Points are stored normalized (0..1) so orientation changes never lose the signature.
  function canvasRect() {
    return canvas.getBoundingClientRect();
  }

  function resizeCanvas() {
    var rect = canvasRect();
    if (!rect.width || !rect.height) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 3);
    var pixelWidth = Math.round(rect.width * dpr);
    var pixelHeight = Math.round(rect.height * dpr);
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    lastSize = { width: rect.width, height: rect.height };
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#0E1B2E';
    ctx.fillStyle = '#0E1B2E';
    ctx.lineWidth = 2.7;
    redraw();
  }

  function redraw() {
    var rect = canvasRect();
    if (!rect.width || !rect.height) return;
    ctx.clearRect(0, 0, rect.width, rect.height);
    strokes.forEach(function (stroke) {
      if (!stroke.length) return;
      if (stroke.length === 1) {
        drawDot(stroke[0], rect);
        return;
      }
      ctx.beginPath();
      ctx.moveTo(stroke[0].x * rect.width, stroke[0].y * rect.height);
      for (var i = 1; i < stroke.length; i += 1) {
        ctx.lineTo(stroke[i].x * rect.width, stroke[i].y * rect.height);
      }
      ctx.stroke();
    });
  }

  function drawDot(point, rect) {
    rect = rect || canvasRect();
    if (!rect.width || !rect.height) return;
    var r = 1.4;
    ctx.beginPath();
    ctx.arc(point.x * rect.width, point.y * rect.height, r, 0, Math.PI * 2);
    ctx.fill();
  }

  function pointFromEvent(event) {
    var rect = canvasRect();
    var x = rect.width ? (event.clientX - rect.left) / rect.width : 0;
    var y = rect.height ? (event.clientY - rect.top) / rect.height : 0;
    return {
      x: Math.min(1, Math.max(0, x)),
      y: Math.min(1, Math.max(0, y))
    };
  }

  function hasInk() {
    for (var i = 0; i < strokes.length; i += 1) {
      if (strokes[i].length >= 2) return true;
    }
    return false;
  }

  function syncButton() {
    confirmBtn.disabled = saving || !hasInk();
  }

  function clearPad() {
    strokes = [];
    currentStroke = null;
    activePointer = null;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(Math.min(window.devicePixelRatio || 1, 3), 0, 0, Math.min(window.devicePixelRatio || 1, 3), 0, 0);
    syncButton();
  }

  // ------------------------------------------------------------------ Pointer drawing
  canvas.addEventListener('pointerdown', function (event) {
    if (saving) return;
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    if (activePointer !== null) return;
    event.preventDefault();
    clearError();
    activePointer = event.pointerId;
    try { canvas.setPointerCapture(event.pointerId); } catch (error) { /* older browsers */ }
    var point = pointFromEvent(event);
    currentStroke = [point];
    strokes.push(currentStroke);
    drawDot(point);
    syncButton();
  });

  canvas.addEventListener('pointermove', function (event) {
    if (event.pointerId !== activePointer || !currentStroke) return;
    event.preventDefault();
    var events = (typeof event.getCoalescedEvents === 'function') ? event.getCoalescedEvents() : [event];
    if (!events || !events.length) events = [event];
    var rect = canvasRect();
    for (var i = 0; i < events.length; i += 1) {
      var point = pointFromEvent(events[i]);
      var last = currentStroke[currentStroke.length - 1];
      if (!last) break;
      var dx = (point.x - last.x) * rect.width;
      var dy = (point.y - last.y) * rect.height;
      if (dx * dx + dy * dy < 0.6) continue;
      currentStroke.push(point);
      ctx.beginPath();
      ctx.moveTo(last.x * rect.width, last.y * rect.height);
      ctx.lineTo(point.x * rect.width, point.y * rect.height);
      ctx.stroke();
    }
    syncButton();
  });

  function endStroke(event) {
    if (event.pointerId !== activePointer) return;
    activePointer = null;
    currentStroke = null;
    syncButton();
  }

  canvas.addEventListener('pointerup', endStroke);
  canvas.addEventListener('pointercancel', endStroke);
  canvas.addEventListener('lostpointercapture', function (event) {
    if (event.pointerId === activePointer) {
      activePointer = null;
      currentStroke = null;
      syncButton();
    }
  });

  // Keyboard support: Delete/Backspace clears the pad while the canvas is focused.
  canvas.addEventListener('keydown', function (event) {
    if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault();
      clearPad();
      clearError();
    }
  });

  if (clearBtn) {
    clearBtn.addEventListener('click', function () {
      clearError();
      clearPad();
      canvas.focus();
    });
  }

  nameInput.addEventListener('input', function () {
    nameInput.classList.remove('is-invalid');
    clearError();
  });

  window.addEventListener('resize', function () {
    if (dialog.open) resizeCanvas();
  });
  window.addEventListener('orientationchange', function () {
    if (dialog.open) window.setTimeout(resizeCanvas, 220);
  });

  // ------------------------------------------------------------------ Open / close
  function openDialog() {
    if (dialog.open) return;
    saving = false;
    clearError();
    strokes = [];
    currentStroke = null;
    activePointer = null;
    confirmBtn.disabled = true;
    var label = confirmBtn.querySelector('[data-sig-confirm-text]');
    if (label) label.textContent = 'אישור וחתימה';

    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', 'open');

    // Wait one frame so layout is final before measuring the canvas.
    window.requestAnimationFrame(function () {
      resizeCanvas();
      clearPad();
      try { nameInput.focus({ preventScroll: true }); } catch (error) { /* noop */ }
    });
  }

  function closeDialog() {
    if (!dialog.open) return;
    if (typeof dialog.close === 'function') dialog.close();
    else dialog.removeAttribute('open');
  }

  document.addEventListener('click', function (event) {
    var opener = event.target.closest('[data-open-signature]');
    if (opener && dialog.contains(opener) === false) {
      event.preventDefault();
      openDialog();
      return;
    }
    var closer = event.target.closest('[data-sig-close]');
    if (closer) {
      event.preventDefault();
      closeDialog();
    }
  });

  dialog.addEventListener('click', function (event) {
    if (event.target === dialog) closeDialog();
  });

  dialog.addEventListener('close', function () {
    strokes = [];
    currentStroke = null;
    activePointer = null;
    saving = false;
    clearError();
  });

  // ------------------------------------------------------------------ Submit signature
  function validSignatureDataUrl() {
    try {
      return canvas.toDataURL('image/png');
    } catch (error) {
      return '';
    }
  }

  confirmBtn.addEventListener('click', function () {
    if (saving) return;
    clearError();

    var signer = (nameInput.value || '').trim().replace(/\s+/g, ' ');
    if (signer.length < 2) {
      nameInput.classList.add('is-invalid');
      showError('יש להזין את שם החותם/ת (לפחות 2 תווים).');
      nameInput.focus();
      return;
    }
    if (!hasInk()) {
      showError('יש לחתום בתוך המסגרת לפני האישור.');
      return;
    }

    var dataUrl = validSignatureDataUrl();
    if (!dataUrl || dataUrl.indexOf('data:image/png;base64,') !== 0) {
      showError('לא הצלחנו לקרוא את החתימה. נקו את המסגרת ונסו שוב.');
      return;
    }

    saving = true;
    confirmBtn.disabled = true;
    var label = confirmBtn.querySelector('[data-sig-confirm-text]');
    if (label) label.textContent = 'שומר את החתימה…';

    fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRF-Token': csrfToken
      },
      credentials: 'same-origin',
      body: JSON.stringify({
        signature: dataUrl,
        signed_by: signer,
        source_quote_id: sourceQuoteId
      })
    })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          return { ok: response.ok, status: response.status, body: body };
        });
      })
      .then(function (result) {
        if (!result.ok || !result.body.ok) {
          saving = false;
          syncButton();
          if (label) label.textContent = 'אישור וחתימה';
          showError(result.body.error || 'לא הצלחנו לשמור את החתימה. נסו שוב בעוד רגע.');
          if (result.status === 409) {
            window.setTimeout(function () { window.location.reload(); }, 1600);
          }
          return;
        }

        // Success: reload the page with a confirmation flag.
        var target;
        try {
          target = new URL(redirectUrl || window.location.href, window.location.origin);
          target.searchParams.set('signed', '1');
          window.location.assign(target.pathname + target.search + target.hash);
        } catch (error) {
          window.location.reload();
        }
      })
      .catch(function () {
        saving = false;
        syncButton();
        if (label) label.textContent = 'אישור וחתימה';
        showError('אין חיבור לשרת כרגע. החתימה לא נשמרה — נסו שוב.');
      });
  });

  // Keep hint element available for future a11y announcements.
  if (hint) hint.setAttribute('aria-live', 'polite');

  // Expose a tiny hook so the quote form can guard against losing a draft if desired.
  window.qcSignature = { open: openDialog, close: closeDialog, clear: clearPad };
})();
