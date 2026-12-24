/* QuoteClick — smart quote form: live totals, item rows, free-text drafting. */
(function () {
  'use strict';

  var form = document.querySelector('[data-quote-form]');
  if (!form) return;

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.content : '';
  var draftUrl = form.dataset.draftUrl;
  var vatRate = parseInt(form.dataset.vatBp || '1800', 10) / 10000;

  var modeInput = document.getElementById('inputModeInput');
  var modeButtons = Array.prototype.slice.call(form.querySelectorAll('.mode-btn'));
  var panels = {
    items: form.querySelector('[data-panel="items"]'),
    free: form.querySelector('[data-panel="free"]')
  };
  var itemsList = document.getElementById('itemsList');
  var rowTemplate = document.getElementById('itemRowTemplate');
  var addItemBtn = document.getElementById('addItemBtn');

  var freeDescription = form.querySelector('[data-free-description]');
  var freePrice = form.querySelector('[data-free-price]');
  var categoryLabel = form.querySelector('[data-category-label]');
  var paymentTerms = form.querySelector('[data-payment-terms]');
  var warrantyTerms = form.querySelector('[data-warranty-terms]');
  var redraftBtn = form.querySelector('[data-redraft]');
  var draftStatus = form.querySelector('[data-draft-status]');
  var draftStatusText = form.querySelector('[data-draft-status-text]');

  var summaryBusiness = form.querySelector('[data-summary-business]');
  var summaryClient = form.querySelector('[data-summary-client]');
  var summaryList = form.querySelector('[data-summary-list]');
  var summaryEmpty = form.querySelector('[data-summary-empty]');
  var summarySubtotal = form.querySelector('[data-summary-subtotal]');
  var summaryVat = form.querySelector('[data-summary-vat]');
  var summaryTotal = form.querySelector('[data-summary-total]');

  // On edit pages the terms come from the saved quote, so auto-drafting stays off
  // until the user explicitly asks for a fresh draft. New quotes auto-draft freely.
  var termsTouched = form.dataset.existing === '1';
  var draftTimer = null;
  var draftSeq = 0;
  var lastDraftKey = '';
  var isDrafting = false;

  // ------------------------------------------------------------------ Formatting helpers
  function money(agorot) {
    var value = (Math.round(agorot || 0) / 100).toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
    return '₪' + value;
  }

  function toAgorot(raw) {
    var n = parseFloat(String(raw == null ? '' : raw).replace(/,/g, ''));
    return Number.isFinite(n) && n > 0 ? Math.round(n * 100) : 0;
  }

  function rowParts(row) {
    return {
      row: row,
      title: row.querySelector('[data-item-title]'),
      qty: row.querySelector('[data-item-qty]'),
      unit: row.querySelector('[data-item-unit]'),
      price: row.querySelector('[data-item-price]'),
      totalEl: row.querySelector('[data-line-total]')
    };
  }

  function rows() {
    return Array.prototype.slice.call(itemsList.querySelectorAll('[data-item-row]')).map(rowParts);
  }

  // ------------------------------------------------------------------ Mode switching
  function applyModeUI(mode) {
    modeInput.value = mode;
    modeButtons.forEach(function (button) {
      var active = button.dataset.mode === mode;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    Object.keys(panels).forEach(function (key) {
      if (panels[key]) panels[key].hidden = key !== mode;
    });
  }

  modeButtons.forEach(function (button) {
    button.addEventListener('click', function () {
      var next = button.dataset.mode;
      if (next === modeInput.value) return;
      applyModeUI(next);
      renderSummary();
      scheduleDraft(350);
    });
  });

  // ------------------------------------------------------------------ Live calculation
  function renderSummary() {
    var mode = modeInput.value;

    if (summaryBusiness) {
      var bizInput = form.querySelector('[name="business_name"]');
      var biz = bizInput ? bizInput.value.trim() : '';
      summaryBusiness.textContent = biz || 'שם העסק שלכם';
    }
    if (summaryClient) {
      var clientInput = form.querySelector('[name="client_name"]');
      var client = clientInput ? clientInput.value.trim() : '';
      summaryClient.textContent = client || 'שם הלקוח';
    }

    var displayItems = [];
    var subtotal = 0;

    if (mode === 'free') {
      var description = freeDescription ? freeDescription.value.trim() : '';
      var price = freePrice ? toAgorot(freePrice.value) : 0;
      if (description || price > 0) {
        displayItems.push({ title: description || 'תיאור ההצעה', total: price });
        subtotal = price;
      }
    } else {
      rows().forEach(function (parts) {
        var title = parts.title ? parts.title.value.trim() : '';
        var qtyRaw = parts.qty ? parts.qty.value : '1';
        var qty = parseFloat(String(qtyRaw).replace(',', '.'));
        var price = parts.price ? toAgorot(parts.price.value) : 0;
        var lineTotal = Number.isFinite(qty) && qty > 0 ? Math.round(qty * price) : 0;
        if (parts.totalEl) parts.totalEl.textContent = money(lineTotal);
        if (title || price > 0) {
          displayItems.push({ title: title || 'פריט ללא תיאור', total: lineTotal });
          subtotal += lineTotal;
        }
      });
    }

    var vat = Math.round(subtotal * vatRate);
    var total = subtotal + vat;

    if (summarySubtotal) summarySubtotal.textContent = money(subtotal);
    if (summaryVat) summaryVat.textContent = money(vat);
    if (summaryTotal) summaryTotal.textContent = money(total);

    if (summaryList) {
      summaryList.textContent = '';
      var maxVisible = 4;
      displayItems.slice(0, maxVisible).forEach(function (item) {
        var li = document.createElement('li');
        var titleSpan = document.createElement('span');
        titleSpan.className = 'summary-item-title';
        titleSpan.textContent = item.title;
        var priceSpan = document.createElement('span');
        priceSpan.className = 'summary-item-price';
        priceSpan.textContent = money(item.total);
        li.appendChild(titleSpan);
        li.appendChild(priceSpan);
        summaryList.appendChild(li);
      });
      if (displayItems.length > maxVisible) {
        var more = document.createElement('li');
        more.className = 'summary-item-more';
        more.textContent = 'ועוד ' + (displayItems.length - maxVisible) + ' פריטים בהצעה';
        summaryList.appendChild(more);
      }
    }
    if (summaryEmpty) summaryEmpty.hidden = displayItems.length > 0;
  }

  // ------------------------------------------------------------------ Item rows
  function refreshRowTotals() {
    rows().forEach(function (parts) {
      var qty = parseFloat(String(parts.qty ? parts.qty.value : '1').replace(',', '.'));
      var price = parts.price ? toAgorot(parts.price.value) : 0;
      var lineTotal = Number.isFinite(qty) && qty > 0 ? Math.round(qty * price) : 0;
      if (parts.totalEl) parts.totalEl.textContent = money(lineTotal);
    });
  }

  if (itemsList) {
    itemsList.addEventListener('input', function (event) {
      var target = event.target;
      if (!target.matches('[data-item-title], [data-item-qty], [data-item-price]')) return;
      target.classList.remove('is-invalid');
      refreshRowTotals();
      renderSummary();
      scheduleDraft(750);
    });

    itemsList.addEventListener('change', function (event) {
      if (!event.target.matches('[data-item-unit]')) return;
      renderSummary();
      scheduleDraft(400);
    });

    itemsList.addEventListener('click', function (event) {
      var removeBtn = event.target.closest('[data-remove-item]');
      if (!removeBtn) return;
      var row = removeBtn.closest('[data-item-row]');
      if (!row) return;
      var allRows = itemsList.querySelectorAll('[data-item-row]');
      if (allRows.length <= 1) {
        var parts = rowParts(row);
        if (parts.title) parts.title.value = '';
        if (parts.price) parts.price.value = '';
        if (parts.qty) parts.qty.value = '1';
        if (parts.title) parts.title.focus();
      } else {
        row.remove();
      }
      refreshRowTotals();
      renderSummary();
      scheduleDraft(400);
    });
  }

  if (addItemBtn && rowTemplate && itemsList) {
    addItemBtn.addEventListener('click', function () {
      var fragment = rowTemplate.content.cloneNode(true);
      var newRow = fragment.querySelector('[data-item-row]');
      itemsList.appendChild(fragment);
      refreshRowTotals();
      renderSummary();
      if (newRow) {
        var titleInput = newRow.querySelector('[data-item-title]');
        if (titleInput) titleInput.focus();
      }
      scheduleDraft(300);
    });
  }

  // ------------------------------------------------------------------ Free-text mode
  if (freeDescription) {
    freeDescription.addEventListener('input', function () {
      freeDescription.classList.remove('is-invalid');
      renderSummary();
      scheduleDraft(650);
    });
  }
  if (freePrice) {
    freePrice.addEventListener('input', function () {
      freePrice.classList.remove('is-invalid');
      renderSummary();
      scheduleDraft(650);
    });
  }

  form.querySelectorAll('[data-suggestion]').forEach(function (chip) {
    chip.addEventListener('click', function () {
      if (!freeDescription) return;
      applyModeUI('free');
      freeDescription.value = chip.dataset.suggestion || '';
      freeDescription.classList.remove('is-invalid');
      renderSummary();
      freeDescription.focus();
      scheduleDraft(150);
    });
  });

  ['business_name', 'client_name'].forEach(function (name) {
    var field = form.querySelector('[name="' + name + '"]');
    if (field) field.addEventListener('input', renderSummary);
  });

  // ------------------------------------------------------------------ Smart Hebrew drafting
  function setStatus(text, state) {
    if (draftStatusText) draftStatusText.textContent = text;
    if (draftStatus) draftStatus.dataset.state = state || 'ok';
  }

  function setDrafting(active) {
    isDrafting = active;
    form.classList.toggle('is-drafting', active);
    if (redraftBtn) redraftBtn.disabled = active;
  }

  function buildPayload() {
    if (modeInput.value === 'free') {
      return {
        mode: 'free',
        description: freeDescription ? freeDescription.value.trim() : '',
        price: freePrice ? freePrice.value.trim() : ''
      };
    }
    return {
      mode: 'items',
      items: rows().map(function (parts) {
        return {
          title: parts.title ? parts.title.value.trim() : '',
          quantity: parts.qty ? parts.qty.value : '1',
          price: parts.price ? parts.price.value : ''
        };
      })
    };
  }

  function hasDraftSource(payload) {
    if (payload.mode === 'free') return payload.description.length >= 3;
    return payload.items.some(function (item) { return item.title.length >= 2; });
  }

  function applyDraft(data, force) {
    if (categoryLabel && data.category_label) categoryLabel.textContent = data.category_label;

    if (
      modeInput.value === 'free' && freePrice && !freePrice.value.trim() &&
      data.amount_agorot && data.amount_agorot > 0
    ) {
      freePrice.value = (data.amount_agorot / 100).toFixed(2);
      renderSummary();
    }

    if (!force && termsTouched) return;
    if (typeof data.payment_terms !== 'string' || typeof data.warranty_terms !== 'string') return;

    if (paymentTerms) {
      paymentTerms.value = data.payment_terms;
      paymentTerms.classList.remove('is-invalid');
    }
    if (warrantyTerms) {
      warrantyTerms.value = data.warranty_terms;
      warrantyTerms.classList.remove('is-invalid');
    }
    setStatus('הנוסח עודכן אוטומטית לפי התיאור — אפשר לערוך אותו כרצונכם', 'ok');
  }

  function runDraft(force) {
    var payload = buildPayload();
    if (!hasDraftSource(payload)) {
      if (force) {
        setStatus('כדי לנסח תנאים, כתבו קודם תיאור קצר או הוסיפו פריט עם תיאור ומחיר.', 'info');
      }
      return;
    }

    var key = JSON.stringify(payload);
    if (!force && key === lastDraftKey) return;

    draftSeq += 1;
    var mySeq = draftSeq;
    setDrafting(true);
    setStatus('מנסח תנאי תשלום ואחריות לפי מה שכתבתם…', 'loading');

    fetch(draftUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRF-Token': csrfToken
      },
      credentials: 'same-origin',
      body: JSON.stringify(payload)
    })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          return { ok: response.ok, body: body };
        });
      })
      .then(function (result) {
        if (mySeq !== draftSeq) return;
        if (!result.ok || result.body.error) {
          setStatus(result.body.error || 'לא הצלחנו לנסח מחדש. אפשר לערוך את התנאים ידנית.', 'err');
          return;
        }
        lastDraftKey = key;
        applyDraft(result.body, force);
      })
      .catch(function () {
        if (mySeq !== draftSeq) return;
        setStatus('אין חיבור כרגע — הנוסח הקיים נשמר ואפשר לערוך אותו ידנית.', 'err');
      })
      .finally(function () {
        if (mySeq === draftSeq) setDrafting(false);
      });
  }

  function scheduleDraft(delay) {
    if (termsTouched) return;
    window.clearTimeout(draftTimer);
    draftTimer = window.setTimeout(function () { runDraft(false); }, delay || 700);
  }

  if (paymentTerms) {
    paymentTerms.addEventListener('input', function () {
      termsTouched = true;
      paymentTerms.classList.remove('is-invalid');
      setStatus('התנאים נערכים ידנית — לחצו ״נסח מחדש״ כדי לעדכן אותם לפי התיאור', 'manual');
    });
  }
  if (warrantyTerms) {
    warrantyTerms.addEventListener('input', function () {
      termsTouched = true;
      warrantyTerms.classList.remove('is-invalid');
      setStatus('האחריות נערכת ידנית — לחצו ״נסח מחדש״ כדי לעדכן אותה לפי התיאור', 'manual');
    });
  }

  if (redraftBtn) {
    redraftBtn.addEventListener('click', function () {
      termsTouched = false;
      window.clearTimeout(draftTimer);
      runDraft(true);
    });
  }

  // ------------------------------------------------------------------ Initial state & submit
  var initialMode = modeInput.value === 'free' ? 'free' : 'items';
  applyModeUI(initialMode);
  refreshRowTotals();
  renderSummary();

  form.addEventListener('submit', function () {
    var saveBtn = document.getElementById('saveQuoteBtn');
    if (!saveBtn) return;
    var label = saveBtn.querySelector('[data-save-label]');
    var original = label ? label.textContent : '';
    saveBtn.disabled = true;
    if (label) label.textContent = 'שומר את ההצעה…';
    window.setTimeout(function () {
      saveBtn.disabled = false;
      if (label) label.textContent = original;
    }, 8000);
  });
})();
