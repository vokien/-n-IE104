/**
 * =============================================================
 * VENUES.JS - Trang Tra Cứu Danh Bạ Hội Nghị & Tạp Chí (ESM)
 * Điều phối nạp dữ liệu hai giai đoạn, lọc/sắp xếp/phân trang,
 * hiển thị hạn nộp song song (Giờ thiết bị & AoE) và điều hướng ?id=
 * =============================================================
 */
import { loadVenues, nearestDeadline, safeUrl } from './modules/venue-data.js?v=20261017-sort2';
import { selectVenues, sortOptions, paginateVenues } from './filter.js';
import { isBookmarked } from './modules/storage.js';
import { updateTriggerButtons } from './modules/bookmark-modal.js';

// Số lượng thẻ hội nghị/tạp chí tối đa trên mỗi trang kết quả
const PAGE_SIZE = 10;
// Bộ định dạng số theo chuẩn tiếng Việt (tối đa 3 chữ số thập phân cho chỉ số SJR/CiteScore)
const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 3 });

/**
 * Tạo khối hiển thị hạn nộp toàn văn song song hai múi giờ:
 * Giờ thiết bị của người dùng và Giờ chuẩn hội nghị (AoE - UTC-12).
 *
 * @param {Object} deadline - Đối tượng hạn nộp được chuẩn hóa từ nearestDeadline()
 * @param {number} deadline.value - Dấu thời gian Unix (ms)
 * @param {string} deadline.raw - Chuỗi ngày hoặc timestamp gốc từ dữ liệu
 * @param {boolean} deadline.dateOnly - Cờ cho biết dữ liệu chỉ có ngày (YYYY-MM-DD)
 * @returns {HTMLDivElement} Phần tử DOM chứa thông tin hạn nộp hai múi giờ
 */
