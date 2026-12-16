/**
 * =============================================================
 * FILTER.JS - Venue Filtering, Sorting & Pagination Helpers (ESM)
 * Cung cấp các hàm thuần (pure functions) lọc, sắp xếp và phân trang venue
 * =============================================================
 */

import { normalize, nearestDeadline } from './modules/venue-data.js';

// Bộ so sánh chuỗi tiếng Việt không phân biệt hoa thường/dấu phụ quá mức, có sắp xếp số tự nhiên
const collator = new Intl.Collator('vi', { sensitivity: 'base', numeric: true });
/** Số lượng bản ghi hiển thị trên mỗi trang kết quả */
export const PAGE_SIZE = 10;

/**
 * Trả về danh sách tùy chọn sắp xếp khả dụng tương ứng với loại hình venue.
 * @param {"all"|"journal"|"conference"} kind Loại hình đang lọc
 * @returns {Array<[string, string]>} Mảng cặp [giá_trị_sort, nhãn_hiển_thị]
 */
export function sortOptions(kind) {
  // Tùy chọn mặc định theo tên áp dụng cho mọi loại hình
  const options = [['name', 'Tên A-Z'], ['name_desc', 'Tên Z-A']];
  // Chỉ tạp chí mới có các chỉ số CiteScore, SJR, H-index
  if (kind === 'journal') options.push(['citescore', 'CiteScore cao nhất'], ['sjr', 'SJR cao nhất'], ['h_index', 'H-index cao nhất']);
  // Chỉ hội nghị mới có hạn nộp bài (CFP deadline)
  if (kind === 'conference') options.push(['deadline', 'Hạn nộp bài gần nhất'], ['deadline_desc', 'Hạn nộp bài xa nhất']);
  return options;
}

/**
 * Lọc và sắp xếp danh sách hội nghị/tạp chí theo bộ tiêu chí của người dùng.
 * @param {Array<Object>} rows Mảng toàn bộ dữ liệu venue đã chuẩn hóa
 * @param {Object} filters Đối tượng chứa query, kind, sort, subject, quartiles, core
 * @returns {Array<Object>} Mảng venue đã được lọc và sắp xếp
 */
