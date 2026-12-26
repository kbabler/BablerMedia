const form = document.getElementById("login-form");
const errorEl = document.getElementById("login-error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorEl.hidden = true;
  const password = document.getElementById("password").value;
  const response = await fetch("/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (!response.ok) {
    errorEl.textContent = "That password did not match.";
    errorEl.hidden = false;
    return;
  }
  window.location.href = "/";
});
