const $ = s => document.querySelector(s);

const state = {
  memberPage: 0,
  memberPageSize: 50,
  memberTotal: 0,

  table: "",
  tablePage: 0,
  tablePageSize: 50,
  tableTotal: 0,
  tableSearch: "",
  tableColumns: [],
  tablePrimaryKey: "",

  tableWritable: false,
  isAdmin: false,

  drawerDirty: false,
  drawerOnClose: null,
};

const RELATED_GROUPS = [
  "Spouses",
  "Children",
  "CoreFamily",
  "MemberSiblings",
  "Siblings",
  "SpouseSiblings",
  "CoreFamilySpouse",
  "SpouseSibling",
];

const PROTECTED_TABLES = new Set([
  "Members",
  "Members_new",
  "Spouses",
  "Children",
  "CoreFamily",
  "MemberSiblings",
  "Siblings",
  "SpouseSiblings",
  "CoreFamilySpouse",
  "SpouseSibling",
]);

const MEMBER_LINKED_TABLES = new Set([
  "Spouses",
  "Children",
  "CoreFamily",
  "MemberSiblings",
  "Siblings",
  "SpouseSiblings",
  "CoreFamilySpouse",
  "SpouseSibling",
]);

const DECEASED_STATUS_OPTIONS = [
  { value: "በሕወት ያሉ", label: "በሕወት ያሉ (Alive)" },
  { value: "በሕወት ያሌሉ", label: "በሕወት ያሌሉ (Deceased)" },
];

const MEMBER_STATUS_OPTIONS = [
  { value: "ንቁ", label: "ንቁ (Active)" },
  { value: "ተቀምጧል", label: "ተቀምጧል (Archived)" },
];

const MEMBER_STATUS_DEFAULT = "ንቁ";

function ensureToastStack() {
  let stack = document.getElementById("toastStack");
  if (!stack) {
    stack = document.createElement("div");
    stack.id = "toastStack";
    stack.className = "toast-stack";
    document.body.appendChild(stack);
  }
  return stack;
}

function toast(message, kind = "info", duration = 2800) {
  const stack = ensureToastStack();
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

function getAdminToken() {
  return sessionStorage.getItem("adminToken") || "";
}

function clearAdminToken() {
  sessionStorage.removeItem("adminToken");
}

async function promptForAdminPassword() {
  const dialog = $("#adminLoginDialog");
  const form = $("#adminLoginForm");
  const input = $("#adminPassword");
  const entered = await new Promise(resolve => {
    const onSubmit = event => {
      event.preventDefault();
      if (input.value) dialog.close("login");
    };
    const onClose = () => {
      form.removeEventListener("submit", onSubmit);
      const password = dialog.returnValue === "login" ? input.value : "";
      input.value = "";
      resolve(password);
    };
    dialog.returnValue = "";
    form.addEventListener("submit", onSubmit);
    dialog.addEventListener("close", onClose, { once: true });
    dialog.showModal();
    input.focus();
  });
  if (!entered) return false;
  try {
    await api("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: entered }),
    });
    clearAdminToken();
    state.isAdmin = true;
    toast("Admin signed in", "success");
    refreshSignupBadge();
    return true;
  } catch (e) {
    toast(e.message, "error");
    return false;
  }
}

$("#adminLoginCancel").addEventListener("click", () => {
  $("#adminLoginDialog").close();
});

function show(id) {
  document.querySelectorAll(".view").forEach(x => x.classList.remove("active"));
  $("#" + id).classList.add("active");
  document.querySelectorAll("nav button").forEach(x =>
    x.classList.toggle("active", x.dataset.view === id)
  );
  if (id === "members") loadMembers();
  if (id === "database") loadTables();
  if (id === "dashboard") dashboard();
  if (id === "signups") loadSignups();
}

document.querySelectorAll("nav button").forEach(b => (b.onclick = () => show(b.dataset.view)));

function requiresAdmin(url, method) {
  const path = new URL(url, location.origin).pathname;
  if (
    path === "/api/members" ||
    path.startsWith("/api/members/") ||
    path === "/api/table" ||
    path.startsWith("/api/table/") ||
    path === "/api/import/csv" ||
    path === "/api/admin/notify" ||
    (path === "/api/profile/password" && method === "POST")
  ) {
    return true;
  }
  if (path === "/api/signup") return method !== "POST";
  return path.startsWith("/api/signup/");
}

async function api(url, opt = {}) {
  const method = (opt.method || "GET").toUpperCase();
  const path = new URL(url, location.origin).pathname;
  const adminRequired = requiresAdmin(url, method);
  const headers = { ...(opt.headers || {}) };
  const token = getAdminToken();

  if (token && (adminRequired || path === "/api/admin/status")) {
    headers["X-Admin-Token"] = token;
  }

  const requestOptions = { ...opt, headers };
  let r = await fetch(url, requestOptions);

  if (adminRequired && r.status === 401) {
    const ok = await promptForAdminPassword();
    if (!ok) throw Error("Admin password required.");
    const refreshedToken = getAdminToken();
    if (refreshedToken) {
      requestOptions.headers["X-Admin-Token"] = refreshedToken;
    } else {
      delete requestOptions.headers["X-Admin-Token"];
    }
    r = await fetch(url, requestOptions);
  }

  const j = await r.json();
  if (!r.ok) throw Error(j.error || "Request failed");
  return j;
}

