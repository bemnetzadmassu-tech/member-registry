const $ = s => document.querySelector(s);
const params = new URLSearchParams(location.search);
const invite = params.get("invite") || "";

function esc(v) {
  return String(v ?? "").replace(
    /[&<>'"]/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[c])
  );
}

async function api(url, opt = {}) {
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  const err = new Error(j.error || `Request failed (${r.status})`);
  err.status = r.status;
  if (!r.ok) throw err;
  return j;
}

function toast(msg, kind = "info", duration = 3000) {
  const stack = $("#toastStack");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  const icon = kind === "success" ? "✓" : kind === "error" ? "✗" : "ℹ";
  el.innerHTML = `<span style="font-weight:700">${icon}</span><span>${esc(msg)}</span>`;
  stack.appendChild(el);
  setTimeout(() => { el.classList.add("removing"); setTimeout(() => el.remove(), 220); }, duration);
}

function render() {
  const isInvite = Boolean(invite);
  const notice = isInvite
    ? `<div class="profile-note">
         You were invited to register. Please fill out this form
         and staff will review your submission.
       </div>`
    : `<div class="profile-note">
         Submit your information below. Registry staff will review
         your request and contact you when it is approved.
       </div>`;

  $("#signupCard").innerHTML = `
    <h1>የአባልነት ምዝገባ · Member sign-up</h1>
    <div class="meta">${isInvite ? "Invited registration" : "Public registration"}</div>
    ${notice}
    <form id="signupForm" class="member-form" novalidate>
      <label>ሙሉ ስም · Full name
        <input name="FullName" required>
      </label>
      <label>ጾታ · Gender
        <select name="Gender">
          <option value="">—</option>
          <option value="ወንድ">ወንድ · Male</option>
          <option value="ሴት">ሴት · Female</option>
        </select>
      </label>
      <label>እድሜ · Age
        <input name="Age" type="number" min="0" max="120">
      </label>
      <label>ስልክ ቁጥር · Phone
        <input name="ContactNumber" placeholder="09xxxxxxxx or +2519xxxxxxxx">
      </label>
      <label>ኢሜይል · Email
        <input name="Email" type="email">
      </label>
      <label>አሁን ያሉበት ክፍለ ከተማ · Current kefle ketema
        <input name="CurrentKefleKetema">
      </label>
      <label>አሁን ያለበት ወረዳ · Current woreda
        <input name="CurrentWoreda" type="number" min="0">
      </label>
      <label>የቤት ቁጥር · House number
        <input name="CurrentHouseNo">
      </label>
      <label>አሁን ያለበት አድራሻ · Current address
        <input name="CurrentAddress">
      </label>
      <label>የስራ አይነት · Occupation
        <input name="OccupationType">
      </label>
      <label>የትምህርት ደረጃ · Education
        <input name="EducationStatus">
      </label>
      <label>ተጨማሪ ማስታወሻ · Notes
        <textarea name="Notes" rows="3"></textarea>
      </label>
      <div class="profile-actions">
        <button class="primary" type="submit">Submit request</button>
      </div>
    </form>
    <div id="signupError" class="profile-error" style="display:none;margin-top:16px"></div>`;

  const form = $("#signupForm");
  const errBox = $("#signupError");
  const submitBtn = form.querySelector('button[type="submit"]');

  form.onsubmit = async e => {
    e.preventDefault();
    errBox.style.display = "none";
    submitBtn.disabled = true;

    const data = Object.fromEntries(new FormData(form));
    if (invite) data.invite = invite;

    try {
      await api("/api/signup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      $("#signupCard").innerHTML = `
        <div class="signup-success">
          <b>✅ Your request has been submitted.</b>
          Registry staff will review it shortly. You will be contacted
          when your membership is approved.
        </div>
        <p class="muted" style="margin-top:20px">
          <a href="/">Return to homepage</a>
        </p>`;
      toast("Request submitted", "success");
    } catch (err) {
      errBox.textContent = err.message;
      errBox.style.display = "block";
      submitBtn.disabled = false;
    }
  };
}

render();