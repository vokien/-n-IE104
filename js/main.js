/**
 * =============================================================
 * MAIN.JS - Primary Application ESM Entrypoint
 * Đồ án IE104 - Internet và Công nghệ Web
 * Tích hợp kiến trúc Module Vanilla JS theo chuẩn SRP
 * =============================================================
 */

import { initTheme } from "./modules/theme.js";
import { initNavigation } from "./modules/navigation.js";
import { initBookmarkModal, updateTriggerButtons } from "./modules/bookmark-modal.js";
import { initNotificationCenter } from "./modules/notification-manager.js";
import { saveSearchQuery, AppStorage } from "./modules/storage.js";
import { hydrateVenueStats, renderHeroTags, readCachedHeroTags } from "./modules/venue-data.js";
import "./modules/i18n.js";

// Đảm bảo tương thích toàn cục cho console DevTools và kiểm thử
if (typeof window !== "undefined") {
  window.AppStorage = AppStorage;
  window.updateTriggerButtons = updateTriggerButtons;
  window.hydrateVenueStats = hydrateVenueStats;
}

document.addEventListener("DOMContentLoaded", () => {
  // 1. Khởi tạo hệ thống Theme Sáng / Tối
  initTheme();

  // 2. Khởi tạo thanh điều hướng Hub-and-Spoke mô hình bánh xe
  initNavigation();

  // 3. Khởi tạo Hộp thoại Bookmark & Danh sách mục tiêu
  initBookmarkModal();

  // 4. Khởi tạo Trung tâm Thông báo Biến động Deadline & Mục tiêu
  initNotificationCenter();

  // 5. Lắng nghe form tìm kiếm nhanh trên Hero Banner
  const heroSearchForm = document.querySelector(".hero-search-form");
  const heroSearchInput = document.getElementById("hero-search-input");

  if (heroSearchForm && heroSearchInput) {
    heroSearchForm.addEventListener("submit", () => {
      const query = heroSearchInput.value.trim();
      if (query) {
        saveSearchQuery(query);
      }
    });
  }

  // 6. Thích ứng placeholder trên màn hình nhỏ (chống bị cắt chữ trên Samsung S24 / mobile)
  function adaptResponsivePlaceholders() {
    const isMobile = window.matchMedia("(max-width: 576px)").matches;
    document.querySelectorAll("input[data-placeholder-mobile]").forEach(input => {
      const mobilePh = input.getAttribute("data-placeholder-mobile");
      const desktopPh = input.getAttribute("data-placeholder-desktop") || input.placeholder;
      if (isMobile && mobilePh) {
        input.placeholder = mobilePh;
      } else if (!isMobile && desktopPh) {
        input.placeholder = desktopPh;
      }
    });
  }

  adaptResponsivePlaceholders();
  window.addEventListener("resize", adaptResponsivePlaceholders, { passive: true });

  // 7. Hydrate tức thì từ khóa gợi ý từ cache (0ms, Zero CLS) rồi đồng bộ dữ liệu thời gian thực
  const cachedHeroTags = readCachedHeroTags();
  if (cachedHeroTags) {
    renderHeroTags(cachedHeroTags);
  }
  hydrateVenueStats();

  console.log("🌐 [IE104] Kiến trúc Mô hình Bánh xe (Wheel Model Hub) đã sẵn sàng - 100% Vanilla JS ESM.");
});