export function selectVenues(rows, filters) {
  // Chuẩn hóa và tách từ khóa tìm kiếm thành từng token (AND matching)
  const terms = normalize(filters.query).trim().split(/\s+/).filter(Boolean);
  // Kiểm tra tiêu chí sort có hợp lệ với loại hình hiện tại không, nếu không thì fallback về 'name'
  const sort = sortOptions(filters.kind).some(([value]) => value === filters.sort) ? filters.sort : 'name';
  // Kiểm tra người dùng có đang chọn ít nhất một bộ lọc xếp hạng (Q hoặc CORE) hay không
  const hasRankSelection = filters.quartiles.length > 0 || filters.core.length > 0;
  const filtered = rows.filter(row => {
    // Lọc theo loại hình (journal / conference) nếu không chọn 'all'
    if (filters.kind !== 'all' && row.kind !== filters.kind) return false;
    // Yêu cầu tất cả từ khóa đều xuất hiện trong chuỗi searchText đã chuẩn hóa
    if (!terms.every(term => row.searchText.includes(term))) return false;
    // Lọc theo lĩnh vực nghiên cứu nếu người dùng có chọn subject
    if (filters.subject && !(row.subject_area ?? []).includes(filters.subject)) return false;
    // Chọn tập thứ hạng cần đối chiếu tùy thuộc bản ghi là tạp chí hay hội nghị
    const ranks = row.kind === 'journal' ? filters.quartiles : filters.core;
    const rank = row.kind === 'journal' ? row.scopus_rank : row.core_rank ?? 'unranked';
    // Gom các hạng CORE ngoài chuẩn A*/A/B/C/unranked vào nhóm 'other'
    const filterRank = row.kind === 'conference' && !['A*', 'A', 'B', 'C', 'unranked'].includes(rank) ? 'other' : rank;
    // Khi xem tất cả loại hình và có tick chọn hạng, chỉ giữ bản ghi khớp mảng hạng tương ứng
    if (filters.kind === 'all' && hasRankSelection) return ranks.includes(filterRank);
    // Nếu không chọn hạng nào cho loại hình đó thì cho qua, ngược lại bắt buộc nằm trong ranks
    return !ranks.length || ranks.includes(filterRank);
  });
  // Lưu mốc thời gian hiện tại và cache deadline để tránh tính lặp khi sort
  const now = Date.now();
  const deadlines = new Map();
  /**
   * Lấy timestamp hạn nộp bài sắp tới gần nhất của một venue (có memoization).
   * @param {Object} row Bản ghi venue
   * @returns {number} Timestamp ms hợp lệ hoặc Infinity nếu đã quá hạn / không có lịch
   */
  const upcoming = row => {
    if (!deadlines.has(row.id)) {
      const deadline = nearestDeadline(row, now);
      // Nếu deadline chỉ có ngày (dateOnly), lấy mốc 00:00 UTC của hôm nay để không loại nhầm ngày hiện tại
      const floor = deadline?.dateOnly ? Date.parse(new Date(now).toISOString().slice(0, 10)) : now;
      deadlines.set(row.id, deadline && deadline.value >= floor ? deadline.value : Infinity);
    }
    return deadlines.get(row.id);
  };
  /**
   * Trích xuất chỉ số định lượng của tạp chí để sắp xếp giảm dần.
   * @param {Object} row Bản ghi venue
   * @param {string} field Tên trường chỉ số ('citescore' | 'sjr' | 'h_index')
   * @returns {number} Giá trị số hoặc -Infinity nếu thiếu dữ liệu
   */
  const metric = (row, field) => row.kind === 'journal' && Number.isFinite(row[field]) ? row[field] : -Infinity;
  return filtered.sort((a, b) => {
    let delta = 0;
    // Sắp xếp hạn nộp bài tăng dần (gần nhất trước; Infinity tự động xếp cuối)
    if (sort === 'deadline') delta = upcoming(a) - upcoming(b);
    // Sắp xếp hạn nộp bài giảm dần (xa nhất trước, nhưng vẫn đẩy mục không có hạn/quá hạn Infinity xuống cuối)
    if (sort === 'deadline_desc') {
      const first = upcoming(a);
      const second = upcoming(b);
      delta = first === Infinity ? (second === Infinity ? 0 : 1) : second === Infinity ? -1 : second - first;
    }
    // Sắp xếp chỉ số học thuật giảm dần (cao nhất lên đầu)
    if (['citescore', 'sjr', 'h_index'].includes(sort)) delta = metric(b, sort) - metric(a, sort);
    // Nếu delta bằng 0 hoặc NaN thì dùng tên venue làm tiêu chí phụ để ổn định thứ tự
    return (Number.isNaN(delta) ? 0 : delta) || collator.compare(a.name, b.name) * (sort === 'name_desc' ? -1 : 1);
  });
}

/**
 * Cắt mảng venue đã lọc theo trang yêu cầu dựa trên PAGE_SIZE.
 * @param {Array<Object>} rows Danh sách venue sau khi lọc/sắp xếp
 * @param {number} [requestedPage=1] Số thứ tự trang người dùng yêu cầu (bắt đầu từ 1)
 * @returns {{items: Array<Object>, page: number, pages: number, start: number, total: number}} Dữ liệu trang hiện tại và thông tin phân trang
 */
export function paginateVenues(rows, requestedPage = 1) {
  // Tổng số trang tối thiểu là 1 ngay cả khi danh sách rỗng
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  // Ép số trang nằm trong biên hợp lệ [1, pages]
  const page = Math.min(pages, Math.max(1, Math.trunc(Number(requestedPage)) || 1));
  // Tính vị trí phần tử bắt đầu cắt
  const start = (page - 1) * PAGE_SIZE;
  return { items: rows.slice(start, start + PAGE_SIZE), page, pages, start, total: rows.length };
}
