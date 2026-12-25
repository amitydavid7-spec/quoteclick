document.addEventListener("DOMContentLoaded", function() {
  var btn = document.getElementById("demoBtn");
  if (btn) {
    btn.addEventListener("click", function() {
      var val = document.getElementById("demoInput").value.trim() || "עבודת התקנה ושיפוץ";
      document.getElementById("demoTitle").textContent = val;
      document.getElementById("demoOut").style.display = "block";
    });
  }
});
