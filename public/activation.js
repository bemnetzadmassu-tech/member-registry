const card = document.querySelector("#activationCard");
const params = new URLSearchParams(location.search);
const setupToken = params.get("setup");
const prefillId = params.get("member") || "";

function esc(value) {
  return String(value ?? "").replace(
    /[&<>'"]/g,
    character => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      "'": "&#39;",
      '"': "&quot;",
    }[character])
  );
}

async function api(url, options = {}) {
  options.headers = { ...(options.headers || {}) };
  options.credentials = "same-origin";
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error || `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function renderActivate(memberId = "") {
  card.innerHTML = `
    <h1>አካውንትዎን ያስጀምሩ · Activate your account</h1>
    <div class="activation-meta">One-time setup for your first sign-in. Verify your identity using the phone number on file.</div>
    <div class="activation-note">
      Enter your Member ID and the phone number on record. If needed, enter
      only its last four digits.
    </div>
    <form id="activateForm" class="member-form" novalidate autocomplete="off">
      <label>የአባል ቁጥር · Member ID
        <input name="memberId" value="${esc(memberId)}" autocomplete="off" required>
      </label>
      <label>ስልክ ቁጥር · Phone (or last 4 digits)
        <input name="phone" type="tel" placeholder="0911917570 or 7570" autocomplete="off" required>
      </label>
      <div class="profile-actions">
        <button class="primary" type="submit">Verify &amp; continue</button>
        <button type="button" id="backToLogin">← Back to sign in</button>
      </div>
    </form>
    <div id="activationError" class="activation-error" style="display:none;margin-top:16px"></div>`;

  const form = card.querySelector("#activateForm");
  const errorBox = card.querySelector("#activationError");
  card.querySelector("#backToLogin").addEventListener("click", () => {
    const query = memberId ? `?member=${encodeURIComponent(memberId)}` : "";
    window.location.assign(`/profile.html${query}`);
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    errorBox.style.display = "none";
    const formData = new FormData(form);
    const submittedId = String(formData.get("memberId") || "").trim();
    const phone = String(formData.get("phone") || "").trim();
    if (!submittedId || !phone) {
      errorBox.textContent = "Enter your Member ID and phone number to continue.";
      errorBox.style.display = "block";
      return;
    }

    const submitButton = form.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    try {
      const data = await api("/api/profile/self-activate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ memberId: submittedId, phone }),
      });
      renderSetPassword(data.memberId, data.fullName, data.token, false);
    } catch (error) {
      errorBox.textContent = error.message;
      errorBox.style.display = "block";
      submitButton.disabled = false;
    }
  });
}

function renderSetPassword(memberId, fullName, token, isSetupLink) {
  card.innerHTML = `
    <h1>የመግቢያ ቃል ይምረጡ · Set your password</h1>
    <div class="activation-meta">Welcome, <b>${esc(fullName)}</b> (${esc(memberId)}). Choose a username and password for future sign-ins.</div>
    <form id="passwordForm" class="member-form" novalidate>
      <label>Username
        <input name="username" type="text" minlength="3" maxlength="30"
               pattern="[A-Za-z0-9][A-Za-z0-9._-]{2,29}" autocomplete="username" required>
      </label>
      <p class="activation-hint">3-30 characters; letters, numbers, periods, underscores, and hyphens.</p>
      <label>New password
        <input name="password" type="password" minlength="8" required autocomplete="new-password">
      </label>
      <label>Confirm password
        <input name="confirm" type="password" minlength="8" required autocomplete="new-password">
      </label>
      <div class="profile-actions">
        <button class="primary" type="submit">Save username &amp; password</button>
      </div>
    </form>
    <div id="passwordError" class="activation-error" style="display:none;margin-top:16px"></div>`;

  const form = card.querySelector("#passwordForm");
  const errorBox = card.querySelector("#passwordError");
  form.addEventListener("submit", async event => {
    event.preventDefault();
    errorBox.style.display = "none";
    const formData = new FormData(form);
    const username = String(formData.get("username") || "").trim();
    const password = String(formData.get("password") || "");
    const confirmation = String(formData.get("confirm") || "");
    if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{2,29}$/.test(username)) {
      errorBox.textContent = "Username must be 3-30 characters using letters, numbers, periods, underscores, or hyphens.";
      errorBox.style.display = "block";
      return;
    }
    if (password.length < 8) {
      errorBox.textContent = "Password must be at least 8 characters.";
      errorBox.style.display = "block";
      return;
    }
    if (password !== confirmation) {
      errorBox.textContent = "Passwords do not match.";
      errorBox.style.display = "block";
      return;
    }

    const submitButton = form.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    try {
      await api(
        isSetupLink ? "/api/profile/setup" : "/api/profile/self-activate/complete",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token, username, password }),
        }
      );
      window.location.assign("/profile.html?activated=1");
    } catch (error) {
      errorBox.textContent = error.message;
      errorBox.style.display = "block";
      submitButton.disabled = false;
    }
  });
}

async function loadSetupLink(token) {
  card.innerHTML = `<p class="muted">Verifying your one-time activation link…</p>`;
  try {
    const data = await api(
      `/api/profile/setup/verify?token=${encodeURIComponent(token)}`
    );
    renderSetPassword(data.memberId, data.fullName, token, true);
  } catch (error) {
    card.innerHTML = `
      <div class="activation-error">
        <b>This one-time activation link can't be used.</b><br>
        ${esc(error.message)}<br><br>
        <a href="/profile.html">Go to member sign-in</a>
      </div>`;
  }
}

if (setupToken) {
  loadSetupLink(setupToken);
} else {
  renderActivate(prefillId);
}
