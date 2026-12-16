/**
 * ==========================================================
 * SCOPUSVENUE - COUNTDOWN & TIMELINE MODULE (Thành viên 4)
 * Xử lý: Nạp dữ liệu hội nghị từ conf.json,
 * tự động kích hoạt đồng hồ đếm ngược cho deadline gần nhất.
 * Múi giờ: Múi giờ chuẩn hội nghị (AoE - UTC-12) & Múi giờ theo thiết bị
 * Chuẩn: 100% Vanilla JS, 0% Inline CSS, Memory Safe.
 * ==========================================================
 */

(function () {
  "use strict";

  // Hằng số quy đổi đơn vị thời gian sang mili-giây (ms)
  const MS_SECOND = 1000;
  const MS_MINUTE = 60 * MS_SECOND;
  const MS_HOUR   = 60 * MS_MINUTE;
  const MS_DAY    = 24 * MS_HOUR;

  // Múi giờ mặc định dự phòng (Việt Nam UTC+7) khi trình duyệt không hỗ trợ Intl
  const VN_TIMEZONE = "Asia/Ho_Chi_Minh";

  // Icon SVG Calendar chuẩn pixel dùng lại cho các thẻ mốc thời gian
  const CALENDAR_ICON_SVG = `
    <svg class="timeline-date-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect>
      <line x1="16" y1="2" x2="16" y2="6"></line>
      <line x1="8" y1="2" x2="8" y2="6"></line>
      <line x1="3" y1="10" x2="21" y2="10"></line>
    </svg>
  `;

  // Trạng thái toàn cục trong phạm vi module (closure)
  let allConferences = [];
  let bannerTimerInterval = null;
  let activeFeaturedConference = null;

  // Khóa lưu tùy chọn múi giờ người dùng trong localStorage
  const TZ_STORAGE_KEY = "cfp_timezone_pref";

  /**
   * Lấy tên múi giờ IANA hiện tại của thiết bị người dùng (ví dụ: "Asia/Ho_Chi_Minh").
   * Tự động fallback về múi giờ Việt Nam nếu API Intl không khả dụng hoặc bị chặn.
   *
   * @returns {string} Tên múi giờ chuẩn IANA
   */
  function getUserLocalTz() {
    try {
      // Trích xuất timeZone từ cấu hình ngôn ngữ/vùng của trình duyệt
      return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Ho_Chi_Minh";
    } catch (e) {
      // Dự phòng an toàn khi môi trường thực thi không hỗ trợ Intl.DateTimeFormat
      return "Asia/Ho_Chi_Minh";
    }
  }

  /**
   * Lấy nhãn độ lệch giờ GMT/UTC dạng ngắn cho một múi giờ IANA (ví dụ: "GMT+7", "UTC-5").
   *
   * @param {string} tz - Tên múi giờ chuẩn IANA
   * @returns {string} Chuỗi nhãn độ lệch múi giờ
   */
  function getLocalOffsetLabel(tz) {
    try {
      // Dùng formatToParts với timeZoneName: "short" để lấy chuỗi nhãn múi giờ chính xác theo DST
      const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "short" }).formatToParts(new Date());
      const p = parts.find((x) => x.type === "timeZoneName");
      if (p) return p.value;
    } catch (e) {}
    // Fallback thủ công: getTimezoneOffset() trả về (UTC - Local) tính bằng phút nên cần đảo dấu
    const offsetMin = -new Date().getTimezoneOffset();
    const sign = offsetMin >= 0 ? "+" : "-";
    const hours = Math.floor(Math.abs(offsetMin) / 60);
    return `UTC${sign}${hours}`;
  }

  /**
   * Trích xuất cấu hình múi giờ đang được kích hoạt dựa theo tùy chọn của người dùng.
   * Hỗ trợ song song 2 chế độ:
   * - "aoe": Múi giờ chuẩn hội nghị AoE (UTC-12, trong IANA tương ứng với "Etc/GMT+12" do quy ước đảo dấu của POSIX)
   * - "local": Múi giờ tự động theo thiết bị người dùng
   *
   * @returns {{key: string, iana: string, bannerLabel: string, stepperLabel: string, itemLabel: string}} Đối tượng cấu hình múi giờ
   */
  function getActiveTimezoneConfig() {
    let pref = "local";
    try {
      // Đọc lựa chọn đã lưu; bỏ qua lỗi nếu trình duyệt chặn localStorage (chế độ ẩn danh nghiêm ngặt)
      pref = localStorage.getItem(TZ_STORAGE_KEY) || "local";
    } catch (e) {}

    // Lấy múi giờ thiết bị và nhãn offset tương ứng
    const userLocalTz = getUserLocalTz();
    const localOffset = getLocalOffsetLabel(userLocalTz);
    const shortTzName = userLocalTz.split("/").pop().replace(/_/g, " ");

    if (pref === "aoe") {
      // Lưu ý IANA: "Etc/GMT+12" tương đương UTC-12 (AoE - Anywhere on Earth)
      return {
        key: "aoe",
        iana: "Etc/GMT+12",
        bannerLabel: "AoE",
        stepperLabel: "AoE",
        itemLabel: "AoE",
      };
    }
    // Mặc định: local (tự động theo máy tính / thiết bị người dùng), chuẩn hóa "UTC" thành "GMT" cho đồng bộ UI
    const formattedOffset = localOffset.replace("UTC", "GMT");
    return {
      key: "local",
      iana: userLocalTz,
      bannerLabel: formattedOffset,
      stepperLabel: formattedOffset,
      itemLabel: formattedOffset,
    };
  }

  // Bộ quản lý đếm ngược thời gian thực dùng chung cho danh sách venues (venues.html)
  // Dùng Map<HTMLElement, number> để gom tất cả bộ đếm vào 1 setInterval duy nhất
  const venueCountdownRegistry = new Map();
  let venueGlobalInterval = null;

  /**
   * 1. Tiện ích chuẩn hóa chuỗi thời gian sang timestamp mili-giây (UTC epoch).
   * - Thay khoảng trắng thành "T" để tuân thủ ISO-8601 (tránh lỗi NaN trên Safari/WebKit).
   * - Nếu chuỗi chỉ có ngày (YYYY-MM-DD), tự động gán cuối ngày 23:59:59+07:00.
   * - Nếu chuỗi có giờ nhưng thiếu offset múi giờ, fallback mặc định +07:00.
   *
   * @param {string} dateString - Chuỗi ngày giờ đầu vào
   * @returns {number} Timestamp tính bằng mili-giây hoặc NaN nếu không hợp lệ
   */
  function parseVietnamDate(dateString) {
    if (!dateString) return NaN;
    // Chuẩn hóa khoảng trắng giữa ngày và giờ thành ký tự "T" theo chuẩn ISO-8601
    let normalized = String(dateString).trim().replace(" ", "T");
    if (!normalized.includes("T")) {
      // Chỉ có phần ngày: mặc định tính đến cuối ngày theo múi giờ +07:00
      normalized = `${normalized}T23:59:59+07:00`;
    } else if (!normalized.match(/([+-]\d{2}:\d{2}|Z)$/)) {
      // Có phần giờ nhưng chưa có thông tin múi giờ (+HH:MM hoặc Z): gắn fallback +07:00
      normalized = `${normalized}+07:00`;
    }
    return new Date(normalized).getTime();
  }

  // Tương thích ngược với các lệnh gọi parseAoEDate cũ
  const parseAoEDate = parseVietnamDate;

  /**
   * 2a. Phân loại trạng thái chuyên biệt cho Mốc 3 - Notification (Ngày thông báo kết quả).
   * Sử dụng chuẩn ngữ nghĩa học thuật thay vì các nhãn nộp bài gây nhầm lẫn:
   * - "Chưa công bố" (khi chưa có ngày)
   * - "Đã công bố kết quả" (khi đã đến hoặc qua ngày)
   * - "Sắp công bố (X ngày)" (khi còn <= 7 ngày)
   * - "Đang phản biện" (khi còn <= 30 ngày)
   * - "Chờ công bố kết quả" (khi còn > 30 ngày)
   *
   * @param {string|null} dateString - Chuỗi ngày thông báo kết quả
   * @returns {{type: string, label: string, className: string, diffDays?: number, isEnded: boolean}} Thông tin badge trạng thái
   */
  function getNotificationStatus(dateString) {
    // Guard: nếu ban tổ chức chưa ấn định ngày thông báo
    if (!dateString) {
      return {
        type: "unannounced",
        label: "Chưa công bố",
        className: "badge--ended",
        isEnded: true,
      };
    }

    // Tính khoảng thời gian còn lại (làm tròn lên theo ngày)
    const targetTime = parseVietnamDate(dateString);
    const remaining  = targetTime - Date.now();
    const diffDays   = Math.ceil(remaining / MS_DAY);

    // Đã quá ngày hoặc chuỗi ngày không hợp lệ
    if (isNaN(targetTime) || remaining <= 0) {
      return {
        type: "announced",
        label: "Đã công bố kết quả",
        className: "badge--ended",
        diffDays: 0,
        isEnded: true,
      };
    }

    // Giai đoạn sát ngày công bố (từ 1 đến 7 ngày)
    if (diffDays <= 7) {
      return {
        type: "announcing-soon",
        label: `Sắp công bố (${diffDays} ngày)`,
        className: "badge--warning",
        diffDays: diffDays,
        isEnded: false,
      };
    }

    // Giai đoạn đang diễn ra phản biện (8 đến 30 ngày)
    if (diffDays <= 30) {
      return {
        type: "in-review",
        label: "Đang phản biện",
        className: "badge--review",
        diffDays: diffDays,
        isEnded: false,
      };
    }

    // Còn hơn 30 ngày mới đến ngày công bố
    return {
      type: "pending",
      label: "Chờ công bố kết quả",
      className: "badge--review",
      diffDays: diffDays,
      isEnded: false,
    };
  }

  /**
   * 2b. Phân loại trạng thái deadline thông minh cho việc nộp bài (Abstract, Full Paper).
   * Tự động điều hướng sang getNotificationStatus() nếu milestoneType là "notification".
   *
   * @param {string|null} dateString - Chuỗi ngày hạn chót
   * @param {string} [milestoneType="paper"] - Loại mốc ("abstract" | "paper" | "notification")
   * @returns {{type: string, label: string, className: string, diffDays?: number, isEnded: boolean}} Thông tin badge trạng thái
   */
  function getSmartStatus(dateString, milestoneType = "paper") {
    // Ủy quyền riêng cho luồng Notification để đảm bảo ngữ nghĩa chính xác
    if (milestoneType === "notification") {
      return getNotificationStatus(dateString);
    }

    const targetTime = parseVietnamDate(dateString);
    const remaining  = targetTime - Date.now();
    const diffDays   = Math.ceil(remaining / MS_DAY);
    const isAbstract = milestoneType === "abstract";

    // Đã quá hạn nộp bài hoặc không parse được ngày
    if (isNaN(targetTime) || remaining <= 0) {
      return {
        type: "ended",
        label: isAbstract ? "Đã đóng nhận abstract" : "Đã kết thúc nhận bài",
        className: "badge--ended",
        diffDays: 0,
        isEnded: true,
      };
    }
    // Mức khẩn cấp: còn từ 7 ngày trở xuống
    if (diffDays <= 7) {
      return {
        type: "urgent",
        label: `Còn ${diffDays} ngày`,
        className: "badge--urgent",
        diffDays: diffDays,
        isEnded: false,
      };
    }
    // Mức cảnh báo: còn từ 8 đến 30 ngày
    if (diffDays <= 30) {
      return {
        type: "warning",
        label: `Còn ${diffDays} ngày`,
        className: "badge--warning",
        diffDays: diffDays,
        isEnded: false,
      };
    }
    // Còn nhiều thời gian (> 30 ngày)
    return {
      type: "open",
      label: isAbstract ? "Đang mở nhận abstract" : "Đang mở nhận bài",
      className: "badge--open",
      diffDays: diffDays,
      isEnded: false,
    };
  }

  /**
   * 3a. Tính toán mốc deadline hiệu lực gần nhất của hội nghị.
   * Xét cả 3 mốc theo thứ tự quy trình: Abstract Submission, Full Paper Submission, Notification.
   * Chỉ giữ các mốc còn hạn (> now), sắp xếp tăng dần để chọn mốc sắp diễn ra sớm nhất.
   * Nếu toàn bộ đã qua hạn, trả về object fallback mang cờ isEnded: true.
   *
   * @param {string|null} abstractStr - Chuỗi ngày hạn nộp Abstract
   * @param {string|null} paperStr - Chuỗi ngày hạn nộp Full Paper
   * @param {string|null} decisionStr - Chuỗi ngày công bố kết quả (Notification)
   * @returns {{type: string, label: string, badge: string, timestamp: number, dateStr: string, isSubmission: boolean, isEnded: boolean}} Mốc gần nhất hoặc trạng thái đã kết thúc
   */
  function computeNearestMilestone(abstractStr, paperStr, decisionStr) {
    const now = Date.now();
    // Chuyển đổi từng mốc sang timestamp (NaN nếu chuỗi trống hoặc sai định dạng)
    const abstractTs = abstractStr ? parseVietnamDate(abstractStr) : NaN;
    const paperTs    = paperStr ? parseVietnamDate(paperStr) : NaN;
    const decisionTs = decisionStr ? parseVietnamDate(decisionStr) : NaN;

    const candidates = [];

    // Đưa mốc Abstract vào danh sách ứng viên nếu vẫn còn ở tương lai
    if (!isNaN(abstractTs) && abstractTs > now) {
      candidates.push({
        type: "abstract",
        label: "Abstract Submission",
        badge: "Abstract",
        timestamp: abstractTs,
        dateStr: abstractStr,
        isSubmission: true,
      });
    }

    // Đưa mốc Full Paper vào danh sách ứng viên nếu vẫn còn ở tương lai
    if (!isNaN(paperTs) && paperTs > now) {
      candidates.push({
        type: "fullpaper",
        label: "Full Paper Submission",
        badge: "Full Paper",
        timestamp: paperTs,
        dateStr: paperStr,
        isSubmission: true,
      });
    }

    // Đưa mốc Notification vào danh sách ứng viên nếu vẫn còn ở tương lai
    if (!isNaN(decisionTs) && decisionTs > now) {
      candidates.push({
        type: "notification",
        label: "Notification",
        badge: "Notification",
        timestamp: decisionTs,
        dateStr: decisionStr,
        isSubmission: false,
      });
    }

    // Nếu không còn bất kỳ mốc nào ở tương lai -> đánh dấu hội nghị đã kết thúc
    if (candidates.length === 0) {
      const fallbackTs = !isNaN(paperTs) ? paperTs : (!isNaN(abstractTs) ? abstractTs : decisionTs);
      return {
        type: "ended",
        label: "Đã kết thúc",
        badge: "Đã đóng",
        timestamp: fallbackTs || 0,
        dateStr: paperStr || abstractStr || decisionStr || "",
        isSubmission: false,
        isEnded: true,
      };
    }

    // Sắp xếp tăng dần theo timestamp để lấy mốc có thời gian gần hiện tại nhất
    candidates.sort((a, b) => a.timestamp - b.timestamp);
    const nearest = candidates[0];
    nearest.isEnded = false;
    return nearest;
  }

  /**
   * 3b. Trích xuất đợt nộp bài (edition/round) phù hợp nhất từ mảng submission_deadlines của 1 hội nghị.
   * Chỉ chọn những đợt còn ít nhất 1 mốc hợp lệ (> now) và ưu tiên đợt có mốc gần nhất sớm nhất.
   *
   * @param {Object} venue - Đối tượng hội nghị thô từ JSON
   * @returns {Object|null} Đợt nộp bài đang mở gần nhất hoặc null nếu tất cả đã kết thúc
   */
  function extractActiveEdition(venue) {
    // Guard: kiểm tra mảng submission_deadlines tồn tại và không rỗng
    if (!venue.submission_deadlines || !Array.isArray(venue.submission_deadlines) || venue.submission_deadlines.length === 0) {
      return null;
    }

    // Tính mốc gần nhất cho từng đợt, loại bỏ các đợt đã hết hạn và sắp xếp tăng dần
    const upcoming = venue.submission_deadlines
      .map((e) => {
        if (!e) return null;
        const nearest = computeNearestMilestone(e.abstract_deadline, e.deadline, e.decision_deadline);
        if (!nearest || nearest.isEnded) return null;
        return { edition: e, nearest };
      })
      .filter(Boolean)
      .sort((a, b) => a.nearest.timestamp - b.nearest.timestamp);

    return upcoming.length > 0 ? upcoming[0].edition : null;
  }

  /**
   * 4. Chuẩn hóa dữ liệu hội nghị về một cấu trúc thống nhất (tương thích cả venues.json lẫn conf.json).
   * Tự động trích xuất đợt nộp bài còn hạn, tính mốc gần nhất và trả về null nếu hội nghị đã quá hạn.
   *
   * @param {Object} item - Bản ghi hội nghị thô từ JSON
   * @returns {Object|null} Đối tượng hội nghị đã chuẩn hóa hoặc null nếu không còn hạn
   */
  function normalizeConference(item) {
    // Lấy các trường ngày theo nhiều biến thể tên cột cũ/mới
    let deadlineStr      = item.deadline || item.cfp_deadline || item.submission_deadline || "";
    let abstractDeadline = item.abstract_deadline || null;
    let decisionDeadline = item.decision_deadline || null;
    let yearStr  = item.year ? ` ${item.year}` : "";
    let shortName = item.acronym ? `${item.acronym}${yearStr}` : (item.name || item.title || "Hội nghị");
    let fullName  = item.name || item.title || item.full_name || shortName;

    // Nếu hội nghị có nhiều đợt nộp bài (submission_deadlines), chọn đợt đang mở gần nhất
    if (item.submission_deadlines && Array.isArray(item.submission_deadlines) && item.submission_deadlines.length > 0) {
      const edition = extractActiveEdition(item);
      if (!edition) return null;
      deadlineStr      = edition.deadline || "";
      abstractDeadline = edition.abstract_deadline || null;
      decisionDeadline = edition.decision_deadline || null;
      yearStr   = edition.year ? ` ${edition.year}` : "";
      shortName = item.acronym ? `${item.acronym}${yearStr}` : item.name;
      fullName  = item.name;
    }

    // Bỏ qua nếu thiếu cả hạn nộp Full Paper lẫn Abstract
    if (!deadlineStr && !abstractDeadline) return null;

    // Xác định mốc gần nhất; loại bỏ hội nghị nếu toàn bộ mốc đã kết thúc
    const nearest = computeNearestMilestone(abstractDeadline, deadlineStr, decisionDeadline);
    if (!nearest || nearest.isEnded) return null;

    // Chuẩn hóa nhãn xếp hạng (ưu tiên CORE -> Scopus -> rank chung)
    let rankLabel = "";
    if (item.core_rank)        rankLabel = `CORE ${item.core_rank}`;
    else if (item.scopus_rank) rankLabel = `Scopus ${item.scopus_rank}`;
    else if (item.rank)        rankLabel = item.rank;

    return {
      id: item.id || Math.random().toString(36).substring(2, 9),
      name: shortName,
      fullName: fullName,
      deadline: deadlineStr,
      abstractDeadline: abstractDeadline,
      decisionDeadline: decisionDeadline,
      rank: rankLabel,
      comment: item.comment || "",
      nearestMilestone: nearest,
      targetTime: nearest.timestamp,
      homepage: item.homepage_url || item.link || "#",
    };
  }

  /**
   * Cập nhật chuỗi thông báo hạn nộp bài trên Featured Banner theo múi giờ đang chọn.
   *
   * @param {Object} conference - Đối tượng hội nghị nổi bật đã chuẩn hóa
   * @returns {void}
   */
  function updateFeaturedDeadlineText(conference) {
    if (!conference || !conference.nearestMilestone) return;
    const deadlineEl = document.querySelector(".countdown-featured-deadline");
    if (!deadlineEl) return;

    // Định dạng timestamp đích theo múi giờ đang kích hoạt (AoE hoặc thiết bị)
    const tzConfig = getActiveTimezoneConfig();
    const formatted = new Intl.DateTimeFormat("vi-VN", {
      timeZone: tzConfig.iana,
      day: "2-digit", month: "long", year: "numeric",
      hour: "2-digit", minute: "2-digit",
    }).format(new Date(conference.targetTime));

    // Phân biệt câu chữ cho mốc thông báo kết quả với mốc nộp bài
    const isNotif = conference.nearestMilestone.type === "notification";
    const prefix = isNotif ? "Thời gian công bố kết quả" : "Hạn nộp";

    deadlineEl.innerHTML = `${prefix} (${conference.nearestMilestone.label}): <time datetime="${conference.nearestMilestone.dateStr}">${formatted} (${tzConfig.bannerLabel})</time>`;
  }

  /**
   * 5. Khởi động đồng hồ đếm ngược nổi bật (Featured Banner - timeline.html).
   * Tự động cập nhật số ngày/giờ/phút/giây mỗi giây và dọn dẹp interval khi hết hạn.
   *
   * @param {Object} conference - Đối tượng hội nghị có deadline gần nhất
   * @returns {void}
   */
  function startFeaturedCountdown(conference) {
    if (!conference) return;
    // Lưu lại tham chiếu để có thể render lại chuỗi giờ khi đổi múi giờ
    activeFeaturedConference = conference;

    const daysEl    = document.getElementById("days");
    const hoursEl   = document.getElementById("hours");
    const minutesEl = document.getElementById("minutes");
    const secondsEl = document.getElementById("seconds");
    const titleEl   = document.getElementById("featured-countdown");
    const milestoneBadgeEl = document.getElementById("countdown-featured-milestone-badge");

    // Cập nhật tiêu đề hội nghị và badge tên mốc deadline trên banner
    if (titleEl) {
      titleEl.textContent = `${conference.name} - ${conference.nearestMilestone.label}`;
    }

    if (milestoneBadgeEl) {
      milestoneBadgeEl.textContent = conference.nearestMilestone.label;
    }

    updateFeaturedDeadlineText(conference);

    // Guard: nếu trang không có đủ 4 ô hiển thị đồng hồ thì dừng sớm
    if (!daysEl || !hoursEl || !minutesEl || !secondsEl) return;

    // Hủy interval cũ (nếu có) trước khi tạo interval mới để tránh chạy chồng chéo
    if (bannerTimerInterval) {
      clearInterval(bannerTimerInterval);
      bannerTimerInterval = null;
    }

    /**
     * Đổ giá trị đếm ngược (đã pad 2 chữ số) vào các ô DOM.
     *
     * @param {number} d - Số ngày còn lại
     * @param {number} h - Số giờ còn lại
     * @param {number} m - Số phút còn lại
     * @param {number} s - Số giây còn lại
     * @returns {void}
     */
    function render(d, h, m, s) {
      daysEl.textContent    = String(d).padStart(2, "0");
      hoursEl.textContent   = String(h).padStart(2, "0");
      minutesEl.textContent = String(m).padStart(2, "0");
      secondsEl.textContent = String(s).padStart(2, "0");
    }

    // Khởi tạo trạng thái 00 trước nhịp tính đầu tiên
    render(0, 0, 0, 0);

    /**
     * Tính thời gian còn lại ở từng nhịp 1 giây và cập nhật DOM.
     * Tự động hủy bannerTimerInterval khi distance <= 0.
     *
     * @returns {boolean} true nếu đồng hồ vẫn còn thời gian đếm tiếp, false nếu đã hết hạn
     */
    function update() {
      const distance = conference.targetTime - Date.now();
      if (distance <= 0) {
        render(0, 0, 0, 0);
        if (bannerTimerInterval) { clearInterval(bannerTimerInterval); bannerTimerInterval = null; }
        return false;
      }
      // Tách phần dư mili-giây theo từng đơn vị ngày / giờ / phút / giây
      render(
        Math.floor(distance / MS_DAY),
        Math.floor((distance % MS_DAY)  / MS_HOUR),
        Math.floor((distance % MS_HOUR) / MS_MINUTE),
        Math.floor((distance % MS_MINUTE) / MS_SECOND)
      );
      return true;
    }

    // Chạy ngay lập tức 1 lần; chỉ lập lịch setInterval nếu deadline chưa hết hạn
    if (update()) {
      bannerTimerInterval = setInterval(update, MS_SECOND);
    }
  }

  /**
   * 5b. Cập nhật động 3 bước CFP Stepper (Abstract -> Full Paper -> Notification)
   * theo hội nghị đang theo dõi và múi giờ được chọn.
   *
   * @param {Object} conference - Đối tượng hội nghị đã chuẩn hóa
   * @returns {void}
   */
  function renderCFPStepper(conference) {
    if (!conference) return;
    const tzConfig = getActiveTimezoneConfig();

    // Làm rõ quan hệ: Gắn trực tiếp tên hội nghị vào tiêu đề phần CFP Stepper
    const confNameEl = document.getElementById("cfp-flow-conf-name");
    if (confNameEl) {
      confNameEl.textContent = conference.name;
    }
    const confDescEl = document.getElementById("cfp-flow-conf-desc");
    if (confDescEl) {
      confDescEl.textContent = `Chi tiết quy trình 3 mốc nộp bài và thông báo kết quả của hội nghị "${conference.name}" (${conference.fullName}) đang được theo dõi ở trên.`;
    }

    /**
     * Định dạng ngày hiển thị cho một bước trong CFP Stepper theo múi giờ đang chọn.
     *
     * @param {{date: string|null}} st - Đối tượng bước CFP
     * @param {number} idx - Chỉ số bước (0: Abstract, 1: Full Paper, 2: Notification)
     * @returns {string} Chuỗi ngày đã định dạng hoặc thông báo chưa công bố
     */
    const formatStageDate = (st, idx) => {
      if (!st.date) {
        return idx === 0 ? "Không có vòng nộp abstract" : "Chưa công bố";
      }
      const ts = parseVietnamDate(st.date);
      if (isNaN(ts)) return `${st.date} (${tzConfig.stepperLabel})`;
      const formatted = new Intl.DateTimeFormat("vi-VN", {
        timeZone: tzConfig.iana,
        day: "2-digit", month: "2-digit", year: "numeric",
      }).format(new Date(ts));
      return `${formatted} (${tzConfig.stepperLabel})`;
    };

    // Chuẩn bị dữ liệu hiển thị cho 3 giai đoạn chuẩn của quy trình CFP
    const stages = [
      {
        title: "Abstract Submission",
        date:  conference.abstractDeadline || null,
        desc:  conference.abstractDeadline
          ? "Đăng ký tiêu đề, danh sách tác giả và tóm tắt bài báo lên hệ thống phản biện."
          : "Hội nghị không có vòng nộp abstract; tác giả nộp trực tiếp toàn văn bản thảo (Full Paper) tại Mốc 2.",
        status: conference.abstractDeadline
          ? getSmartStatus(conference.abstractDeadline, "abstract")
          : { className: "badge--neutral", label: "Không có vòng nộp abstract", isEnded: true },
      },
      {
        title: "Full Paper Submission",
        date:  conference.deadline || null,
        desc:  "Nộp toàn văn bản thảo nghiên cứu hoàn chỉnh (Double-blind review).",
        status: conference.deadline
          ? getSmartStatus(conference.deadline, "paper")
          : { className: "badge--ended", label: "Chưa công bố", isEnded: true },
      },
      {
        title: "Notification",
        date:  conference.decisionDeadline || null,
        desc:  conference.decisionDeadline
          ? "Hội đồng khoa học công bố kết quả chấp nhận bài báo và gửi phản biện."
          : "Hội đồng khoa học chưa công bố ngày thông báo kết quả chấp nhận bài báo.",
        status: conference.decisionDeadline
          ? getNotificationStatus(conference.decisionDeadline)
          : { className: "badge--ended", label: "Chưa công bố", isEnded: true },
      },
    ];

    // Tìm container chính để render lại toàn bộ danh sách bước
    const container = (
      document.getElementById("cfp-flow-container") ||
      document.getElementById("timeline-flow-container") ||
      document.getElementById("cfp-stepper-container")
    );

    if (container) {
      container.innerHTML = `<ol class="cfp-flow-stepper">${stages.map((st, idx) => `
        <li class="cfp-flow-step ${st.status.isEnded ? "" : "cfp-flow-step--active"} cfp-flow-step--col${idx + 1}">
          <div class="cfp-flow-node ${st.status.isEnded ? "cfp-flow-node--done" : "cfp-flow-node--active"}" aria-hidden="true">
            <span>${idx + 1}</span>
          </div>
          <div class="cfp-flow-body">
            <div class="cfp-flow-header-row">
              <span class="badge ${st.status.className}">${st.status.label}</span>
            </div>
            <h3 class="cfp-flow-name">${st.title}</h3>
            <p class="cfp-flow-date ${!st.date ? "cfp-flow-date--empty" : ""}">${formatStageDate(st, idx)}</p>
            <p class="cfp-flow-desc">${st.desc}</p>
          </div>
        </li>
      `).join("")}</ol>`;
      return;
    }

    // Fallback: nếu trang dùng markup stepper dựng sẵn thì cập nhật từng thẻ theo chỉ số
    const stepCards = document.querySelectorAll(".cfp-flow-step, .cfp-step-item");
    if (stepCards.length > 0) {
      stages.forEach((st, idx) => {
        const card = stepCards[idx];
        if (!card) return;
        card.classList.add(`cfp-flow-step--col${idx + 1}`);
        const dateEl  = card.querySelector(".cfp-flow-date, .cfp-step-date, time");
        const titleEl = card.querySelector(".cfp-flow-name, .cfp-step-title, h3, h4");
        const nodeEl  = card.querySelector(".cfp-flow-node, .cfp-step-marker");
        if (dateEl)  {
          dateEl.textContent = formatStageDate(st, idx);
          if (dateEl.tagName === "TIME") dateEl.setAttribute("datetime", st.date || "");
          dateEl.classList.toggle("cfp-flow-date--empty", !st.date);
        }
        if (titleEl) titleEl.textContent = st.title;
        if (nodeEl)  { nodeEl.classList.toggle("cfp-flow-node--done", st.status.isEnded); nodeEl.classList.toggle("cfp-flow-node--active", !st.status.isEnded); }
      });
    }
  }

  /**
   * Định dạng chuỗi ngày giờ theo múi giờ đang kích hoạt (AoE hoặc Thiết bị).
   *
   * @param {string|null} dateStr - Chuỗi ngày giờ đầu vào
   * @param {{iana: string, stepperLabel: string}} tzConfig - Cấu hình múi giờ hiện tại
   * @param {string} [fallbackText="Chưa công bố"] - Chuỗi thay thế khi dateStr rỗng
   * @returns {string} Chuỗi ngày giờ đã định dạng kèm nhãn múi giờ
   */
  function formatDateWithTz(dateStr, tzConfig, fallbackText = "Chưa công bố") {
    if (!dateStr) return fallbackText;
    const ts = parseVietnamDate(dateStr);
    if (isNaN(ts)) return `${dateStr} (${tzConfig.stepperLabel})`;
    try {
      // Dùng Intl.DateTimeFormat định dạng ngày và giờ phút theo múi giờ IANA đích
      const formatted = new Intl.DateTimeFormat("vi-VN", {
        timeZone: tzConfig.iana,
        day: "2-digit", month: "2-digit", year: "numeric",
        hour: "2-digit", minute: "2-digit",
      }).format(new Date(ts));
      return `${formatted} (${tzConfig.stepperLabel})`;
    } catch (e) {
      // Fallback giữ nguyên chuỗi gốc kèm nhãn múi giờ nếu trình duyệt lỗi Intl
      return `${dateStr} (${tzConfig.stepperLabel})`;
    }
  }

  /**
   * 6. Render danh sách hội nghị vào Dòng thời gian ziczac (#timeline-events-container).
   * Chỉ hiển thị các hội nghị còn hạn nộp bài, định dạng thời gian theo múi giờ đang chọn,
   * sắp xếp theo mốc deadline gần nhất và hỗ trợ mở rộng (Expand/Collapse) xem 3 mốc CFP.
   *
   * @param {Object[]} conferences - Danh sách hội nghị đã chuẩn hóa và sắp xếp
   * @param {Set<string>} [expandedIds=new Set()] - Tập ID các thẻ cần giữ trạng thái mở rộng sau khi render lại
   * @returns {void}
   */
  function renderTimelineList(conferences, expandedIds = new Set()) {
    const container = document.getElementById("timeline-events-container");
    if (!container) return;

    // Hiển thị thông báo trống nếu không có hội nghị nào đang mở
    if (!conferences || conferences.length === 0) {
      container.innerHTML = `<p class="timeline-empty-message">Hiện không có hội nghị nào đang mở nhận bài.</p>`;
      return;
    }

    // Lấy cấu hình múi giờ hiện tại để đồng bộ toàn bộ thẻ
    const tzConfig = getActiveTimezoneConfig();

    // Render toàn bộ danh sách hội nghị thành HTML chuỗi
    container.innerHTML = `<div class="timeline-wrapper">${conferences.map((item) => {
      const milestone = item.nearestMilestone || { label: "Hạn nộp", dateStr: item.deadline };
      const isNotifMilestone = milestone.type === "notification";
      // Xác định trạng thái badge theo đúng loại mốc gần nhất
      const status = isNotifMilestone
        ? getNotificationStatus(milestone.dateStr)
        : getSmartStatus(milestone.dateStr, milestone.type);
      const milestonePrefix = isNotifMilestone ? "Ngày công bố kết quả" : "Hạn chót";

      // Định dạng ngày hiển thị ở đầu thẻ theo múi giờ đang kích hoạt
      const formattedDate = new Intl.DateTimeFormat("vi-VN", {
        timeZone: tzConfig.iana, day: "2-digit", month: "long", year: "numeric",
      }).format(new Date(item.targetTime));
      
      const rankBadge = item.rank
        ? `<span class="badge badge--rank">${item.rank}</span>`
        : "";

      const milestoneBadge = `<span class="badge badge--milestone">${milestone.label}</span>`;
      // Kiểm tra xem thẻ này có đang nằm trong tập các thẻ được mở rộng trước đó hay không
      const isExpanded = expandedIds.has(String(item.id));

      // Trạng thái và ngày tháng 3 mốc deadline chi tiết (Phân biệt chuẩn ngữ nghĩa học thuật)
      const m1Date = item.abstractDeadline ? formatDateWithTz(item.abstractDeadline, tzConfig) : "Không có vòng nộp abstract";
      const m1Status = item.abstractDeadline ? getSmartStatus(item.abstractDeadline, "abstract") : { className: "badge--neutral", label: "Không có", isEnded: true };

      const m2Date = item.deadline ? formatDateWithTz(item.deadline, tzConfig) : "Chưa công bố";
      const m2Status = item.deadline ? getSmartStatus(item.deadline, "paper") : { className: "badge--ended", label: "Chưa công bố", isEnded: true };

      const m3Date = item.decisionDeadline ? formatDateWithTz(item.decisionDeadline, tzConfig) : "Chưa công bố";
      const m3Status = item.decisionDeadline ? getNotificationStatus(item.decisionDeadline) : { className: "badge--ended", label: "Chưa công bố", isEnded: true };

      return `
        <article class="timeline-item ${isExpanded ? "is-expanded" : ""}" id="conf-${item.id}" data-conf-id="${item.id}" data-status="${status.type}">
          <div class="timeline-dot" aria-hidden="true"></div>
          <div class="timeline-content">
            <div class="timeline-header">
              <time class="timeline-date" datetime="${milestone.dateStr}">
                ${CALENDAR_ICON_SVG}
                <span>${milestonePrefix} [${milestone.label}]: ${formattedDate} (${tzConfig.itemLabel})</span>
              </time>
              <div class="timeline-badges">
                ${rankBadge}
                ${milestoneBadge}
                <span class="badge ${status.className}">
                  <span class="status-dot" aria-hidden="true"></span>
                  ${status.label}
                </span>
              </div>
            </div>
            <h3 class="timeline-title">${item.name}</h3>
            <p class="timeline-desc">${item.fullName}</p>
            
            <div class="timeline-item-actions">
              <button type="button" class="timeline-expand-btn" data-conf-id="${item.id}" aria-expanded="${isExpanded}" aria-controls="drawer-${item.id}">
                <svg class="timeline-expand-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"></polyline></svg>
                <span class="timeline-expand-label">${isExpanded ? "Thu gọn 3 mốc CFP" : "Xem chi tiết 3 mốc CFP"}</span>
              </button>
            </div>

            <!-- Vùng mở rộng xem chi tiết 3 mốc deadline CFP của riêng hội nghị này -->
            <div class="timeline-milestones-drawer" id="drawer-${item.id}">
              <div class="timeline-milestones-grid">
                <div class="timeline-milestone-item ${m1Status.isEnded ? 'timeline-milestone--ended' : 'timeline-milestone--active'}">
                  <div class="timeline-milestone-title-group">
                    <span class="timeline-milestone-number">1</span>
                    <span class="timeline-milestone-name">Abstract Submission</span>
                  </div>
                  <span class="badge ${m1Status.className}">${m1Status.label}</span>
                  <div class="timeline-milestone-date ${!item.abstractDeadline ? 'timeline-milestone-date--empty' : ''}">${m1Date}</div>
                  <p class="timeline-milestone-desc">${item.abstractDeadline ? 'Đăng ký tiêu đề, thông tin tác giả và bản tóm tắt bài báo.' : 'Hội nghị không mở vòng tóm tắt; nộp thẳng toàn văn bản thảo.'}</p>
                </div>

                <div class="timeline-milestone-item ${m2Status.isEnded ? 'timeline-milestone--ended' : 'timeline-milestone--active'}">
                  <div class="timeline-milestone-title-group">
                    <span class="timeline-milestone-number">2</span>
                    <span class="timeline-milestone-name">Full Paper Submission</span>
                  </div>
                  <span class="badge ${m2Status.className}">${m2Status.label}</span>
                  <div class="timeline-milestone-date">${m2Date}</div>
                  <p class="timeline-milestone-desc">Nộp toàn văn bản thảo nghiên cứu hoàn chỉnh để phản biện kín.</p>
                </div>

                <div class="timeline-milestone-item ${m3Status.isEnded ? 'timeline-milestone--ended' : 'timeline-milestone--active'}">
                  <div class="timeline-milestone-title-group">
                    <span class="timeline-milestone-number">3</span>
                    <span class="timeline-milestone-name">Notification</span>
                  </div>
                  <span class="badge ${m3Status.className}">${m3Status.label}</span>
                  <div class="timeline-milestone-date">${m3Date}</div>
                  <p class="timeline-milestone-desc">${item.decisionDeadline ? 'Hội đồng công bố kết quả xét duyệt và gửi phiếu phản biện.' : 'Ban tổ chức chưa ấn định ngày công bố kết quả xét duyệt.'}</p>
                </div>
              </div>
            </div>
          </div>
        </article>
      `;
    }).join("")}</div>`;

    /**
     * Event delegation xử lý click vào nút mở rộng hoặc tiêu đề thẻ hội nghị
     * để bật/tắt drawer chi tiết 3 mốc CFP và đồng bộ thuộc tính aria-expanded.
     *
     * @param {MouseEvent} e - Sự kiện click chuột
     * @returns {void}
     */
    container.onclick = (e) => {
      const expandBtn = e.target.closest(".timeline-expand-btn");
      const titleClick = e.target.closest(".timeline-title");
      if (!expandBtn && !titleClick) return;

      const article = (expandBtn || titleClick).closest(".timeline-item");
      if (!article) return;

      // Đảo trạng thái mở rộng hiện tại trên class is-expanded
      const isExpanded = article.classList.contains("is-expanded");
      article.classList.toggle("is-expanded", !isExpanded);

      // Đồng bộ trạng thái ARIA và nhãn chữ trên nút điều khiển
      const btn = article.querySelector(".timeline-expand-btn");
      if (btn) {
        btn.setAttribute("aria-expanded", String(!isExpanded));
        const labelEl = btn.querySelector(".timeline-expand-label");
        if (labelEl) {
          labelEl.textContent = !isExpanded ? "Thu gọn 3 mốc CFP" : "Xem chi tiết 3 mốc CFP";
        }
      }
    };
  }

  /**
   * Khởi tạo bộ lắng nghe sự kiện chuyển đổi múi giờ (#timezone-selector).
   * Khôi phục tùy chọn từ localStorage, hiển thị tên múi giờ thiết bị và re-render UI khi thay đổi.
   *
   * @returns {void}
   */
  function setupTimezoneSelector() {
    const selectEl = document.getElementById("timezone-selector");
    if (!selectEl) return;

    // Đọc tùy chọn múi giờ đã lưu và kiểm tra tính hợp lệ
    let currentPref = "local";
    try {
      currentPref = localStorage.getItem(TZ_STORAGE_KEY) || "local";
      if (currentPref !== "local" && currentPref !== "aoe") {
        currentPref = "local";
      }
    } catch (e) {}

    selectEl.value = currentPref;

    // Cập nhật nhãn option local hiển thị đúng tên múi giờ và offset máy tính
    const localOption = selectEl.querySelector('option[value="local"]');
    if (localOption) {
      const userLocalTz = getUserLocalTz();
      const localOffset = getLocalOffsetLabel(userLocalTz);
      const shortTzName = userLocalTz.split("/").pop().replace(/_/g, " ");
      localOption.textContent = `Múi giờ của thiết bị: ${shortTzName} (${localOffset}) - Tự động`;
    }

    // Lắng nghe sự kiện đổi múi giờ và cập nhật đồng bộ toàn bộ trang timeline
    selectEl.addEventListener("change", (e) => {
      const newPref = e.target.value;
      try {
        localStorage.setItem(TZ_STORAGE_KEY, newPref);
      } catch (err) {}

      // Banner & Stepper luôn luôn là hội nghị có deadline gần nhất toàn hệ thống
      if (activeFeaturedConference) {
        updateFeaturedDeadlineText(activeFeaturedConference);
        renderCFPStepper(activeFeaturedConference);
      }

      // Lưu lại danh sách các thẻ đang mở rộng để bảo toàn trạng thái sau khi render lại
      const currentlyExpanded = new Set();
      document.querySelectorAll(".timeline-item.is-expanded").forEach((el) => {
        const id = el.getAttribute("data-conf-id");
        if (id) currentlyExpanded.add(id);
      });

      renderTimelineList(allConferences, currentlyExpanded);
    });
  }

  /**
   * Cuộn mượt, tự động mở rộng drawer 3 mốc và tạo hiệu ứng highlight
   * cho thẻ hội nghị mục tiêu khi điều hướng từ trang tra cứu (venues.html).
   *
   * @param {string} targetId - ID hoặc mã định danh hội nghị cần làm nổi bật
   * @returns {void}
   */
  function highlightTargetConference(targetId) {
    if (!targetId) return;

    // Đợi 250ms để trình duyệt hoàn tất layout DOM trước khi đo vị trí cuộn
    setTimeout(() => {
      const targetElement = (
        document.getElementById(`conf-${targetId}`) ||
        document.querySelector(`.timeline-item[data-conf-id="${targetId}"]`)
      );

      if (targetElement) {
        // Tự động mở rộng 3 mốc deadline của hội nghị mục tiêu
        targetElement.classList.add("is-expanded");
        const btn = targetElement.querySelector(".timeline-expand-btn");
        if (btn) {
          btn.setAttribute("aria-expanded", "true");
          const labelEl = btn.querySelector(".timeline-expand-label");
          if (labelEl) labelEl.textContent = "Thu gọn 3 mốc CFP";
        }

        // Cuộn mượt tới vị trí giữa màn hình
        targetElement.scrollIntoView({ behavior: "smooth", block: "center" });

        // Kích hoạt hiệu ứng nổi bật (pulse viền sáng) trong 3.5 giây rồi tự gỡ class
        targetElement.classList.add("timeline-item--highlight");
        setTimeout(() => {
          targetElement.classList.remove("timeline-item--highlight");
        }, 3500);
      }
    }, 250);
  }

  /**
   * 7. Hàm chính: Tự động nạp dữ liệu hội nghị từ ./data/conf.json, chuẩn hóa, lọc còn hạn và khởi tạo UI.
   * - Banner đếm ngược và Stepper 3 mốc luôn bám theo hội nghị có deadline gần nhất.
   * - Danh sách timeline hiển thị tất cả hội nghị đang mở kèm nút mở rộng 3 mốc.
   * - Hỗ trợ liên kết trực tiếp từ trang Tra cứu (qua query ?id= / ?conf= hoặc hash #conf-).
   *
   * @returns {Promise<void>}
   */
  async function loadTimelineData() {
    try {
      // Gọi API fetch đọc tập dữ liệu hội nghị tĩnh
      const response = await fetch("./data/conf.json");
      if (!response.ok) throw new Error(`HTTP ${response.status}: Không tìm thấy file dữ liệu conf.json`);

      const rawData = await response.json();
      // Hỗ trợ cả định dạng mảng gốc lẫn object bọc ngoài (conferences/venues/data)
      const list = Array.isArray(rawData) ? rawData : (rawData.conferences || rawData.venues || rawData.data || []);

      const now = Date.now();

      // Chuẩn hóa và loại bỏ toàn bộ hội nghị đã quá hạn nộp bài
      allConferences = list
        .map(normalizeConference)
        .filter((c) => c !== null && c.targetTime > now);

      // Sắp xếp tăng dần theo timestamp mốc deadline gần nhất
      allConferences.sort((a, b) => a.targetTime - b.targetTime);

      console.log(`✅ [ScopusVenue] Đã nạp ${allConferences.length} hội nghị đang mở nhận bài!`);

      // Banner & Stepper trên cùng: luôn luôn là hội nghị có deadline gần nhất
      if (allConferences.length > 0) {
        const nearestConference = allConferences[0];
        startFeaturedCountdown(nearestConference);
        renderCFPStepper(nearestConference);
      } else {
        // Trường hợp không còn hội nghị nào đang mở: cập nhật thông báo rỗng trên banner
        const titleEl = document.getElementById("featured-countdown");
        if (titleEl) titleEl.textContent = "Hiện không có hội nghị nào đang mở nhận bài";
        const deadlineEl = document.querySelector(".countdown-featured-deadline");
        if (deadlineEl) deadlineEl.textContent = "Tất cả các đợt nộp bài trong năm đã kết thúc.";
      }

      // Render danh sách timeline và gắn sự kiện chọn múi giờ
      renderTimelineList(allConferences);
      setupTimezoneSelector();

      // Kiểm tra tham số URL (?id=, ?conf=, hoặc #conf-) để cuộn đến hội nghị liên kết từ venues.html
      const urlParams = new URLSearchParams(window.location.search);
      let targetConfId = urlParams.get("id") || urlParams.get("conf");
      if (!targetConfId && window.location.hash) {
        targetConfId = window.location.hash.replace("#conf-", "").replace("#", "");
      }

      if (targetConfId) {
        highlightTargetConference(targetConfId);
      }

    } catch (error) {
      console.error("❌ Lỗi khi tải dữ liệu hội nghị:", error);
    }
  }

  /* ==========================================================
   * TASK 4.3 - ĐẾM NGƯỢC TỪNG GIÂY TRÊN VENUES.HTML
   * ========================================================== */

  /**
   * Cập nhật nội dung badge đếm ngược cho một phần tử hội nghị trên trang venues.html.
   *
   * @param {HTMLElement} element - Phần tử DOM chứa badge đếm ngược
   * @param {number} targetTime - Timestamp đích (ms)
   * @returns {boolean} true nếu vẫn còn thời gian, false nếu đã kết thúc
   */
  function updateSingleVenueCountdown(element, targetTime) {
    const remaining = targetTime - Date.now();

    // Đã quá hạn -> hiển thị badge kết thúc và báo hiệu ngừng cập nhật phần tử này
    if (remaining <= 0) {
      element.innerHTML = `<span class="badge badge--ended">ĐÃ KẾT THÚC</span>`;
      return false;
    }

    // Quy đổi phần dư thời gian sang ngày, giờ, phút, giây
    const days    = Math.floor(remaining / MS_DAY);
    const hours   = Math.floor((remaining % MS_DAY)    / MS_HOUR);
    const minutes = Math.floor((remaining % MS_HOUR)   / MS_MINUTE);
    const seconds = Math.floor((remaining % MS_MINUTE) / MS_SECOND);
    /**
     * Đệm số 0 đứng trước nếu giá trị nhỏ hơn 10.
     * @param {number} n - Giá trị số cần định dạng
     * @returns {string} Chuỗi tối thiểu 2 ký tự
     */
    const pad     = (n) => String(n).padStart(2, "0");

    // Chọn màu sắc badge theo ngưỡng thời gian còn lại
    let badgeClass = "badge--open";
    if (days <= 7)  badgeClass = "badge--urgent";
    else if (days <= 30) badgeClass = "badge--warning";

    element.innerHTML = `
      <span class="badge ${badgeClass} countdown-text">
        CÒN ${days}D ${pad(hours)}H ${pad(minutes)}M ${pad(seconds)}S
      </span>
    `;

    return true;
  }

  /**
   * Đăng ký một phần tử DOM vào hàng đợi đếm ngược dùng chung (venueCountdownRegistry)
   * và khởi chạy vòng lặp setInterval toàn cục nếu chưa chạy.
   * Tự động loại bỏ phần tử đã bị gỡ khỏi DOM để đảm bảo Memory Safe.
   *
   * @param {string|HTMLElement} container - ID chuỗi hoặc tham chiếu phần tử DOM
   * @param {number|string} deadlineDate - Timestamp (ms) hoặc chuỗi ngày hạn chót
   * @returns {void}
   */
  function attachCountdown(container, deadlineDate) {
    const el = typeof container === "string" ? document.getElementById(container) : container;
    if (!el || !deadlineDate) return;

    // Chấp nhận cả timestamp số hoặc chuỗi ngày cần parse
    const targetTime = typeof deadlineDate === "number" ? deadlineDate : parseAoEDate(deadlineDate);
    if (isNaN(targetTime)) return;

    // Đăng ký vào Map và cập nhật giao diện ngay lập tức ở lần đầu
    venueCountdownRegistry.set(el, targetTime);
    updateSingleVenueCountdown(el, targetTime);

    // Chỉ tạo 1 setInterval duy nhất phục vụ cho toàn bộ các thẻ đếm ngược đang hiển thị
    if (!venueGlobalInterval) {
      venueGlobalInterval = setInterval(() => {
        let activeCount = 0;
        venueCountdownRegistry.forEach((time, element) => {
          // Kiểm tra phần tử còn gắn trong DOM hay không (tránh rò rỉ bộ nhớ khi lọc/render lại bảng)
          if (document.body.contains(element)) {
            if (updateSingleVenueCountdown(element, time)) activeCount++;
          } else {
            venueCountdownRegistry.delete(element);
          }
        });
        // Ngừng timer toàn cục khi không còn phần tử nào trong registry
        if (activeCount === 0 && venueCountdownRegistry.size === 0) {
          clearInterval(venueGlobalInterval);
          venueGlobalInterval = null;
        }
      }, MS_SECOND);
    }
  }

  /**
   * Quét toàn bộ phần tử khớp selector (mặc định ".countdown-box") và gắn bộ đếm ngược
   * dựa trên thuộc tính data-deadline của từng phần tử.
   *
   * @param {string} [selector=".countdown-box"] - Bộ chọn CSS của các hộp đếm ngược
   * @returns {void}
   */
  function initVenueCountdowns(selector = ".countdown-box") {
    document.querySelectorAll(selector).forEach((box) => {
      const deadline = box.dataset.deadline || box.getAttribute("data-deadline");
      if (deadline) attachCountdown(box, deadline);
    });
  }

  /**
   * Khởi tạo nút cuộn lên đầu trang (#back-to-top-btn) cho trang CFP.
   * Lắng nghe sự kiện cuộn (passive) để hiện/ẩn nút và tôn trọng prefers-reduced-motion.
   *
   * @returns {void}
   */
  function initBackToTop() {
    const btn = document.getElementById("back-to-top-btn");
    if (!btn) return;

    /**
     * Bật/tắt class hiển thị nút dựa trên vị trí cuộn dọc (ngưỡng 300px).
     * @returns {void}
     */
    const handleScroll = () => {
      const scrollY = window.scrollY || document.documentElement.scrollTop || 0;
      if (scrollY > 300) {
        btn.classList.add("is-visible");
      } else {
        btn.classList.remove("is-visible");
      }
    };

    // Dùng passive: true để không cản trở hiệu năng cuộn trang
    window.addEventListener("scroll", handleScroll, { passive: true });
    handleScroll();

    // Cuộn mượt về đầu trang hoặc cuộn tức thì nếu người dùng bật giảm chuyển động
    btn.addEventListener("click", () => {
      const prefersReduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.scrollTo({
        top: 0,
        behavior: prefersReduced ? "auto" : "smooth",
      });
    });
  }

  /**
   * Tự động nhận diện trang hiện tại dựa theo các phần tử DOM có mặt để kích hoạt module phù hợp.
   *
   * @returns {void}
   */
  function autoInitialize() {
    // Trang timeline.html: có danh sách timeline hoặc đồng hồ đếm ngược nổi bật
    if (document.getElementById("timeline-events-container") || document.getElementById("days")) {
      loadTimelineData();
    }
    // Trang venues.html hoặc trang có hộp đếm ngược inline
    if (document.querySelector(".countdown-box")) {
      initVenueCountdowns();
    }
    initBackToTop();
  }

  // Xuất API dùng chung trên window.CountdownService cho cả timeline.html và venues.html
  window.CountdownService = {
    parseVietnamDate,
    parseAoEDate,
    getSmartStatus,
    getNotificationStatus,
    loadTimelineData,
    attachCountdown,
    initVenueCountdowns,
    initBackToTop,
    /**
     * Trả về danh sách hội nghị đã chuẩn hóa và đang mở nhận bài.
     * @returns {Object[]} Mảng hội nghị hiện tại
     */
    getAllConferences: () => allConferences,
    getActiveTimezoneConfig,
    setupTimezoneSelector,
    getUserLocalTz,
    getLocalOffsetLabel,
  };

  // Kích hoạt an toàn ngay khi cây DOM đã sẵn sàng
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", autoInitialize);
  } else {
    autoInitialize();
  }
})();