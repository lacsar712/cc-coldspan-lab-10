/* 冷链跨段 · 交班贯验（coldspan-10：缺铅封闸 + 旁路影子 + 封号锁） */
(function () {
  const PAGE = "surveys";

  function badge(v) {
    return CS.statusBadge(v == null || v === "" ? "—" : String(v));
  }

  function kindText(k) {
    return k === "formal" ? "正式贯验" : k === "bypass_shadow" ? "旁路影子" : k || "";
  }

  function renderView(view) {
    const host = document.getElementById("data-table");
    const items = view.items || [];
    if (!items.length) {
      host.innerHTML = '<p class="empty">暂无贯验记录</p>';
      return;
    }
    const cols = [
      ["survey_no", "贯验单号"],
      ["box_code", "箱号"],
      ["seal_no", "铅封号"],
      ["kit_light", "齐套灯"],
      ["status", "状态"],
      ["seal_stamp", "封戳"],
      ["reject_reason", "拒因"],
      ["row_kind", "行轨"],
      ["actor", "操作人"],
      ["created_at", "时刻"],
    ];
    let html = "<table><thead><tr>";
    html += cols.map(([, label]) => `<th>${CS.esc(label)}</th>`).join("");
    html += "<th>操作</th></tr></thead><tbody>";
    for (const r of items) {
      const isShadow = r.row_kind === "bypass_shadow";
      html += `<tr class="${isShadow ? "row-shadow" : "row-formal"}">`;
      for (const [key] of cols) {
        const v = r[key];
        if (key === "kit_light" || key === "status" || key === "seal_stamp") {
          html += `<td>${v ? badge(v) : ""}</td>`;
        } else if (key === "row_kind") {
          html += `<td>${CS.esc(kindText(v))}${r.track ? ` / ${CS.esc(r.track)}` : ""}</td>`;
        } else if (key === "seal_no") {
          html += `<td>${v ? CS.esc(v) : '<span class="seal-empty">封号空缺</span>'}</td>`;
        } else if (key === "reject_reason") {
          html += `<td class="reject-reason">${CS.esc(v || "")}</td>`;
        } else {
          html += `<td>${CS.esc(v ?? "")}</td>`;
        }
      }
      html += "<td class=\"row-actions\">";
      if (isShadow) {
        html += '<span class="muted">影子留痕·不占正式行</span>';
      } else {
        html += `<button type="button" class="btn-sm" data-status-id="${r.id}" data-write-only>改状态</button>`;
      }
      html += "</td></tr>";
    }
    html += "</tbody></table>";
    host.innerHTML = html;

    host.querySelectorAll("[data-status-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!CS.canWrite()) {
          CS.flash("观察员只读，不能改状态", true);
          return;
        }
        const id = btn.getAttribute("data-status-id");
        const status = window.prompt("输入新状态（收口为「已贯验」须过铅封闸）");
        if (!status) return;
        try {
          await CS.api("POST", `/api/surveys/${id}/status`, { status });
          CS.flash("状态已改写");
          await reload();
        } catch (e) {
          CS.flash(String(e.message || e), true);
          await reload();
        }
      });
    });
  }

  async function reload() {
    try {
      const view = await CS.api("GET", "/api/surveys/view");
      renderView(view);
      const s = await CS.api("GET", "/api/surveys/summary");
      const el = document.getElementById("summary-box");
      if (el) {
        el.hidden = false;
        el.textContent =
          `正式贯验汇总：总数 ${s.total}；按状态 ${JSON.stringify(s.by_status)}` +
          `；旁路影子 ${(view.shadows || []).length} 行（含两轨）`;
      }
    } catch (e) {
      CS.flash(String(e.message || e), true);
    }
  }

  function renderKitLight(d) {
    const out = document.getElementById("kit-set-out");
    out.textContent =
      `箱 ${d.box_code} 齐套灯：${d.kit_light}（有封=${d.sealed}，正式集合=${d.in_formal_set}）\n` +
      `封号：${d.seal_no || "（空缺）"}\n判定：${d.reason}`;
  }

  function renderKitSet(ks) {
    const out = document.getElementById("kit-set-out");
    const lines = [
      `齐套读集合：正式收货 ${ks.formal_set.length} 箱；有封轨 ${ks.sealed_count}、无封轨 ${ks.unsealed_count}；影收不进集合：${(ks.outside_formal || []).join("、") || "无"}`,
      "",
      "【有封 · 灯齐套】",
      ...ks.sealed.map((r) => `  ${r.box_code} -> ${r.kit_light}（${r.seal_no}）`),
      "",
      "【无封 · 灯未齐，不得空亮】",
      ...ks.unsealed.map((r) => `  ${r.box_code} -> ${r.kit_light}（${r.reason}）`),
      "",
      ks.note,
    ];
    out.textContent = lines.join("\n");
  }

  CS.ready(async () => {
    CS.mountDrawer(PAGE);
    await reload();

    document.getElementById("action-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!CS.canWrite()) {
        CS.flash("观察员只读，不能提交贯验", true);
        return;
      }
      const fd = new FormData(ev.target);
      const body = {};
      for (const [k, v] of fd.entries()) {
        const s = String(v || "").trim();
        if (s) body[k] = s;
      }
      if (!body.box_code) {
        CS.flash("箱号不能为空", true);
        return;
      }
      try {
        const res = await CS.api("POST", "/api/surveys/submit", body);
        const item = res.item || {};
        CS.flash(`贯验通过：${item.survey_no} 双绿已写（铅封号 ${item.seal_no || "—"}）`, false);
        ev.target.reset();
        await reload();
      } catch (e) {
        // 拒因同时进列表影子行，刷新后即可在表内读到
        CS.flash(`贯验被拒：${String(e.message || e)}`, true);
        await reload();
      }
    });

    document.getElementById("btn-refresh")?.addEventListener("click", () => reload());
    document.getElementById("btn-cross")?.addEventListener("click", () => CS.loadOverview());

    document.getElementById("btn-kit-light")?.addEventListener("click", async () => {
      const box = document.getElementById("kit-box").value.trim();
      if (!box) {
        CS.flash("请输入箱号，例如 锡苗袋22", true);
        return;
      }
      try {
        renderKitLight(await CS.api("GET", `/api/releases/kit-light?box_code=${encodeURIComponent(box)}`));
      } catch (e) {
        document.getElementById("kit-set-out").textContent = String(e.message || e);
      }
    });

    document.getElementById("btn-kit-set")?.addEventListener("click", async () => {
      try {
        renderKitSet(await CS.api("GET", "/api/releases/kit-set"));
      } catch (e) {
        document.getElementById("kit-set-out").textContent = String(e.message || e);
      }
    });

    document.getElementById("btn-reconcile")?.addEventListener("click", async () => {
      const out = document.getElementById("cross-box-out");
      try {
        const r = await CS.api("GET", "/api/linkage/shadow-reconcile");
        out.textContent =
          `影子对账：${r.ok ? "平 ✅" : "不平 ❌"}（配对 ${r.pairs}）\n` +
          `无封戳箱：${(r.stamped_boxes || []).join("、") || "无"}\n` +
          `正式表无封戳双绿：${JSON.stringify(r.formal_green_on_stamped_boxes || [])}\n` +
          `不一致：${(r.mismatches || []).join("；") || "无"}`;
      } catch (e) {
        out.textContent = String(e.message || e);
      }
    });
  });
})();
