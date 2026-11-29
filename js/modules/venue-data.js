export const normalize = value => String(value ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/đ/g, 'd');

function buildSearchText(row) {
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

export function safeUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

export function deadlineValue(timeline) {
  const timestamp = timeline.deadline;
  if (timestamp && /(?:Z|[+-]\d{2}:\d{2})$/.test(timestamp)) {
    const value = Date.parse(timestamp);
    if (Number.isFinite(value)) return { value, raw: timestamp, dateOnly: false, timeline };
  }
  const day = timeline.deadline_dates?.deadline;
  if (day && /^\d{4}-\d{2}-\d{2}$/.test(day)) {
    return { value: Date.parse(`${day}T23:59:59+07:00`), raw: day, dateOnly: true, timeline };
  }
  return null;
}

export function nearestDeadline(row, now = Date.now()) {
  const dates = (row.submission_deadlines ?? []).map(deadlineValue).filter(Boolean).sort((a, b) => a.value - b.value);
  const utcToday = Date.parse(new Date(now).toISOString().slice(0, 10));
  return dates.find(day => day.value >= (day.dateOnly ? utcToday : now)) ?? dates.at(-1) ?? null;
}

let memoryCache = null;

async function fetchJsonWithRetry(url, retries = 2, delayMs = 800) {
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timeoutId = controller ? setTimeout(() => controller.abort(), 25000) : null;
      const response = await fetch(url, controller ? { signal: controller.signal } : undefined);
      if (timeoutId) clearTimeout(timeoutId);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      if (attempt === retries) throw err;
      await new Promise(r => setTimeout(r, delayMs * Math.pow(1.5, attempt)));
    }
  }
}

export async function loadVenues(onProgress = null) {
  if (memoryCache && Array.isArray(memoryCache) && memoryCache.length) {
    if (typeof onProgress === 'function') onProgress(memoryCache, { isComplete: true, stage: 'cache' });
    return memoryCache;
  }

  // Chia tách tải dữ liệu theo 2 giai đoạn (Staged Loading):
  // Giai đoạn 1: conf.json nhẹ (~230KB) tải siêu tốc trong ~100ms để hiển thị ngay lập tức trên di động.
  // Giai đoạn 2: jour.json nặng (~8.8MB) tải song song ngầm và cập nhật liền mạch.
  const confUrl = new URL('../../data/conf.json', import.meta.url);
  const jourUrl = new URL('../../data/jour.json', import.meta.url);

  let confRows = [];
  try {
    const rawConf = await fetchJsonWithRetry(confUrl, 2, 600);
    if (Array.isArray(rawConf)) {
      confRows = rawConf.map(row => ({
        ...row,
        kind: 'conference',
        searchText: buildSearchText(row)
      }));
      if (typeof onProgress === 'function' && confRows.length > 0) {
        onProgress(confRows, { isComplete: false, stage: 'conferences' });
      }
    }
  } catch (err) {
    console.warn('[venue-data] Không tải được conf.json ở giai đoạn 1, thử tiếp tục...', err);
  }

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

  const combined = [...confRows, ...jourRows];
  if (!combined.length) {
    throw new Error('Không thể tải dữ liệu danh mục (conf.json hoặc jour.json).');
  }

  memoryCache = combined;
  if (typeof window !== 'undefined') {
    window.__IE104_VENUES_CACHE__ = combined;
  }

  hydrateHeroTags(combined);

  if (typeof onProgress === 'function') {
    onProgress(combined, { isComplete: true, stage: 'all' });
  }

  return combined;
}

export const HERO_TAGS_CACHE_KEY = 'ie104_cached_hero_tags';
const HERO_TAG_ACRONYM_RE = /^[A-Z][A-Za-z0-9]{1,9}$/;

function classifyHeroDomain(venue) {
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

function scoreHeroCandidate(venue, now = Date.now()) {
  let score = 0;

  if (venue.kind === 'conference' || venue.core_rank) {
    const coreScores = { 'A*': 100, 'A': 80, 'B': 45, 'C': 20 };
    score += coreScores[venue.core_rank] ?? 10;
  } else if (venue.kind === 'journal' || venue.scopus_rank) {
    const scopusScores = { Q1: 75, Q2: 40, Q3: 20, Q4: 10 };
    score += scopusScores[venue.scopus_rank] ?? 10;
  }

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

export function extractHeroTags(venues, limit = 4, now = Date.now()) {
  if (!Array.isArray(venues) || limit <= 0) return [];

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

export function readCachedHeroTags() {
  if (typeof localStorage === 'undefined') return null;
  try {
    const raw = localStorage.getItem(HERO_TAGS_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return null;
    const valid = parsed
      .filter(tag => typeof tag === 'string' && HERO_TAG_ACRONYM_RE.test(tag.trim()))
      .map(tag => tag.trim());
    return valid.length ? valid : null;
  } catch {
    return null;
  }
}

export function renderHeroTags(tags) {
  if (typeof document === 'undefined') return false;
  const container = document.querySelector('.hero-tags');
  if (!container || !Array.isArray(tags) || !tags.length) return false;

  const existingTags = [...container.querySelectorAll('.tag-item')].map(el => el.textContent.trim());
  if (existingTags.length === tags.length && existingTags.every((t, i) => t === tags[i])) {
    return true;
  }

  let label = container.querySelector(':scope > span');
  if (!label) {
    label = document.createElement('span');
    label.textContent = 'Gợi ý phổ biến:';
  }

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

export function calculateVenueStats(venues) {
  let totalConferences = 0;
  let totalJournals = 0;
  let totalCfps = 0;
  let coreConferences = 0;
  let scopusQuartiles = 0;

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

let venueStatsCache = null;

export async function hydrateVenueStats() {
  const statElements = document.querySelectorAll('[data-stat]');

  const applyStatsToDom = (stats) => {
    if (!statElements || !statElements.length) return;
    statElements.forEach(el => {
      const key = el.getAttribute('data-stat');
      if (key && stats[key] !== undefined) {
        el.textContent = new Intl.NumberFormat('vi-VN').format(stats[key]);
      }
    });
  };

  if (venueStatsCache) {
    applyStatsToDom(venueStatsCache);
    if (memoryCache) hydrateHeroTags(memoryCache);
    return venueStatsCache;
  }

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
