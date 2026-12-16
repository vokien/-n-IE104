/**
 * =============================================================
 * MODULES/BOOKMARK-MODAL.JS - Watchlist Modal & Card Triggers (ESM)
 * Quản lý popup xem nhanh danh sách mục tiêu đã lưu
 * Áp dụng Event Delegation và Keyboard Accessibility (a11y)
 * =============================================================
 */

import {
  getBookmarks,
  isBookmarked,
  toggleBookmark,
  removeBookmark,
  clearAllBookmarks,
  updateBadgeCounter
} from "./storage.js";

let previousActiveElement = null;

/**
 * Khởi tạo Modal danh sách mục tiêu (Watchlist) và gán các sự kiện tương tác bookmark
 * thông qua Event Delegation cùng hỗ trợ điều hướng bàn phím (Accessibility).
 * @returns {void}
 */
export function initBookmarkModal() {
  // Truy vấn các phần tử DOM điều khiển Modal Bookmark
  const modalBackdrop = document.getElementById("bookmark-modal-backdrop");
  const modalContainer = modalBackdrop ? modalBackdrop.querySelector(".bookmark-modal") : null;
  const openBtn = document.getElementById("bookmark-header-btn");
  const closeBtn = document.getElementById("bookmark-modal-close-btn");
  const clearBtn = document.getElementById("bookmark-modal-clear-btn");
  const modalBody = document.getElementById("bookmark-modal-body");

  /**
   * Đóng và gỡ bỏ hộp thoại overlay xác nhận xóa tất cả nếu đang tồn tại trong DOM.
   * @returns {void}
   */
  function hideConfirmOverlay() {
    const existingOverlay = document.querySelector(".confirm-overlay");
    if (existingOverlay) {
      existingOverlay.remove();
    }
  }

  /**
   * Tạo và hiển thị overlay xác nhận xóa toàn bộ danh sách mục tiêu đè lên Watchlist modal.
   * @returns {void}
   */
  function showConfirmOverlay() {
    // Xóa overlay cũ (nếu có) trước khi tạo mới để tránh chồng lớp
    hideConfirmOverlay();

    // Khởi tạo phần tử alertdialog phục vụ xác nhận hành động nguy hiểm
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.setAttribute("role", "alertdialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-labelledby", "confirm-overlay-title");
    overlay.setAttribute("aria-describedby", "confirm-overlay-desc");

    overlay.innerHTML = `
      <div class="confirm-overlay-dialog">
        <div class="confirm-overlay-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>
            <line x1="12" y1="9" x2="12" y2="13"/>
            <line x1="12" y1="17" x2="12.01" y2="17"/>
          </svg>
        </div>
        <h4 id="confirm-overlay-title" class="confirm-overlay-title">Xác Nhận Xóa Danh Sách</h4>
        <p id="confirm-overlay-desc" class="confirm-overlay-desc">
          Bạn có chắc chắn muốn xóa toàn bộ danh sách mục tiêu đã lưu không?
        </p>
        <div class="confirm-overlay-actions">
          <button type="button" class="btn-cancel-confirm" id="confirm-cancel-btn">Hủy bỏ</button>
          <button type="button" class="btn-danger-confirm" id="confirm-accept-btn">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <polyline points="3 6 5 6 21 6"></polyline>
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
            </svg>
            <span>Xác nhận xóa</span>
          </button>
        </div>
      </div>
    `;

    // Gắn sự kiện cho nút Hủy bỏ
    overlay.querySelector("#confirm-cancel-btn")?.addEventListener("click", hideConfirmOverlay);
    /**
     * Xác nhận xóa toàn bộ bookmark, render lại modal rỗng và đồng bộ các nút trên thẻ.
     * @returns {void}
     */
    overlay.querySelector("#confirm-accept-btn")?.addEventListener("click", () => {
      clearAllBookmarks();
      renderBookmarksList();
      updateTriggerButtons();
      hideConfirmOverlay();
    });

    /**
     * Đóng hộp thoại xác nhận khi người dùng bấm ra vùng nền mờ bên ngoài dialog.
     * @param {MouseEvent} e Sự kiện click trên overlay
     * @returns {void}
     */
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) {
        hideConfirmOverlay();
      }
    });

    document.body.appendChild(overlay);

    // Focus nút Hủy bỏ an toàn để tránh bấm nhầm phím Enter xóa dữ liệu
    const cancelBtn = overlay.querySelector("#confirm-cancel-btn");
    if (cancelBtn) cancelBtn.focus();
  }

  /**
   * Mở Bookmark Modal, render danh sách mới nhất và khóa cuộn nền trang.
   * @returns {void}
   */
  function openModal() {
    if (!modalBackdrop) return;
    // Ghi nhớ phần tử đang focus trước đó để khôi phục khi đóng modal
    previousActiveElement = document.activeElement;
    renderBookmarksList();
    modalBackdrop.classList.add("active");
    modalBackdrop.setAttribute("aria-hidden", "false");
    
    // Đưa focus vào nút đóng hoặc nội dung modal để hỗ trợ bàn phím
    if (closeBtn) {
      closeBtn.focus();
    }
    document.body.style.overflow = "hidden"; // Ngăn cuộn trang nền
  }

  /**
   * Đóng Bookmark Modal, dọn confirm overlay và trả lại focus về nút kích hoạt ban đầu.
   * @returns {void}
   */
  function closeModal() {
    if (!modalBackdrop) return;
    hideConfirmOverlay();
    modalBackdrop.classList.remove("active");
    modalBackdrop.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";

    // Phục hồi focus lại nút trigger ban đầu nếu còn tồn tại trong DOM
    if (previousActiveElement && typeof previousActiveElement.focus === "function") {
      previousActiveElement.focus();
    }
  }

  // Gán sự kiện mở/đóng modal cho nút trên Header và nút dấu X
  if (openBtn) {
    openBtn.addEventListener("click", openModal);
  }

  if (closeBtn) {
    closeBtn.addEventListener("click", closeModal);
  }

  // Đóng khi click ngoài backdrop
  if (modalBackdrop) {
    /**
     * Đóng modal khi người dùng bấm trực tiếp lên phần nền mờ backdrop.
     * @param {MouseEvent} e Sự kiện click trên backdrop
     * @returns {void}
     */
    modalBackdrop.addEventListener("click", (e) => {
      if (e.target === modalBackdrop) {
        closeModal();
      }
    });
  }

  /**
   * Đóng overlay xác nhận hoặc Bookmark Modal khi nhấn phím Escape.
   * @param {KeyboardEvent} e Sự kiện bàn phím toàn cục
   * @returns {void}
   */
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      // Ưu tiên đóng hộp thoại xác nhận trước nếu đang mở chồng lên modal
      const activeOverlay = document.querySelector(".confirm-overlay");
      if (activeOverlay) {
        e.stopPropagation();
        hideConfirmOverlay();
        return;
      }
      if (modalBackdrop && modalBackdrop.classList.contains("active")) {
        closeModal();
      }
    }
  });

  // Kích hoạt hộp thoại xác nhận khi bấm nút Xóa tất cả
  if (clearBtn) {
    /**
     * Kiểm tra danh sách không rỗng trước khi mở overlay xác nhận xóa tất cả.
     * @returns {void}
     */
    clearBtn.addEventListener("click", () => {
      const list = getBookmarks();
      if (list.length === 0) return;
      showConfirmOverlay();
    });
  }

  // EVENT DELEGATION: Xử lý tương tác trong Modal Body (xóa từng mục hoặc click điều hướng)
  if (modalBody) {
    /**
     * Ủy quyền xử lý click trong danh sách mục tiêu (xóa một venue hoặc mở chi tiết venue).
     * @param {MouseEvent} e Sự kiện click bên trong modal body
     * @returns {void}
     */
    modalBody.addEventListener("click", (e) => {
      // Trường hợp 1: Bấm nút xóa một mục tiêu cụ thể
      const removeBtn = e.target.closest(".remove-item-btn");
      if (removeBtn) {
        const venueId = removeBtn.getAttribute("data-id");
        if (venueId) {
          removeBookmark(venueId);
          renderBookmarksList();
          updateTriggerButtons();
        }
        return;
      }

      // Trường hợp 2: Xử lý điều hướng khi bấm vào liên kết mục tiêu
      const itemLink = e.target.closest(".watchlist-item-link");
      if (itemLink) {
        const venueId = itemLink.getAttribute("data-id");
        const isVenuesPage = window.location.pathname.endsWith("venues.html");

        // Nếu đang ở sẵn trang venues.html thì focus trực tiếp venue thay vì tải lại trang
        if (isVenuesPage && typeof window.focusVenueById === "function") {
          e.preventDefault();
          closeModal();
          window.focusVenueById(venueId);
          window.history.pushState(null, "", `venues.html?id=${encodeURIComponent(venueId)}`);
        } else {
          // Ở các trang khác chỉ đóng modal và để thẻ <a> điều hướng bình thường
          closeModal();
        }
      }
    });
  }

  /**
   * EVENT DELEGATION: Lắng nghe click vào các nút Bookmark (.bookmark-trigger-btn) trên toàn trang.
   * @param {MouseEvent} e Sự kiện click trên document
   * @returns {void}
   */
  document.addEventListener("click", (e) => {
    const triggerBtn = e.target.closest(".bookmark-trigger-btn");
    if (!triggerBtn) return;

    // Thu thập metadata venue từ thuộc tính data-* của nút kích hoạt
    const id = triggerBtn.getAttribute("data-id");
    const name = triggerBtn.getAttribute("data-name");
    const rank = triggerBtn.getAttribute("data-rank");
    // Phân loại hội nghị / tạp chí theo tiền tố mã ID
    const isConf = id.startsWith("CONF");
    const type = isConf ? "conference" : "journal";

    // Bật/tắt bookmark và cập nhật lại toàn bộ nút bấm tương ứng
    toggleBookmark({
      id,
      name,
      acronym: isConf ? (triggerBtn.getAttribute("data-acronym") ?? name.split(" ")[0]) : null,
      type,
      scopus_rank: !isConf ? rank : null,
      core_rank: isConf ? rank : null
    });

    updateTriggerButtons();
  });

  /**
   * Lắng nghe sự kiện toàn cục khi danh sách bookmark thay đổi từ các module khác.
   * @returns {void}
   */
  window.addEventListener("venueBookmarkChanged", () => {
    updateTriggerButtons();
    updateBadgeCounter();
  });

  // Cập nhật trạng thái nút và số đếm ban đầu ngay khi khởi tạo
  updateTriggerButtons();
  updateBadgeCounter();
}

