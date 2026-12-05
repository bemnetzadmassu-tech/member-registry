const $ = s => document.querySelector(s);
const state = { member: null, mode: null, editable: [], readOnly: [], view: "dashboard" };

function esc(v) {
  return String(v ?? "").replace(
    /[&<>'"]/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[c])
  );
}

function getAdminToken() {
  try { return sessionStorage.getItem("adminToken") || ""; }
  catch { return ""; }
}

async function api(url, opt = {}) {
  opt.headers = { ...(opt.headers || {}) };
  const token = getAdminToken();
  if (token) opt.headers["X-Admin-Token"] = token;
  opt.credentials = "same-origin";
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  const err = new Error(j.error || `Request failed (${r.status})`);
  err.status = r.status;
  if (!r.ok) throw err;
  return j;
}

function toast(message, kind = "info", duration = 2800) {
  let stack = $("#toastStack");
  if (!stack) {
    stack = document.createElement("div");
    stack.id = "toastStack";
    stack.className = "toast-stack";
    document.body.appendChild(stack);
  }
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  const icon = kind === "success" ? "✓" : kind === "error" ? "✗" : "ℹ";
  el.innerHTML = `<span style="font-weight:700">${icon}</span><span>${esc(message)}</span>`;
  stack.appendChild(el);
  setTimeout(() => {
    el.classList.add("removing");
    setTimeout(() => el.remove(), 220);
  }, duration);
}

const FIELD_LABELS = {
  ContactNumber: "ስልክ ቁጥር · Phone",
  Email: "ኢሜይል · Email",
  Lives: "የሚኖርበት ቦታ · Country of residence",
  CurrentKefleKetema: "አሁን ያሉበት ክፍለ ከተማ · Current kefle ketema",
  CurrentWoreda: "አሁን ያለበት ወረዳ · Current woreda",
  CurrentHouseNo: "የቤት ቁጥር · House number",
  CurrentAddress: "አሁን ያለበት አድራሻ · Current address",
  CondominiumAddress: "ኮንዶሚኒየም አድራሻ · Condominium address",
  AbroadAddress: "የውጪ አድራሻ · Abroad address",
  AbroadCity: "የውጪ ከተማ · Abroad city",
  AbroadContactNumber: "የውጪ ስልክ · Abroad phone",
  OccupationType: "የስራ አይነት · Occupation",
  EducationStatus: "የትምህርት ደረጃ · Education",
};

const READ_ONLY_LABELS = {
  MemberID: "የአባል ቁጥር · Member ID",
  IDNumber: "መታወቂያ ቁጥር · ID number",
  FullName: "ሙሉ ስም · Full name",
  Gender: "ጾታ · Gender",
  Age: "እድሜ · Age",
  DateJoined: "የተመዘገበበት ቀን · Joined",
  MemberStatus: "የአባል ሁኔታ · Status",
  DeceasedStatus: "የሞት ሁኔታ · Deceased status",
  DeceasedDate: "የሞት ቀን · Deceased date",
  StatusDate: "የሁኔታ ቀን · Status date",
};

function renderLogin(prefillId = "") {
  const activationNotice = new URLSearchParams(location.search).get("activated")
    ? `<div class="profile-success">
         Account activated. Sign in with the username and password you just created.
       </div>`
    : "";
  $("#profileCard").innerHTML = `
    <div class="profile-header">
      <div>
        <h1>የአባል መግቢያ · Member sign-in</h1>
        <div class="meta">Enter your username and password.</div>
      </div>
    </div>
    ${activationNotice}
    <form id="loginForm" class="member-form" novalidate>
      <label>የመጠቀሚያ ስም · Username or Member ID
        <input name="username" value="${esc(prefillId)}" autocomplete="username" required>
      </label>
      <label>የመግቢያ ቃል · Password
        <input name="password" type="password" autocomplete="current-password" required>
      </label>
      <div class="profile-actions">
        <button class="primary" type="submit">Sign in</button>
        <button type="button" data-pwa-install hidden>Install app</button>
      </div>
    </form>
    <div id="loginError" class="profile-error" style="display:none;margin-top:16px"></div>`;

  const installButton = document.querySelector("[data-pwa-install]");
  if (installButton && window.pwaInstallAvailable) installButton.hidden = false;

  const form = $("#loginForm");
  const errBox = $("#loginError");
  form.onsubmit = async e => {
    e.preventDefault();
    errBox.style.display = "none";
    const fd = new FormData(form);
    try {
      await api("/api/profile/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: (fd.get("username") || "").trim(),
          password: fd.get("password") || "",
        }),
      });
      toast("Signed in", "success");
      history.replaceState(null, "", "/profile.html");
      state.view = "dashboard";
      await load();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.style.display = "block";
    }
  };
}

function render(member, editable) {
  if (state.mode === "cookie" && state.view === "dashboard") {
    renderMemberDashboard(member, editable);
    return;
  }
  renderMemberDetails(member, editable);
}