function esc(v) {
  return String(v).replace(
    /[&<>'"]/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[c])
  );
}

function card(label, value) {
  return `<div class="card"><b>${esc(value)}</b><span>${esc(label)}</span></div>`;
}

function renderSelect(name, value, options, defaultValue, attrs = "") {
  const current = options.some(o => o.value === value) ? value : defaultValue;
  return `<select name="${esc(name)}" ${attrs}>
    ${options.map(o =>
      `<option value="${esc(o.value)}" ${o.value === current ? "selected" : ""}>${esc(o.label)}</option>`
    ).join("")}
  </select>`;
}

function renderDeceasedSelect(name, value, attrs = "") {
  return renderSelect(name, value, DECEASED_STATUS_OPTIONS, "በሕወት ያሉ", attrs);
}

function renderMemberStatusSelect(name, value, attrs = "") {
  return renderSelect(name, value, MEMBER_STATUS_OPTIONS, MEMBER_STATUS_DEFAULT, attrs);
}

function inlineStatusSelect(columnName, recordId, value, options, defaultValue) {
  const current = options.some(o => o.value === value) ? value : defaultValue;
  return `<td class="select-cell" data-col="${esc(columnName)}" data-row="${esc(String(recordId ?? ""))}">
    <select class="inline-select"
            data-col="${esc(columnName)}"
            data-row="${esc(String(recordId ?? ""))}"
            data-original="${esc(current)}">
      ${options.map(o =>
        `<option value="${esc(o.value)}" ${o.value === current ? "selected" : ""}>${esc(o.value)}</option>`
      ).join("")}
    </select>
  </td>`;
}

function openDrawer(html, options = {}) {
  $("#drawerContent").innerHTML = html;
  $("#drawer").classList.add("open");
  state.drawerDirty = false;
  state.drawerOnClose = options.onClose || null;

  setTimeout(() => {
    const first = $("#drawerContent input, #drawerContent select");
    if (first) first.focus();
  }, 50);
}

function closeDrawer({ force = false } = {}) {
  if (state.drawerDirty && !force) {
    if (!confirm("You have unsaved changes. Discard them?")) return;
  }
  $("#drawer").classList.remove("open");
  state.drawerDirty = false;
  const cb = state.drawerOnClose;
  state.drawerOnClose = null;
  if (cb) cb();
}

function markDrawerDirty() {
  state.drawerDirty = true;
}

async function dashboard() {
  const s = await api("/api/stats");

  const cards = [
    card("Total members", s.total),
    card("ወንድ · Male", s.male),
    card("ሴት · Female", s.female),
    card("Other / unclassified", s.gender_other ?? 0),
    card("ተቀምጧል · Archived", s.archived ?? 0),
    card("ንቁ · Active", s.active ?? s.total - (s.archived ?? 0)),
  ];
  $("#stats").innerHTML = cards.join("");

  const breakdown = Array.isArray(s.deceased_status_breakdown)
    ? s.deceased_status_breakdown
    : [];
  $("#deceasedBreakdown").innerHTML = breakdown.length
    ? breakdown.map(row =>
        `<div class="table-chip"><b>${esc(row.count)}</b><span>${esc(row.status)}</span></div>`
      ).join("")
    : `<p class="muted">No DeceasedStatus column in this database.</p>`;

  const t = await api("/api/tables");
  $("#tableSummary").innerHTML = t.tables
    .map(x =>
      `<div class="table-chip"><b>${esc(x.name)}</b><span>${esc(x.count)} records · ${esc(x.columns)} columns</span></div>`
    ).join("");
}

async function loadMembers() {
  const search = $("#search").value || "";
  const gender = $("#gender").value;
  const status = $("#status").value;
  const limit = state.memberPageSize;
  const offset = state.memberPage * limit;

  const url =
    `/api/members?search=${encodeURIComponent(search)}` +
    `&gender=${encodeURIComponent(gender)}` +
    `&status=${encodeURIComponent(status)}` +
    `&limit=${limit}&offset=${offset}`;

  const d = await api(url);
  state.memberTotal = d.total;

  $("#memberCount").textContent = `${d.total} records`;

  const pages = Math.max(1, Math.ceil(d.total / limit));
  $("#pagerLabel").textContent = `Page ${state.memberPage + 1} of ${pages}`;
  $("#prevPage").disabled = state.memberPage === 0;
  $("#nextPage").disabled = (state.memberPage + 1) * limit >= d.total;

  $("#membersTable tbody").innerHTML = d.rows
    .map(r => `<tr>
      <td><b>${esc(r.MemberID ?? "")}</b></td>
      <td>${esc(r.FullName || "")}</td>
      <td>${esc(r.Gender || "")}</td>
      <td>${esc(r.Age ?? "")}</td>
      <td>${esc(r.ContactNumber || "")}</td>
      <td>${esc(r.CurrentKefleKetema || r.CurrentWoreda || r.CurrentAddress || "")}</td>
      <td><button class="row-action" data-action="open-member" data-id="${esc(r.MemberID ?? "")}">ዝርዝር</button></td>
    </tr>`)
    .join("");
}

const editFields = [
  "FullName",
  "Gender",
  "Age",
  "ContactNumber",
  "Email",
  "CurrentAddress",
  "CurrentKefleKetema",
  "CurrentWoreda",
  "DeceasedStatus",
  "MemberStatus",
];

function memberForm(member = {}) {
  const creating = !member.MemberID;
  return `
    <p class="eyebrow">${creating ? "NEW MEMBER" : "EDIT MEMBER"}</p>
    <h1>${creating ? "አዲስ አባል" : esc(member.FullName || member.MemberID)}</h1>
    <form id="memberForm" class="member-form" novalidate>
      <label>Member ID
        <input name="MemberID" value="${esc(member.MemberID || "")}" ${creating ? "" : "readonly"} required>
      </label>
      ${editFields.map(k => {
        if (k === "DeceasedStatus") {
          return `<label>${esc(k)} ${renderDeceasedSelect(k, member[k] || "በሕወት ያሉ")}</label>`;
        }
        if (k === "MemberStatus") {
          return `<label>${esc(k)} ${renderMemberStatusSelect(k, member[k] || MEMBER_STATUS_DEFAULT)}</label>`;
        }
        return `<label>${esc(k)}
          <input name="${k}" value="${esc(member[k] ?? "")}" ${k === "FullName" ? "required" : ""}>
        </label>`;
      }).join("")}
      <div class="form-actions">
        <button class="primary" type="submit" disabled>Save member</button>
        <button type="button" data-action="close-drawer">Cancel</button>
      </div>
    </form>`;
}

function bindMemberForm(id = "") {
  const form = $("#memberForm");
  const submitBtn = form.querySelector('button[type="submit"]');
  const initialObj = Object.fromEntries(new FormData(form));

  const isDirty = () => {
    const current = Object.fromEntries(new FormData(form));
    return Object.keys(initialObj).some(k => (current[k] ?? "") !== (initialObj[k] ?? ""));
  };

  form.addEventListener("input", () => {
    const dirty = isDirty();
    submitBtn.disabled = !dirty;
    if (dirty) markDrawerDirty();
    else state.drawerDirty = false;
  });
  form.addEventListener("change", () => form.dispatchEvent(new Event("input")));

  form.onsubmit = async e => {
    e.preventDefault();
    if (submitBtn.classList.contains("saving")) return;

    submitBtn.classList.add("saving");
    submitBtn.disabled = true;

    const data = Object.fromEntries(new FormData(form));
    try {
      await api(id ? "/api/members/" + encodeURIComponent(id) : "/api/members", {
        method: id ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      toast(id ? "Member updated" : "Member created", "success");
      state.drawerDirty = false;
      closeDrawer({ force: true });
      await loadMembers();
      await dashboard();
    } catch (err) {
      toast(err.message, "error", 4000);
      submitBtn.classList.remove("saving");
      submitBtn.disabled = false;
    }
  };
}

async function openMember(id) {
  if (!id || typeof id !== "string" || !id.trim()) {
    toast("Invalid member ID", "error");
    return;
  }

  try {
    const d = await api("/api/members/" + encodeURIComponent(id));
    const m = d.member;
    const related = d.related || {};

    let html = `
      <p class="eyebrow">MEMBER DETAIL</p>
      <h1>${esc(m.FullName || id)}</h1>
      <div class="detail-grid">
        ${Object.entries(m).map(([k, v]) =>
          `<div class="detail"><small>${esc(k)}</small>${esc(v ?? "")}</div>`
        ).join("")}
      </div>`;

    for (const group of RELATED_GROUPS) {
      const rows = related[group] || [];
      html += `<div class="related">
        <h3>${esc(group)} · ${rows.length}</h3>
        ${rows.length
          ? rows.slice(0, 12).map(r =>
              `<div class="detail">${Object.entries(r)
                .map(([k, v]) => `<b>${esc(k)}:</b> ${esc(v ?? "")}`)
                .join(" · ")}</div>`
            ).join("") +
            (rows.length > 12 ? `<p class="muted">Showing 12 of ${rows.length}.</p>` : "")
          : `<p class="muted">No related records.</p>`}
      </div>`;
    }

    html += `<div class="form-actions">
  <button class="primary" data-action="edit-member" data-id="${esc(id)}">Edit member</button>
  <button data-action="open-profile" data-id="${esc(id)}">Profile page →</button>
  <button data-action="generate-profile-link" data-id="${esc(id)}">Copy share link</button>
  <button data-action="set-member-password" data-id="${esc(id)}">Set password</button>
  <button data-action="regenerate-setup" data-id="${esc(id)}">Reset setup link</button>
  <button data-action="archive-member" data-id="${esc(id)}">Archive member</button>
</div>`;

    openDrawer(html);
  } catch (err) {
    toast(`Member "${id}" not found — it may have been deleted, or its MemberID is incorrect.`, "error", 5000);
  }
}

async function archiveMember(id) {
  if (!confirm("Archive this member?")) return;
  try {
    await api("/api/members/" + encodeURIComponent(id), { method: "DELETE" });
    toast("Member archived", "success");
    closeDrawer({ force: true });
    loadMembers();
    dashboard();
  } catch (e) {
    toast(e.message, "error");
  }
}

async function openRowDetail(tableName, recordId) {
  try {
    const d = await api(
      `/api/table?name=${encodeURIComponent(tableName)}&limit=500&offset=0`
    );

    const pk = d.primary_key || (d.columns[0] ? d.columns[0].name : "");
    const row = d.rows.find(r => String(r[pk] ?? "") === String(recordId));

    if (!row) {
      toast(`Row "${recordId}" not found in ${tableName}.`, "error", 4000);
      return;
    }

    const memberId = row.MemberID;
    const hasValidMember =
      MEMBER_LINKED_TABLES.has(tableName) &&
      memberId !== null &&
      memberId !== undefined &&
      String(memberId).trim() !== "";

    const title =
      row.FullName || row.Name || row[pk] || `${tableName} row`;

    let html = `
      <p class="eyebrow">${esc(tableName.toUpperCase())} · ROW DETAIL</p>
      <h1>${esc(title)}</h1>
      <div class="detail-grid">
        ${d.columns
          .map(c => {
            const v = row[c.name];
            return `<div class="detail">
              <small>${esc(c.name)}</small>${esc(v ?? "")}
            </div>`;
          })
          .join("")}
      </div>`;

    const actions = [];

    if (hasValidMember) {
      actions.push(
        `<button class="primary"
                 data-action="open-member"
                 data-id="${esc(String(memberId))}">
          Member ${esc(String(memberId))} →
        </button>`
      );
    }

    if (state.tableWritable && state.isAdmin) {
      actions.push(
        `<button data-action="edit-row-form"
                 data-table="${esc(tableName)}"
                 data-id="${esc(String(recordId))}">
          Edit this row
        </button>`
      );
      actions.push(
        `<button data-action="delete-row"
                 data-table="${esc(tableName)}"
                 data-id="${esc(String(recordId))}"
                 style="color:#a33">
          Delete this row
        </button>`
      );
    }

    if (actions.length) {
      html += `<div class="form-actions">${actions.join("")}</div>`;
    }

    openDrawer(html);
  } catch (err) {
    toast(err.message, "error", 4000);
  }
}

async function loadTables() {
  const d = await api("/api/tables");
  $("#tableList").innerHTML = d.tables
    .map(
      t => `<button class="table-btn" data-action="open-table" data-table="${esc(
        t.name
      )}">${esc(t.name)} <span style="float:right;color:#888">${esc(
        t.count
      )}</span></button>`
    )
    .join("");
}

function tableSkeleton(colCount = 4, rows = 5) {
  return `<table><thead><tr>
    ${Array.from({ length: colCount }).map(() => `<th><span class="skeleton"></span></th>`).join("")}
  </tr></thead><tbody>
    ${Array.from({ length: rows }).map(() =>
      `<tr class="row-skeleton">${Array.from({ length: colCount }).map(() => `<td><span class="skeleton"></span></td>`).join("")}</tr>`
    ).join("")}
  </tbody></table>`;
}

async function openTable(t) {
  state.table = t;
  state.tablePage = 0;
  state.tableSearch = "";
  state.tableWritable = !PROTECTED_TABLES.has(t);

  document.querySelectorAll(".table-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.table === t);
  });

  $("#tableToolbar").style.display = "flex";
  $("#tablePager").style.display = "flex";

  const canNew = state.tableWritable && state.isAdmin;
  $("#newRowBtn").style.display = canNew ? "inline-block" : "none";

  const search = $("#tableSearch");
  search.value = "";
  search.placeholder = `Search ${t}…`;

  $("#genericTable").innerHTML = tableSkeleton();
  await loadTablePage();
  $("#newRowBtn").style.display =
    state.tableWritable && state.isAdmin ? "inline-block" : "none";
}

async function loadTablePage() {
  if (!state.table) return;

  const limit = state.tablePageSize;
  const offset = state.tablePage * limit;
  const search = state.tableSearch || "";

  const url =
    `/api/table?name=${encodeURIComponent(state.table)}` +
    `&limit=${limit}&offset=${offset}` +
    (search ? `&search=${encodeURIComponent(search)}` : "");

  const d = await api(url);

  state.tableColumns = d.columns;
  state.tableTotal = d.count;
  state.tablePrimaryKey = d.primary_key || (d.columns[0] ? d.columns[0].name : "");

  const pages = Math.max(1, Math.ceil(d.count / limit));
  $("#tablePagerLabel").textContent = `Page ${state.tablePage + 1} of ${pages}`;
  $("#prevTablePage").disabled = state.tablePage === 0;
  $("#nextTablePage").disabled = (state.tablePage + 1) * limit >= d.count;

  const mode =
    !state.tableWritable
      ? " · read-only (protected)"
      : state.isAdmin
      ? " · editable"
      : " · read-only (admin login required)";

  $("#tableHeader").innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:end;margin-bottom:10px">
      <div>
        <h2 style="margin:0">${esc(state.table)}</h2>
        <p class="muted" style="margin:4px 0 0">${esc(d.count)} records · ${esc(
    d.columns.length
  )} columns${mode}</p>
      </div>
    </div>`;

  const pk = state.tablePrimaryKey;
  const canEditCells = state.tableWritable && state.isAdmin;
  const isMembersTable = state.table === "Members";
  const isFamilyTable = MEMBER_LINKED_TABLES.has(state.table);

  $("#genericTable").innerHTML = `
    <table>
      <thead><tr>
        ${d.columns.map(c => `<th>${esc(c.name)}</th>`).join("")}
        <th></th>
      </tr></thead>
      <tbody>
        ${
          d.rows.length
            ? d.rows
                .map(r => {
                  const rowId = r[pk];
                  const memberId = r.MemberID;
                  const hasValidMember =
                    isFamilyTable &&
                    memberId !== null &&
                    memberId !== undefined &&
                    String(memberId).trim() !== "";

                  let actions = "";

                  if (isMembersTable) {
                    if (
                      memberId !== null &&
                      memberId !== undefined &&
                      String(memberId).trim() !== ""
                    ) {
                      actions += `<button class="row-action"
                        data-action="open-member"
                        data-id="${esc(String(memberId))}">ዝርዝር</button>`;
                    }
                  } else {
                    actions += `<button class="row-action"
                      data-action="open-row-detail"
                      data-table="${esc(state.table)}"
                      data-id="${esc(String(rowId ?? ""))}">ዝርዝር</button>`;

                    if (hasValidMember) {
                      actions += ` <button class="row-action"
                        data-action="open-member"
                        data-id="${esc(String(memberId))}">Member →</button>`;
                    }
                  }

                  if (canEditCells) {
                    actions += ` <button class="row-action"
                      data-action="delete-row"
                      data-table="${esc(state.table)}"
                      data-id="${esc(String(rowId ?? ""))}"
                      style="color:#a33">Delete</button>`;
                  }

                  return `<tr>
                    ${d.columns
                      .map(c => {
                        const isPk = c.name === pk;
                        const editable = canEditCells && !isPk;

                        if (c.name === "DeceasedStatus" && editable) {
                          return inlineStatusSelect(
                            c.name,
                            rowId,
                            r[c.name] || "በሕወት ያሉ",
                            DECEASED_STATUS_OPTIONS,
                            "በሕወት ያሉ"
                          );
                        }
                        if (c.name === "MemberStatus" && editable) {
                          return inlineStatusSelect(
                            c.name,
                            rowId,
                            r[c.name] || MEMBER_STATUS_DEFAULT,
                            MEMBER_STATUS_OPTIONS,
                            MEMBER_STATUS_DEFAULT
                          );
                        }
                        if (
                          c.name === "DeceasedStatus" ||
                          c.name === "MemberStatus"
                        ) {
                          return `<td class="readonly">${esc(r[c.name] ?? "")}</td>`;
                        }

                        const cls = editable ? "editable" : "readonly";
                        return `<td class="${cls}"
                                     data-col="${esc(c.name)}"
                                     data-row="${esc(String(rowId ?? ""))}"
                                     data-original="${esc(String(r[c.name] ?? ""))}"
                                     ${editable ? `contenteditable="true" spellcheck="false"` : ""}>
                                  ${esc(r[c.name] ?? "")}
                                </td>`;
                      })
                      .join("")}
                    <td style="white-space:nowrap">${actions}</td>
                  </tr>`;
                })
                .join("")
            : `<tr><td colspan="${d.columns.length + 1}" class="empty">No records.</td></tr>`
        }
      </tbody>
    </table>`;
}

document.addEventListener("keydown", e => {
  if (e.ctrlKey && e.key === "s") {
    const form = $("#memberForm") || $("#rowForm");
    if (form) {
      e.preventDefault();
      form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    }
    return;
  }
  if (e.key === "Escape") {
    if ($("#drawer").classList.contains("open")) {
      e.preventDefault();
      closeDrawer();
    }
    return;
  }
  if (!e.target.classList || !e.target.classList.contains("editable")) return;
  if (e.key === "Enter") {
    e.preventDefault();
    e.target.blur();
  } else if (e.key === "Escape") {
    e.preventDefault();
    e.target.textContent = e.target.dataset.original;
    e.target.blur();
  }
});

document.addEventListener("focusout", async e => {
  const cell = e.target;
  if (!cell.classList || !cell.classList.contains("editable")) return;

  const recordId = cell.dataset.row;
  const columnName = cell.dataset.col;
  const original = cell.dataset.original ?? "";
  const newValue = cell.textContent.trim();

  if (newValue === original) return;
  if (!state.tableWritable || !state.isAdmin) {
    cell.textContent = original;
    return;
  }

  cell.classList.add("saving");
  try {
    await api(
      `/api/table/${encodeURIComponent(state.table)}/${encodeURIComponent(recordId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [columnName]: newValue }),
      }
    );
    cell.dataset.original = newValue;
    cell.classList.remove("saving");
    cell.classList.add("saved");
    setTimeout(() => cell.classList.remove("saved"), 900);
  } catch (err) {
    cell.classList.remove("saving");
    cell.classList.add("error");
    cell.textContent = original;
    setTimeout(() => cell.classList.remove("error"), 900);
    toast(`Save failed: ${err.message}`, "error", 4000);
  }
});

