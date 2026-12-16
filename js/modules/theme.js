/**
 * =============================================================
 * MODULES/THEME.JS - Theme Management (Light / Dark Mode)
 * Quản lý giao diện sáng/tối theo chuẩn CSS Variables & LocalStorage
 * =============================================================
 */

import { STORAGE_KEYS } from "./storage.js";

/**
 * Lấy theme hiện tại từ LocalStorage hoặc tùy chọn hệ điều hành
 * @returns {"light" | "dark"} Tên giao diện đang được ưu tiên
 */
export function getTheme() {
  // Ưu tiên cấu hình người dùng đã chủ động lưu trong LocalStorage
  const saved = localStorage.getItem(STORAGE_KEYS.THEME);
  if (saved === "light" || saved === "dark") {
    return saved;
  }
  // Mặc định kiểm tra tùy chọn chế độ tối của hệ điều hành
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

/**
 * Thiết lập theme lên thẻ gốc <html>, lưu vào LocalStorage và cập nhật giao diện nút bấm
 * @param {"light" | "dark"} theme Chế độ giao diện mong muốn
 * @returns {void}
 */
export function setTheme(theme) {
  // Chuẩn hóa giá trị đầu vào chỉ nhận "dark" hoặc "light"
  const validTheme = theme === "dark" ? "dark" : "light";
  // Cập nhật thuộc tính data-theme để kích hoạt bộ CSS variables tương ứng
  document.documentElement.setAttribute("data-theme", validTheme);
  try {
    localStorage.setItem(STORAGE_KEYS.THEME, validTheme);
  } catch (e) {
    // Ghi cảnh báo nếu trình duyệt chặn LocalStorage (ví dụ chế độ riêng tư nghiêm ngặt)
    console.warn("[Theme] Không thể lưu theme vào LocalStorage:", e);
  }
  // Đồng bộ biểu tượng và nhãn văn bản trên các nút đổi theme
  updateThemeButton(validTheme);
}

// Danh sách ID của nút đổi theme trên Header desktop và Drawer mobile
const THEME_BTN_IDS = ["theme-toggle-btn", "drawer-theme-toggle-btn"];

/**
 * Kiểm tra ngôn ngữ hiện tại có phải tiếng Anh hay không
 * @returns {boolean} true nếu giao diện đang hiển thị tiếng Anh
 */
function isEnglishLang() {
  // 1. Ưu tiên đọc từ module i18n toàn cục nếu đã khởi tạo
  if (typeof window !== "undefined" && window.AppI18n && typeof window.AppI18n.getLang === "function") {
    return window.AppI18n.getLang() === "en";
  }
  // 2. Dự phòng bằng thuộc tính lang trên thẻ <html>
  const docLang = document.documentElement.getAttribute("lang");
  if (docLang) {
    return docLang.toLowerCase().startsWith("en");
  }
  // 3. Dự phòng cuối cùng từ khóa lưu trong LocalStorage
  try {
    return localStorage.getItem("ie104_lang_preference") === "en";
  } catch {
    return false;
  }
}

/**
 * Tạo icon SVG mặt trời hoặc mặt trăng theo theme và kích thước
 * @param {boolean} isDark true nếu giao diện đang ở chế độ Tối (hiển thị icon mặt trời để chuyển sang Sáng)
 * @param {number} size Kích thước chiều rộng/cao của icon SVG theo pixel
 * @returns {string} Chuỗi HTML của phần tử <svg>
 */
function buildThemeIconSvg(isDark, size) {
  // Ở chế độ Tối hiển thị biểu tượng Mặt Trời; ở chế độ Sáng hiển thị Mặt Trăng
  return isDark
    ? `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="5"/><path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/></svg>`
    : `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
}

/**
 * Cập nhật icon, nội dung thẻ và nhãn aria trên các nút bấm đổi theme
 * @param {"light" | "dark"} theme Chế độ giao diện đang kích hoạt
 * @returns {void}
 */
export function updateThemeButton(theme) {
  const isDark = theme === "dark";
  const isEn = isEnglishLang();

  // Chuẩn bị bộ chuỗi hiển thị song ngữ Việt/Anh cho trạng thái, gợi ý và thuộc tính a11y
  const currentText = isDark
    ? (isEn ? "Dark Mode" : "Chế độ Tối")
    : (isEn ? "Light Mode" : "Chế độ Sáng");
  const hintText = isDark
    ? (isEn ? "Tap to switch Light" : "Chạm để đổi sang Sáng")
    : (isEn ? "Tap to switch Dark" : "Chạm để đổi sang Tối");
  const labelText = isDark
    ? (isEn ? "Switch to Light Mode" : "Chuyển sang giao diện Sáng")
    : (isEn ? "Switch to Dark Mode" : "Chuyển sang giao diện Tối");

  // Duyệt cả nút trên Header và thẻ hành động trong Drawer mobile
  for (const id of THEME_BTN_IDS) {
    const btn = document.getElementById(id);
    if (!btn) continue;

    // Nút trong drawer dùng kích thước 16px, nút header dùng 18px
    const iconSize = id === "drawer-theme-toggle-btn" ? 16 : 18;
    const iconSpan = btn.querySelector(".theme-icon");
    if (iconSpan) {
      iconSpan.innerHTML = buildThemeIconSvg(isDark, iconSize);
    }

    // Cập nhật chữ trạng thái và gợi ý nếu nút có cấu trúc thẻ Drawer
    const currentEl = btn.querySelector(".theme-current-text");
    if (currentEl) {
      currentEl.textContent = currentText;
    }

    const hintEl = btn.querySelector(".theme-switch-hint");
    if (hintEl) {
      hintEl.textContent = hintText;
    }

    // Cập nhật thuộc tính aria-label và tooltip title để hỗ trợ trình đọc màn hình
    btn.setAttribute("aria-label", labelText);
    btn.setAttribute("title", labelText);
  }
}

/**
 * Chuyển đổi qua lại giữa chế độ Sáng và Tối khi người dùng bấm nút
 * @returns {void}
 */
function handleThemeToggleClick() {
  // Đọc trạng thái hiện tại trên thẻ <html> rồi đảo sang chế độ còn lại
  const active = document.documentElement.getAttribute("data-theme") || "light";
  const next = active === "dark" ? "light" : "dark";
  setTheme(next);
}

/**
 * Khởi tạo theme khi trang được nạp và đăng ký các listener đồng bộ giao diện
 * @returns {void}
 */
export function initTheme() {
  // Áp dụng theme ban đầu ngay khi module khởi chạy
  const current = getTheme();
  setTheme(current);

  // Gán sự kiện click cho các nút chuyển đổi theme hiện có trên trang
  for (const id of THEME_BTN_IDS) {
    const btn = document.getElementById(id);
    if (btn) {
      btn.addEventListener("click", handleThemeToggleClick);
    }
  }

  /**
   * Đồng bộ nhãn thẻ Theme trên Drawer và Header khi người dùng đổi ngôn ngữ.
   * @returns {void}
   */
  window.addEventListener("languageChanged", () => {
    const active = document.documentElement.getAttribute("data-theme") || getTheme();
    updateThemeButton(active);
  });

  // Lắng nghe thay đổi theme từ hệ điều hành nếu người dùng chưa chọn thủ công
  if (window.matchMedia) {
    /**
     * Tự động chuyển giao diện theo hệ điều hành khi chưa có tùy chọn lưu tay trong LocalStorage.
     * @param {MediaQueryListEvent} e Sự kiện thay đổi prefers-color-scheme
     * @returns {void}
     */
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      if (!localStorage.getItem(STORAGE_KEYS.THEME)) {
        setTheme(e.matches ? "dark" : "light");
      }
    });
  }
}