function renderMemberDashboard(member, editable) {
  const overview = [
    ["MemberID", "Member ID"],
    ["MemberStatus", "Membership status"],
    ["DateJoined", "Member since"],
  ].filter(([name]) => member[name] !== undefined && member[name] !== null && member[name] !== "");
  overview.push(["username", "Sign-in username"]);

  $("#profileCard").innerHTML = `
    <div class="member-dashboard">
      <header class="dashboard-hero">
        <div>
          <p class="eyebrow">MEMBER PORTAL</p>
          <h1>Welcome, ${esc(member.FullName || member.MemberID)}</h1>
          <p>Your private space for membership information and community resources.</p>
        </div>
        <span class="profile-badge badge-member">MEMBER · SELF-SERVICE</span>
      </header>
      <section class="dashboard-section" aria-labelledby="membershipHeading">
        <div class="dashboard-section-heading">
          <div>
            <h2 id="membershipHeading">Membership overview</h2>
            <p>General account information. Your detailed personal record is only shown when you open it.</p>
          </div>
        </div>
        <div class="dashboard-grid">
          ${overview.map(([name, label]) => `
            <div class="dashboard-stat">
              <small>${esc(label)}</small>
              <b>${esc(name === "username" ? (member.username || member.MemberID) : member[name])}</b>
            </div>`).join("")}
        </div>
      </section>
      <section class="dashboard-section" aria-labelledby="communityHeading">
        <div class="dashboard-section-heading">
          <div>
            <h2 id="communityHeading">Our community</h2>
            <p>Stay connected through our shared history, community activities, and member support.</p>
          </div>
          <a class="dashboard-home-link" href="/">Visit the community homepage →</a>
        </div>
        <div class="dashboard-links">
          <a href="/#about"><b>About us</b><span>Our purpose and community values</span></a>
          <a href="/#activities"><b>Activities</b><span>Community programs and gatherings</span></a>
          <a href="/#history"><b>Our history</b><span>Explore the story of our association</span></a>
          <a href="/#gallery"><b>Photo archive</b><span>Shared memories and gatherings</span></a>
        </div>
      </section>
      <section class="dashboard-section dashboard-account" aria-labelledby="accountHeading">
        <div class="dashboard-section-heading">
          <div>
            <h2 id="accountHeading">Account tools</h2>
            <p>Manage your contact information and sign-in security.</p>
          </div>
        </div>
        <div class="dashboard-actions">
          <button type="button" class="primary" id="manageDetailsButton">Manage my details</button>
          <button type="button" id="changePasswordButton" aria-expanded="false">Change password</button>
          <button type="button" data-pwa-install hidden>Install app</button>
          <button type="button" id="dashboardLogoutButton">Sign out</button>
        </div>
        <div id="changePasswordPanel" hidden></div>
      </section>
    </div>`;

  const installButton = document.querySelector("[data-pwa-install]");
  if (installButton && window.pwaInstallAvailable) installButton.hidden = false;

  $("#manageDetailsButton").addEventListener("click", () => {
    state.view = "details";
    renderMemberDetails(member, editable);
  });
  $("#changePasswordButton").addEventListener("click", event => {
    const panel = $("#changePasswordPanel");
    if (!panel.innerHTML) renderChangePassword(panel);
    panel.hidden = !panel.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  $("#dashboardLogoutButton").addEventListener("click", async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api("/api/profile/logout", { method: "POST" });
      state.member = null;
      state.mode = null;
      state.view = "dashboard";
      await load();
    } catch (error) {
      button.disabled = false;
      toast(error.message, "error", 4500);
    }
  });
}