/**
 * Render danh sách bookmarks vào nội dung modal (hoặc trạng thái rỗng nếu chưa lưu mục nào).
 * @returns {void}
 */
export function renderBookmarksList() {
  const modalBody = document.getElementById("bookmark-modal-body");
  if (!modalBody) return;

  const list = getBookmarks();

  // Hiển thị thông báo hướng dẫn nếu người dùng chưa lưu venue nào
  if (list.length === 0) {
    modalBody.innerHTML = `
      <div class="modal-empty-state">
        <svg viewBox="0 0 24 24" width="48" height="48" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" class="empty-icon">
          <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>
        </svg>
        <p class="empty-title">Chưa có venue nào trong danh sách mục tiêu</p>
        <p class="empty-desc">Nhấn vào nút "Lưu" trên các thẻ hội nghị hoặc tạp chí để theo dõi tiến độ nộp bài.</p>
      </div>
    `;
    return;
  }

  // Biến đổi từng mục đã lưu thành thẻ HTML có thoát ký tự đặc biệt (XSS-safe)
  const itemsHtml = list.map(v => {
    const isJournal = v.type === "journal";
    const rankText = v.scopus_rank ? `Scopus ${v.scopus_rank}` : (v.core_rank ? `CORE ${v.core_rank}` : "N/A");
    const typeText = isJournal ? "Tạp chí" : "Hội nghị";

    return `
      <div class="watchlist-item">
        <a href="venues.html?id=${encodeURIComponent(v.id)}" class="watchlist-item-link" data-id="${escapeHtml(v.id)}" title="${escapeHtml(v.name)}">
          <div class="watchlist-item-title">
            ${v.acronym ? `<strong>${v.acronym}</strong> - ` : ""}${escapeHtml(v.name)}
          </div>
          <div class="watchlist-item-meta">
            <span class="watchlist-type-tag">${typeText}</span>
            <span class="watchlist-rank-tag">${rankText}</span>
          </div>
        </a>
        <button type="button" class="btn-icon remove-item-btn" data-id="${escapeHtml(v.id)}" title="Xóa khỏi danh sách" aria-label="Xóa ${escapeHtml(v.name)} khỏi danh sách">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="18" y1="6" x2="6" y2="18"/>
            <line x1="6" y1="6" x2="18" y2="18"/>
          </svg>
        </button>
      </div>
    `;
  }).join("");

  modalBody.innerHTML = `<div class="watchlist-list">${itemsHtml}</div>`;
}

