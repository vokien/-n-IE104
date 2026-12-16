/**
 * =============================================================
 * MODULES/NAVIGATION.JS - Wheel Navigation & Mobile Menu (ESM)
 * Quản lý thanh điều hướng Hub-and-Spoke mô hình bánh xe
 * =============================================================
 */

/**
 * Đóng menu điều hướng trên thiết bị di động nếu đang mở
 * @param {HTMLElement|null} wheelNav Phần tử <nav> điều hướng bánh xe
 * @param {HTMLElement|null} mobileMenuBtn Nút bật/tắt menu trên giao diện mobile
 * @param {boolean} [restoreFocus=false] Có đưa tiêu điểm bàn phím về nút mở menu hay không
 * @returns {void}
 */
function closeMobileMenu(wheelNav, mobileMenuBtn, restoreFocus = false) {
  // Thoát sớm nếu thiếu phần tử DOM hoặc drawer hiện không ở trạng thái mở
  if (!wheelNav || !mobileMenuBtn || !wheelNav.classList.contains("open")) {
    return;
  }
  // Gỡ lớp mở drawer và cập nhật trạng thái a11y aria-expanded
  wheelNav.classList.remove("open");
  mobileMenuBtn.setAttribute("aria-expanded", "false");
  mobileMenuBtn.classList.remove("active");
  // Trả focus về nút menu khi người dùng đóng bằng phím Escape
  if (restoreFocus) {
    mobileMenuBtn.focus();
  }
}

/**
 * Chuẩn hóa pathname để đồng nhất URL gốc thư mục (/) và index.html
 * @param {string} pathname Đường dẫn URL thô cần chuẩn hóa
 * @returns {string} Đường dẫn đã giải mã và chuẩn hóa tệp index.html mặc định
 */
function normalizePathname(pathname) {
  // Giải mã ký tự tiếng Việt / khoảng trắng trong đường dẫn (ví dụ %20)
  const decoded = decodeURIComponent(pathname || "");
  // Nếu đường dẫn rỗng hoặc kết thúc bằng dấu '/', bổ sung index.html để so khớp đồng nhất
  if (!decoded || decoded.endsWith("/")) {
    return `${decoded}index.html`;
  }
  return decoded;
}

/**
 * Kiểm tra liên kết có trỏ tới đúng trang hiện tại hay không (bỏ qua liên kết #hash nội trang)
 * @param {HTMLAnchorElement} link Thẻ liên kết cần kiểm tra
 * @returns {boolean} true nếu link trỏ tới chính trang hiện tại và không chứa hash
 */
function isSamePageLink(link) {
  const rawHref = link.getAttribute("href");
  // Bỏ qua liên kết rỗng hoặc neo nội trang bắt đầu bằng '#'
  if (!rawHref || rawHref.startsWith("#")) return false;

  try {
    // Phân giải cả URL hiện tại và URL đích thành đối tượng URL chuẩn
    const currentUrl = new URL(window.location.href);
    const targetUrl = new URL(rawHref, window.location.href);
    // Loại trừ liên kết ngoài domain hoặc liên kết có gắn #hash cuộn tới section cụ thể
    if (targetUrl.origin !== currentUrl.origin) return false;
    if (targetUrl.hash) return false;
    // Bỏ phần mở rộng .html để hỗ trợ đồng thời cả Clean URL và đường dẫn tệp tĩnh
    const curPath = normalizePathname(currentUrl.pathname).replace(/\.html$/, "");
    const tarPath = normalizePathname(targetUrl.pathname).replace(/\.html$/, "");
    return curPath === tarPath;
  } catch {
    // Trả về false an toàn nếu href không hợp lệ khi phân tích bằng new URL()
    return false;
  }
}

/**
 * Cuộn mượt lên đầu trang, tôn trọng cài đặt giảm chuyển động của hệ thống
 * @returns {void}
 */
function scrollToPageTop() {
  // Kiểm tra tùy chọn prefers-reduced-motion của hệ điều hành nhằm bảo vệ a11y
  const prefersReducedMotion =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Dùng 'instant' nếu người dùng yêu cầu giảm chuyển động, ngược lại dùng 'smooth'
  window.scrollTo({
    top: 0,
    left: 0,
    behavior: prefersReducedMotion ? "instant" : "smooth"
  });
}

/**
 * Khi đang ở trong một trang mà bấm lại mục tương ứng trên menu, cuộn mượt lên đầu trang thay vì tải lại
 * @param {HTMLElement|null} wheelNav Phần tử điều hướng chính
 * @param {HTMLElement|null} mobileMenuBtn Nút menu di động
 * @returns {void}
 */
