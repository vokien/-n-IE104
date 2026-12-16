/**
 * =============================================================
 * MODULES/STORAGE.JS - Client-side Storage Management (ESM)
 * Quản lý LocalStorage an toàn (try/catch chống QuotaExceededError)
 * Tuân thủ chuẩn Vanilla Web & SRP (Single Responsibility Principle)
 * =============================================================
 */

export const STORAGE_KEYS = {
  BOOKMARKS: "ie104_venue_bookmarks",
  SEARCH_HISTORY: "ie104_search_history",
  THEME: "ie104_theme_preference"
};

/**
 * Lấy danh sách bookmark từ localStorage
 * @returns {Array<Object>} Mảng danh sách venue đã lưu
 */
export function getBookmarks() {
  try {
    // Đọc chuỗi JSON từ khóa BOOKMARKS và phân tích thành mảng đối tượng
    const raw = localStorage.getItem(STORAGE_KEYS.BOOKMARKS);
    return raw ? JSON.parse(raw) : [];
  } catch (error) {
    // Trả về mảng rỗng nếu dữ liệu lưu bị hỏng hoặc trình duyệt chặn Storage
    console.error("[Storage] Không thể đọc danh sách bookmarks:", error);
    return [];
  }
}

/**
 * Kiểm tra một venue đã được lưu hay chưa
 * @param {string} venueId Mã định danh duy nhất của venue
 * @returns {boolean} true nếu venue đã có trong Watchlist
 */
export function isBookmarked(venueId) {
  // Guard khi venueId rỗng hoặc undefined
  if (!venueId) return false;
  const list = getBookmarks();
  return list.some(item => item.id === venueId);
}

/**
 * Thêm hoặc xóa bookmark (Toggle)
 * @param {Object} venue Thông tin venue cần thêm hoặc gỡ khỏi Watchlist
 * @returns {boolean} true nếu vừa thêm, false nếu vừa xóa hoặc dữ liệu không hợp lệ
 */
export function toggleBookmark(venue) {
  // Bỏ qua nếu đối tượng venue thiếu thông tin định danh
  if (!venue || !venue.id) return false;
  const list = getBookmarks();
  const existingIndex = list.findIndex(item => item.id === venue.id);

  let isAdded = false;
  if (existingIndex > -1) {
    // Đã tồn tại trong danh sách -> xóa bỏ phần tử tại vị trí tìm thấy
    list.splice(existingIndex, 1);
    isAdded = false;
  } else {
    // Trích xuất hạn nộp bài nếu có (để theo dõi biến động deadline)
    let initialDeadline = venue.deadline || null;
    let initialAbstractDeadline = venue.abstract_deadline || null;
    let initialDecisionDeadline = venue.decision_deadline || null;
    // Nếu chưa có trường deadline phẳng, lấy mốc đầu tiên từ mảng submission_deadlines
    if (venue.submission_deadlines && Array.isArray(venue.submission_deadlines) && venue.submission_deadlines.length > 0) {
      initialDeadline = initialDeadline || venue.submission_deadlines[0].deadline || null;
      initialAbstractDeadline = initialAbstractDeadline || venue.submission_deadlines[0].abstract_deadline || null;
      initialDecisionDeadline = initialDecisionDeadline || venue.submission_deadlines[0].decision_deadline || null;
    }

    // Tự suy luận loại hình venue nếu caller không truyền sẵn trường type
    const detectedType = venue.type || (venue.core_rank ? "conference" : (venue.scopus_rank ? "journal" : "unknown"));

    // Đẩy bản ghi rút gọn kèm timestamp lưu để kiểm tra thay đổi hạn nộp về sau
    list.push({
      id: venue.id,
      name: venue.name,
      acronym: venue.acronym || null,
      type: detectedType,
      scopus_rank: venue.scopus_rank || null,
      core_rank: venue.core_rank || null,
      saved_deadline: initialDeadline,
      saved_abstract_deadline: initialAbstractDeadline,
      saved_decision_deadline: initialDecisionDeadline,
      saved_at: new Date().toISOString()
    });
    isAdded = true;
  }

  // Ghi lại vào localStorage và phát sự kiện đồng bộ toàn cục
  saveBookmarks(list);
  dispatchBookmarkEvent(isAdded ? "added" : "removed", venue, list.length);
  return isAdded;
}

/**
 * Xóa một venue khỏi bookmarks theo ID
 * @param {string} venueId Mã định danh của venue cần xóa
 * @returns {void}
 */
