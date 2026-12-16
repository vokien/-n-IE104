/**
 * =============================================================
 * MODULES/VENUE-DATA.JS - Nạp, Chuẩn Hóa & Thống Kê Dữ Liệu Venue (ESM)
 * Quản lý tải dữ liệu conf.json / jour.json theo 2 giai đoạn,
 * phân tích hạn nộp CFP, trích xuất tag nổi bật và thống kê hệ thống
 * =============================================================
 */

/**
 * Chuẩn hóa chuỗi phục vụ tìm kiếm không dấu: tách tổ hợp Unicode (NFD),
 * loại bỏ dấu thanh, chuyển chữ thường và thay 'đ' thành 'd'.
 *
 * @param {*} value - Giá trị đầu vào cần chuẩn hóa thành chuỗi tìm kiếm
 * @returns {string} Chuỗi đã chuẩn hóa chữ thường không dấu
 */
export const normalize = value => String(value ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/đ/g, 'd');

/**
 * Ghép các trường thông tin quan trọng của một venue thành chuỗi tìm kiếm duy nhất đã chuẩn hóa.
 *
 * @param {Object} row - Bản ghi hội nghị hoặc tạp chí thô
 * @returns {string} Chuỗi tổng hợp không dấu phục vụ lọc từ khóa nhanh
 */
function buildSearchText(row) {
  // Gom id, tên, acronym, nhà xuất bản, scope, lĩnh vực và từ khóa rồi chuẩn hóa
  return normalize([
    row.id,
    row.name,
    row.acronym,
    row.publisher,
    typeof row.scope === 'string' ? row.scope : '',
    ...(row.subject_area ?? []),
    ...(row.scope_keywords ?? [])
  ].join(' '));
}

/**
 * Kiểm tra và chuẩn hóa URL, chỉ cho phép giao thức HTTP hoặc HTTPS để đảm bảo an toàn XSS.
 *
 * @param {string} value - Chuỗi URL đầu vào
 * @returns {string|null} URL hợp lệ đã chuẩn hóa hoặc null nếu không an toàn/không hợp lệ
 */
export function safeUrl(value) {
  try {
    const url = new URL(value);
    // Chỉ chấp nhận http: hoặc https:, chặn các scheme như javascript: hoặc data:
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

/**
 * Phân tích một mốc timeline thành đối tượng deadline chuẩn hóa có timestamp (ms).
 *
 * @param {Object} timeline - Đối tượng mốc CFP từ trường submission_deadlines
 * @returns {{value: number, raw: string, dateOnly: boolean, timeline: Object}|null} Dữ liệu deadline hoặc null nếu không hợp lệ
 */
export function deadlineValue(timeline) {
  // Ưu tiên chuỗi ISO có múi giờ rõ ràng (Z hoặc +/-HH:MM)
  const timestamp = timeline.deadline;
  if (timestamp && /(?:Z|[+-]\d{2}:\d{2})$/.test(timestamp)) {
    const value = Date.parse(timestamp);
    if (Number.isFinite(value)) return { value, raw: timestamp, dateOnly: false, timeline };
  }
  // Dự phòng khi dữ liệu chỉ có ngày YYYY-MM-DD: neo về cuối ngày theo UTC+7
  const day = timeline.deadline_dates?.deadline;
  if (day && /^\d{4}-\d{2}-\d{2}$/.test(day)) {
    return { value: Date.parse(`${day}T23:59:59+07:00`), raw: day, dateOnly: true, timeline };
  }
  return null;
}

/**
 * Tìm hạn nộp bài gần nhất sắp tới của một hội nghị (hoặc hạn cuối cùng đã qua nếu tất cả đều hết hạn).
 *
 * @param {Object} row - Bản ghi hội nghị chứa mảng submission_deadlines
 * @param {number} [now=Date.now()] - Mốc thời gian tham chiếu (ms)
 * @returns {{value: number, raw: string, dateOnly: boolean, timeline: Object}|null} Hạn nộp phù hợp nhất hoặc null
 */
export function nearestDeadline(row, now = Date.now()) {
  // Chuyển đổi, loại bỏ mốc lỗi và sắp xếp tăng dần theo thời gian
  const dates = (row.submission_deadlines ?? []).map(deadlineValue).filter(Boolean).sort((a, b) => a.value - b.value);
  // Mốc 00:00 UTC của ngày hiện tại dùng để so sánh các deadline dạng dateOnly
  const utcToday = Date.parse(new Date(now).toISOString().slice(0, 10));
  // Chọn mốc đầu tiên chưa quá hạn; nếu không còn, lấy mốc gần hiện tại nhất ở cuối mảng
  return dates.find(day => day.value >= (day.dateOnly ? utcToday : now)) ?? dates.at(-1) ?? null;
}

// Bộ nhớ đệm RAM cấp module để tránh fetch lại JSON nhiều lần trong cùng phiên
let memoryCache = null;

/**
 * Tải và parse JSON từ URL với giới hạn timeout 25 giây và cơ chế thử lại theo độ trễ tăng dần.
 *
 * @param {string|URL} url - Đường dẫn tới tệp JSON cần tải
 * @param {number} [retries=2] - Số lần thử lại tối đa sau lần đầu thất bại
 * @param {number} [delayMs=800] - Thời gian chờ cơ sở (ms) trước khi thử lại
 * @returns {Promise<*>} Dữ liệu JSON đã được parse
 */
async function fetchJsonWithRetry(url, retries = 2, delayMs = 800) {
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      // Tạo AbortController để hủy request nếu treo quá 25 giây
      const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timeoutId = controller ? setTimeout(() => controller.abort(), 25000) : null;
      const response = await fetch(url, controller ? { signal: controller.signal } : undefined);
      if (timeoutId) clearTimeout(timeoutId);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      // Hết lượt retry thì ném lỗi ra ngoài cho caller xử lý
      if (attempt === retries) throw err;
      // Chờ theo lũy thừa 1.5^attempt trước khi thử lại
      await new Promise(r => setTimeout(r, delayMs * Math.pow(1.5, attempt)));
    }
  }
}