function bindSamePageSmoothScroll(wheelNav, mobileMenuBtn) {
  const menuLinks = document.querySelectorAll(".wheel-nav a, .brand-logo, .footer-nav a");

  menuLinks.forEach(link => {
    /**
     * Xử lý sự kiện click lên liên kết điều hướng để cuộn lên đầu trang nếu trùng trang hiện tại.
     * @param {MouseEvent} e Sự kiện click chuột
     * @returns {void}
     */
    link.addEventListener("click", (e) => {
      // Bỏ qua nếu người dùng giữ phím bổ trợ (mở tab mới) hoặc không phải chuột trái
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) {
        return;
      }
      // Chỉ chặn tải lại trang khi đúng là liên kết trỏ tới chính trang hiện tại
      if (!isSamePageLink(link)) return;

      e.preventDefault();
      // Đóng drawer di động (nếu đang mở) trước khi cuộn
      closeMobileMenu(wheelNav, mobileMenuBtn);

      // Xóa #hash còn sót trên thanh địa chỉ mà không làm tải lại trang
      if (window.location.hash && window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
      }

      scrollToPageTop();
    });
  });
}

/**
 * Khởi tạo điều hướng mô hình bánh xe, bao gồm nút menu mobile,
 * phím Escape, click ngoài vùng drawer, highlight link active và smooth scroll.
 * @returns {void}
 */
export function initNavigation() {
  const mobileMenuBtn = document.querySelector(".mobile-menu-btn");
  const wheelNav = document.querySelector(".wheel-nav");

  if (mobileMenuBtn && wheelNav) {
    /**
     * Đảo trạng thái đóng/mở menu điều hướng di động khi bấm nút Hamburger.
     * @returns {void}
     */
    mobileMenuBtn.addEventListener("click", () => {
      // Đồng bộ class open/active và giá trị aria-expanded cho trình đọc màn hình
      const isOpen = wheelNav.classList.toggle("open");
      mobileMenuBtn.setAttribute("aria-expanded", String(isOpen));
      mobileMenuBtn.classList.toggle("active", isOpen);
    });

    /**
     * Đóng drawer điều hướng khi người dùng nhấn phím Escape và trả focus về nút menu.
     * @param {KeyboardEvent} e Sự kiện bàn phím
     * @returns {void}
     */
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeMobileMenu(wheelNav, mobileMenuBtn, true);
      }
    });

    /**
     * Tự động đóng drawer điều hướng khi người dùng bấm ra ngoài vùng menu và nút toggle.
     * @param {MouseEvent} e Sự kiện click trên document
     * @returns {void}
     */
    document.addEventListener("click", (e) => {
      if (
        wheelNav.classList.contains("open") &&
        !wheelNav.contains(e.target) &&
        !mobileMenuBtn.contains(e.target)
      ) {
        closeMobileMenu(wheelNav, mobileMenuBtn);
      }
    });
  }

  // Tự động highlight trang hiện tại (Active Nav Link)
  highlightActiveLink();

  // Cuộn mượt lên đầu trang nếu bấm vào mục của trang hiện tại trên menu
  bindSamePageSmoothScroll(wheelNav, mobileMenuBtn);
}

/**
 * Đánh dấu link active tương ứng với trang đang duyệt
 * @returns {void}
 */
export function highlightActiveLink() {
  // 1. Ưu tiên kiểm tra thuộc tính active đã được chỉ định từ <app-header active="...">
  const appHeader = document.querySelector("app-header");
  const headerActiveKey = (appHeader?.getAttribute("active") || "").toLowerCase().trim();

  // 2. Chuẩn hóa đường dẫn URL hiện tại (hỗ trợ cả Clean URL /venues lẫn file URL /venues.html)
  const rawPath = (window.location.pathname.split("/").pop() || "index.html").split("?")[0].split("#")[0];
  const currentBase = rawPath.replace(/\.html$/, "").toLowerCase() || "index";

  const navLinks = document.querySelectorAll(".wheel-nav a, .footer-nav a");

  navLinks.forEach(link => {
    const href = link.getAttribute("href");
    if (!href) return;
    
    // Tách bỏ query/hash và phần đuôi .html của href để so khớp linh hoạt
    const pageKey = (link.getAttribute("data-nav-key") || "").toLowerCase().trim();
    const cleanHref = href.split("?")[0].split("#")[0];
    const targetBase = cleanHref.replace(/\.html$/, "").toLowerCase();

    // So khớp theo header active key, data-nav-key hoặc URL pathname chuẩn hóa
    const isCurrent =
      (headerActiveKey && (pageKey === headerActiveKey || targetBase === headerActiveKey || (headerActiveKey === "home" && targetBase === "index"))) ||
      targetBase === currentBase ||
      ((currentBase === "" || currentBase === "index") && (targetBase === "" || targetBase === "index"));

    // Gán hoặc gỡ class active cùng thuộc tính aria-current="page"
    if (isCurrent) {
      link.classList.add("active");
      link.setAttribute("aria-current", "page");
    } else {
      link.classList.remove("active");
      link.removeAttribute("aria-current");
    }
  });
}
