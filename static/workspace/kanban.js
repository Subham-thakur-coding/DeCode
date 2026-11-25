(() => {
  "use strict";
  const notice = document.getElementById("kanban-notice");
  const zones = [...document.querySelectorAll("[data-dropzone]")];
  let dragged = null;
  let busy = false;

  function csrfToken(card) {
    const input = card.querySelector(
      'input[name="csrfmiddlewaretoken"]'
    );
    if (!input || !input.value) {
      throw new Error("Security token unavailable. Refresh the page.");
    }
    return input.value;
  }
  function notify(message, isError = false) {
    notice.textContent = message;
    notice.classList.remove("hidden");
    notice.classList.toggle(
      "kanban-notice-error", isError
    );
    notice.classList.toggle(
      "kanban-notice-success", !isError
    );
    notice.setAttribute("role", isError ? "alert" : "status");
  }
  function refreshCounts() {
    for (const zone of zones) {
      const lane = zone.closest("[data-lane-status]");
      const count = zone.querySelectorAll(".kanban-card").length;
      lane.querySelector(".kanban-count").textContent = count;
      let empty = zone.querySelector(".kanban-empty");
      if (count && empty) empty.remove();
      if (!count && !empty) {
        empty = document.createElement("div");
        empty.className = "kanban-empty rounded-xl border border-dashed border-slate-700 px-4 py-10 text-center text-sm text-slate-500";
        empty.textContent = "No tasks in this column.";
        zone.append(empty);
      }
    }
    const completed = document.querySelector('[data-lane-status="DONE"] .kanban-count');
    const badge = document.getElementById("kanban-done-count");
    if (badge && completed) badge.textContent = completed.textContent;
  }
  document.addEventListener("dragstart", event => {
    const card = event.target.closest('.kanban-card[draggable="true"]');
    if (!card || busy) { event.preventDefault(); return; }
    dragged = card;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", card.dataset.taskId);
    card.classList.add("is-dragging");
  });
  document.addEventListener("dragend", () => {
    if (dragged) dragged.classList.remove("is-dragging");
    dragged = null;
    zones.forEach(z => z.classList.remove("is-over"));
  });
  zones.forEach(zone => {
    zone.addEventListener("dragover", event => {
      if (!dragged || busy) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      zone.classList.add("is-over");
    });
    zone.addEventListener("dragleave", event => {
      if (!zone.contains(event.relatedTarget)) zone.classList.remove("is-over");
    });
    zone.addEventListener("drop", async event => {
      event.preventDefault();
      zone.classList.remove("is-over");
      if (!dragged || busy) return;
      const card = dragged;
      const targetStatus = zone.closest("[data-lane-status]").dataset.laneStatus;
      if (targetStatus === card.dataset.status) return;
      busy = true;
      try {
        const response = await fetch(card.dataset.statusUrl, {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(card),
            "Accept": "application/json"
          },
          body: JSON.stringify({status: targetStatus})
        });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok || !payload.ok) throw new Error(payload.error || "Unable to update task.");
        card.dataset.status = payload.status;
        const select = card.querySelector('select[name="status"]');
        if (select) select.value = payload.status;
        zone.append(card);
        refreshCounts();
        notify("Task status updated successfully.");
      } catch (error) {
        notify(error.message || "Unable to update task.", true);
      } finally {
        busy = false;
      }
    });
  });
})();