/**
 * Nạp toàn bộ danh mục hội nghị và tạp chí từ `conf.json` và `jour.json` theo cơ chế 2 giai đoạn,
 * hỗ trợ callback tiến độ và lưu cache trong RAM lẫn `window.__IE104_VENUES_CACHE__`.
 *
 * @param {Function|null} [onProgress=null] - Callback nhận `(rows, { isComplete, stage })` sau mỗi đợt nạp
 * @returns {Promise<Array<Object>>} Mảng tổng hợp toàn bộ hội nghị và tạp chí đã chuẩn hóa
 */
export async function loadVenues(onProgress = null) {
  // Nếu đã có dữ liệu trong cache RAM thì trả về ngay lập tức
  if (memoryCache && Array.isArray(memoryCache) && memoryCache.length) {
    if (typeof onProgress === 'function') onProgress(memoryCache, { isComplete: true, stage: 'cache' });
    return memoryCache;
  }

  // Chia tách tải dữ liệu theo 2 giai đoạn (Staged Loading):
  // Giai đoạn 1: conf.json nhẹ (~230KB) tải siêu tốc trong ~100ms để hiển thị ngay lập tức trên di động.
  // Giai đoạn 2: jour.json nặng (~8.8MB) tải song song ngầm và cập nhật liền mạch.
  const confUrl = new URL('../../data/conf.json', import.meta.url);
  const jourUrl = new URL('../../data/jour.json', import.meta.url);

  // Giai đoạn 1: Tải và chuẩn hóa danh sách hội nghị
  let confRows = [];
  try {
    const rawConf = await fetchJsonWithRetry(confUrl, 2, 600);
    if (Array.isArray(rawConf)) {
      confRows = rawConf.map(row => ({
        ...row,
        kind: 'conference',
        searchText: buildSearchText(row)
      }));
      // Báo tiến độ sớm để UI hiển thị hội nghị trước khi jour.json tải xong
      if (typeof onProgress === 'function' && confRows.length > 0) {
        onProgress(confRows, { isComplete: false, stage: 'conferences' });
      }
    }
  } catch (err) {
    console.warn('[venue-data] Không tải được conf.json ở giai đoạn 1, thử tiếp tục...', err);
  }

  // Giai đoạn 2: Tải và chuẩn hóa danh sách tạp chí Scopus
  let jourRows = [];
  try {
    const rawJour = await fetchJsonWithRetry(jourUrl, 2, 1000);
    if (Array.isArray(rawJour)) {
      jourRows = rawJour.map(row => ({
        ...row,
        kind: 'journal',
        searchText: buildSearchText(row)
      }));
    }
  } catch (err) {
    console.warn('[venue-data] Lỗi tải jour.json...', err);
  }

  // Gộp 2 nguồn dữ liệu; chỉ ném lỗi nếu cả hai đều thất bại
  const combined = [...confRows, ...jourRows];
  if (!combined.length) {
    throw new Error('Không thể tải dữ liệu danh mục (conf.json hoặc jour.json).');
  }

  // Lưu cache vào biến module và phạm vi window để các module khác tái sử dụng
  memoryCache = combined;
  if (typeof window !== 'undefined') {
    window.__IE104_VENUES_CACHE__ = combined;
  }

  // Cập nhật các thẻ tag gợi ý phổ biến ở Hero (nếu có trên trang)
  hydrateHeroTags(combined);

  if (typeof onProgress === 'function') {
    onProgress(combined, { isComplete: true, stage: 'all' });
  }

  return combined;
}

