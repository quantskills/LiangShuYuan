(() => {
  "use strict";

  const state = {
    view: "strategies",
    platform: "ALL",
    cohort: "ALL",
    domain: "ALL",
    grade: "ALL",
    sort: "cohort_desc",
    query: "",
    honorsScope: "overall",
    strategies: [],
    stats: null,
    honors: null,
    filtered: [],
    activeDrawerIndex: -1,
  };

  const COHORT_ORDER = {
    "LSY-04": 0,
    "LSY-03": 1,
    "LEGACY-2026-02": 2,
    "LEGACY-2026-01": 3,
  };

  const PLATFORM_INFO = {
    QuantStudio: {
      cls: "banner-qs",
      badgeCls: "badge-qs",
      text: "QuantStudio 本地 AI 量化工作台：覆盖 3～4 期实测复跑通过 42 项（期货 CTA、风控执行、因子监控与交易助手）及 1～2 期 PandaData/QuantStudio 共创归档 66 项。",
    },
    EVO: {
      cls: "banner-evo",
      badgeCls: "badge-evo",
      text: "EVO 演化研究引擎：20 项实测通过策略，聚焦 AI 策略搜索、红队反例检验、策略生命周期管理、同质化检测、动态资金分配与交易成本失效边界。",
    },
    QUBE: {
      cls: "banner-qube",
      badgeCls: "badge-qube",
      text: "QUBE 原生回测与仿真引擎：三期 5 项通过验收（分时突破、波动压缩、公告与财报风控、K 线形态匹配）；量枢院五期已重开 QUBE 原生赛道 20 题（11 项已认领，2026-12-17 开工）。",
    },
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function platformBadgeClass(platform) {
    if (platform === "QuantStudio") return "badge-qs";
    if (platform === "EVO") return "badge-evo";
    if (platform === "QUBE") return "badge-qube";
    return "badge-all";
  }

  function formatScore(s) {
    if (s.score === null || s.score === undefined) return s.grade || "通过";
    return s.grade ? `${s.score} · ${s.grade}` : `${s.score} 分`;
  }

  function switchView(view) {
    state.view = view === "honors" ? "honors" : "strategies";
    $("viewStrategies").hidden = state.view !== "strategies";
    $("viewHonors").hidden = state.view !== "honors";
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const active = btn.dataset.view === state.view;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    if (state.view === "honors") {
      closeDrawer();
      renderHonors();
    }
    if (location.hash !== "#" + state.view) {
      history.replaceState(null, "", "#" + state.view);
    }
  }

  function applyFilters() {
    const q = state.query.trim().toLowerCase();
    let list = state.strategies.filter((s) => {
      if (state.platform !== "ALL" && s.platform !== state.platform) return false;
      if (state.cohort !== "ALL" && s.cohort !== state.cohort) return false;
      if (state.domain !== "ALL" && s.domain !== state.domain) return false;
      if (state.grade === "SA" && !["S", "A"].includes(s.grade)) return false;
      if (state.grade === "B" && s.grade !== "B") return false;
      if (state.grade === "C" && ["S", "A", "B"].includes(s.grade)) return false;
      if (q) {
        const hay = `${s.code} ${s.taskNumber} ${s.title} ${s.summary} ${s.verificationNote} ${s.domain} ${s.platform} ${s.cohortName} ${s.author}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list = list.slice().sort((a, b) => {
      if (state.sort === "score_desc") {
        return (b.score || 0) - (a.score || 0) || COHORT_ORDER[a.cohort] - COHORT_ORDER[b.cohort];
      }
      if (state.sort === "code_asc") {
        return a.code.localeCompare(b.code, "zh-CN", { numeric: true });
      }
      return COHORT_ORDER[a.cohort] - COHORT_ORDER[b.cohort] || (b.score || 0) - (a.score || 0) || a.code.localeCompare(b.code);
    });

    state.filtered = list;
    renderStrategies();
  }

  function renderStrategies() {
    const grid = $("strategyGrid");
    const empty = $("emptyState");
    const banner = $("platformBanner");
    const resetBtn = $("resetBtn");

    const hasFilter =
      state.platform !== "ALL" ||
      state.cohort !== "ALL" ||
      state.domain !== "ALL" ||
      state.grade !== "ALL" ||
      state.query.trim() !== "";
    resetBtn.hidden = !hasFilter;

    if (state.platform !== "ALL" && PLATFORM_INFO[state.platform]) {
      const info = PLATFORM_INFO[state.platform];
      banner.className = `platform-banner ${info.cls}`;
      banner.innerHTML = `<div><strong>${escapeHtml(state.platform)}</strong> — ${escapeHtml(info.text)}</div><span class="mono">${state.filtered.length} 项匹配</span>`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }

    const total = state.strategies.length;
    const platLabel = state.platform === "ALL" ? "全部平台" : state.platform;
    $("resultMeta").innerHTML = `当前显示 <strong class="mono">${state.filtered.length}</strong> / <span class="mono">${total}</span> 项可跑通策略（${escapeHtml(platLabel)} · 不含源码）`;

    if (state.filtered.length === 0) {
      grid.innerHTML = "";
      empty.hidden = false;
      return;
    }
    empty.hidden = true;

    const frag = document.createDocumentFragment();
    state.filtered.forEach((s, idx) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "strategy-card";
      card.dataset.platform = s.platform;
      card.dataset.index = String(idx);
      card.innerHTML = `
        <div class="card-head">
          <div class="card-tags">
            <span class="engine-badge ${platformBadgeClass(s.platform)}">${escapeHtml(s.platform)}</span>
            <span class="cohort-chip">${escapeHtml(s.cohortShort)} · ${escapeHtml(s.code)}</span>
          </div>
          <span class="score-pill grade-${escapeHtml(s.grade || "A")}">${escapeHtml(formatScore(s))}</span>
        </div>
        <h3 class="card-title">${escapeHtml(s.title)}</h3>
        <p class="card-summary">${escapeHtml(s.summary)}</p>
        <div class="card-foot">
          <span class="verify-chip" title="${escapeHtml(s.verificationMode)}">${escapeHtml(s.verificationMode)}</span>
          <span class="domain-label">${escapeHtml(s.domain)}</span>
        </div>
      `;
      card.addEventListener("click", () => openDrawer(idx));
      frag.appendChild(card);
    });
    grid.innerHTML = "";
    grid.appendChild(frag);
  }

  function openDrawer(index) {
    if (index < 0 || index >= state.filtered.length) return;
    state.activeDrawerIndex = index;
    const s = state.filtered[index];

    $("drawerBadges").innerHTML = `
      <span class="engine-badge ${platformBadgeClass(s.platform)}">${escapeHtml(s.platform)}</span>
      <span class="cohort-chip">${escapeHtml(s.cohortName)}</span>
      <span class="score-pill grade-${escapeHtml(s.grade || "A")}">${escapeHtml(formatScore(s))}</span>
    `;

    $("drawerPrev").disabled = index <= 0;
    $("drawerNext").disabled = index >= state.filtered.length - 1;

    $("drawerContent").innerHTML = `
      <h2 id="drawerTitle" class="drawer-title">${escapeHtml(s.title)}</h2>

      <div class="drawer-facts">
        <div class="fact-item">
          <span>运行平台</span>
          <strong>${escapeHtml(s.platform)}</strong>
        </div>
        <div class="fact-item">
          <span>课题 / 任务编号</span>
          <strong class="mono">${escapeHtml(s.code)}</strong>
        </div>
        <div class="fact-item">
          <span>研究领域</span>
          <strong>${escapeHtml(s.domain)}</strong>
        </div>
        <div class="fact-item">
          <span>公开贡献者</span>
          <strong>${escapeHtml(s.author)}</strong>
        </div>
      </div>

      <div class="dossier-block">
        <h3>策略定位与核心思路</h3>
        <p>${escapeHtml(s.summary)}</p>
      </div>

      <div class="dossier-block dossier-verify">
        <h3>平台实测验证结论 · ${escapeHtml(s.verificationMode)}</h3>
        <p>${escapeHtml(s.verificationNote)}</p>
      </div>

      <div class="no-source-notice">
        <strong>无源码公开边界说明：</strong>本页面仅展示该策略在 <strong>${escapeHtml(s.platform)}</strong> 平台上的实测跑通档案、研究方向与适用边界，不提供任何策略代码、参数脚本或附件下载。研究结论受历史样本期与交易成本假设约束，不构成投资建议。
      </div>
    `;

    $("drawerBackdrop").hidden = false;
    $("strategyDrawer").hidden = false;
    document.body.style.overflow = "hidden";
    $("drawerClose").focus();
  }

  function closeDrawer() {
    $("drawerBackdrop").hidden = true;
    $("strategyDrawer").hidden = true;
    document.body.style.overflow = "";
    state.activeDrawerIndex = -1;
  }

  function renderHonors() {
    if (!state.honors) return;
    const scope = state.honorsScope;
    const data = state.honors[scope] || state.honors.overall;
    const ranking = data.ranking || [];
    const isOverall = scope === "overall";

    $("thAchievement").hidden = !isOverall;
    $("thBio").hidden = !isOverall;

    // Podium for top 3 with positive points
    const top3 = ranking.filter((r) => r.points > 0).slice(0, 3);
    const medals = ["NO.1 · 榜首", "NO.2 · 榜眼", "NO.3 · 探花"];
    $("honorsPodium").innerHTML = top3
      .map(
        (r, i) => `
        <article class="podium-card rank-${i + 1}">
          <div class="podium-top">
            <span class="podium-rank">${medals[i]}</span>
            <span class="podium-pts">${r.points} <small style="font-size:12px;font-weight:500;color:var(--muted)">pts</small></span>
          </div>
          <div class="podium-name">${escapeHtml(r.nickname)}</div>
          <div class="podium-meta mono">${escapeHtml(r.memberNumber)} · ${r.scoredResultCount} 项计分成果${r.achievement ? " · " + escapeHtml(r.achievement.name) : ""}</div>
          ${isOverall && r.bio ? `<p class="podium-bio">${escapeHtml(r.bio)}</p>` : ""}
        </article>
      `
      )
      .join("");

    $("honorsTbody").innerHTML = ranking
      .map((r) => {
        const achCell = isOverall
          ? `<td><span class="ach-tag">${escapeHtml((r.achievement && r.achievement.name) || "—")}</span></td>`
          : "";
        const bioCell = isOverall ? `<td>${escapeHtml(r.bio || "—")}</td>` : "";
        const medal = r.rank === 1 ? "🥇 1" : r.rank === 2 ? "🥈 2" : r.rank === 3 ? "🥉 3" : String(r.rank);
        return `
          <tr>
            <td class="col-rank mono"><strong>${medal}</strong></td>
            <td><strong>${escapeHtml(r.nickname)}</strong></td>
            <td class="mono">${escapeHtml(r.memberNumber)}</td>
            ${achCell}
            <td class="col-num"><strong>${r.points}</strong></td>
            <td class="col-num">${r.scoredResultCount}</td>
            ${bioCell}
          </tr>
        `;
      })
      .join("");
  }

  function hydrateStats() {
    const { stats, strategies } = state;
    const saCount = strategies.filter((s) => ["S", "A"].includes(s.grade)).length;
    $("statTotal").textContent = String(stats.total);
    $("statTopGrade").textContent = `${saCount} (${Math.round((saCount / stats.total) * 100)}%)`;
    $("statUpdated").textContent = (state.honors?.overall?.generatedAt || "").slice(0, 10) || "2026-12-11";

    $("navStrategyCount").textContent = String(stats.total);
    $("cntAll").textContent = String(stats.total);
    $("cntQS").textContent = String(stats.platforms.QuantStudio || 0);
    $("cntEVO").textContent = String(stats.platforms.EVO || 0);
    $("cntQUBE").textContent = String(stats.platforms.QUBE || 0);

    // Populate domain dropdown
    const domainSel = $("domainSelect");
    Object.entries(stats.domains)
      .sort((a, b) => b[1] - a[1])
      .forEach(([dom, cnt]) => {
        const opt = document.createElement("option");
        opt.value = dom;
        opt.textContent = `${dom} (${cnt})`;
        domainSel.appendChild(opt);
      });

    // Honors summary
    if (state.honors && state.honors.overall) {
      const rank = state.honors.overall.ranking || [];
      $("navHonorsCount").textContent = String(rank.length);
      $("honorsMembers").textContent = String(rank.length);
      $("honorsPoints").textContent = String(rank.reduce((a, r) => a + (r.points || 0), 0));
      $("honorsResults").textContent = String(rank.reduce((a, r) => a + (r.scoredResultCount || 0), 0));
      $("honorsDate").textContent = `快照：${(state.honors.overall.generatedAt || "").slice(0, 10)}`;
    }
  }

  function bindEvents() {
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("brandLink").addEventListener("click", (e) => {
      e.preventDefault();
      switchView("strategies");
    });

    document.querySelectorAll(".engine-card").forEach((card) => {
      card.addEventListener("click", () => {
        state.platform = card.dataset.platform;
        document.querySelectorAll(".engine-card").forEach((c) => {
          const active = c === card;
          c.classList.toggle("is-active", active);
          c.setAttribute("aria-selected", String(active));
        });
        applyFilters();
      });
    });

    document.querySelectorAll("#cohortPills .pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.cohort = pill.dataset.cohort;
        document.querySelectorAll("#cohortPills .pill").forEach((p) => p.classList.toggle("is-active", p === pill));
        applyFilters();
      });
    });

    $("domainSelect").addEventListener("change", (e) => {
      state.domain = e.target.value;
      applyFilters();
    });

    $("gradeSelect").addEventListener("change", (e) => {
      state.grade = e.target.value;
      applyFilters();
    });

    $("sortSelect").addEventListener("change", (e) => {
      state.sort = e.target.value;
      applyFilters();
    });

    let timer = null;
    $("searchInput").addEventListener("input", (e) => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        state.query = e.target.value;
        applyFilters();
      }, 120);
    });

    const resetAll = () => {
      state.platform = "ALL";
      state.cohort = "ALL";
      state.domain = "ALL";
      state.grade = "ALL";
      state.sort = "cohort_desc";
      state.query = "";
      $("searchInput").value = "";
      $("domainSelect").value = "ALL";
      $("gradeSelect").value = "ALL";
      $("sortSelect").value = "cohort_desc";
      document.querySelectorAll(".engine-card").forEach((c) => {
        const active = c.dataset.platform === "ALL";
        c.classList.toggle("is-active", active);
        c.setAttribute("aria-selected", String(active));
      });
      document.querySelectorAll("#cohortPills .pill").forEach((p) => {
        p.classList.toggle("is-active", p.dataset.cohort === "ALL");
      });
      applyFilters();
    };
    $("resetBtn").addEventListener("click", resetAll);
    $("emptyResetBtn").addEventListener("click", resetAll);

    // Honors scope tabs
    document.querySelectorAll("#honorsTabs .pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.honorsScope = btn.dataset.honorsScope;
        document.querySelectorAll("#honorsTabs .pill").forEach((b) => b.classList.toggle("is-active", b === btn));
        renderHonors();
      });
    });

    // Drawer controls & keyboard navigation
    $("drawerClose").addEventListener("click", closeDrawer);
    $("drawerBackdrop").addEventListener("click", closeDrawer);
    $("drawerPrev").addEventListener("click", () => openDrawer(state.activeDrawerIndex - 1));
    $("drawerNext").addEventListener("click", () => openDrawer(state.activeDrawerIndex + 1));

    document.addEventListener("keydown", (e) => {
      if ($("strategyDrawer").hidden) return;
      if (e.key === "Escape") closeDrawer();
      if (e.key === "ArrowLeft" && state.activeDrawerIndex > 0) openDrawer(state.activeDrawerIndex - 1);
      if (e.key === "ArrowRight" && state.activeDrawerIndex < state.filtered.length - 1) openDrawer(state.activeDrawerIndex + 1);
    });
  }

  async function init() {
    bindEvents();
    try {
      const [stratRes, honorsRes] = await Promise.all([
        fetch("./data/strategies.json"),
        fetch("./data/honors.json"),
      ]);
      if (!stratRes.ok || !honorsRes.ok) throw new Error("数据加载失败");
      const stratPayload = await stratRes.json();
      state.strategies = stratPayload.strategies || [];
      state.stats = stratPayload.stats;
      state.honors = await honorsRes.json();

      hydrateStats();
      applyFilters();

      if (location.hash === "#honors") {
        switchView("honors");
      }
    } catch (err) {
      $("resultMeta").textContent = "加载策略数据时出错，请刷新页面重试。";
      console.error(err);
    }
  }

  init();
})();
