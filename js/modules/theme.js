/**
 * =============================================================
 * MODULES/THEME.JS - Theme Management (Light / Dark Mode)
 * Quản lý giao diện sáng/tối theo chuẩn CSS Variables & LocalStorage
 * =============================================================
 */

import { STORAGE_KEYS } from "./storage.js";

/**
 * Lấy theme hiện tại
 * @returns {"light" | "dark"}
 */
export function getTheme() {
  const saved = localStorage.getItem(STORAGE_KEYS.THEME);
  if (saved === "light" || saved === "dark") {
    return saved;
  }
  // Mặc định kiểm tra tùy chọn hệ thống của người dùng
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

/**
 * Thiết lập theme
 * @param {"light" | "dark"} theme
 */
export function setTheme(theme) {
  const validTheme = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", validTheme);
  try {
    localStorage.setItem(STORAGE_KEYS.THEME, validTheme);
  } catch (e) {
    console.warn("[Theme] Không thể lưu theme vào LocalStorage:", e);
  }
  updateThemeButton(validTheme);
}

const THEME_BTN_IDS = ["theme-toggle-btn", "drawer-theme-toggle-btn"];

/**
 * Kiểm tra ngôn ngữ hiện tại có phải tiếng Anh hay không
 * @returns {boolean}
 */
function isEnglishLang() {
  if (typeof window !== "undefined" && window.AppI18n && typeof window.AppI18n.getLang === "function") {
    return window.AppI18n.getLang() === "en";
  }
  const docLang = document.documentElement.getAttribute("lang");
  if (docLang) {
    return docLang.toLowerCase().startsWith("en");
  }
  try {
    return localStorage.getItem("ie104_lang_preference") === "en";
  } catch {
    return false;
  }
}

/**
 * Tạo icon SVG mặt trời hoặc mặt trăng theo theme và kích thước
 * @param {boolean} isDark
 * @param {number} size
 * @returns {string}
 */
function buildThemeIconSvg(isDark, size) {
  return isDark
    ? `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/></svg>`
    : `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
}

/**
 * Cập nhật icon và nhãn aria trên nút bấm đổi theme
 * @param {"light" | "dark"} theme
 */
export function updateThemeButton(theme) {
  const isDark = theme === "dark";
  const isEn = isEnglishLang();

  const currentText = isDark
    ? (isEn ? "Dark Mode" : "Chế độ Tối")
    : (isEn ? "Light Mode" : "Chế độ Sáng");
  const hintText = isDark
    ? (isEn ? "Tap to switch Light" : "Chạm để đổi sang Sáng")
    : (isEn ? "Tap to switch Dark" : "Chạm để đổi sang Tối");
  const labelText = isDark
    ? (isEn ? "Switch to Light Mode" : "Chuyển sang giao diện Sáng")
    : (isEn ? "Switch to Dark Mode" : "Chuyển sang giao diện Tối");

  for (const id of THEME_BTN_IDS) {
    const btn = document.getElementById(id);
    if (!btn) continue;

    const iconSize = id === "drawer-theme-toggle-btn" ? 16 : 18;
    const iconSpan = btn.querySelector(".theme-icon");
    if (iconSpan) {
      iconSpan.innerHTML = buildThemeIconSvg(isDark, iconSize);
    }

    const currentEl = btn.querySelector(".theme-current-text");
    if (currentEl) {
      currentEl.textContent = currentText;
    }

    const hintEl = btn.querySelector(".theme-switch-hint");
    if (hintEl) {
      hintEl.textContent = hintText;
    }

    btn.setAttribute("aria-label", labelText);
    btn.setAttribute("title", labelText);
  }
}

/**
 * Chuyển đổi qua lại giữa chế độ Sáng và Tối
 */
function handleThemeToggleClick() {
  const active = document.documentElement.getAttribute("data-theme") || "light";
  const next = active === "dark" ? "light" : "dark";
  setTheme(next);
}

/**
 * Khởi tạo theme khi trang được nạp
 */
export function initTheme() {
  const current = getTheme();
  setTheme(current);

  for (const id of THEME_BTN_IDS) {
    const btn = document.getElementById(id);
    if (btn) {
      btn.addEventListener("click", handleThemeToggleClick);
    }
  }

  // Đồng bộ nhãn thẻ Theme trên Drawer khi người dùng đổi ngôn ngữ
  window.addEventListener("languageChanged", () => {
    const active = document.documentElement.getAttribute("data-theme") || getTheme();
    updateThemeButton(active);
  });

  // Lắng nghe thay đổi theme từ hệ điều hành nếu người dùng chưa chọn thủ công
  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      if (!localStorage.getItem(STORAGE_KEYS.THEME)) {
        setTheme(e.matches ? "dark" : "light");
      }
    });
  }
}