// Khóa localStorage lưu danh sách tag gợi ý ở Hero
export const HERO_TAGS_CACHE_KEY = 'ie104_cached_hero_tags';
// Biểu thức chính quy nhận diện tên viết tắt (acronym) hợp lệ để hiển thị làm tag
const HERO_TAG_ACRONYM_RE = /^[A-Z][A-Za-z0-9]{1,9}$/;

/**
 * Phân nhóm lĩnh vực chính của một venue để đa dạng hóa danh sách tag gợi ý trên Hero.
 *
 * @param {Object} venue - Bản ghi hội nghị hoặc tạp chí
 * @returns {'security_networks'|'software_hci'|'ai_data'|'theory_other'} Nhóm lĩnh vực
 */
function classifyHeroDomain(venue) {
  // Ghép lĩnh vực chính và tối đa 5 từ khóa đầu để đối sánh theo nhóm chủ đề
  const text = normalize([
    ...(venue.subject_area ?? []),
    ...(venue.scope_keywords ?? []).slice(0, 5)
  ].join(' '));

  if (/(security|privacy|crypt|network|distributed|communication|hardware|architecture|systems engineering)/.test(text)) {
    return 'security_networks';
  }
  if (/(software|human-cent|human-computer|hci|graphic|visualization|augmented reality|games)/.test(text)) {
    return 'software_hci';
  }
  if (/(artificial intelligence|machine learning|data management|data science|computer vision|pattern recognition|multimedia|language|linguistics|information system|signal processing)/.test(text)) {
    return 'ai_data';
  }
  return 'theory_other';
}

/**
 * Chấm điểm ưu tiên cho từng venue ứng viên dựa trên thứ hạng (CORE/Scopus) và độ gần của hạn nộp bài.
 *
 * @param {Object} venue - Bản ghi hội nghị hoặc tạp chí
 * @param {number} [now=Date.now()] - Mốc thời gian hiện tại (ms)
 * @returns {number} Điểm đánh giá dùng để xếp hạng ứng viên tag
 */
function scoreHeroCandidate(venue, now = Date.now()) {
  let score = 0;

  // Cộng điểm theo thứ hạng học thuật (ưu tiên CORE A*/A và Scopus Q1)
  if (venue.kind === 'conference' || venue.core_rank) {
    const coreScores = { 'A*': 100, 'A': 80, 'B': 45, 'C': 20 };
    score += coreScores[venue.core_rank] ?? 10;
  } else if (venue.kind === 'journal' || venue.scopus_rank) {
    const scopusScores = { Q1: 75, Q2: 40, Q3: 20, Q4: 10 };
    score += scopusScores[venue.scopus_rank] ?? 10;
  }

  // Cộng thêm điểm thưởng nếu có deadline còn hạn và sắp diễn ra
  const deadline = nearestDeadline(venue, now);
  if (deadline) {
    const utcToday = Date.parse(new Date(now).toISOString().slice(0, 10));
    const floor = deadline.dateOnly ? utcToday : now;
    if (deadline.value >= floor) {
      score += 30;
      const daysUntil = Math.max(0, (deadline.value - floor) / 86400000);
      score += Math.max(0, 15 - daysUntil * 0.08);
    } else {
      score += 5;
    }
  }

  return score;
}

/**
 * Chọn lọc danh sách acronym tiêu biểu (tối đa `limit` mục) từ tập venues,
 * đảm bảo không trùng acronym và ưu tiên phân bổ đều qua các lĩnh vực.
 *
 * @param {Array<Object>} venues - Danh sách toàn bộ hội nghị và tạp chí
 * @param {number} [limit=4] - Số lượng tag cần trích xuất
 * @param {number} [now=Date.now()] - Mốc thời gian hiện tại (ms)
 * @returns {Array<string>} Danh sách chuỗi acronym được chọn
 */
