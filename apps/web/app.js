const authScreen = document.querySelector("#auth-screen");
const appShell = document.querySelector("#app-shell");
const toast = document.querySelector("#toast");
const TOKEN_KEY = "orbit-session";
const COLORS = ["#4b7959", "#d89b62", "#6e91a4", "#b77d79", "#a89b64", "#8075a1", "#76a091", "#c5a475"];

function localDate(value = new Date()) {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

const state = {
  token: localStorage.getItem(TOKEN_KEY) || "",
  user: null,
  page: "overview",
  month: localDate().slice(0, 7),
  search: "",
  typeFilter: "",
  transactionPage: 1,
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function monthLabel(value) {
  return new Date(`${value}-01T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

function money(value, currency = state.user?.currency || "INR", digits = 0) {
  return new Intl.NumberFormat(undefined, {
    style: "currency", currency, maximumFractionDigits: digits, minimumFractionDigits: digits,
  }).format(Number(value) || 0);
}

function dateLabel(value, options = { month: "short", day: "numeric" }) {
  const parsed = new Date(`${value}T12:00:00`);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString(undefined, options);
}

function showToast(message, isError = false) {
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  clearTimeout(showToast.timeout);
  showToast.timeout = setTimeout(() => toast.classList.remove("show"), 3200);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new Error("Could not reach the local app server. Check that it is still running.");
  }
  const result = await response.json().catch(() => ({}));
  if (response.status === 401 && state.token) {
    localStorage.removeItem(TOKEN_KEY);
    state.token = "";
    state.user = null;
    renderAuth();
  }
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
  return result;
}

function renderAuth(registering = false) {
  appShell.hidden = true;
  authScreen.innerHTML = `
    <div class="auth-layout">
      <section class="auth-art" aria-label="About Orbit">
        <div class="brand"><span class="brand-mark">✳</span> orbit</div>
        <div class="art-copy">
          <p class="eyebrow">A little more clarity, every day</p>
          <h1>Your money.<br />A clearer picture.</h1>
          <p>Bring spending, plans and small wins into one calm place. Make thoughtful choices with a view that is entirely yours.</p>
        </div>
        <div class="art-foot">Personal finance, made a little more human.</div>
      </section>
      <main class="auth-panel">
        <section class="auth-card">
          <div class="brand"><span class="brand-mark">✳</span> orbit</div>
          <p class="eyebrow">${registering ? "Make room for good habits" : "Welcome back"}</p>
          <h2>${registering ? "Create your account" : "Sign in to Orbit"}</h2>
          <p class="auth-subtitle">${registering ? "Start with a clear view of where your money goes." : "Your financial snapshot is right where you left it."}</p>
          <form id="auth-form" class="auth-fields">
            ${registering ? `<div class="field"><label for="auth-name">Your name</label><input id="auth-name" name="name" autocomplete="name" placeholder="Alex Morgan" required maxlength="60" /></div>` : ""}
            <div class="field"><label for="auth-email">Email address</label><input id="auth-email" name="email" type="email" autocomplete="email" placeholder="you@example.com" required maxlength="254" /></div>
            ${registering ? `<div class="field"><label for="auth-currency">Base currency</label><select id="auth-currency" name="currency"><option value="INR">Indian Rupee (INR)</option><option value="USD">US Dollar (USD)</option><option value="EUR">Euro (EUR)</option><option value="GBP">British Pound (GBP)</option><option value="CAD">Canadian Dollar (CAD)</option><option value="AUD">Australian Dollar (AUD)</option></select></div>` : ""}
            <div class="field"><label for="auth-password">Password</label><input id="auth-password" name="password" type="password" autocomplete="${registering ? "new-password" : "current-password"}" placeholder="${registering ? "At least 8 characters" : "Enter your password"}" required minlength="8" maxlength="128" /></div>
            <button class="button auth-submit full" type="submit">${registering ? "Create account" : "Sign in"} <span aria-hidden="true">→</span></button>
          </form>
          ${registering ? "" : `<div class="demo-note"><strong>Want a quick look?</strong><br />Demo account: demo@example.com &nbsp;·&nbsp; Password: demo1234</div>`}
          <p class="auth-switch">${registering ? "Already have an account?" : "New to Orbit?"} <button type="button" class="text-button" data-auth-toggle>${registering ? "Sign in" : "Create an account"}</button></p>
        </section>
      </main>
    </div>`;
  authScreen.hidden = false;
  authScreen.querySelector("[data-auth-toggle]").addEventListener("click", () => renderAuth(!registering));
  authScreen.querySelector("#auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    button.textContent = "One moment…";
    try {
      const result = await api(`/api/auth/${registering ? "register" : "login"}`, {
        method: "POST",
        body: JSON.stringify({
          email: form.get("email"),
          password: form.get("password"),
          ...(registering ? { name: form.get("name"), currency: form.get("currency") } : {}),
        }),
      });
      state.token = result.token;
      state.user = result.user;
      localStorage.setItem(TOKEN_KEY, state.token);
      state.page = "overview";
      await renderShell();
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
      button.innerHTML = `${registering ? "Create account" : "Sign in"} <span aria-hidden="true">→</span>`;
    }
  });
}

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: "⌂" },
  { id: "transactions", label: "Transactions", icon: "↗" },
  { id: "budgets", label: "Budgets", icon: "◷" },
  { id: "imports", label: "Import data", icon: "↥" },
];

const PAGE_META = {
  overview: ["Your overview", "Here’s how things are looking this month."],
  transactions: ["Transactions", "Every in and out, thoughtfully organized."],
  budgets: ["Monthly budgets", "Set a gentle limit and keep your plans in view."],
  imports: ["Bring it all together", "Add a statement or try the receipt demo."],
};

function navMarkup(mobile = false) {
  return `<nav class="${mobile ? "mobile-nav" : "nav-list"}" aria-label="${mobile ? "Mobile" : "Main"} navigation">
    ${NAV_ITEMS.map((item) => `<button class="nav-link ${state.page === item.id ? "active" : ""}" type="button" data-page="${item.id}" ${state.page === item.id ? 'aria-current="page"' : ""}><span class="nav-icon" aria-hidden="true">${item.icon}</span><span>${item.label}</span></button>`).join("")}
  </nav>`;
}

function renderShell() {
  if (!state.user) {
    return api("/api/me").then((user) => {
      state.user = user;
      return renderShell();
    }).catch(() => {
      localStorage.removeItem(TOKEN_KEY);
      state.token = "";
      renderAuth();
    });
  }
  authScreen.hidden = true;
  appShell.hidden = false;
  appShell.innerHTML = `
    <div class="shell">
      <aside class="sidebar">
        <div class="brand"><span class="brand-mark">✳</span> orbit</div>
        <p class="nav-caption">Workspace</p>
        ${navMarkup()}
        <div class="sidebar-bottom">
          <div class="sidebar-tip"><strong>A little reminder</strong><p>Small, consistent check-ins can make money feel a lot less mysterious.</p></div>
          <div class="profile">
            <span class="avatar">${escapeHtml((state.user.name || "O").slice(0, 1).toUpperCase())}</span>
            <div class="profile-copy"><strong>${escapeHtml(state.user.name)}</strong><span>${escapeHtml(state.user.email)}</span></div>
            <button class="logout" type="button" data-action="logout" aria-label="Sign out" title="Sign out">↪</button>
          </div>
        </div>
      </aside>
      <main class="main-area">
        <div class="mobile-brand"><span class="brand-mark">✳</span> orbit</div>
        <header class="topbar">
          <div><p class="eyebrow">PERSONAL FINANCE</p><h1 class="page-heading">${PAGE_META[state.page][0]}</h1><p class="page-subtitle">${PAGE_META[state.page][1]}</p></div>
          <div class="top-actions">
            <input class="month-input" type="month" aria-label="Choose month" value="${escapeHtml(state.month)}" />
            <button class="button" type="button" data-action="add-transaction">＋ <span class="desktop-add-label">Add transaction</span></button>
          </div>
        </header>
        <div id="view-root"><div class="loading">Putting your picture together…</div></div>
      </main>
      ${navMarkup(true)}
    </div>`;
  appShell.querySelectorAll("[data-page]").forEach((button) => {
    button.addEventListener("click", () => changePage(button.dataset.page));
  });
  appShell.querySelector("[data-action=logout]").addEventListener("click", logout);
  appShell.querySelector("[data-action=add-transaction]").addEventListener("click", () => changePage("transactions"));
  appShell.querySelector(".month-input").addEventListener("change", (event) => {
    if (/^\d{4}-\d{2}$/.test(event.target.value)) {
      state.month = event.target.value;
      state.transactionPage = 1;
      renderPage();
    }
  });
  renderPage();
}

async function logout() {
  try {
    await api("/api/auth/logout", { method: "POST", body: "{}" });
  } catch (error) {
    console.warn("Sign-out request failed:", error.message);
  }
  localStorage.removeItem(TOKEN_KEY);
  state.token = "";
  state.user = null;
  state.page = "overview";
  renderAuth();
}

async function changePage(page) {
  if (!PAGE_META[page]) return;
  state.page = page;
  renderShell();
}

async function renderPage() {
  if (!state.user) return;
  const root = appShell.querySelector("#view-root");
  if (!root) return;
  root.innerHTML = `<div class="loading">Putting your picture together…</div>`;
  try {
    if (state.page === "overview") await renderOverview(root);
    else if (state.page === "transactions") await renderTransactions(root);
    else if (state.page === "budgets") await renderBudgets(root);
    else if (state.page === "imports") renderImports(root);
  } catch (error) {
    if (!state.token) return;
    root.innerHTML = `<div class="card empty-state"><strong>We couldn’t load this view.</strong>${escapeHtml(error.message)}<br /><button class="button secondary" type="button" data-action="retry">Try again</button></div>`;
    root.querySelector("[data-action=retry]")?.addEventListener("click", renderPage);
  }
}

async function renderOverview(root) {
  const [summary, transactions] = await Promise.all([
    api(`/api/reports/summary?month=${encodeURIComponent(state.month)}`),
    api(`/api/transactions?month=${encodeURIComponent(state.month)}&page=1`),
  ]);
  root.innerHTML = `
    <section class="welcome-card">
      <div><h2>A clearer month, ${escapeHtml((state.user.name || "friend").split(/\s+/)[0])}.</h2><p>A little progress adds up. Here’s the shape of your month so far.</p>
        <div class="welcome-amount">${money(summary.net)}</div><span class="welcome-caption">net cash flow this month</span>
      </div>
    </section>
    <section class="kpi-grid" aria-label="Monthly totals">
      ${kpiCard("Income", money(summary.monthIncome), "↗", "Money received this month")}
      ${kpiCard("Spent", money(summary.monthSpend), "↘", "Money spent this month")}
      ${kpiCard("Available", money(summary.net), "◈", "Income less spending")}
      ${kpiCard("Budget set", money(summary.budgetTotal), "◷", `${summary.transactionCount} transactions this month`)}
    </section>
    <div class="content-grid">
      <section class="card panel"><div class="panel-heading"><div><h3>Spending rhythm</h3><p>Your daily outgoings through the month</p></div></div>${lineChart(summary.dailySpend, state.month)}</section>
      <section class="card panel"><div class="panel-heading"><div><h3>Where it goes</h3><p>Spending by category this month</p></div></div>${donutChart(summary.categoryBreakdown, state.user.currency)}</section>
    </div>
    <section class="card panel" style="margin-top:15px">
    <div class="panel-heading"><div><h3>Recent activity</h3><p>The latest from your ${escapeHtml(monthLabel(state.month))} transactions</p></div><button class="quiet-link" data-page="transactions" type="button">View all →</button></div>
      ${transactionTable(transactions.items.slice(0, 5), false)}
    </section>`;
  root.querySelector("[data-page=transactions]").addEventListener("click", () => changePage("transactions"));
}

function kpiCard(label, value, icon, foot) {
  return `<article class="card kpi-card"><div class="kpi-top"><span>${label}</span><span class="kpi-icon" aria-hidden="true">${icon}</span></div><div class="kpi-value">${value}</div><div class="kpi-foot">${escapeHtml(foot)}</div></article>`;
}

function lineChart(entries, month) {
  if (!entries.length) return `<div class="chart-area"><div class="empty-chart">Your spending story will appear here.</div></div>`;
  const [year, monthNumber] = month.split("-").map(Number);
  const days = new Date(year, monthNumber, 0).getDate();
  const totals = Array(days).fill(0);
  entries.forEach((entry) => { totals[Number(entry.date.slice(-2)) - 1] = entry.amount; });
  const width = 620, height = 190, left = 34, right = 12, top = 14, bottom = 28;
  const max = Math.max(...totals, 1);
  const points = totals.map((amount, index) => {
    const x = left + index / Math.max(days - 1, 1) * (width - left - right);
    const y = top + (1 - amount / max) * (height - top - bottom);
    return [x, y];
  });
  const line = points.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} L${points[points.length - 1][0].toFixed(1)},${height - bottom} L${left},${height - bottom} Z`;
  const labels = [1, Math.ceil(days / 3), Math.ceil(days * 2 / 3), days];
  return `<div class="chart-area"><svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Daily spending chart for ${escapeHtml(month)}">
    <defs><linearGradient id="chartFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#6e9a76" stop-opacity=".2"/><stop offset="100%" stop-color="#6e9a76" stop-opacity="0"/></linearGradient></defs>
    ${[0, 1, 2].map((step) => `<line class="chart-grid" x1="${left}" x2="${width - right}" y1="${top + step * (height - top - bottom) / 2}" y2="${top + step * (height - top - bottom) / 2}"/>`).join("")}
    <path class="chart-fill" d="${area}"/><path class="chart-line" d="${line}"/>
    ${points.filter((_, index) => totals[index] > 0).map(([x, y]) => `<circle class="chart-dot" cx="${x}" cy="${y}" r="3"/>`).join("")}
    ${labels.map((day) => `<text class="chart-label" x="${left + (day - 1) / Math.max(days - 1, 1) * (width - left - right)}" y="${height - 5}" text-anchor="middle">${day}</text>`).join("")}
  </svg></div>`;
}

function donutChart(items, currency) {
  if (!items.length) return `<div class="donut-wrap"><div class="empty-chart">No expenses to break down yet.</div></div>`;
  const total = items.reduce((sum, item) => sum + item.amount, 0);
  let offset = 0;
  const gradient = items.slice(0, COLORS.length).map((item, index) => {
    const start = offset;
    offset += item.amount / total * 360;
    return `${COLORS[index]} ${start}deg ${offset}deg`;
  }).join(", ");
  const legend = items.slice(0, 5).map((item, index) => `<div class="legend-row"><span class="legend-dot" style="background:${COLORS[index % COLORS.length]}"></span><span class="legend-name">${escapeHtml(item.name)}</span><span class="legend-value">${money(item.amount, currency)}</span></div>`).join("");
  return `<div class="donut-wrap"><div class="donut" style="background:conic-gradient(${gradient})"><div class="donut-hole"><strong>${money(total, currency)}</strong><span>total spend</span></div></div><div class="legend">${legend}</div></div>`;
}

function transactionTable(items, actions = true) {
  if (!items?.length) return `<div class="empty-state"><strong>No transactions just yet.</strong>Add your first one or import a statement to get started.</div>`;
  return `<div class="transaction-table-wrap"><table class="transaction-table">
    <thead><tr><th>TRANSACTION</th><th>DATE</th><th>TYPE</th><th>AMOUNT</th>${actions ? "<th></th>" : ""}</tr></thead>
    <tbody>${items.map((item) => `<tr>
      <td><div class="merchant-cell"><span class="merchant-icon">${escapeHtml(item.categoryIcon || "✦")}</span><span><strong>${escapeHtml(item.description || item.categoryName || "Transaction")}</strong><small>${escapeHtml(item.categoryName || "Uncategorised")}${item.recurring ? " · recurring" : ""}${item.source === "csv" ? " · imported" : ""}</small></span></div></td>
      <td>${escapeHtml(dateLabel(item.date))}</td><td><span class="type-pill">${item.kind === "INCOME" ? "Income" : "Expense"}</span></td>
      <td class="${item.kind === "INCOME" ? "amount-income" : "amount-expense"}">${item.kind === "INCOME" ? "+" : "−"}${money(item.amount, item.currency, 2)}</td>
      ${actions ? `<td><button class="text-button" type="button" data-delete="${item.id}" aria-label="Delete ${escapeHtml(item.description)}">×</button></td>` : ""}
    </tr>`).join("")}</tbody></table></div>`;
}

async function loadCategories() {
  return api("/api/categories");
}

async function renderTransactions(root) {
  const [result, categories] = await Promise.all([
    api(`/api/transactions?page=${state.transactionPage}&month=${encodeURIComponent(state.month)}&q=${encodeURIComponent(state.search)}&type=${encodeURIComponent(state.typeFilter)}`),
    loadCategories(),
  ]);
  const expenseCategories = categories.filter((category) => category.type === "EXPENSE");
  const incomeCategories = categories.filter((category) => category.type === "INCOME");
  root.innerHTML = `
    <div class="budget-layout">
      <section class="card panel">
        <div class="panel-heading"><div><h3>All activity</h3><p>${result.total} transaction${result.total === 1 ? "" : "s"} in ${escapeHtml(monthLabel(state.month))}</p></div></div>
        <form class="search-row" id="filter-form">
          <input class="search-input" name="q" value="${escapeHtml(state.search)}" placeholder="Search descriptions or categories" aria-label="Search transactions" />
          <select class="field search-input filter-select" name="type" aria-label="Filter by transaction type">
            <option value="" ${!state.typeFilter ? "selected" : ""}>All types</option><option value="EXPENSE" ${state.typeFilter === "EXPENSE" ? "selected" : ""}>Expenses</option><option value="INCOME" ${state.typeFilter === "INCOME" ? "selected" : ""}>Income</option>
          </select><button class="button secondary" type="submit">Filter</button>
        </form>
        ${transactionTable(result.items, true)}
        ${result.total > 100 ? `<div class="table-actions pagination"><span>Showing ${(result.page - 1) * 100 + 1}–${Math.min(result.page * 100, result.total)} of ${result.total}</span><div><button class="button secondary" type="button" data-page-nav="prev" ${result.page <= 1 ? "disabled" : ""}>Previous</button> <button class="button secondary" type="button" data-page-nav="next" ${result.page * 100 >= result.total ? "disabled" : ""}>Next</button></div></div>` : ""}
      </section>
      <section class="card form-panel">
        <h3>Add a transaction</h3>
        <form id="transaction-form" class="form-grid">
          <div class="field span-two"><label for="txn-description">What was it for?</label><input id="txn-description" name="description" placeholder="e.g. Coffee with Maya" maxlength="160" /></div>
          <div class="field"><label for="txn-amount">Amount</label><input id="txn-amount" name="amount" type="number" min="0.01" step="0.01" placeholder="0.00" required /></div>
          <div class="field"><label for="txn-currency">Currency</label><select id="txn-currency" name="currency">${currencyOptions(state.user.currency)}</select></div>
          <div class="field"><label for="txn-kind">Type</label><select id="txn-kind" name="kind"><option value="EXPENSE">Expense</option><option value="INCOME">Income</option></select></div>
          <div class="field"><label for="txn-date">Date</label><input id="txn-date" name="date" type="date" value="${localDate()}" required /></div>
          <div class="field span-two"><label for="txn-category">Category</label><select id="txn-category" name="categoryId"><option value="">Suggest for me</option>${categoryOptions(expenseCategories, incomeCategories)}</select></div>
          <label class="recurring-choice span-two"><input type="checkbox" name="recurring" /> Repeat this transaction monthly</label>
          <button class="button full span-two" type="submit">Save transaction</button>
        </form>
      </section>
    </div>`;
  root.querySelector("#filter-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    state.search = String(data.get("q") || "");
    state.typeFilter = String(data.get("type") || "");
    state.transactionPage = 1;
    renderPage();
  });
  root.querySelectorAll("[data-page-nav]").forEach((button) => button.addEventListener("click", () => {
    state.transactionPage += button.dataset.pageNav === "next" ? 1 : -1;
    renderPage();
  }));
  root.querySelector("#txn-kind").addEventListener("change", (event) => {
    const categoriesForKind = event.target.value === "INCOME" ? incomeCategories : expenseCategories;
    root.querySelector("#txn-category").innerHTML = `<option value="">Suggest for me</option>${categoriesForKind.map(categoryOption).join("")}`;
  });
  root.querySelector("#transaction-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api("/api/transactions", {
        method: "POST",
        body: JSON.stringify({
          description: data.get("description"),
          amount: Number(data.get("amount")),
          currency: data.get("currency"),
          kind: data.get("kind"),
          date: data.get("date"),
          categoryId: data.get("categoryId") || null,
          recurring: data.get("recurring") === "on",
          period: "monthly",
        }),
      });
      state.month = String(data.get("date")).slice(0, 7);
      appShell.querySelector(".month-input").value = state.month;
      showToast("Transaction saved. Nice and clear.");
      state.search = "";
      state.typeFilter = "";
      state.transactionPage = 1;
      await renderPage();
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
  });
  root.querySelectorAll("[data-delete]").forEach((button) => button.addEventListener("click", async () => {
    if (!confirm("Remove this transaction? This can’t be undone.")) return;
    try {
      await api(`/api/transactions/${button.dataset.delete}`, { method: "DELETE" });
      showToast("Transaction removed.");
      await renderPage();
    } catch (error) {
      showToast(error.message, true);
    }
  }));
}