function renderMemberDetails(member, editable) {
  const isMember = state.mode === "token" || state.mode === "cookie";
  const badge = isMember
    ? `<span class="profile-badge badge-member">MEMBER · SELF-SERVICE</span>`
    : `<span class="profile-badge badge-admin">STAFF · ADMIN MODE</span>`;

  const readOnlyEntries = Object.keys(READ_ONLY_LABELS)
    .filter(k => member[k] !== undefined && member[k] !== null && member[k] !== "")
    .map(k => `<div class="readonly-item">
        <small>${esc(READ_ONLY_LABELS[k])}</small>
        <b>${esc(member[k])}</b>
      </div>`).join("");

  const fieldsHtml = editable.map(name => {
    const label = FIELD_LABELS[name] || name;
    const value = member[name] ?? "";
    return `<label>${esc(label)}
      <input name="${esc(name)}" value="${esc(value)}"
             data-original="${esc(value)}">
    </label>`;
  }).join("");

  const notice = isMember
    ? `<div class="profile-note">
         ይህን ቅጽ በመጠቀም የእርስዎን የመገኛ መረጃ ማሻሻል ይችላሉ።
         ሌሎች መረጃዎች በቢሮ ብቻ ይሻሻላሉ።<br>
         You can update your contact details below.
         Other fields are managed by registry staff.
       </div>`
    : `<div class="profile-note">
         Staff mode: you are editing this member's record as an administrator.
       </div>`;

  const logoutBtn = state.mode === "cookie"
    ? `<div class="profile-actions" style="border-top:0;padding-top:0;margin-top:0">
         <button type="button" id="dashboardBackButton">← Member dashboard</button>
         <button type="button" id="logoutBtn" style="margin-left:auto">Sign out</button>
       </div>`
    : "";

  $("#profileCard").innerHTML = `
    <div class="profile-header">
      <div>
        <h1>${esc(member.FullName || member.MemberID)}</h1>
        <div class="meta">
          ${esc(member.MemberID)}
          ${member.Gender ? ` · ${esc(member.Gender)}` : ""}
          ${member.Age ? ` · ${esc(member.Age)}` : ""}
        </div>
      </div>
      ${badge}
    </div>
    ${logoutBtn}
    ${notice}
    ${readOnlyEntries ? `<div class="profile-section">
        <h2>Registry information (read-only)</h2>
        <div class="readonly-grid">${readOnlyEntries}</div>
      </div>` : ""}
    <div class="profile-section">
      <h2>${isMember ? "Your information" : "Editable information"}</h2>
      <form id="profileForm" class="member-form" novalidate>
        ${fieldsHtml}
        <div class="profile-actions">
          <button class="primary" type="submit" disabled>Save changes</button>
          <button type="button" id="resetBtn" disabled>Reset</button>
        </div>
      </form>
    </div>`;

  bindForm(member);
  if (state.mode === "cookie") renderChangePassword();

  const dashboardBack = $("#dashboardBackButton");
  if (dashboardBack) {
    dashboardBack.onclick = () => {
      state.view = "dashboard";
      renderMemberDashboard(member, state.editable);
    };
  }

  const logout = $("#logoutBtn");
  if (logout) {
    logout.onclick = async () => {
      try { await api("/api/profile/logout", { method: "POST" }); } catch {}
      state.member = null;
      state.mode = null;
      await load();
    };
  }
}

function renderChangePassword(container = $("#profileCard")) {
  container.insertAdjacentHTML("beforeend", `
    <div class="profile-section" id="changePwSection">
      <h2>Change password</h2>
      <form id="changePwForm" class="member-form" novalidate>
        <label>Current password
          <input name="currentPassword" type="password" autocomplete="current-password" required>
        </label>
        <label>New password (min 8 characters)
          <input name="password" type="password" autocomplete="new-password" minlength="8" required>
        </label>
        <div class="profile-actions">
          <button class="primary" type="submit">Update password</button>
        </div>
      </form>
    </div>`);
  const form = $("#changePwForm");
  form.onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(form);
    try {
      await api("/api/profile/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          currentPassword: fd.get("currentPassword") || "",
          password: fd.get("password") || "",
        }),
      });
      toast("Password updated", "success");
      form.reset();
    } catch (err) {
      toast(err.message, "error", 4500);
    }
  };
}

function bindForm(member) {
  const form = $("#profileForm");
  const submitBtn = form.querySelector('button[type="submit"]');
  const resetBtn = $("#resetBtn");
  const isDirty = () => {
    for (const i of form.querySelectorAll("input")) {
      if (i.value.trim() !== (i.dataset.original ?? "")) return true;
    }
    return false;
  };
  const syncButtons = () => {
    const d = isDirty();
    submitBtn.disabled = !d;
    resetBtn.disabled = !d;
  };
  form.addEventListener("input", syncButtons);
  resetBtn.addEventListener("click", () => {
    form.querySelectorAll("input").forEach(i => {
      i.value = i.dataset.original ?? "";
    });
    syncButtons();
  });
  form.onsubmit = async e => {
    e.preventDefault();
    if (submitBtn.classList.contains("saving")) return;
    const payload = {};
    form.querySelectorAll("input").forEach(i => {
      const v = i.value.trim();
      if (v !== (i.dataset.original ?? "")) payload[i.name] = v;
    });
    if (!Object.keys(payload).length) {
      toast("No changes to save.", "info");
      return;
    }
    submitBtn.classList.add("saving");
    submitBtn.disabled = true;
    try {
      await api(`/api/profile${location.search || ""}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      toast("Profile saved", "success");
      await load();
    } catch (err) {
      toast(err.message, "error", 4500);
      submitBtn.classList.remove("saving");
      syncButtons();
    }
  };
}

async function load() {
  const card = $("#profileCard");
  const params = new URLSearchParams(location.search);
  const setupToken = params.get("setup");
  if (setupToken) {
    window.location.replace(`/activate.html?setup=${encodeURIComponent(setupToken)}`);
    return;
  }

  try {
    const d = await api(`/api/profile${location.search || ""}`);
    state.member = { ...d.member, username: d.username || "" };
    state.mode = d.mode;
    state.editable = d.editable_fields;
    state.readOnly = d.read_only_fields;
    render(state.member, d.editable_fields);
  } catch (err) {
    if (err.status === 401 && !params.get("token")) {
      renderLogin(params.get("member") || "");
      return;
    }
    card.innerHTML = `
      <div class="profile-error">
        <b>Unable to load profile.</b><br>
        ${esc(err.message)}<br><br>
        <span class="muted">
          If you followed a link, it may have expired.
          Ask the registry office for a new one.
        </span>
      </div>`;
  }
}

load();