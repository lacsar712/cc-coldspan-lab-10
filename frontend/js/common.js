/* 冷链跨段 · 公共前端 */
window.CS = {
  LABELS: {
    id: "编号",
    lane_code: "廊道编码",
    zone_name: "温区名称",
    temp_set_c: "设定℃",
    status: "状态",
    note: "备注",
    created_at: "创建时间",
    updated_at: "更新时间",
    lot_no: "到件批号",
    box_code: "箱号",
    product_sku: "品规",
    qty: "件数",
    actor: "操作人",
    logger_no: "记录仪号",
    bound_at: "绑定时刻",
    unbound_at: "解绑时刻",
    peak_c: "峰值℃",
    threshold_c: "阈值℃",
    opened_at: "开事件",
    closed_at: "关事件",
    reason: "扣留原因",
    placed_at: "入匣时刻",
    released_at: "出匣时刻",
    cert_no: "放行证号",
    cert_kind: "证类",
    issued_at: "签发时刻",
    void_reason: "作废原因",
    seal_no: "铅封号",
    route_seg: "路段",
    sealed_at: "施封时刻",
    broken_at: "断封时刻",
    survey_no: "贯验单号",
    kit_light: "齐套灯",
    concluded_at: "收口时刻",
    seal_stamp: "封戳",
    reject_reason: "拒因",
    reason: "原因",
    row_kind: "行轨",
    track: "双写轨",
    fingerprint: "指纹集",
    pair_key: "影子对账键",
    shadow_no: "影子单号",
    gate_key: "缺封闸键",
  },
  STATUS_CLASS: {
    "启用": "st-ok",
    "停用": "st-warn",
    "正式收货": "st-ok",
    "影收": "st-warn",
    "有效": "st-ok",
    "失效": "st-bad",
    "未关": "st-bad",
    "已关": "st-ok",
    "扣留中": "st-bad",
    "已放": "st-ok",
    "草案": "st-warn",
    "正式": "st-ok",
    "作废": "st-bad",
    "完好": "st-ok",
    "断封": "st-bad",
    "齐套": "st-ok",
    "未齐": "st-warn",
    "待贯验": "st-warn",
    "已贯验": "st-ok",
    "拒贯验": "st-bad",
    "无封": "st-bad",
  },
  esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[c]);
  },
  label(key) {
    return this.LABELS[key] || key;
  },
  async api(method, url, body) {
    const opt = {
      method,
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
    };
    if (body !== undefined) opt.body = JSON.stringify(body);
    const res = await fetch(url, opt);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = data.detail;
      let msg = data.message || res.statusText;
      if (typeof detail === "string") msg = detail;
      else if (Array.isArray(detail)) msg = detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      throw new Error(msg || "请求失败");
    }
    return data;
  },
  canWrite() {
    return !!(window.__cs_session && window.__cs_session.can_write);
  },
  flash(msg, err) {
    const el = document.getElementById("flash-bar");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden", "ok", "err");
    el.classList.add(err ? "err" : "ok");
  },
  mountDrawer(active) {
    const nav = [
      ["lanes", "廊道名册"],
      ["intake", "到件收货"],
      ["loggers", "记录仪绑箱"],
      ["excursions", "超温事件"],
      ["holds", "扣留匣"],
      ["releases", "放行证"],
      ["seals", "路段铅封"],
      ["surveys", "交班贯验"],
    ];
    const host = document.getElementById("drawer-nav");
    if (!host) return;
    host.innerHTML =
      '<div class="brand">冷链跨段</div><p class="drawer-sub">右侧抽屉 · 八页主链</p>' +
      nav
        .map(
          ([s, t]) =>
            `<a href="/${s}" class="${s === active ? "active" : ""}">${this.esc(t)}</a>`
        )
        .join("");
  },
  statusBadge(st) {
    const cls = this.STATUS_CLASS[st] || "st-neutral";
    return `<span class="badge ${cls}">${this.esc(st)}</span>`;
  },
  renderTable(host, items, preferredKeys) {
    if (!host) return;
    if (!items || !items.length) {
      host.innerHTML = '<p class="empty">暂无数据 · seed 启动后应有样例</p>';
      return;
    }
    const keys =
      preferredKeys && preferredKeys.length
        ? preferredKeys.filter((k) => k in items[0])
        : Object.keys(items[0]);
    let html = "<table><thead><tr>";
    html += keys.map((k) => `<th>${this.esc(this.label(k))}</th>`).join("");
    html += '<th>状态改写</th></tr></thead><tbody>';
    for (const row of items) {
      html += "<tr>";
      for (const k of keys) {
        const v = row[k];
        if (k === "status" || k === "kit_light") {
          html += `<td>${this.statusBadge(v)}</td>`;
        } else {
          html += `<td>${this.esc(v)}</td>`;
        }
      }
      html += `<td class="row-actions"><button type="button" class="btn-sm" data-status-id="${row.id}" data-write-only>改状态</button></td>`;
      html += "</tr>";
    }
    html += "</tbody></table>";
    host.innerHTML = html;
  },
  wireStatusButtons(apiBase, reload) {
    const host = document.getElementById("data-table");
    if (!host) return;
    host.querySelectorAll("[data-status-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!CS.canWrite()) {
          CS.flash("观察员只读，不能改状态", true);
          return;
        }
        const id = btn.getAttribute("data-status-id");
        const status = window.prompt("输入新状态（须与本页业务语义一致）");
        if (!status) return;
        try {
          await CS.api("POST", `${apiBase}/${id}/status`, { status });
          CS.flash("状态已改写");
          await reload();
        } catch (e) {
          CS.flash(String(e.message || e), true);
        }
      });
    });
  },
  async loadOverview(boxHint) {
    const boxEl = document.getElementById("cross-box");
    const out = document.getElementById("cross-box-out");
    if (!out) return;
    try {
      const overview = await CS.api("GET", "/api/linkage/overview");
      const policy = await CS.api("GET", "/api/policy");
      let text = `主链计数：${JSON.stringify(overview.counts)}\n`;
      text += `未关超温 ${overview.open_excursions} · 扣留中 ${overview.active_holds} · 影收 ${overview.shadow_intake}\n`;
      text += `正式门闩：${(policy.formal_gates || []).join(" → ")}\n`;
      const box = (boxHint || (boxEl && boxEl.value) || "").trim();
      if (box) {
        const ev = await CS.api("POST", "/api/linkage/evaluate", { box_code: box });
        text += `\n箱 ${box} 联检：\n`;
        text += `正式可发：${ev.formal_ok.ok ? "是" : "否"}\n`;
        text += `拒因：${(ev.blockers || []).join("；") || "无"}\n`;
        text += `交班就绪：${ev.handoff.ready ? "是" : "否"}\n`;
      } else if (overview.risk_boxes && overview.risk_boxes.length) {
        text += "\n风险箱样例：\n";
        overview.risk_boxes.slice(0, 5).forEach((r) => {
          text += `- ${r.box_code}: ${(r.blockers || []).join("；")}\n`;
        });
      }
      out.textContent = text;
    } catch (e) {
      out.textContent = String(e.message || e);
    }
  },
  bindPage({ active, apiBase, preferredKeys, formMap }) {
    async function reload() {
      const data = await CS.api("GET", apiBase);
      CS.renderTable(document.getElementById("data-table"), data.items, preferredKeys);
      CS.wireStatusButtons(apiBase, reload);
      const s = await CS.api("GET", apiBase + "/summary");
      const el = document.getElementById("summary-box");
      if (el) {
        el.textContent =
          `标题：${s.title}\n总数：${s.total}\n按状态：${JSON.stringify(s.by_status, null, 2)}`;
      }
      await CS.loadOverview();
    }
    document.getElementById("action-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!CS.canWrite()) {
        CS.flash("观察员只读", true);
        return;
      }
      const fd = new FormData(ev.target);
      const body = Object.fromEntries(fd.entries());
      if (formMap) {
        for (const [k, fn] of Object.entries(formMap)) {
          if (body[k] !== undefined) body[k] = fn(body[k]);
        }
      }
      try {
        await CS.api("POST", apiBase, body);
        CS.flash("已写入本页业务表");
        ev.target.reset();
        await reload();
      } catch (e) {
        CS.flash(String(e.message || e), true);
      }
    });
    document.getElementById("btn-refresh")?.addEventListener("click", () => reload());
    document.getElementById("btn-cross")?.addEventListener("click", () => CS.loadOverview());
    CS.ready(async () => {
      CS.mountDrawer(active);
      await reload();
    });
  },
  async ready(fn) {
    try {
      const s = await CS.api("GET", "/api/session");
      window.__cs_session = s;
      const b = document.getElementById("session-banner");
      if (b) {
        if (!s.ok) {
          location.href = "/login";
          return;
        }
        b.textContent =
          `${s.user.label} · ${s.user.username}` + (s.can_write ? " · 可写" : " · 只读");
      }
      if (!s.can_write) {
        document.querySelectorAll("[data-write-only]").forEach((el) =>
          el.setAttribute("disabled", "disabled")
        );
      }
      await fn();
    } catch (e) {
      location.href = "/login";
    }
  },
};
