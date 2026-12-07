"use strict";

const menuButton = document.querySelector("#menu-toggle");
const sidebar = document.querySelector("#sidebar");

if (menuButton && sidebar) {
  menuButton.addEventListener("click", () => {
    const expanded = menuButton.getAttribute("aria-expanded") === "true";
    menuButton.setAttribute("aria-expanded", String(!expanded));
    sidebar.classList.toggle("open", !expanded);
  });
}

const links = [...document.querySelectorAll(".nav-link")];
for (const link of links) {
  link.addEventListener("click", () => {
    for (const item of links) {
      item.classList.remove("active");
      item.removeAttribute("aria-current");
    }
    link.classList.add("active");
    link.setAttribute("aria-current", "page");
    if (menuButton && sidebar) {
      menuButton.setAttribute("aria-expanded", "false");
      sidebar.classList.remove("open");
    }
  });
}


// Explicitly local-only interaction: no order is created or transmitted.
const riskDemoButton = document.querySelector("#simulate-risk-denial");
const riskDemoOutput = document.querySelector("#risk-demo-output");

if (riskDemoButton && riskDemoOutput) {
  riskDemoButton.addEventListener("click", () => {
    riskDemoOutput.hidden = false;
    riskDemoOutput.textContent =
      "سناریوی محلی: سفارش فرضی به دلیل عبور از سقف تمرکز توسط Risk Gate رد شد. هیچ سفارشی ساخته یا ارسال نشده است.";
  });
}