export function extractHeroTags(venues, limit = 4, now = Date.now()) {
  if (!Array.isArray(venues) || limit <= 0) return [];

  // Bước 1: Gom nhóm theo acronym (không phân biệt hoa/thường), giữ bản có điểm cao nhất
  const byAcronym = new Map();
  for (const venue of venues) {
    if (!venue || typeof venue.acronym !== 'string') continue;
    const acronym = venue.acronym.trim();
    if (!HERO_TAG_ACRONYM_RE.test(acronym)) continue;

    const key = acronym.toLowerCase();
    const score = scoreHeroCandidate(venue, now);
    const domain = classifyHeroDomain(venue);
    const existing = byAcronym.get(key);
    if (!existing || score > existing.score) {
      byAcronym.set(key, { acronym, score, domain });
    }
  }

  // Bước 2: Sắp xếp ứng viên giảm dần theo điểm, hòa điểm thì xếp theo bảng chữ cái
  const ranked = [...byAcronym.values()].sort((a, b) => {
    const diff = b.score - a.score;
    return Math.abs(diff) > 1e-6 ? diff : a.acronym.localeCompare(b.acronym);
  });

  const selected = [];
  const usedAcronyms = new Set();
  const usedDomains = new Set();

  // Lượt 1: ưu tiên đa dạng hóa theo từng lĩnh vực nghiên cứu khác nhau
  for (const item of ranked) {
    if (selected.length >= limit) break;
    if (usedDomains.has(item.domain)) continue;
    selected.push(item);
    usedAcronyms.add(item.acronym.toLowerCase());
    usedDomains.add(item.domain);
  }

  // Lượt 2: lấp đầy nếu chưa đủ số lượng limit
  for (const item of ranked) {
    if (selected.length >= limit) break;
    const key = item.acronym.toLowerCase();
    if (usedAcronyms.has(key)) continue;
    selected.push(item);
    usedAcronyms.add(key);
  }

  return selected.map(item => item.acronym);
}

/**
 * Đọc danh sách tag Hero đã lưu trong localStorage và kiểm tra tính hợp lệ.
 *
 * @returns {Array<string>|null} Mảng tag hợp lệ hoặc null nếu chưa có/dữ liệu hỏng
 */
export function readCachedHeroTags() {
  if (typeof localStorage === 'undefined') return null;
  try {
    const raw = localStorage.getItem(HERO_TAGS_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return null;
    // Lọc lại các tag đạt chuẩn regex acronym trước khi sử dụng
    const valid = parsed
      .filter(tag => typeof tag === 'string' && HERO_TAG_ACRONYM_RE.test(tag.trim()))
      .map(tag => tag.trim());
    return valid.length ? valid : null;
  } catch {
    return null;
  }
}

/**
 * Vẽ các liên kết tag gợi ý vào vùng `.hero-tags` trên trang chủ (tránh render lại nếu không đổi).
 *
 * @param {Array<string>} tags - Danh sách chuỗi acronym cần hiển thị
 * @returns {boolean} True nếu phần tử tồn tại và cập nhật thành công, ngược lại False
 */
export function renderHeroTags(tags) {
  if (typeof document === 'undefined') return false;
  const container = document.querySelector('.hero-tags');
  if (!container || !Array.isArray(tags) || !tags.length) return false;

  // Bỏ qua cập nhật DOM nếu các tag hiện tại đã giống hệt danh sách mới
  const existingTags = [...container.querySelectorAll('.tag-item')].map(el => el.textContent.trim());
  if (existingTags.length === tags.length && existingTags.every((t, i) => t === tags[i])) {
    return true;
  }

  // Giữ lại nhãn mở đầu sẵn có hoặc tạo mới nếu chưa có
  let label = container.querySelector(':scope > span');
  if (!label) {
    label = document.createElement('span');
    label.textContent = 'Gợi ý phổ biến:';
  }

  // Tạo các thẻ <a> trỏ sang trang venues.html với truy vấn ?q=<tag>
  const links = tags.map(tag => {
    const link = document.createElement('a');
    link.href = `venues.html?q=${encodeURIComponent(tag)}`;
    link.className = 'tag-item';
    link.textContent = tag;
    return link;
  });

  container.replaceChildren(label, ...links);
  return true;
}

/**
 * Trích xuất tag nổi bật từ dữ liệu venues, render lên DOM và lưu cache vào localStorage.
 *
 * @param {Array<Object>} venues - Danh sách toàn bộ hội nghị và tạp chí
 * @param {number} [limit=4] - Số lượng tag tối đa
 * @returns {Array<string>} Danh sách tag đã được hydrate (hoặc mảng rỗng nếu thiếu container)
 */
export function hydrateHeroTags(venues, limit = 4) {
  if (typeof document === 'undefined') return [];
  const container = document.querySelector('.hero-tags');
  if (!container) return [];

  const tags = extractHeroTags(venues, limit);
  if (!tags.length) return [];

  renderHeroTags(tags);
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.setItem(HERO_TAGS_CACHE_KEY, JSON.stringify(tags));
    } catch {
      // Bỏ qua nếu localStorage bị chặn hoặc đầy
    }
  }
  return tags;
}