function renderDualVenueDeadline(deadline) {
  // Tạo khung bao ngoài và tiêu đề nhỏ cho phần hạn nộp toàn văn
  const container = element('div', undefined, 'venue-deadline');
  container.append(element('small', 'Hạn nộp toàn văn (Full Paper)'));

  const dualBox = element('div', undefined, 'venue-deadline-dual');

  // Bước 1: Xác định múi giờ IANA trên thiết bị người dùng (ưu tiên CountdownService nếu đã nạp)
  let userLocalTz = 'Asia/Ho_Chi_Minh';
  if (window.CountdownService && typeof window.CountdownService.getUserLocalTz === 'function') {
    userLocalTz = window.CountdownService.getUserLocalTz();
  } else {
    try {
      userLocalTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Ho_Chi_Minh';
    } catch (e) {}
  }

  // Bước 2: Lấy nhãn độ lệch múi giờ ngắn gọn (ví dụ: GMT+7, UTC+7) với cơ chế dự phòng thủ công
  let localOffset = '';
  if (window.CountdownService && typeof window.CountdownService.getLocalOffsetLabel === 'function') {
    localOffset = window.CountdownService.getLocalOffsetLabel(userLocalTz);
  } else {
    try {
      const parts = new Intl.DateTimeFormat('en-US', { timeZone: userLocalTz, timeZoneName: 'short' }).formatToParts(new Date());
      const p = parts.find((x) => x.type === 'timeZoneName');
      localOffset = p ? p.value : '';
    } catch (e) {}
    if (!localOffset) {
      // Đảo dấu getTimezoneOffset() vì JS trả về (UTC - Local) tính bằng phút
      const offsetMin = -new Date().getTimezoneOffset();
      const sign = offsetMin >= 0 ? '+' : '-';
      const hours = Math.floor(Math.abs(offsetMin) / 60);
      localOffset = `UTC${sign}${hours}`;
    }
  }

  const dtOpts = { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' };

  let localText = '';
  let aoeText = '';

  // Bước 3: Định dạng chuỗi hiển thị tùy theo dữ liệu chỉ có ngày hay có kèm giờ & múi giờ
  if (deadline.dateOnly) {
    // Chuyển YYYY-MM-DD sang DD/MM/YYYY khi không có thông tin giờ cụ thể
    const formattedDate = deadline.raw.split('-').reverse().join('/');
    localText = formattedDate;
    aoeText = `${formattedDate} (AoE)`;
  } else {
    // Định dạng theo múi giờ thiết bị, dự phòng về Asia/Ho_Chi_Minh nếu trình duyệt không hỗ trợ IANA zone
    try {
      const localFormatted = new Intl.DateTimeFormat('vi-VN', { ...dtOpts, timeZone: userLocalTz }).format(deadline.value);
      localText = `${localFormatted} (${localOffset})`;
    } catch (e) {
      const localFormatted = new Intl.DateTimeFormat('vi-VN', { ...dtOpts, timeZone: 'Asia/Ho_Chi_Minh' }).format(deadline.value);
      localText = `${localFormatted} (GMT+7)`;
    }

    // Định dạng theo chuẩn AoE (Etc/GMT+12 trong IANA tương đương UTC-12), dự phòng UTC nếu lỗi
    try {
      const aoeFormatted = new Intl.DateTimeFormat('vi-VN', { ...dtOpts, timeZone: 'Etc/GMT+12' }).format(deadline.value);
      aoeText = `${aoeFormatted} (AoE)`;
    } catch (e) {
      const aoeFormatted = new Intl.DateTimeFormat('vi-VN', { ...dtOpts, timeZone: 'UTC' }).format(deadline.value);
      aoeText = `${aoeFormatted} (AoE)`;
    }
  }

  // Bước 4: Dựng hai dòng thẻ <time> cho múi giờ thiết bị và múi giờ hội nghị (AoE)
  // Dòng 1: Múi giờ thiết bị
  const localRow = element('div', undefined, 'venue-deadline-item');
  const localTag = element('span', 'Giờ thiết bị:', 'venue-deadline-tz');
  const localTime = element('time', localText, 'venue-deadline-time');
  localTime.dateTime = deadline.raw;
  localRow.append(localTag, localTime);

  // Dòng 2: Múi giờ hội nghị (AoE)
  const aoeRow = element('div', undefined, 'venue-deadline-item');
  const aoeTag = element('span', 'Giờ hội nghị:', 'venue-deadline-tz');
  const aoeTime = element('time', aoeText, 'venue-deadline-time');
  aoeTime.dateTime = deadline.raw;
  aoeRow.append(aoeTag, aoeTime);

  dualBox.append(localRow, aoeRow);
  container.append(dualBox);
  return container;
}

/**
 * Hàm tiện ích tạo nhanh phần tử HTML kèm nội dung text và tên class CSS.
 *
 * @param {string} tag - Tên thẻ HTML cần tạo (ví dụ: 'div', 'p', 'span')
 * @param {string} [text] - Nội dung văn bản gán qua textContent (bỏ qua nếu undefined)
 * @param {string} [className] - Chuỗi class CSS gán cho phần tử
 * @returns {HTMLElement} Phần tử DOM mới được khởi tạo
 */
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

/**
 * Tạo thẻ bài viết (<article class="venue-entry">) hiển thị đầy đủ thông tin
 * của một hội nghị (CORE) hoặc tạp chí (Scopus) trong danh bạ.
 *
 * @param {Object} row - Bản ghi hội nghị hoặc tạp chí đã chuẩn hóa
 * @returns {HTMLElement} Thẻ <article> hoàn chỉnh để chèn vào danh sách
 */
function makeCard(row) {
  // Khởi tạo thẻ <article> và gắn data-venue-id phục vụ tìm kiếm/cuộn theo ?id=
  const card = element('article', undefined, 'venue-entry');
  card.dataset.venueId = row.id;

  // Dựng phần đầu thẻ gồm loại hình (Tạp chí / Hội nghị) và huy hiệu phân hạng
  const header = element('header', undefined, 'venue-entry-header');
  header.append(element('p', row.kind === 'journal' ? 'Tạp chí' : 'Hội nghị', 'venue-kind'));
  const rank = row.kind === 'journal' ? row.scopus_rank : row.core_rank;
  const rankText = rank == null ? 'No Rank' : `Rank: ${rank}`;
  const badge = element('p', rankText, 'venue-rank');
  badge.dataset.rank = rank ?? 'unranked';
  header.append(badge);

  // Tiêu đề chính (ưu tiên ghép Acronym - Name nếu có) và tên nhà xuất bản
  card.append(header, element('h3', row.acronym ? `${row.acronym} - ${row.name}` : row.name));
  if (row.publisher) card.append(element('p', row.publisher, 'venue-publisher'));

  // Hiển thị danh sách lĩnh vực nghiên cứu (ngăn cách bằng dấu '/')
  const subjects = element('p', undefined, 'venue-subjects');
  const subjectLabel = row.kind === 'journal' ? 'Lĩnh vực của tạp chí: ' : 'Lĩnh vực của hội nghị: ';
  subjects.append(element('strong', subjectLabel), document.createTextNode(row.subject_area?.length ? row.subject_area.join(' / ') : 'Chưa có thông tin'));
  card.append(subjects);

  // Hiển thị mô tả phạm vi (scope) nếu chuỗi sau trim không rỗng
  const scopeText = typeof row.scope === 'string' ? row.scope.trim() : '';
  if (scopeText) {
    card.append(element('p', scopeText, 'venue-scope'));
  }

  // Tạo khối <details> đóng/mở danh sách từ khóa chủ đề nghiên cứu nếu có
  if (row.scope_keywords?.length) {
    const details = element('details');
    details.append(element('summary', `Chủ đề nghiên cứu (${row.scope_keywords.length})`));
    const list = element('ul', undefined, 'venue-topics');
    list.append(...row.scope_keywords.map((topic) => element('li', topic)));
    details.append(list);
    card.append(details);
  }

  // Khởi tạo footer chứa chỉ số/deadline, nút bookmark và các liên kết hành động
  const footer = element('footer', undefined, 'venue-entry-footer');
  const saved = isBookmarked(row.id);
  const bookmark = element('button', saved ? 'Đã lưu' : 'Lưu', 'directory-button bookmark-trigger-btn');
  bookmark.type = 'button';
  bookmark.dataset.id = row.id;
  bookmark.dataset.name = row.name;
  bookmark.dataset.acronym = row.acronym ?? '';
  bookmark.dataset.rank = rank ?? '';
  bookmark.classList.toggle('bookmarked', saved);
  bookmark.setAttribute('aria-pressed', String(saved));
  bookmark.setAttribute('aria-label', `Lưu ${row.acronym || row.name}`);
  // Lọc URL trang chủ qua safeUrl() để chặn giao thức nguy hiểm (như javascript:)
  let homepage = safeUrl(row.homepage_url);

  if (row.kind === 'journal') {
    // Với tạp chí: hiển thị bảng chỉ số CiteScore, SJR và H-index kèm năm cập nhật
    const metrics = element('dl', undefined, 'venue-metrics');
    for (const [field, title, year] of [['citescore', 'CiteScore', row.citescore_year], ['sjr', 'SJR', row.sjr_year], ['h_index', 'H-index', null]]) {
      const group = element('div');
      group.append(element('dt', year ? `${title} (${year})` : title), element('dd', row[field] == null ? 'Chưa có' : number.format(row[field])));
      metrics.append(group);
    }
    footer.append(metrics);
  } else {
    // Với hội nghị: tìm hạn nộp gần nhất và dựng khối deadline + đồng hồ đếm ngược
    const deadline = nearestDeadline(row);
    const block = element('div', undefined, 'venue-deadline-block');

    if (deadline) {
      const deadlineInfo = renderDualVenueDeadline(deadline);
      block.append(deadlineInfo);

      // Thẻ countdown box tích hợp cho Task 4.3
      const countdownBox = element('div', undefined, 'countdown-box');
      countdownBox.dataset.deadline = deadline.raw;
      countdownBox.dataset.venueId = row.id;
      block.append(countdownBox);

      // Ưu tiên link trang CFP của kỳ deadline gần nhất nếu hợp lệ
      homepage = safeUrl(deadline.timeline?.link) ?? homepage;
    } else {
      const blockEmpty = element('p', undefined, 'venue-deadline');
      blockEmpty.append(element('small', 'Chưa có hạn nộp bài'));
      block.append(blockEmpty);
    }
    footer.append(block);
  }

  // Nút liên kết trực tiếp sang thẻ tương ứng tại trang Tiến trình CFP (timeline.html)
  if (row.kind !== 'journal') {
    const cfpLink = element('a', 'Tiến trình CFP \u2192', 'directory-button directory-button--cfp');
    cfpLink.href = `timeline.html?id=${encodeURIComponent(row.id)}#conf-${encodeURIComponent(row.id)}`;
    cfpLink.setAttribute('aria-label', `Xem tiến trình 3 mốc deadline CFP của hội nghị ${row.acronym || row.name}`);
    footer.append(cfpLink);
  }

  // Chỉ tạo nút mở website chính thức khi URL hợp lệ (http/https)
  if (homepage) {
    const link = element('a', 'Website chính thức', 'directory-button');
    link.href = homepage;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.setAttribute('aria-label', `Website ${row.acronym || row.name} (mở tab mới)`);
    footer.append(link);
  }

  footer.append(bookmark);
  card.append(footer);
  return card;
}

/**
 * Xác định chế độ hiển thị thanh phân trang dựa theo chiều rộng khung nhìn hiện tại.
 *
 * @returns {'mobile'|'tablet'|'desktop'} Chế độ phân trang tương ứng breakpoint
 */
function getPaginationMode() {
  const w = window.innerWidth;
  if (w <= 540) return 'mobile';
  if (w <= 900) return 'tablet';
  return 'desktop';
}

/**
 * Tính danh sách số trang và dấu '...' cần hiển thị trên thanh phân trang
 * sao cho gọn gàng theo từng kích thước màn hình (mobile/tablet/desktop).
 *
 * @param {number} current - Số trang hiện tại (bắt đầu từ 1)
 * @param {number} total - Tổng số trang
 * @param {'mobile'|'tablet'|'desktop'} [mode='desktop'] - Chế độ hiển thị theo breakpoint
 * @returns {Array<number|string>} Mảng số trang xen kẽ chuỗi '...'
 */
function getPaginationItems(current, total, mode = 'desktop') {
  if (total <= 1) return [1];

  // Chế độ mobile: giữ tối đa 5 nút (thu gọn bằng '...' khi tổng số trang > 5)
  if (mode === 'mobile') {
    if (total <= 5) {
      return Array.from({ length: total }, (_, i) => i + 1);
    }
    if (current <= 3) {
      const count = total >= 6 ? 3 : 2;
      return [...Array.from({ length: count }, (_, i) => i + 1), '...', total];
    }
    if (current >= total - 2) {
      const count = total >= 6 ? 3 : 2;
      const start = total - count + 1;
      return [1, '...', ...Array.from({ length: count }, (_, i) => start + i)];
    }
    return [1, '...', current, '...', total];
  }

  // Chế độ tablet: mở rộng cửa sổ hiển thị lên tối đa 7 mục
  if (mode === 'tablet') {
    if (total <= 7) {
      return Array.from({ length: total }, (_, i) => i + 1);
    }
    if (current <= 4) {
      return [...Array.from({ length: 4 }, (_, i) => i + 1), '...', total];
    }
    if (current >= total - 3) {
      return [1, '...', ...Array.from({ length: 4 }, (_, i) => total - 3 + i)];
    }
    return [1, '...', current - 1, current, current + 1, '...', total];
  }

  // Desktop mode: hiển thị trực tiếp nếu <= 10 trang, ngược lại rút gọn ở giữa bằng '...'
  if (total <= 10) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  if (current <= 5) {
    const count = Math.min(total - 3, 10);
    const items = Array.from({ length: count }, (_, i) => i + 1);
    items.push('...');
    items.push(total - 1, total);
    return items;
  }
  if (current >= total - 4) {
    const count = Math.min(total - 3, 10);
    const items = [1, 2, '...'];
    for (let p = total - count + 3; p <= total; p++) {
      items.push(p);
    }
    return items;
  }
  return [1, 2, '...', current - 2, current - 1, current, current + 1, current + 2, '...', total - 1, total];
}

/**
 * Khởi tạo toàn bộ logic của trang Tra cứu danh bạ (venues.html):
 * gắn bộ lắng nghe lọc/tìm kiếm/sắp xếp/phân trang, nạp dữ liệu hai giai đoạn
 * và tự động định vị hội nghị/tạp chí nếu URL có tham số ?id=.
 *
 * @returns {Promise<void>}
 */
async function initDirectory() {
  // Kiểm tra sự tồn tại của vùng chứa danh sách trước khi gắn sự kiện
  const container = document.getElementById('venues-list-container');
  if (!container) return;
  const filterForm = document.getElementById('filter-form');
  const searchForm = document.getElementById('directory-search');
  const search = document.getElementById('search-input');
  const sort = document.getElementById('sort-select');
  const subject = document.getElementById('subject-filter');
  const count = document.getElementById('result-count');
  const status = document.getElementById('directory-status');
  const results = document.querySelector('.directory-results');
  const pagination = document.getElementById('directory-pagination');
  const paginationPages = document.getElementById('pagination-pages');
  const previous = document.getElementById('previous-page');
  const next = document.getElementById('next-page');
  let rows = [];
  let page = 1;
  let pages = 1;

  /**
   * Render lại dãy nút số trang và dấu '...' trong vùng phân trang.
   *
   * @returns {void}
   */
  function renderPaginationButtons() {
    if (!paginationPages) return;
    paginationPages.replaceChildren();
    const mode = getPaginationMode();
    const items = getPaginationItems(page, pages, mode);
    for (const item of items) {
      if (item === '...') {
        // Phần tử trang trí '...' được ẩn khỏi trình đọc màn hình
        const dots = element('span', '...', 'pagination-ellipsis');
        dots.setAttribute('aria-hidden', 'true');
        paginationPages.append(dots);
      } else {
        const btn = element('button', String(item), 'pagination-btn');
        btn.type = 'button';
        btn.setAttribute('aria-label', `Trang ${item}`);
        if (item === page) {
          // Đánh dấu trang đang xem và không gắn sự kiện click thừa
          btn.classList.add('active');
          btn.setAttribute('aria-current', 'page');
        } else {
          // Chuyển sang trang được bấm và đưa focus lên đầu vùng kết quả
          btn.addEventListener('click', () => {
            page = item;
            render(true);
          });
        }
        paginationPages.append(btn);
      }
    }
  }

  // Tự động thu gọn bảng bộ lọc trên màn hình <= 768px và mở rộng trên desktop
  const compact = window.matchMedia('(max-width: 768px)');
  const panel = document.querySelector('.filter-panel');
  panel.open = !compact.matches;
  compact.addEventListener('change', (event) => { panel.open = !event.matches; });
  // Khôi phục từ khóa tìm kiếm từ query ?q= nếu được điều hướng từ trang khác sang
  search.value = new URLSearchParams(location.search).get('q') ?? '';

  /**
   * Thực hiện lọc, sắp xếp, phân trang và vẽ lại toàn bộ danh sách thẻ kết quả.
   *
   * @param {boolean} [moveFocus=false] - Có đưa focus và cuộn tới tiêu đề kết quả sau khi render hay không
   * @returns {void}
   */
  function render(moveFocus = false) {
    // Bước 1: Đồng bộ tùy chọn sắp xếp hợp lệ theo loại hình (tạp chí / hội nghị / tất cả)
    const data = new FormData(filterForm);
    const kind = data.get('kind');
    const options = sortOptions(kind);
    const selectedSort = options.some(([value]) => value === sort.value) ? sort.value : 'name';
    sort.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
    sort.value = selectedSort;
    // Ẩn bộ lọc phân hạng không tương ứng với loại hình đang chọn
    document.getElementById('quartile-filter').hidden = kind === 'conference';
    document.getElementById('core-filter').hidden = kind === 'journal';

    // Bước 2: Lọc và sắp xếp tập dữ liệu hiện có thông qua module filter.js
    const selected = selectVenues(rows, {
      query: search.value,
      kind,
      subject: subject.value,
      quartiles: data.getAll('quartile'),
      core: data.getAll('core'),
      sort: sort.value,
    });

    // Nếu có tham số ?id=... và tìm thấy trong kết quả, đưa venue mục tiêu lên đầu trang 1
    const currentTargetId = new URLSearchParams(location.search).get('id');
    if (currentTargetId && selected.length > 0) {
      const targetIdx = selected.findIndex(r => r.id === currentTargetId || (r.acronym && r.acronym.toLowerCase() === currentTargetId.toLowerCase()));
      if (targetIdx > 0) {
        const [targetItem] = selected.splice(targetIdx, 1);
        selected.unshift(targetItem);
      }
    }

    // Bước 3: Cắt trang bằng hàm paginateVenues() và cập nhật biến trạng thái page/pages
    // DÙNG HÀM paginateVenues CỦA BẠN LÊN
    const paged = paginateVenues(selected, page, PAGE_SIZE);
    page = paged.page ?? page;
    pages = paged.totalPages ?? Math.max(1, Math.ceil(selected.length / PAGE_SIZE));
    const items = paged.items ?? selected.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    const start = (page - 1) * PAGE_SIZE;

    // Bước 4: Đổ các thẻ kết quả vào DOM và đồng bộ trạng thái nút Bookmark
    container.replaceChildren(...items.map(makeCard));
    updateTriggerButtons();

    // Kích hoạt đồng hồ đếm ngược Task 4.3 cho các thẻ vừa render
    if (window.CountdownService && typeof window.CountdownService.initVenueCountdowns === 'function') {
      window.CountdownService.initVenueCountdowns('.countdown-box');
    }

    // Bước 5: Cập nhật bộ đếm kết quả và trạng thái rỗng (kèm nút Xóa bộ lọc)
    count.textContent = selected.length
      ? `${number.format(selected.length)} kết quả · Hiển thị ${number.format(start + 1)}-${number.format(Math.min(start + PAGE_SIZE, selected.length))}`
      : '0 kết quả';
    status.hidden = selected.length > 0;
    if (!selected.length) {
      status.replaceChildren(element('h3', 'Không tìm thấy kết quả'), element('p', 'Thử từ khóa khác hoặc bỏ bớt điều kiện lọc.'));
      const reset = element('button', 'Xóa bộ lọc', 'directory-button');
      reset.type = 'button';
      reset.addEventListener('click', () => filterForm.reset());
      status.append(reset);
    }

    // Bước 6: Cập nhật điều hướng phân trang và nhãn "Trang X / Y"
    pagination.hidden = selected.length === 0;
    previous.disabled = page === 1;
    next.disabled = page === pages;
    const pageLabel = document.getElementById('page-label');
    if (pageLabel) {
      pageLabel.textContent = `Trang ${number.format(page)} / ${number.format(pages)}`;
    }
    renderPaginationButtons();

    // Tùy chọn đưa focus về tiêu đề kết quả cho khả năng truy cập bàn phím khi chuyển trang
    if (moveFocus) {
      const heading = document.getElementById('results-heading');
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      heading.scrollIntoView({ block: 'center' });
    }
  }

  // Hàm trợ giúp đặt lại về trang 1 và render lại mỗi khi điều kiện lọc thay đổi
  const update = () => { page = 1; render(); };
  // Ngăn submit form gây tải lại trang và kích hoạt lọc ngay
  searchForm.addEventListener('submit', (event) => { event.preventDefault(); update(); });
  filterForm.addEventListener('submit', (event) => event.preventDefault());
  filterForm.addEventListener('change', update);
  // Xử lý reset bộ lọc thủ công để đảm bảo đồng bộ cả input tìm kiếm, select và checkbox
  filterForm.addEventListener('reset', (event) => {
    event.preventDefault();
    filterForm.querySelectorAll('input').forEach((input) => { input.checked = input.defaultChecked; });
    subject.value = '';
    search.value = '';
    sort.value = 'name';
    update();
  });
  sort.addEventListener('change', update);

  // GÕ LÀ TỰ LỌC TỨC THÌ (THEO ĐÚNG Ý BẠN LÊN)
  search.addEventListener('input', update);
  search.addEventListener('search', update);

  // Điều hướng trang trước / trang sau và di chuyển focus lên đầu kết quả
  previous.addEventListener('click', () => { page--; render(true); });
  next.addEventListener('click', () => { page++; render(true); });

  // Debounce sự kiện resize cửa sổ 150ms để vẽ lại nút phân trang theo breakpoint mới
  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (pagination && !pagination.hidden) {
        renderPaginationButtons();
      }
    }, 150);
  });

  /**
   * Nạp dữ liệu hội nghị & tạp chí theo cơ chế tăng dần (Staged Loading),
   * cập nhật danh mục lĩnh vực và render danh sách ngay khi có dữ liệu từng đợt.
   *
   * @returns {Promise<void>}
   */
  async function load() {
    // Khóa tạm các điều khiển lọc và bật aria-busy trong lúc chờ dữ liệu mạng
    const controls = [...document.querySelectorAll('#filter-form input, #filter-form select, #filter-form button, #directory-search input, #directory-search button, #sort-select')];
    controls.forEach((control) => { control.disabled = true; });
    results.setAttribute('aria-busy', 'true');
    status.hidden = false;
    status.replaceChildren(element('p', 'Đang tải hội nghị và tạp chí khoa học…'));
    try {
      // Truyền callback onProgress để hiển thị ngay 106 hội nghị trong lúc đang tải jour.json
      rows = await loadVenues((progressiveRows, meta) => {
        rows = progressiveRows;
        const currentSub = subject.value;
        const subjects = [...new Set(rows.flatMap((row) => row.subject_area ?? []))].sort((a, b) => a.localeCompare(b));
        subject.replaceChildren(new Option('Tất cả lĩnh vực', ''), ...subjects.map((value) => new Option(value, value)));
        if (subjects.includes(currentSub)) subject.value = currentSub;
        controls.forEach((control) => { control.disabled = false; });
        render();
        // Giữ thông báo tiến độ nếu danh mục tạp chí ở giai đoạn 2 vẫn đang đồng bộ
        if (meta && !meta.isComplete) {
          status.hidden = false;
          status.replaceChildren(element('p', 'Đã tải 106 hội nghị · Đang đồng bộ danh mục tạp chí Scopus…'));
        }
      });
      // Đồng bộ lại danh sách lĩnh vực đầy đủ sau khi cả 2 file dữ liệu đã nạp xong
      const currentSub = subject.value;
      const subjects = [...new Set(rows.flatMap((row) => row.subject_area ?? []))].sort((a, b) => a.localeCompare(b));
      subject.replaceChildren(new Option('Tất cả lĩnh vực', ''), ...subjects.map((value) => new Option(value, value)));
      if (subjects.includes(currentSub)) subject.value = currentSub;
      controls.forEach((control) => { control.disabled = false; });
      render();
    } catch (error) {
      // Hiển thị trạng thái lỗi kèm nút "Thử lại" gọi lại hàm load()
      count.textContent = 'Chưa tải được dữ liệu hội nghị & tạp chí';
      status.replaceChildren(element('h3', 'Không tải được dữ liệu'), element('p', 'Kiểm tra kết nối rồi thử lại. Nếu đang mở file trực tiếp, hãy mở website qua máy chủ HTTP.'));
      const retry = element('button', 'Thử lại', 'directory-button primary');
      retry.type = 'button';
      retry.addEventListener('click', load);
      status.append(retry);
      console.error('[Directory]', error);
    } finally {
      results.setAttribute('aria-busy', 'false');
    }
  }

  /**
   * Tìm một hội nghị/tạp chí theo ID hoặc tên viết tắt (acronym), đặt bộ lọc phù hợp,
   * render lại danh sách và cuộn mượt kèm hiệu ứng highlight tới thẻ tương ứng.
   *
   * @param {string} targetId - ID bản ghi hoặc acronym cần định vị
   * @returns {boolean} True nếu tìm thấy và điều hướng thành công, ngược lại False
   */
  function focusVenueById(targetId) {
    if (!targetId || !rows.length) return false;
    const cleanId = String(targetId).trim();
    const target = rows.find(r => r.id === cleanId || (r.acronym && r.acronym.toLowerCase() === cleanId.toLowerCase()));
    if (!target) return false;

    // Reset bộ lọc rank & subject để tránh vô tình ẩn mất venue mục tiêu
    filterForm.querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.checked = false; });
    subject.value = '';

    // Chuyển loại hình tương ứng (conference hoặc journal)
    const kindRadio = filterForm.querySelector(`input[name="kind"][value="${target.kind}"]`);
    if (kindRadio) {
      kindRadio.checked = true;
    }

    // Đặt từ khóa tìm kiếm và render về trang 1
    search.value = target.acronym || target.name;
    page = 1;
    render();

    // Cuộn mượt và gắn lớp highlight-target tạm thời trong 3.5 giây sau khi DOM vẽ xong
    requestAnimationFrame(() => {
      const card = container.querySelector(`[data-venue-id="${target.id}"]`);
      if (card) {
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.classList.add('highlight-target');
        setTimeout(() => card.classList.remove('highlight-target'), 3500);
      }
    });

    return true;
  }

  // Đăng ký toàn cục để bookmark-modal có thể điều hướng trực tiếp khi ở venues.html
  window.focusVenueById = focusVenueById;

  await load();

  // Tự động cuộn đến venue mục tiêu nếu có tham số ?id= trên URL
  const initialTargetId = new URLSearchParams(location.search).get('id');
  if (initialTargetId) {
    focusVenueById(initialTargetId);
  }
}

// Khởi chạy trang Tra cứu ngay khi module được thực thi
initDirectory();