/* QuoteClick — print view helpers (auto-open the print dialog once fonts are ready). */
(function () {
  'use strict';

  function fontsReady() {
    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') {
      return document.fonts.ready.catch(function () { return null; });
    }
    return Promise.resolve();
  }

  function imagesReady() {
    var images = Array.prototype.slice.call(document.images || []);
    if (!images.length) return Promise.resolve();
    return Promise.all(images.map(function (img) {
      if (img.complete) return Promise.resolve();
      return new Promise(function (resolve) {
        img.addEventListener('load', resolve, { once: true });
        img.addEventListener('error', resolve, { once: true });
        window.setTimeout(resolve, 1500);
      });
    }));
  }

  var body = document.body;
  if (body && body.dataset.page === 'print' && body.dataset.autoPrint === '1') {
    window.setTimeout(function () {
      Promise.all([fontsReady(), imagesReady()]).then(function () {
        window.setTimeout(function () { window.print(); }, 180);
      });
    }, 220);
  }

  // Close button on the print toolbar: go back where possible, otherwise try closing the tab.
  document.querySelectorAll('[data-print-close]').forEach(function (button) {
    button.addEventListener('click', function () {
      if (window.history.length > 1) {
        window.history.back();
      } else {
        window.close();
        window.setTimeout(function () {
          if (!window.closed) window.location.href = button.dataset.fallback || '/dashboard';
        }, 250);
      }
    });
  });
})();