function currencyOptions(selected) {
  return ["INR", "USD", "EUR", "GBP", "CAD", "AUD"].map((currency) => `<option value="${currency}" ${selected === currency ? "selected" : ""}>${currency}</option>`).join("");
}

function categoryOption(category) {
  return `<option value="${category.id}">${escapeHtml(category.icon)} ${escapeHtml(category.name)}</option>`;
}

function categoryOptions(expenses, incomes) {
  return `<optgroup label="Expenses">${expenses.map(categoryOption).join("")}</optgroup><optgroup label="Income">${incomes.map(categoryOption).join("")}</optgroup>`;
}

async function renderBudgets(root) {
  const [budgets, categories] = await Promise.all([api("/api/budgets"), loadCategories()]);
  const expenses = categories.filter((category) => category.type === "EXPENSE");
  const budgetCards = budgets.length
    ? budgets.map((budget) => {
      const percent = budget.amount > 0 ? Math.min(100, budget.spent / budget.amount * 100) : 0;
      return `<article class="card budget-item"><div class="budget-top"><div class="budget-name"><span class="merchant-icon">${escapeHtml(budget.categoryIcon)}</span><div><strong>${escapeHtml(budget.categoryName)}</strong><span>${escapeHtml(budget.period)} plan</span></div></div><div class="budget-numbers">${money(budget.spent, state.user.currency)} <span>of ${money(budget.amount, state.user.currency)}</span></div></div><div class="progress-track"><div class="progress-fill ${percent >= 100 ? "over" : ""}" style="width:${percent}%"></div></div><div class="kpi-foot">${percent >= 100 ? "You’ve reached this budget." : `${Math.round(percent)}% of this month's budget used`}</div></article>`;
    }).join("")
    : `<section class="card empty-state"><strong>No budgets set yet.</strong>Pick a category and give this month a helpful guardrail.</section>`;
  root.innerHTML = `<div class="budget-layout">
    <section><div class="panel-heading"><div><h3>Your plans</h3><p>Category spending is compared with your monthly limits.</p></div></div><div class="budget-list">${budgetCards}</div></section>
    <section class="card form-panel"><h3>Set a monthly budget</h3>
      <form id="budget-form" class="form-grid">
        <div class="field span-two"><label for="budget-category">Category</label><select id="budget-category" name="categoryId"><option value="">All expenses</option>${expenses.map(categoryOption).join("")}</select></div>
        <div class="field span-two"><label for="budget-amount">Monthly limit (${escapeHtml(state.user.currency)})</label><input id="budget-amount" name="amount" type="number" min="0.01" step="0.01" placeholder="e.g. 12000" required /></div>
        <button class="button full span-two" type="submit">Save budget</button>
      </form>
      <p class="kpi-foot" style="line-height:1.6;margin-top:13px">Saving a budget for a category updates its current monthly limit.</p>
    </section>
  </div>`;
  root.querySelector("#budget-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    try {
      await api("/api/budgets", {
        method: "POST",
        body: JSON.stringify({ categoryId: data.get("categoryId") || null, amount: Number(data.get("amount")) }),
      });
      showToast("Monthly budget saved.");
      await renderPage();
    } catch (error) {
      showToast(error.message, true);
    }
  });
}