/**
 * Cập nhật trạng thái (class, aria-pressed, icon và nhãn) của tất cả nút bookmark trên các thẻ venue.
 * @returns {void}
 */
export function updateTriggerButtons() {
  const buttons = document.querySelectorAll(".bookmark-trigger-btn");
  buttons.forEach(btn => {
    const id = btn.getAttribute("data-id");
    // Bỏ qua nút thiếu thuộc tính data-id
    if (!id) return;

    // Kiểm tra venue hiện có trong Watchlist hay chưa để đổi trạng thái hiển thị
    const saved = isBookmarked(id);
    btn.classList.toggle("bookmarked", saved);
    btn.setAttribute("aria-pressed", String(saved));

    // Dùng icon trái tim tô đặc khi đã lưu và viền rỗng khi chưa lưu
    const iconSvg = saved
      ? `<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>`
      : `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>`;

    btn.innerHTML = `${iconSvg} <span>${saved ? "Đã lưu" : "Lưu"}</span>`;
  });
}

/**
 * Thoát các ký tự đặc biệt HTML nhằm ngăn ngừa lỗi chèn mã (XSS) khi render bằng innerHTML.
 * @param {string|number|null|undefined} str Chuỗi đầu vào cần làm sạch
 * @returns {string} Chuỗi đã được mã hóa các thực thể HTML an toàn
 */
function escapeHtml(str) {
  // Trả về chuỗi rỗng nếu đầu vào falsy
  if (!str) return "";
  // Thay thế tuần tự &, <, >, ", ' sang thực thể HTML tương ứng
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