export function removeBookmark(venueId) {
  if (!venueId) return;
  let list = getBookmarks();
  // Lọc bỏ mục tiêu có id trùng khớp rồi lưu lại danh sách mới
  list = list.filter(item => item.id !== venueId);
  saveBookmarks(list);
  dispatchBookmarkEvent("removed", { id: venueId }, list.length);
}

/**
 * Xóa toàn bộ bookmarks khỏi localStorage và cập nhật giao diện liên quan
 * @returns {void}
 */
export function clearAllBookmarks() {
  try {
    // Gỡ hẳn khóa lưu trữ, đặt lại badge về 0 và thông báo sự kiện "cleared"
    localStorage.removeItem(STORAGE_KEYS.BOOKMARKS);
    updateBadgeCounter();
    dispatchBookmarkEvent("cleared", null, 0);
  } catch (error) {
    console.error("[Storage] Không thể xóa toàn bộ bookmarks:", error);
  }
}

/**
 * Lưu mảng bookmarks vào localStorage an toàn
 * @param {Array<Object>} list Mảng các đối tượng bookmark cần lưu
 * @returns {void}
 */
export function saveBookmarks(list) {
  try {
    // Tuần tự hóa JSON và đồng bộ lại số đếm trên các badge header
    localStorage.setItem(STORAGE_KEYS.BOOKMARKS, JSON.stringify(list));
    updateBadgeCounter();
  } catch (error) {
    console.error("[Storage] Lỗi lưu trữ LocalStorage (vượt quota hoặc bị chặn):", error);
  }
}

/**
 * Cập nhật số lượng trên các badge hiển thị.
 * Hiển thị rõ ràng số lượng mục tiêu và giữ cố định kích thước.
 * @returns {void}
 */
export function updateBadgeCounter() {
  // Lấy tổng số mục tiêu hiện có và cập nhật tất cả phần tử .bookmark-count trong DOM
  const count = getBookmarks().length;
  const badgeElements = document.querySelectorAll(".bookmark-count");
  badgeElements.forEach(el => {
    el.textContent = count;
  });
}

/**
 * Phát CustomEvent toàn cục khi danh sách bookmark biến đổi
 * @param {string} action Hành động vừa thực hiện: 'added' | 'removed' | 'cleared'
 * @param {Object|null} venue Thông tin venue liên quan (hoặc null khi xóa toàn bộ)
 * @param {number} total Tổng số lượng bookmark còn lại sau thay đổi
 * @returns {void}
 */
export function dispatchBookmarkEvent(action, venue, total) {
  // Tạo sự kiện tùy chỉnh trên window để các module khác (notification, modal) tự đồng bộ
  const event = new CustomEvent("venueBookmarkChanged", {
    detail: { action, venue, total }
  });
  window.dispatchEvent(event);
}

/**
 * Lưu truy vấn tìm kiếm gần đây (tối đa 5 mục gần nhất, không trùng lặp)
 * @param {string} query Chuỗi từ khóa tìm kiếm của người dùng
 * @returns {void}
 */
export function saveSearchQuery(query) {
  // Bỏ qua chuỗi rỗng hoặc chỉ chứa khoảng trắng
  if (!query || !query.trim()) return;
  try {
    let history = getSearchHistory();
    const clean = query.trim();
    // Loại bỏ bản ghi trùng (không phân biệt hoa thường) trước khi đưa lên đầu mảng
    history = history.filter(q => q.toLowerCase() !== clean.toLowerCase());
    history.unshift(clean);
    // Giới hạn lịch sử tối đa 5 truy vấn gần nhất để tiết kiệm dung lượng
    history = history.slice(0, 5);
    localStorage.setItem(STORAGE_KEYS.SEARCH_HISTORY, JSON.stringify(history));
  } catch (error) {
    console.warn("[Storage] Không thể lưu lịch sử tìm kiếm:", error);
  }
}

/**
 * Lấy lịch sử tìm kiếm
 * @returns {Array<string>} Mảng tối đa 5 từ khóa tìm kiếm gần đây
 */
export function getSearchHistory() {
  try {
    // Đọc và parse mảng chuỗi từ localStorage
    const raw = localStorage.getItem(STORAGE_KEYS.SEARCH_HISTORY);
    return raw ? JSON.parse(raw) : [];
  } catch (error) {
    // Fallback về mảng rỗng khi gặp lỗi JSON hoặc quyền truy cập Storage
    return [];
  }
}

export const AppStorage = {
  KEYS: STORAGE_KEYS,
  getBookmarks,
  isBookmarked,
  toggleBookmark,
  removeBookmark,
  clearAllBookmarks,
  saveBookmarks,
  saveSearchQuery,
  getSearchHistory,
  _updateBadgeCounter: updateBadgeCounter
};