function renderImports(root) {
  root.innerHTML = `<div class="import-grid">
    <section class="card panel"><div class="panel-heading"><div><h3>Import a bank statement</h3><p>Bring in a CSV and we’ll do the tidy-up.</p></div></div>
      <div class="drop-zone"><div><span class="drop-icon" aria-hidden="true">↥</span><strong>Choose a CSV file</strong><span>Up to 2 MB · date, description and amount columns</span><input id="csv-file" type="file" accept=".csv,text/csv" aria-label="Choose CSV file" /></div></div>
      <div id="csv-result" aria-live="polite"></div>
      <p class="kpi-foot" style="line-height:1.7;margin-top:13px">Supported headers: <strong>Date</strong>, <strong>Description</strong>, <strong>Amount</strong>, optional <strong>Type</strong> and <strong>Currency</strong>. Debit/Credit columns are supported too.</p>
    </section>
    <section class="card panel"><div class="panel-heading"><div><h3>Receipt preview</h3><p>A small demo of the receipt-to-transaction flow.</p></div></div>
      <div class="drop-zone"><div><span class="drop-icon" aria-hidden="true">▧</span><strong>OCR preview stub</strong><span>No image is uploaded; this sample shows the future extraction step.</span></div></div>
      <button class="button secondary full" id="ocr-preview" type="button" style="margin-top:13px">Preview sample extraction</button><div id="ocr-result" aria-live="polite"></div>
    </section>
  </div>`;
  root.querySelector("#csv-file").addEventListener("change", async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const result = root.querySelector("#csv-result");
    if (file.size > 2_000_000) {
      result.innerHTML = `<div class="result-box">This CSV is larger than 2 MB. Choose a smaller file.</div>`;
      return;
    }
    try {
      const response = await api("/api/import/csv", { method: "POST", body: JSON.stringify({ content: await file.text() }) });
      result.innerHTML = `<div class="result-box">Imported ${response.imported} transaction${response.imported === 1 ? "" : "s"}${response.skipped ? ` · skipped ${response.skipped}` : ""}${response.errors.length ? `\n${response.errors.map(escapeHtml).join("\n")}` : ""}</div>`;
      showToast(`${response.imported} transaction${response.imported === 1 ? "" : "s"} imported.`);
    } catch (error) {
      result.textContent = error.message;
      result.className = "result-box";
      showToast(error.message, true);
    }
  });
  root.querySelector("#ocr-preview").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      const preview = await api("/api/import/ocr", { method: "POST", body: "{}" });
      root.querySelector("#ocr-result").innerHTML = `<div class="result-box">${preview.lines.map(escapeHtml).join("\n")}\n\n${escapeHtml(preview.notice)}</div>`;
    } catch (error) {
      showToast(error.message, true);
    }
  });
}

async function start() {
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    navigator.serviceWorker.register("/service-worker.js").catch((error) => {
      console.warn("Offline shell is unavailable:", error.message);
    });
  }
  if (!state.token) {
    renderAuth();
    return;
  }
  await renderShell();
}

start();