document.addEventListener("change", async e => {
  const sel = e.target;
  if (!sel.classList || !sel.classList.contains("inline-select")) return;

  const recordId = sel.dataset.row;
  const columnName = sel.dataset.col;
  const original = sel.dataset.original ?? "";
  const newValue = sel.value;

  if (newValue === original) return;
  if (!state.isAdmin) {
    sel.value = original;
    return;
  }

  try {
    await api(
      `/api/table/${encodeURIComponent(state.table)}/${encodeURIComponent(recordId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [columnName]: newValue }),
      }
    );
    sel.dataset.original = newValue;
    sel.classList.add("saved");
    setTimeout(() => sel.classList.remove("saved"), 900);
  } catch (err) {
    sel.value = original;
    toast(`Save failed: ${err.message}`, "error", 4000);
  }
});

async function openRowForm(tableName, recordId = "") {
  const d = await api(
    `/api/table?name=${encodeURIComponent(tableName)}&limit=500&offset=0`
  );
  const pk = d.primary_key || (d.columns[0] ? d.columns[0].name : "");
  const cols = d.columns.map(c => c.name);
  if (!cols.length) return;

  const editing = recordId !== "";
  const existing = editing
    ? d.rows.find(r => String(r[pk] ?? "") === String(recordId))
    : null;

  if (editing && !existing) {
    toast("Row not found.", "error");
    return;
  }

  const fieldsHtml = cols
    .map(name => {
      const value = existing ? existing[name] : "";
      const readonly = editing && name === pk;

      if (name === "DeceasedStatus") {
        return `<label>${esc(name)} ${renderDeceasedSelect(
          name,
          value || "በሕወት ያሉ"
        )}</label>`;
      }
      if (name === "MemberStatus") {
        return `<label>${esc(name)} ${renderMemberStatusSelect(
          name,
          value || MEMBER_STATUS_DEFAULT
        )}</label>`;
      }
      return `<label>${esc(name)}
        <input name="${esc(name)}" value="${esc(value ?? "")}" ${
        readonly ? "readonly" : ""
      }>
      </label>`;
    })
    .join("");

  openDrawer(`
    <p class="eyebrow">${editing ? "EDIT ROW" : "NEW ROW"}</p>
    <h1>${esc(tableName)}</h1>
    <form id="rowForm" class="member-form" novalidate>
      ${fieldsHtml}
      <div class="form-actions">
        <button class="primary" type="submit">${editing ? "Save" : "Insert"}</button>
        <button type="button" data-action="close-drawer">Cancel</button>
      </div>
    </form>`);

  const form = $("#rowForm");
  form.addEventListener("input", () => markDrawerDirty());

  form.onsubmit = async e => {
    e.preventDefault();
    const btn = form.querySelector('button[type="submit"]');
    if (btn.classList.contains("saving")) return;
    btn.classList.add("saving");
    btn.disabled = true;

    const data = Object.fromEntries(new FormData(e.target));
    if (editing) delete data[pk];

    try {
      const url = editing
        ? `/api/table/${encodeURIComponent(tableName)}/${encodeURIComponent(recordId)}`
        : `/api/table/${encodeURIComponent(tableName)}`;
      await api(url, {
        method: editing ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      toast(editing ? "Row updated" : "Row inserted", "success");
      state.drawerDirty = false;
      closeDrawer({ force: true });
      await loadTablePage();
      await dashboard();
    } catch (err) {
      toast(err.message, "error", 4000);
      btn.classList.remove("saving");
      btn.disabled = false;
    }
  };
}

async function deleteRow(tableName, recordId) {
  if (!confirm(`Delete row "${recordId}" from ${tableName}?`)) return;
  try {
    await api(
      `/api/table/${encodeURIComponent(tableName)}/${encodeURIComponent(recordId)}`,
      { method: "DELETE" }
    );
    toast("Row deleted", "success");
    closeDrawer({ force: true });
    await loadTablePage();
    await dashboard();
  } catch (e) {
    toast(e.message, "error");
  }
}

async function backupDatabase() {
  try {
    const d = await api("/api/backup", { method: "POST" });
    toast("Backup created: " + d.file, "success", 4000);
  } catch (e) {
    toast(e.message, "error");
  }
}

async function importCsv() {
  const result = $("#importResult");
  try {
    const d = await api("/api/import/csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        table: $("#importTable").value,
        csv: $("#csvText").value,
      }),
    });
    result.innerHTML = `<p style="color:#286b42">Imported ${esc(
      d.rowsInserted
    )} rows into <b>${esc(d.table)}</b>.</p>`;
    toast(`Imported ${d.rowsInserted} rows`, "success");
    loadTables();
    dashboard();
  } catch (e) {
    result.innerHTML = `<p style="color:#a33">${esc(e.message)}</p>`;
    toast(e.message, "error");
  }
}

async function refreshSignupBadge() {
  if (!state.isAdmin) {
    const el = $("#navSignups");
    if (el) el.hidden = true;
    return;
  }
  try {
    const d = await api("/api/signup?status=pending");
    const n = d.pendingCount || 0;
    const el = $("#navSignups");
    if (el) {
      el.hidden = false;
      el.textContent = n > 0 ? `Signups (${n})` : "Signups";
    }
  } catch {
    const el = $("#navSignups");
    if (el) el.hidden = true;
  }
}

async function loadSignups() {
  const filterEl = $("#signupFilter");
  const status = filterEl ? filterEl.value : "pending";
  try {
    const d = await api(`/api/signup?status=${encodeURIComponent(status)}`);
    const countEl = $("#signupCount");
    if (countEl) {
      countEl.textContent =
        `${d.pendingCount} pending · showing ${d.requests.length} ${status}`;
    }
    const tbody = document.querySelector("#signupTable tbody");
    if (!tbody) return;
    tbody.innerHTML = d.requests.length
      ? d.requests.map(r => `
          <tr>
            <td><b>#${r.RequestID}</b></td>
            <td>${esc(r.FullName)}</td>
            <td>${esc(r.ContactNumber || "—")}</td>
            <td>${esc(r.SubmittedAt)}</td>
            <td>${esc(r.Status)}${r.InvitedBy ? ` (invited by ${esc(r.InvitedBy)})` : ""}</td>
            <td style="white-space:nowrap">
              ${r.Status === "pending" ? `
                <button class="row-action" data-action="approve-signup" data-id="${r.RequestID}">Approve</button>
                <button class="row-action" data-action="reject-signup" data-id="${r.RequestID}" style="color:#a33">Reject</button>
              ` : r.Status === "approved" ? `
                <span class="muted">→ ${esc(r.CreatedMemberID || "")}</span>
                <button class="row-action" data-action="reopen-signup" data-id="${r.RequestID}">Reopen</button>
                <button class="row-action" data-action="regenerate-setup" data-id="${esc(r.CreatedMemberID || "")}">Reset setup link</button>
              ` : `
                <span class="muted">${esc(r.RejectReason || "")}</span>
              `}
            </td>
          </tr>`).join("")
      : `<tr><td colspan="6" class="empty">No requests.</td></tr>`;
  } catch (e) {
    toast(e.message, "error");
  }
}

document.addEventListener("click", async e => {
  const el = e.target.closest("[data-action]");
  if (!el) return;
  const action = el.dataset.action;

  if (action === "open-member") return openMember(el.dataset.id);
  if (action === "open-row-detail") return openRowDetail(el.dataset.table, el.dataset.id);
  if (action === "archive-member") return archiveMember(el.dataset.id);

  if (action === "edit-member") {
    const d = await api("/api/members/" + encodeURIComponent(el.dataset.id));
    openDrawer(memberForm(d.member));
    bindMemberForm(el.dataset.id);
    return;
  }

  if (action === "edit-row-form") {
    return openRowForm(el.dataset.table, el.dataset.id);
  }

  if (action === "open-profile") {
    const id = el.dataset.id;
    if (!id) return;
    window.open(`/profile.html?member=${encodeURIComponent(id)}`, "_blank");
    return;
  }

  if (action === "generate-profile-link") {
    const id = el.dataset.id;
    try {
      const d = await api("/api/profile/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ memberId: id }),
      });
      const full = `${location.origin}${d.url}`;
      try { await navigator.clipboard.writeText(full); } catch {}
      prompt(
        `Profile link for ${id} (valid ${d.ttlHours}h, until ${d.expiresAt}):`,
        full
      );
      toast("Profile link copied", "success");
    } catch (e) {
      toast(e.message, "error", 4000);
    }
    return;
  }

  if (action === "set-member-password") {
    const id = el.dataset.id;
    if (!id) return;
    if (!confirm(`Generate a temporary password for ${id}?\n\nThis replaces any existing password.`)) return;
    try {
      const d = await api("/api/profile/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ memberId: id }),
      });
      prompt(
        `Temporary password for ${id} (show this to the member once):`,
        d.password
      );
      toast("Temporary password generated", "success");
    } catch (e) {
      toast(e.message, "error", 4500);
    }
    return;
  }

  if (action === "regenerate-setup") {
    const id = el.dataset.id;
    try {
      const d = await api("/api/profile/setup/regenerate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ memberId: id }),
      });
      const full = `${location.origin}${d.setupUrl}`;
      try { await navigator.clipboard.writeText(full); } catch {}
      prompt(`Setup link for ${id} (valid until ${d.setupExpiresAt}):`, full);
      toast("Setup link copied", "success");
    } catch (e) {
      toast(e.message, "error", 4500);
    }
    return;
  }

  if (action === "approve-signup") {
    if (!confirm(`Approve signup request #${el.dataset.id}?\n\nA new MemberID will be minted.`)) return;
    try {
      const d = await api(`/api/signup/${el.dataset.id}/approve`, { method: "POST" });
      const full = `${location.origin}${d.setupUrl}`;
      try { await navigator.clipboard.writeText(full); } catch {}
      prompt(
        `${d.memberId} created.\n\nGive this setup link to the member (valid until ${d.setupExpiresAt}):`,
        full
      );
      toast(`Approved as ${d.memberId} — setup link copied`, "success");
      loadSignups();
      refreshSignupBadge();
    } catch (e) {
      toast(e.message, "error", 4500);
    }
    return;
  }

  if (action === "reject-signup") {
    const reason = prompt(`Reason for rejecting #${el.dataset.id}?`, "Incomplete information");
    if (!reason) return;
    try {
      await api(`/api/signup/${el.dataset.id}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason }),
      });
      toast("Rejected", "info");
      loadSignups();
      refreshSignupBadge();
    } catch (e) {
      toast(e.message, "error");
    }
    return;
  }

  if (action === "reopen-signup") {
    if (!confirm(`Reopen #${el.dataset.id}? The created Members row will be deleted.`)) return;
    try {
      await api(`/api/signup/${el.dataset.id}/reopen`, { method: "POST" });
      toast("Reopened", "info");
      loadSignups();
      refreshSignupBadge();
    } catch (e) {
      toast(e.message, "error");
    }
    return;
  }

  if (action === "invite-member") {
    try {
      const d = await api("/api/signup/invite", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invitedBy: "admin", hint: "" }),
      });
      const full = `${location.origin}${d.url}`;
      try { await navigator.clipboard.writeText(full); } catch {}
      prompt(`Invite link (valid ${d.ttlHours}h, until ${d.expiresAt}):`, full);
      toast("Invite link copied", "success");
    } catch (e) {
      toast(e.message, "error");
    }
    return;
  }

  if (action === "close-drawer") return closeDrawer();
  if (action === "open-table") return openTable(el.dataset.table);
  if (action === "backup") return backupDatabase();
  if (action === "send-telegram") {
    const message = $("#telegramMessage").value.trim();
    if (!message) {
      toast("Enter a message to send.", "error");
      return;
    }
    if (!confirm(`Send this message to the configured Telegram chat?\n\n${message}`)) return;
    try {
      const result = await api("/api/admin/notify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });
      toast(result.message || "Sent to Telegram!", "success");
      $("#telegramMessage").value = "";
    } catch (e) {
      toast(e.message, "error");
    }
    return;
  }
  if (action === "new-member") {
    openDrawer(memberForm());
    bindMemberForm();
    return;
  }
  if (action === "show-members") return show("members");
  if (action === "import-csv") return importCsv();

  if (action === "new-row") {
    if (!state.isAdmin) {
      toast("Admin login required", "error");
      return;
    }
    if (!state.table || !state.tableWritable) return;
    return openRowForm(state.table);
  }

  if (action === "delete-row") {
    if (!state.isAdmin) {
      toast("Admin login required", "error");
      return;
    }
    return deleteRow(el.dataset.table, el.dataset.id);
  }

  if (action === "prev-page") {
    if (state.memberPage > 0) {
      state.memberPage--;
      loadMembers();
    }
    return;
  }
  if (action === "next-page") {
    state.memberPage++;
    loadMembers();
    return;
  }
  if (action === "prev-table-page") {
    if (state.tablePage > 0) {
      state.tablePage--;
      loadTablePage();
    }
    return;
  }
  if (action === "next-table-page") {
    state.tablePage++;
    loadTablePage();
    return;
  }

  if (action === "admin-login") {
    await promptForAdminPassword();
    return;
  }
  if (action === "admin-logout") {
    try {
      await api("/api/admin/logout", { method: "POST" });
      clearAdminToken();
      state.isAdmin = false;
      toast("Signed out of admin portal", "info");
      refreshSignupBadge();
    } catch (e) {
      toast(e.message, "error");
    }
    return;
  }
});

$("#search").addEventListener("input", () => {
  clearTimeout(window.st);
  window.st = setTimeout(() => {
    state.memberPage = 0;
    loadMembers();
  }, 220);
});
$("#gender").addEventListener("change", () => {
  state.memberPage = 0;
  loadMembers();
});
$("#status").addEventListener("change", () => {
  state.memberPage = 0;
  loadMembers();
});
$("#tableSearch").addEventListener("input", () => {
  clearTimeout(window.tst);
  window.tst = setTimeout(() => {
    state.tableSearch = $("#tableSearch").value.trim();
    state.tablePage = 0;
    loadTablePage();
  }, 220);
});
document.addEventListener("change", e => {
  if (e.target.id === "signupFilter") loadSignups();
});

(async () => {
  try {
    const s = await api("/api/admin/status");
    state.isAdmin = !!s.admin;
  } catch {
    state.isAdmin = false;
  }

  dashboard();
  refreshSignupBadge();
})();

