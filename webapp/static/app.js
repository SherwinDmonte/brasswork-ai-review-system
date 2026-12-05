// A decline needs a reason. The server checks this too; this only gives quicker feedback.
(function () {
  var form = document.getElementById("decision-form");
  if (!form) return;
  var reason = document.getElementById("reason");
  function update() {
    var chosen = form.querySelector("input[name=decision]:checked");
    reason.required = !!chosen && chosen.value === "decline";
  }
  form.addEventListener("change", update);
  update();
})();
