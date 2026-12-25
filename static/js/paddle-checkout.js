(function () {
  var btn = document.getElementById('paddleBtn');
  if (!btn) return;
  var d = btn.dataset;
  if (!window.Paddle) {
    btn.textContent = 'התשלום לא נטען. רעננו את הדף';
    return;
  }
  if (d.token.indexOf('test_') === 0) window.Paddle.Environment.set('sandbox');
  window.Paddle.Initialize({ token: d.token });
  btn.disabled = false;
  btn.addEventListener('click', function () {
    window.Paddle.Checkout.open({
      items: [{ priceId: d.price, quantity: 1 }],
      customer: { email: d.email },
      customData: { user_id: d.uid },
      settings: { displayMode: 'overlay', theme: 'dark', successUrl: window.location.origin + '/upgrade?paid=1' }
    });
  });
})();