/**
 * Tính toán các số liệu thống kê tổng hợp từ danh sách hội nghị và tạp chí.
 *
 * @param {Array<Object>} venues - Mảng dữ liệu hội nghị và tạp chí đã gắn trường `kind`
 * @returns {Object} Đối tượng thống kê với cả hai bộ khóa snake_case và kebab-case
 */
export function calculateVenueStats(venues) {
  let totalConferences = 0;
  let totalJournals = 0;
  let totalCfps = 0;
  let coreConferences = 0;
  let scopusQuartiles = 0;

  // Duyệt một lượt để đếm số lượng theo loại hình, số kỳ CFP và phân hạng hợp lệ
  for (const item of venues) {
    if (item.kind === 'conference') {
      totalConferences++;
      if (Array.isArray(item.submission_deadlines)) {
        totalCfps += item.submission_deadlines.length;
      }
      if (['A*', 'A', 'B', 'C'].includes(item.core_rank)) {
        coreConferences++;
      }
    } else if (item.kind === 'journal') {
      totalJournals++;
      if (['Q1', 'Q2', 'Q3', 'Q4'].includes(item.scopus_rank)) {
        scopusQuartiles++;
      }
    }
  }

  const totalVenues = totalConferences + totalJournals;

  // Trả về cả 2 định dạng key để tương thích mọi thuộc tính data-stat trong HTML
  return {
    total_venues: totalVenues,
    total_conferences: totalConferences,
    total_journals: totalJournals,
    scopus_quartiles: scopusQuartiles,
    core_conferences: coreConferences,
    total_cfps: totalCfps,
    'total-venues': totalVenues,
    'total-conferences': totalConferences,
    'total-journals': totalJournals,
    'scopus-quartiles': scopusQuartiles,
    'core-conferences': coreConferences,
    'total-cfps': totalCfps
  };
}

// Bộ nhớ đệm lưu kết quả thống kê đã tính để tránh tính lại khi gọi lại hydrateVenueStats()
let venueStatsCache = null;

/**
 * Nạp dữ liệu venues, tính thống kê và cập nhật số liệu vào các phần tử `[data-stat]` trên DOM.
 *
 * @returns {Promise<Object|null>} Đối tượng thống kê hoặc null nếu tải dữ liệu thất bại
 */
export async function hydrateVenueStats() {
  const statElements = document.querySelectorAll('[data-stat]');

  /**
   * Đổ các giá trị thống kê đã định dạng kiểu số Việt Nam vào các phần tử có thuộc tính data-stat.
   *
   * @param {Object} stats - Đối tượng kết quả từ calculateVenueStats()
   * @returns {void}
   */
  const applyStatsToDom = (stats) => {
    if (!statElements || !statElements.length) return;
    statElements.forEach(el => {
      const key = el.getAttribute('data-stat');
      if (key && stats[key] !== undefined) {
        el.textContent = new Intl.NumberFormat('vi-VN').format(stats[key]);
      }
    });
  };

  // Nếu đã có cache thống kê thì cập nhật DOM ngay không cần nạp lại dữ liệu
  if (venueStatsCache) {
    applyStatsToDom(venueStatsCache);
    if (memoryCache) hydrateHeroTags(memoryCache);
    return venueStatsCache;
  }

  // Nạp dữ liệu mới, tính thống kê, lưu cache và đồng bộ tag Hero
  try {
    const venues = await loadVenues();
    const stats = calculateVenueStats(venues);
    venueStatsCache = stats;
    applyStatsToDom(stats);
    hydrateHeroTags(venues);
    return stats;
  } catch (err) {
    console.warn('[venue-data] Không thể nạp dữ liệu thống kê venue:', err);
    return null;
  }
}
