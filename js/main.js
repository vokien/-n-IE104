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
  // Gắn các hàm/đối tượng cốt lõi lên window để hỗ trợ debug và tích hợp giữa các script
  window.AppStorage = AppStorage;
  window.updateTriggerButtons = updateTriggerButtons;
  window.hydrateVenueStats = hydrateVenueStats;
}

/**
 * Điểm khởi chạy chính của ứng dụng sau khi cây DOM đã được phân tích xong.
 * Khởi tạo tuần tự theme, điều hướng, bookmark modal, trung tâm thông báo,
 * form tìm kiếm Hero, placeholder responsive và hydrate dữ liệu thống kê.
 * @returns {void}
 */
document.addEventListener("DOMContentLoaded", () => {
  // 1. Khởi tạo hệ thống Theme Sáng / Tối từ LocalStorage hoặc hệ điều hành
  initTheme();

  // 2. Khởi tạo thanh điều hướng Hub-and-Spoke mô hình bánh xe (Wheel Model)
  initNavigation();

  // 3. Khởi tạo Hộp thoại Bookmark & Danh sách mục tiêu (Watchlist)
  initBookmarkModal();

  // 4. Khởi tạo Trung tâm Thông báo Biến động Deadline & Mục tiêu
  initNotificationCenter();

  // 5. Lắng nghe form tìm kiếm nhanh trên Hero Banner
  const heroSearchForm = document.querySelector(".hero-search-form");
  const heroSearchInput = document.getElementById("hero-search-input");

  // Chỉ gắn listener khi trang hiện tại có Hero Search Form (ví dụ index.html)
  if (heroSearchForm && heroSearchInput) {
    /**
     * Lưu từ khóa tìm kiếm hợp lệ vào lịch sử trước khi trình duyệt điều hướng sang venues.html.
     * @returns {void}
     */
    heroSearchForm.addEventListener("submit", () => {
      // Loại bỏ khoảng trắng dư thừa hai đầu để tránh lưu chuỗi rỗng
      const query = heroSearchInput.value.trim();
      if (query) {
        saveSearchQuery(query);
      }
    });
  }

  /**
   * Điều chỉnh nội dung placeholder của các ô nhập liệu theo kích thước màn hình.
   * Giúp rút gọn văn bản gợi ý trên thiết bị di động (<= 576px) để tránh bị cắt chữ.
   * @returns {void}
   */
  function adaptResponsivePlaceholders() {
    // Kiểm tra breakpoint mobile để chọn bộ placeholder phù hợp
    const isMobile = window.matchMedia("(max-width: 576px)").matches;
    document.querySelectorAll("input[data-placeholder-mobile]").forEach(input => {
      // Đọc giá trị placeholder dành riêng cho mobile và desktop (fallback về placeholder mặc định)
      const mobilePh = input.getAttribute("data-placeholder-mobile");
      const desktopPh = input.getAttribute("data-placeholder-desktop") || input.placeholder;
      // Cập nhật placeholder tương ứng theo trạng thái viewport hiện tại
      if (isMobile && mobilePh) {
        input.placeholder = mobilePh;
      } else if (!isMobile && desktopPh) {
        input.placeholder = desktopPh;
      }
    });
  }

  // Chạy ngay khi DOM sẵn sàng và cập nhật thụ động khi người dùng thay đổi kích thước cửa sổ
  adaptResponsivePlaceholders();
  window.addEventListener("resize", adaptResponsivePlaceholders, { passive: true });

  // 7. Hydrate tức thì từ khóa gợi ý từ cache (0ms, Zero CLS) rồi đồng bộ dữ liệu thời gian thực
  const cachedHeroTags = readCachedHeroTags();
  if (cachedHeroTags) {
    // Render trước các thẻ gợi ý từ cache để tránh giật bố cục khi chờ fetch JSON
    renderHeroTags(cachedHeroTags);
  }
  // Nạp và cập nhật số liệu thống kê thực tế từ nguồn dữ liệu venue
  hydrateVenueStats();

  console.log("🌐 [IE104] Kiến trúc Mô hình Bánh xe (Wheel Model Hub) đã sẵn sàng - 100% Vanilla JS ESM.");
});
