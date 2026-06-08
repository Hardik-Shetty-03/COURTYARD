const loader = document.getElementById("loader");
window.addEventListener("load", () => setTimeout(() => loader?.classList.add("hide"), 450));

document.querySelector("[data-menu]")?.addEventListener("click", () => {
  document.querySelector("[data-nav]")?.classList.toggle("open");
});

const lightbox = document.querySelector("[data-lightbox]");
if (lightbox) {
  const lightboxImage = lightbox.querySelector("img");
  const lightboxCaption = lightbox.querySelector("p");
  document.querySelectorAll("[data-lightbox-src]").forEach((button) => {
    button.addEventListener("click", () => {
      lightboxImage.src = button.dataset.lightboxSrc;
      lightboxImage.alt = button.dataset.lightboxCaption || "Event image";
      lightboxCaption.textContent = button.dataset.lightboxCaption || "";
      lightbox.hidden = false;
    });
  });
  lightbox.addEventListener("click", (event) => {
    if (event.target === lightbox || event.target.closest("[data-lightbox-close]")) {
      lightbox.hidden = true;
      lightboxImage.src = "";
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      lightbox.hidden = true;
      lightboxImage.src = "";
    }
  });
}

document.querySelectorAll(".toast").forEach((toast) => {
  setTimeout(() => toast.remove(), 3600);
});

function pushToast(message, type = "success") {
  let stack = document.querySelector(".toast-stack");
  if (!stack) {
    stack = document.createElement("div");
    stack.className = "toast-stack";
    document.body.appendChild(stack);
  }
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  stack.appendChild(toast);
  setTimeout(() => toast.remove(), 3600);
}

const bookingApp = document.querySelector("[data-booking-app]");
if (bookingApp) {
  const courtHourlyPrice = 600;
  const dateInput = bookingApp.querySelector("[data-booking-date]");
  const grid = bookingApp.querySelector("[data-slot-grid]");
  const summary = bookingApp.querySelector("[data-summary-list]");
  const total = bookingApp.querySelector("[data-total]");
  const confirmButton = bookingApp.querySelector("[data-confirm-booking]");
  const selected = new Map();
  const slotsUrl = bookingApp.dataset.slotsUrl;
  const confirmUrl = bookingApp.dataset.confirmUrl;

  function labelHour(hour) {
    const value = Number(hour);
    const suffix = value < 12 ? "AM" : "PM";
    const display = value <= 12 ? value : value - 12;
    return `${display}:00 ${suffix}`;
  }

  function keyFor(slot) {
    return `${slot.court}-${slot.hour}`;
  }

  function renderSummary() {
    const items = [...selected.values()].sort((a, b) => a.court - b.court || a.hour - b.hour);
    if (!items.length) {
      summary.innerHTML = "<p>No slots selected yet.</p>";
      total.textContent = "INR 0";
      return;
    }
    summary.innerHTML = items.map((slot) => `
      <div class="summary-item">
        <span>Court ${slot.court}<small>${labelHour(slot.hour)} - ${labelHour(slot.hour + 1)}</small></span>
        <strong>INR ${courtHourlyPrice}</strong>
      </div>
    `).join("");
    total.textContent = `INR ${items.length * courtHourlyPrice}`;
  }

  async function loadSlots() {
    selected.clear();
    renderSummary();
    grid.innerHTML = "<strong>Time</strong><strong>Court 1</strong><strong>Court 2</strong><strong>Court 3</strong>";
    const response = await fetch(`${slotsUrl}?date=${dateInput.value}`);
    const data = await response.json();
    const byHour = new Map();
    data.slots.forEach((slot) => {
      if (!byHour.has(slot.hour)) byHour.set(slot.hour, []);
      byHour.get(slot.hour).push(slot);
    });
    [...byHour.entries()].forEach(([hour, slots]) => {
      grid.insertAdjacentHTML("beforeend", `<div class="time-cell">${labelHour(hour)}<small>${labelHour(hour + 1)}</small></div>`);
      slots.sort((a, b) => a.court - b.court).forEach((slot) => {
        const disabled = slot.state !== "available";
        const label = slot.state === "available" ? "Available" : slot.state === "past" ? "Past" : slot.state === "blocked" ? "Blocked" : "Booked";
        grid.insertAdjacentHTML("beforeend", `
          <button class="slot-btn ${slot.state}" type="button" ${disabled ? "disabled" : ""} data-court="${slot.court}" data-hour="${slot.hour}">
            Court ${slot.court}<small>${label}</small>
          </button>
        `);
      });
    });
  }

  grid.addEventListener("click", (event) => {
    const button = event.target.closest(".slot-btn:not(:disabled)");
    if (!button) return;
    const slot = { court: Number(button.dataset.court), hour: Number(button.dataset.hour) };
    const key = keyFor(slot);
    if (selected.has(key)) {
      selected.delete(key);
      button.classList.remove("selected");
    } else {
      selected.set(key, slot);
      button.classList.add("selected");
    }
    renderSummary();
  });

  dateInput.addEventListener("change", loadSlots);

  confirmButton.addEventListener("click", async () => {
    const slots = [...selected.values()];
    if (!slots.length) {
      pushToast("Select at least one slot before checkout.", "error");
      return;
    }
    confirmButton.disabled = true;
    confirmButton.textContent = "Confirming...";
    try {
      const response = await fetch(confirmUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date: dateInput.value, slots }),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.message || "Booking failed.");
      pushToast(data.message);
      await loadSlots();
      setTimeout(() => window.location.href = "/bookings", 700);
    } catch (error) {
      pushToast(error.message, "error");
    } finally {
      confirmButton.disabled = false;
      confirmButton.textContent = "Confirm Booking";
    }
  });

  loadSlots().catch(() => pushToast("Could not load court slots.", "error"));
}
