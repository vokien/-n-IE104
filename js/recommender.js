/**
 * =============================================================
 * RECOMMENDER.JS - Động cơ Khuyến nghị Học thuật (TV2)
 * Đồ án IE104 - Internet và Công nghệ Web
 *
 * Thuật toán: Okapi BM25 (Vanilla JS thuần)
 * Không dùng bất kỳ thư viện ngoài nào.
 *
 * Pipeline:
 *   Bước 1 → Tiền xử lý văn bản (Tokenize, Lowercase, Normalize)
 *   Bước 2 → Lọc từ dừng học thuật (Stopword Filtering)
 *   Bước 3 → Tính điểm Okapi BM25 giữa query và mỗi venue
 *   Bước 4 → Xếp hạng & trả về Top-K kết quả kèm matched keywords
 * =============================================================
 */

/* ==============================================================
   BƯỚC 2: DANH SÁCH TỪ DỪNG (STOPWORDS)
   ~150 từ tiếng Anh thông dụng + từ dừng học thuật chuyên ngành
   ============================================================== */
const STOPWORDS = new Set([
  // Từ phổ thông và học thuật; giữ data, model, algorithm và thuật ngữ chuyên môn.
  "a", "an", "the", "and", "or", "but", "in", "on", "at", "to",
  "for", "of", "with", "by", "from", "is", "are", "was", "were", "be",
  "been", "being", "have", "has", "had", "do", "does", "did", "will", "would",
  "could", "should", "may", "might", "shall", "can", "this", "that", "these", "those",
  "i", "me", "my", "we", "our", "you", "your", "he", "him", "his",
  "she", "her", "it", "its", "they", "them", "their", "what", "which", "who",
  "whom", "when", "where", "why", "how", "all", "both", "each", "few", "more",
  "most", "other", "some", "such", "no", "nor", "not", "only", "own", "same",
  "so", "than", "too", "very", "just", "because", "as", "until", "while", "if",
  "then", "there", "here", "about", "above", "after", "before", "between", "into", "through",
  "during", "also", "again", "further", "once", "over", "under", "up", "down", "out",
  "off", "any", "many", "much", "among", "within", "without", "whether", "although", "however",
  "therefore", "thus", "hence", "since", "despite", "per", "via", "upon", "paper", "papers",
  "study", "studies", "propose", "proposed", "proposes", "present", "presented", "presents", "describe", "described",
  "describes", "demonstrate", "demonstrated", "show", "shows", "shown", "discuss", "discussed", "investigate", "investigated",
  "using", "used", "use", "based", "result", "results", "conclusion", "conclusions"
]);

/* ==============================================================
   BƯỚC 1: TIỀN XỬ LÝ VĂN BẢN (TEXT PREPROCESSING)
   ============================================================== */

/**
 * tokenize(text) -> string[]
 *
 * Chuyển đoạn văn bản thô sang mảng các token đã chuẩn hóa.
 * Quy trình xử lý:
 *   1. Kiểm tra kiểu dữ liệu chuỗi hợp lệ
 *   2. Chuyển về chữ thường (lowercase) và chuẩn hóa tổ hợp dấu Unicode NFC
 *   3. Thay thế mọi ký tự không phải chữ cái/dấu/số/khoảng trắng (kể cả dấu gạch ngang) bằng khoảng trắng
 *   4. Gộp khoảng trắng thừa, tách từ và loại bỏ token < 2 ký tự hoặc chỉ chứa chữ số
 *
 * @param {string} text - Văn bản đầu vào
 * @returns {string[]} Mảng token đã chuẩn hóa
 */
function tokenize(text) {
  // Guard: trả về mảng rỗng nếu đầu vào null, undefined hoặc không phải chuỗi
  if (!text || typeof text !== "string") return [];

  return text
    .toLowerCase()
    .normalize("NFC")
    // Giữ chữ cái Unicode (\p{L}), dấu tổ hợp (\p{M}) (kể cả tiếng Việt) và chữ số; thay ký tự đặc biệt bằng khoảng trắng
    .replace(/[^\p{L}\p{M}0-9\s]/gu, " ")
    // Gộp nhiều khoảng trắng liên tiếp thành một dấu cách đơn
    .replace(/\s+/g, " ")
    .trim()
    .split(" ")
    // Loại bỏ token quá ngắn (< 2 ký tự) hoặc chuỗi thuần số (ví dụ: năm 2026)
    .filter(token => token.length >= 2 && !/^\d+$/.test(token));
}

/**
 * removeStopwords(tokens) -> string[]
 *
 * Lọc bỏ các từ dừng tiếng Anh và từ dừng học thuật chung khỏi mảng token.
 * Giữ lại các thuật ngữ chuyên ngành như data, model, algorithm để phục vụ BM25.
 *
 * @param {string[]} tokens - Mảng token đầu vào
 * @returns {string[]} Mảng token sau khi loại bỏ stopwords
 */
function removeStopwords(tokens) {
  // Tra cứu O(1) qua Set STOPWORDS để giữ lại các từ mang nghĩa phân biệt
  return tokens.filter(token => !STOPWORDS.has(token));
}

/**
 * preprocessText(text) -> string[]
 *
 * Pipeline tiền xử lý văn bản đầy đủ: Tokenize -> RemoveStopwords.
 * Kết quả là danh sách các từ khóa có nghĩa, sẵn sàng cho tính toán TF-IDF / BM25.
 *
 * @param {string} text - Văn bản đầu vào thô
 * @returns {string[]} Mảng token đã tiền xử lý
 */
function preprocessText(text) {
  const tokens = tokenize(text);
  return removeStopwords(tokens);
}

/**
 * buildTermFrequency(tokens) -> Map<string, number>
 *
 * Đếm tần suất xuất hiện thô (Term Frequency - TF) của từng token trong một tài liệu.
 *
 * @param {string[]} tokens - Mảng token của một tài liệu
 * @returns {Map<string, number>} Ánh xạ { token -> số lần xuất hiện }
 */
function buildTermFrequency(tokens) {
  const tf = new Map();
  // Cộng dồn số lần xuất hiện cho từng token vào Map
  for (const token of tokens) {
    tf.set(token, (tf.get(token) || 0) + 1);
  }
  return tf;
}

/* ==============================================================
   BƯỚC 3: THUẬT TOÁN OKAPI BM25
   Công thức:
     score(q, d) = Σ_{t∈q} IDF(t) * [ TF(t,d) * (k1+1) ]
                                        / [ TF(t,d) + k1*(1 - b + b*|d|/avgdl) ]
   Trong đó:
     - TF(t,d): Tần suất từ t trong tài liệu d
     - IDF(t): log( (N - df(t) + 0.5) / (df(t) + 0.5) + 1 )  [Robertson IDF]
     - |d|: Độ dài tài liệu (số token sau tiền xử lý)
     - avgdl: Độ dài trung bình corpus
     - k1: Hệ số bão hòa TF (mặc định 1.2)
     - b: Hệ số chuẩn hóa độ dài tài liệu (mặc định 0.75)
   ============================================================== */

const BM25_K1 = 1.2;  // Kiểm soát mức độ bão hòa của TF
const BM25_B  = 0.75; // Kiểm soát mức độ chuẩn hóa theo độ dài tài liệu

/**
 * BM25Engine
 *
 * Class đóng gói toàn bộ logic lập chỉ mục và tìm kiếm theo thuật toán Okapi BM25.
 * Khi khởi tạo với danh sách venue (corpus), class tự động tiền xử lý văn bản,
 * tính độ dài trung bình (avgdl), bảng TF của từng venue và bảng IDF toàn cục.
 */
class BM25Engine {
  /**
   * Khởi tạo bộ máy BM25 từ danh sách hội nghị và tạp chí.
   *
   * @param {Object[]} venues - Danh sách hội nghị & tạp chí từ loadVenues(): jour.json + conf.json
   */
  constructor(venues) {
    // Chuẩn hóa trường kind (mới) với fallback về type (dữ liệu/mock cũ)
    this.venues = venues.map(venue => ({ ...venue, kind: venue.kind || venue.type }));
    this.N = venues.length; // Tổng số tài liệu (venues) trong corpus

    // Ghép nội dung mô tả của mỗi venue (scope, keywords, tên, viết tắt, lĩnh vực) rồi tiền xử lý
    this.docs = venues.map(venue => {
      const venueText = [
        venue.scope || "",
        (venue.scope_keywords || []).join(" "),
        venue.name || "",
        venue.acronym || "",
        (venue.subject_area || []).join(" ")
      ].join(" ");
      return preprocessText(venueText);
    });

    // Tính độ dài trung bình tài liệu (avgdl); fallback về 1 nếu corpus rỗng để tránh chia cho 0
    const totalLen = this.docs.reduce((sum, doc) => sum + doc.length, 0);
    this.avgdl = this.N > 0 && totalLen > 0 ? totalLen / this.N : 1;
    // Tính trước bảng TF (Map<term, count>) cho từng tài liệu để truy vấn nhanh
    this.termFrequencies = this.docs.map(buildTermFrequency);

    // Xây dựng bảng tra cứu IDF toàn cục: df(t) = số tài liệu chứa từ t
    this.idfTable = this._buildIDF();
  }

  /**
   * _buildIDF() -> Map<string, number>
   *
   * Tính trọng số nghịch đảo tần suất tài liệu (Inverse Document Frequency)
   * theo biến thể Robertson BM25 chuẩn:
   *   IDF(t) = ln( (N - df(t) + 0.5) / (df(t) + 0.5) + 1 )
   * Phép cộng "+ 1" bên trong log giúp giá trị IDF luôn không âm ngay cả khi từ xuất hiện quá phổ biến (df > N/2).
   *
   * @returns {Map<string, number>} Ánh xạ { term -> điểm IDF }
   */
  _buildIDF() {
    // Bước 1: Đếm document frequency df(t) - số lượng tài liệu có chứa từ t
    const df = new Map();
    for (const docTokens of this.docs) {
      // Dùng Set để mỗi từ chỉ được tính tối đa 1 lần trên mỗi tài liệu
      const seen = new Set(docTokens);
      for (const term of seen) {
        df.set(term, (df.get(term) || 0) + 1);
      }
    }

    // Bước 2: Áp dụng công thức Robertson IDF với log tự nhiên (Math.log)
    const idf = new Map();
    for (const [term, docFreq] of df.entries()) {
      const score = Math.log(
        (this.N - docFreq + 0.5) / (docFreq + 0.5) + 1
      );
      idf.set(term, score);
    }
    return idf;
  }

  /**
   * _bm25Score(queryTokens, docIndex) -> number
   *
   * Tính tổng điểm tương đồng Okapi BM25 giữa tập token truy vấn và một tài liệu venue cụ thể.
   *
   * @param {string[]} queryTokens - Mảng token duy nhất của query đã tiền xử lý
   * @param {number}   docIndex    - Chỉ số venue trong this.docs
   * @returns {number} Điểm BM25 (không âm)
   */
  _bm25Score(queryTokens, docIndex) {
    const docTokens = this.docs[docIndex];
    const docLen = docTokens.length;
    const tf = this.termFrequencies[docIndex];

    let score = 0;
    for (const term of queryTokens) {
      const termTF = tf.get(term) || 0;
      if (termTF === 0) continue; // Bỏ qua nếu từ khóa không có mặt trong tài liệu

      // Lấy trọng số IDF; từ ngoài từ điển (không có trong corpus) có IDF = 0
      const idf = this.idfTable.get(term) || 0;

      // Công thức BM25 cốt lõi:
      // - Tử số: termTF * (k1 + 1) tạo độ dốc ban đầu cho TF
      // - Mẫu số: chuẩn hóa bão hòa TF kết hợp hệ số độ dài tài liệu (docLen / avgdl) với trọng số b
      const numerator   = termTF * (BM25_K1 + 1);
      const denominator = termTF + BM25_K1 * (1 - BM25_B + BM25_B * docLen / this.avgdl);

      score += idf * (numerator / denominator);
    }
    return score;
  }

  /**
   * _getMatchedKeywords(queryTokens, docIndex) -> string[]
   *
   * Trả về danh sách token duy nhất thực sự xuất hiện trong cả query và tài liệu venue.
   * Dùng để hiển thị "căn cứ gợi ý" minh bạch trên giao diện.
   *
   * @param {string[]} queryTokens - Mảng token của truy vấn
   * @param {number}   docIndex - Chỉ số tài liệu trong corpus
   * @returns {string[]} Danh sách từ khóa trùng khớp
   */
  _getMatchedKeywords(queryTokens, docIndex) {
    const tf = this.termFrequencies[docIndex];
    return [...new Set(queryTokens)].filter(term => tf.has(term));
  }

  /**
   * search(query, options) -> Object
   *
   * API tìm kiếm chính: Nhận văn bản truy vấn, lọc theo loại hình & xếp hạng (Scopus/CORE),
   * chấm điểm Okapi BM25, chuẩn hóa điểm tương đối 0-100% và trả về Top-K venue phù hợp nhất.
   *
   * @param {string} query - Văn bản đầu vào (title + abstract + keywords)
   * @param {Object} [options={}] - Tùy chọn tìm kiếm và bộ lọc
   * @param {number} [options.topK=10] - Số lượng kết quả tối đa trả về
   * @param {string} [options.typeFilter="all"] - Bộ lọc loại hình ("conference" | "journal" | "all")
   * @param {string[]} [options.selectedQuartiles=[]] - Danh sách hạng Scopus Quartile được chọn ("Q1".."Q4", "unranked")
   * @param {string[]} [options.selectedCore=[]] - Danh sách hạng CORE được chọn ("A*", "A", "B", "C", "other", "unranked")
   * @param {string} [options.minRank="any"] - Tham số lọc hạng đơn kiểu cũ (giữ tương thích ngược)
   * @returns {{results: Object[], tokenCount: number, totalSearched: number, error: string|null}} Kết quả tìm kiếm và thống kê
   */
  search(query, options = {}) {
    let {
      topK              = 10,
      typeFilter        = "all",
      selectedQuartiles = [],
      selectedCore      = [],
      minRank           = "any"
    } = options;

    // Tương thích ngược: chuyển đổi minRank (API cũ) sang mảng selectedQuartiles / selectedCore nếu chưa truyền mảng chip
    if (minRank && minRank !== "any" && selectedQuartiles.length === 0 && selectedCore.length === 0) {
      if (["Q1", "Q2", "Q3", "Q4"].includes(minRank)) {
        selectedQuartiles = [minRank];
      } else if (["A*", "A", "B", "C"].includes(minRank)) {
        selectedCore = [minRank];
      } else if (minRank === "unranked") {
        selectedQuartiles = ["unranked"];
        selectedCore = ["unranked"];
      } else if (minRank === "other") {
        selectedCore = ["other"];
      }
    }

    // Bước 1: Tiền xử lý truy vấn và khử trùng lặp token (tránh nhân điểm khi lặp từ trong query)
    const queryTokens = [...new Set(preprocessText(query))];
    if (queryTokens.length === 0) {
      return { results: [], tokenCount: 0, totalSearched: this.N, error: "Van ban query qua ngan hoac chi chua tu dung." };
    }

    // Bước 2: Tính điểm BM25 thô và trích xuất các từ khóa trùng khớp cho từng venue
    let scored = this.venues.map((venue, idx) => {
      const rawScore = this._bm25Score(queryTokens, idx);
      const matched  = this._getMatchedKeywords(queryTokens, idx);
      return { venue, rawScore, matchedKeywords: matched, docIndex: idx };
    });

    // Bước 3: Áp dụng bộ lọc (loại bỏ điểm <= 0, lọc loại hình + lọc chip xếp hạng đồng bộ với venues.html)
    const hasRankSelection = selectedQuartiles.length > 0 || selectedCore.length > 0;
    scored = scored.filter(({ venue, rawScore }) => {
      // Chỉ giữ venue có ít nhất 1 token khớp (BM25 > 0)
      if (rawScore <= 0) return false;
      // Lọc theo loại hình (journal / conference)
      if (typeFilter !== "all" && venue.kind !== typeFilter) return false;

      // Lọc theo chip xếp hạng: tạp chí đối chiếu Scopus Quartile, hội nghị đối chiếu CORE Rank
      if (hasRankSelection) {
        const ranks = venue.kind === "journal" ? selectedQuartiles : selectedCore;
        let vRank;
        if (venue.kind === "journal") {
          const raw = venue.scopus_rank;
          vRank = (!raw || raw === "unranked") ? "unranked" : (!["Q1", "Q2", "Q3", "Q4"].includes(raw) ? "other" : raw);
        } else {
          const raw = venue.core_rank ? normalizeCoreRank(venue.core_rank) : "unranked";
          vRank = (!raw || raw === "unranked") ? "unranked" : (!["A*", "A", "B", "C"].includes(raw) ? "other" : raw);
        }
        // Nếu người dùng không chọn chip nào cho loại hình của venue này -> loại bỏ
        if (!ranks.length) return false;
        return ranks.includes(vRank);
      }

      return true;
    });

    // Bước 4: Sắp xếp giảm dần theo điểm BM25 thô
    scored.sort((a, b) => b.rawScore - a.rawScore);

    // Bước 5: Chuẩn hóa điểm tương đối về thang 0-100% (lấy điểm cao nhất trong kết quả lọc làm mốc 100%)
    const maxScore = scored.length > 0 ? scored[0].rawScore : 1;
    const results = scored.slice(0, topK).map(item => {
      const pct = maxScore > 0 ? Math.round((item.rawScore / maxScore) * 100) : 0;
      // Phân ngưỡng hiển thị màu mức độ phù hợp: >=80% (high), >=45% (medium), còn lại (low)
      let level = "low";
      if (pct >= 80) level = "high";
      else if (pct >= 45) level = "medium";

      return {
        venue:           item.venue,
        bm25Score:       item.rawScore,
        matchScore:      pct,       // Phần trăm 0-100
        matchedKeywords: item.matchedKeywords,
        matchLevel:      level      // "high" | "medium" | "low"
      };
    });

    return {
      results,
      tokenCount:    queryTokens.length,
      totalSearched: this.venues.length,
      error:         null
    };
  }
}

/** Corpus tự tạo: không cần fetch, DOM hay dữ liệu của thành viên khác. */
const MOCK_SCOPE_CORPUS = [
  {
    id: "mock-ai",
    scope: "Research on machine learning, neural networks and computer vision. Topics include deep learning for image recognition and natural language processing."
  },
  {
    id: "mock-security",
    scope: "Research on cybersecurity, cryptography and network security. Topics include intrusion detection, privacy protection and secure communication."
  },
  {
    id: "mock-database",
    scope: "Research on databases, data mining and information retrieval. Topics include query optimization, distributed storage and transaction management."
  }
];

/**
 * Bộ kiểm thử đơn vị (unit tests) cho tiền xử lý văn bản, công thức Okapi BM25 và bộ lọc hạng.
 * Có thể gọi trong Browser Console bằng `runRecommenderTests()` hoặc chạy terminal `node js/recommender.js`.
 * Chỉ đo thời gian build index + search, không tính log, fetch hoặc render giao diện.
 *
 * @returns {{passed: number, elapsedMs: number, results: Object[]}} Thống kê số test đạt và thời gian thực thi
 */
function runRecommenderTests() {
  let passed = 0;
  /**
   * Hàm khẳng định điều kiện test; ném Error nếu thất bại và tăng biến đếm nếu đạt.
   *
   * @param {boolean} condition - Biểu thức điều kiện cần kiểm tra
   * @param {string} message - Mô tả test case
   * @returns {void}
   */
  function check(condition, message) {
    if (!condition) throw new Error(`[FAIL] ${message}`);
    passed++;
    console.log(`[PASS] ${message}`);
  }
  // Kiểm thử bước tiền xử lý: tách từ, lowercase, giữ thuật ngữ chuyên môn, xử lý rỗng và Unicode
  const sample = "This PAPER proposes DATA mining, machine-learning!!! 2026 ---";
  const tokens = preprocessText(sample);
  console.log("Tiền xử lý:", sample, "=>", tokens);
  console.log("Stopwords:", STOPWORDS.size, "k1:", BM25_K1, "b:", BM25_B);
  check(STOPWORDS.size >= 140 && STOPWORDS.size <= 160, "Khoảng 150 stopwords duy nhất");
  check(JSON.stringify(tokens) === JSON.stringify(["data", "mining", "machine", "learning"]),
    "Lowercase, tách từ, loại ký tự lạ/số và lọc stopwords");
  check(preprocessText("data model algorithm architecture information").length === 5,
    "Giữ thuật ngữ chuyên môn");
  check(preprocessText(null).length === 0 && preprocessText("the and paper").length === 0,
    "Đầu vào rỗng và toàn stopwords");
  check(tokenize("HỌC máy").join(" ") === "học máy", "Giữ chữ Unicode");

  // Kiểm thử xếp hạng BM25 trên corpus mẫu (AI, Security, Database) và đo hiệu năng
  const start = performance.now();
  const engine = new BM25Engine(MOCK_SCOPE_CORPUS);
  const output = engine.search("machine learning neural networks computer vision");
  const elapsedMs = performance.now() - start;
  console.table(output.results.map(item => ({
    id: item.venue.id,
    bm25Score: item.bm25Score,
    matchScore: item.matchScore,
    matchedKeywords: item.matchedKeywords.join(", ")
  })));
  check(output.results[0]?.venue.id === "mock-ai", "Xếp AI đứng đầu query AI");
  check(engine.search("cryptography network security").results[0]?.venue.id === "mock-security",
    "Xếp security đứng đầu query security");
  check(engine.search("databases query optimization").results[0]?.venue.id === "mock-database",
    "Xếp database đứng đầu query database");
  const ranked = engine.search("research learning cryptography databases").results;
  check(ranked.length === 3 && ranked.every((r, i) => i === 0 || ranked[i - 1].bm25Score >= r.bm25Score),
    "Ba scope được xếp hạng giảm dần");
  check(ranked.every(r => Number.isFinite(r.matchScore) && r.matchScore >= 0 && r.matchScore <= 100),
    "Match Score hữu hạn trong khoảng 0-100%");
  check(engine.search("volcanology").results.length === 0, "Không trả kết quả không trùng từ nào");
  check(engine.search("machine").results[0].matchedKeywords.join() === "machine",
    "Không báo trùng cả cụm machine learning khi chỉ có machine");
  check(engine.search("machine machine").results[0].bm25Score === engine.search("machine").results[0].bm25Score,
    "Không tăng điểm do lặp từ trong query");
  check(new BM25Engine([]).search("learning").results.length === 0 &&
    new BM25Engine([{ scope: "the and" }]).search("learning").results.length === 0,
    "Corpus rỗng hoặc toàn stopwords không gây NaN/lỗi");

  // Kiểm chứng toán học bằng phép tính tay: N=2, df=1, tf=2, dl=2, avgdl=1.5
  const tiny = new BM25Engine([{ scope: "neural neural" }, { scope: "security" }]);
  const expected = Math.log(2) * (2 * 2.2) / (2 + 1.2 * (0.25 + 0.75 * 2 / 1.5));
  check(Math.abs(tiny.search("neural").results[0].bm25Score - expected) < 1e-12,
    "BM25 khớp phép tính tay với k1=1.2, b=0.75");
  const lengths = new BM25Engine([{ id: "short", scope: "neural" }, { id: "long", scope: "neural security privacy storage" }]);
  check(lengths.search("neural").results[0].venue.id === "short", "Chuẩn hóa độ dài tài liệu");

  // Kiểm thử bộ lọc loại hình (journal/conference/all) và chip xếp hạng (Q1-Q4, A*-C, other, unranked)
  const filterCorpus = [
    { id: "j-q1", kind: "journal", scopus_rank: "Q1", scope: "machine learning computer vision" },
    { id: "j-q2", kind: "journal", scopus_rank: "Q2", scope: "machine learning computer vision" },
    { id: "j-q4", kind: "journal", scopus_rank: "Q4", scope: "machine learning computer vision" },
    { id: "j-unranked", kind: "journal", scopus_rank: null, scope: "machine learning computer vision" },
    { id: "c-astar", kind: "conference", core_rank: "A*", scope: "machine learning computer vision" },
    { id: "c-b", kind: "conference", core_rank: "B", scope: "machine learning computer vision" },
    { id: "c-c", kind: "conference", core_rank: "C", scope: "machine learning computer vision" },
    { id: "c-other", kind: "conference", core_rank: "Australasian B", scope: "machine learning computer vision" },
    { id: "c-unranked", kind: "conference", core_rank: null, scope: "machine learning computer vision" }
  ];
  const filterEngine = new BM25Engine(filterCorpus);
  const dualRes = filterEngine.search("machine learning", {
    typeFilter: "all",
    selectedQuartiles: ["Q1"],
    selectedCore: ["A*"]
  }).results;
  check(dualRes.length === 2 && dualRes.some(r => r.venue.id === "j-q1") && dualRes.some(r => r.venue.id === "c-astar"),
    "Bo loc chip kep Q1 va A* giu dung ca tap chi Q1 va hoi nghi A*");

  const singleJourRes = filterEngine.search("machine learning", {
    typeFilter: "all",
    selectedQuartiles: ["Q1"]
  }).results;
  check(singleJourRes.length === 1 && singleJourRes[0].venue.id === "j-q1",
    "Bo loc all voi chi Q1 loai bo toan bo hoi nghi va tap chi khong phai Q1");

  const confOnlyRes = filterEngine.search("machine learning", {
    typeFilter: "conference",
    selectedCore: ["B"]
  }).results;
  check(confOnlyRes.length === 1 && confOnlyRes[0].venue.id === "c-b",
    "Bo loc conference voi CORE B giu dung hoi nghi hang B");

  // Kiểm thử lọc đơn và kép với Q4 và CORE C
  const dualQ4CRes = filterEngine.search("machine learning", {
    typeFilter: "all",
    selectedQuartiles: ["Q4"],
    selectedCore: ["C"]
  }).results;
  check(dualQ4CRes.length === 2 && dualQ4CRes.some(r => r.venue.id === "j-q4") && dualQ4CRes.some(r => r.venue.id === "c-c"),
    "Bo loc chip kep Q4 va CORE C giu dung tap chi Q4 va hoi nghi CORE C");

  const q4OnlyRes = filterEngine.search("machine learning", {
    typeFilter: "journal",
    selectedQuartiles: ["Q4"]
  }).results;
  check(q4OnlyRes.length === 1 && q4OnlyRes[0].venue.id === "j-q4",
    "Bo loc journal voi Scopus Q4 giu dung tap chi Q4");

  const coreCOnlyRes = filterEngine.search("machine learning", {
    typeFilter: "conference",
    selectedCore: ["C"]
  }).results;
  check(coreCOnlyRes.length === 1 && coreCOnlyRes[0].venue.id === "c-c",
    "Bo loc conference voi CORE C giu dung hoi nghi CORE C");

  // Kiểm thử bộ lọc nhóm "other" và "unranked" cho cả tạp chí và hội nghị
  const confOtherRes = filterEngine.search("machine learning", {
    typeFilter: "conference",
    selectedCore: ["other"]
  }).results;
  check(confOtherRes.length === 1 && confOtherRes[0].venue.id === "c-other",
    "Bo loc conference voi CORE other (chuan khac) giu dung hoi nghi chuan khac");

  const confUnrankedRes = filterEngine.search("machine learning", {
    typeFilter: "conference",
    selectedCore: ["unranked"]
  }).results;
  check(confUnrankedRes.length === 1 && confUnrankedRes[0].venue.id === "c-unranked",
    "Bo loc conference voi CORE unranked (chua co hang) giu dung hoi nghi chua co hang");

  const jourUnrankedRes = filterEngine.search("machine learning", {
    typeFilter: "journal",
    selectedQuartiles: ["unranked"]
  }).results;
  check(jourUnrankedRes.length === 1 && jourUnrankedRes[0].venue.id === "j-unranked",
    "Bo loc journal voi Scopus unranked (chua co hang) giu dung tap chi chua co hang");

  const dualAllQ1UnrankedRes = filterEngine.search("machine learning", {
    typeFilter: "all",
    selectedQuartiles: ["Q1"],
    selectedCore: ["unranked"]
  }).results;
  check(dualAllQ1UnrankedRes.length === 2 &&
    dualAllQ1UnrankedRes.some(r => r.venue.id === "j-q1") &&
    dualAllQ1UnrankedRes.some(r => r.venue.id === "c-unranked"),
    "Bo loc all ket hop Scopus Q1 va CORE unranked giu dung tap chi Q1 va hoi nghi chua co hang");

  console.log(`Build index + search (3 scopes): ${elapsedMs.toFixed(3)} ms`);
  check(elapsedMs < 100, "Build index + search dưới 100ms trong lần đo này");
  console.log(`Hoàn tất: ${passed} kiểm thử đạt.`);
  return { passed, elapsedMs, results: output.results };
}

/**
 * Tải song song cơ sở dữ liệu venues (jour.json + conf.json) cho thuật toán gợi ý BM25.
 * Hỗ trợ đường dẫn chuẩn ./data/ trên trình duyệt và tự động fallback sang ../data/ nếu chạy từ test suite.
 * Kiểm tra cấu trúc dữ liệu hợp lệ và tạo sẵn trường searchText đã chuẩn hóa.
 *
 * @param {string} [baseDir="./data"] - Thư mục gốc chứa file JSON dữ liệu
 * @returns {Promise<Object[]>} Mảng gộp toàn bộ tạp chí và hội nghị đã gắn trường kind và searchText
 */
async function loadVenues(baseDir = "./data") {
  const sources = [["jour.json", "journal"], ["conf.json", "conference"]];
  // Tải đồng thời cả hai file dữ liệu tạp chí và hội nghị bằng Promise.all
  const groups = await Promise.all(sources.map(async ([file, kind]) => {
    let response;
    try {
      // Thử tải từ đường dẫn gốc được truyền vào; nếu lỗi HTTP thì fallback lên cấp thư mục cha
      response = await fetch(`${baseDir}/${file}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch {
      response = await fetch(`../data/${file}`);
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}: Không tìm thấy file dữ liệu ${file}`);
    const rows = await response.json();
    // Xác thực cấu trúc tối thiểu của từng bản ghi trước khi lập chỉ mục
    if (!Array.isArray(rows) || rows.some(row => !row || !row.id || !row.name ||
      (row.scope != null && typeof row.scope !== "string") ||
      (row.subject_area != null && !Array.isArray(row.subject_area)) ||
      (row.scope_keywords != null && !Array.isArray(row.scope_keywords)))) {
      throw new Error(`Invalid directory: ${file}`);
    }
    // Gắn trường kind và chuỗi searchText chuẩn hóa NFC/lowercase để dùng chung
    return rows.map(row => ({ ...row, kind,
      searchText: [row.name, row.acronym, row.publisher,
        typeof row.scope === "string" ? row.scope : "",
        ...(row.subject_area ?? []), ...(row.scope_keywords ?? [])].join(" ")
        .normalize("NFC").toLowerCase().replace(/[^\p{L}\p{M}0-9\s]/gu, " ").replace(/\s+/g, " ").trim()
    }));
  }));
  // Gộp mảng 2 chiều thành mảng 1 chiều duy nhất
  return groups.flat();
}

// Export để dùng trong Node.js; chỉ tự chạy test khi gọi trực tiếp file này.
if (typeof module !== "undefined" && module.exports) {
  module.exports = { tokenize, removeStopwords, preprocessText, BM25Engine, MOCK_SCOPE_CORPUS, runRecommenderTests, loadVenues };
  if (typeof require !== "undefined" && require.main === module) runRecommenderTests();
}

/* ==============================================================
   BƯỚC 4: KẾT NỐI VỚI GIAO DIỆN RECOMMEND.HTML
   Xử lý sự kiện form, gọi BM25Engine, render kết quả vào DOM
   ============================================================== */

/** Instance toàn cục của BM25Engine, được khởi tạo sau khi load data */
let recommenderEngine = null;

/**
 * initRecommender()
 *
 * Tải dữ liệu từ jour.json + conf.json, khởi tạo instance toàn cục BM25Engine
 * và kích hoạt nút phân tích trên giao diện. Được gọi 1 lần khi DOM sẵn sàng.
 *
 * @returns {Promise<void>}
 */
async function initRecommender() {
  try {
    // Nạp toàn bộ danh sách hội nghị và tạp chí rồi lập chỉ mục BM25
    const venues = await loadVenues();

    recommenderEngine = new BM25Engine(venues);
    console.log(`[Recommender] Đã tải ${venues.length} venues. BM25 Engine sẵn sàng.`);

    // Kích hoạt nút phân tích và cập nhật trạng thái sẵn sàng cho người dùng
    const btn = document.getElementById("btn-analyze");
    if (btn) btn.disabled = false;
    const status = document.getElementById("recommender-status");
    if (status) status.textContent = `Sẵn sàng: ${venues.length.toLocaleString("vi-VN")} hội nghị và tạp chí.`;

  } catch (err) {
    // Hiển thị thông báo lỗi thân thiện khi không tải được dữ liệu JSON
    console.error("[Recommender] Lỗi khởi tạo:", err);
    const status = document.getElementById("recommender-status");
    if (status) status.textContent = "Không tải được dữ liệu. Hãy kiểm tra kết nối và tải lại trang.";
    renderError(`Không thể tải cơ sở dữ liệu venues: ${err.message}`);
  }
}

/**
 * Chuẩn hóa chuỗi xếp hạng CORE bằng cách ép kiểu chuỗi và cắt khoảng trắng hai đầu.
 *
 * @param {string|null|undefined} rank - Giá trị xếp hạng CORE thô
 * @returns {string} Chuỗi xếp hạng đã chuẩn hóa
 */
function normalizeCoreRank(rank) {
  return String(rank ?? "").trim();
}

/**
 * Tạo thẻ SVG sprite icon dùng trong module khuyến nghị (recommend.html).
 *
 * @param {string} name - Tên symbol icon trong recommend-icons.svg
 * @returns {string} Chuỗi HTML thẻ <svg>
 */
function getRecommenderIcon(name) {
  return `<svg class="recommend-icon" aria-hidden="true" focusable="false"><use href="images/recommend-icons.svg#${name}"></use></svg>`;
}

/**
 * getBadgeHTML(venue) -> string
 *
 * Tạo chuỗi HTML các badge phân loại (loại hình, Scopus Quartile, CORE Rank) cho một venue.
 *
 * @param {Object} venue - Đối tượng hội nghị hoặc tạp chí
 * @returns {string} Chuỗi HTML chứa các badge xếp hạng
 */
function getBadgeHTML(venue) {
  const badges = [];

  // Badge loại hình (Hội nghị / Tạp chí)
  if (venue.kind === "conference") {
    badges.push(`<span class="rank-badge rank-badge--conf">${getRecommenderIcon("building")} Hội nghị</span>`);
  } else if (venue.kind === "journal") {
    badges.push(`<span class="rank-badge rank-badge--jour">${getRecommenderIcon("book")} Tạp chí</span>`);
  }

  // Badge Scopus Quartile (áp dụng cho tạp chí hoặc bản ghi có scopus_rank)
  if (venue.scopus_rank) {
    const rawQ = String(venue.scopus_rank).toUpperCase();
    const qClass = ["Q1", "Q2", "Q3", "Q4"].includes(rawQ) ? `rank-badge--${rawQ.toLowerCase()}` : "rank-badge--other";
    badges.push(`<span class="rank-badge ${qClass}">Scopus ${escapeHTML(venue.scopus_rank)}</span>`);
  } else if (venue.kind === "journal") {
    badges.push(`<span class="rank-badge rank-badge--unranked">Scopus Chưa có hạng</span>`);
  }

  // Badge CORE Rank (áp dụng cho hội nghị hoặc bản ghi có core_rank)
  if (venue.core_rank) {
    const rank = normalizeCoreRank(venue.core_rank);
    const coreClass = { "A*": "rank-badge--astar", A: "rank-badge--a", B: "rank-badge--b", C: "rank-badge--c" }[rank] || "rank-badge--other";
    badges.push(`<span class="rank-badge ${coreClass}">CORE ${escapeHTML(venue.core_rank)}</span>`);
  } else if (venue.kind === "conference") {
    badges.push(`<span class="rank-badge rank-badge--unranked">CORE Chưa có hạng</span>`);
  }

  return badges.join("");
}

/**
 * renderResults(searchResult)
 *
 * Render danh sách kết quả gợi ý BM25 vào #recommend-results-container,
 * bao gồm thanh thống kê phân tích, thanh tiến độ matchScore, từ khóa khớp và nút lưu mục tiêu.
 *
 * @param {{ results: Object[], tokenCount: number, totalSearched: number, error: string|null }} searchResult - Kết quả từ BM25Engine.search()
 * @returns {void}
 */
function renderResults(searchResult) {
  const placeholder = document.getElementById("recommend-placeholder");
  const container   = document.getElementById("recommend-results-container");
  if (!container) return;

  // Ẩn vùng placeholder hướng dẫn ban đầu
  if (placeholder) placeholder.hidden = true;

  // Nếu có lỗi truy vấn (ví dụ: query quá ngắn) thì hiển thị hộp cảnh báo lỗi
  if (searchResult.error) {
    renderError(searchResult.error);
    return;
  }

  const { results, tokenCount, totalSearched } = searchResult;
  container.hidden = false;

  // Trường hợp không có venue nào đạt bộ lọc / điểm > 0
  if (results.length === 0) {
    container.innerHTML = `
      <div class="results-empty" role="status">
        <p class="results-empty__icon">${getRecommenderIcon("search")}</p>
        <p>Không tìm thấy venue phù hợp với bộ lọc đã chọn.<br>
           Hãy thử mở rộng tiêu chí lọc hoặc nhập thêm từ khóa.</p>
      </div>
    `;
    return;
  }

  // Thanh meta thống kê số token phân tích, tổng số venue quét và số kết quả trả về
  const metaHTML = `
    <div class="analysis-meta" role="status" aria-live="polite">
      <span>${getRecommenderIcon("chart")} <strong>${tokenCount}</strong> từ có nghĩa được phân tích</span>
      <span>${getRecommenderIcon("database")} Đã so khớp với <strong>${totalSearched}</strong> venues</span>
      <span>${getRecommenderIcon("check")} Tìm thấy <strong>${results.length}</strong> kết quả phù hợp</span>
    </div>
    <p class="field-hint">Match Score là điểm tương đối so với kết quả cao nhất trong bộ lọc, không phải xác suất được nhận bài.</p>
  `;

  // Render từng thẻ kết quả xếp hạng từ 1 đến K
  const itemsHTML = results.map((item, idx) => {
    const { venue, matchScore, matchedKeywords, matchLevel } = item;

    // Hiển thị tối đa 6 từ khóa trùng khớp tiêu biểu (đã escape XSS)
    const keywordTagsHTML = matchedKeywords.length > 0
      ? matchedKeywords.slice(0, 6).map(kw =>
          `<span class="keyword-tag">${escapeHTML(kw)}</span>`
        ).join("")
      : `<span class="matched-keywords__empty">Không có từ khóa trực tiếp trùng khớp</span>`;

    // Trích đoạn mô tả phạm vi (scope) được cắt gọn theo ranh giới từ
    const scopeExcerpt = formatScopeExcerpt(venue.scope, 200);
    const scopeHTML = scopeExcerpt
      ? `<p class="result-scope"><strong>Scope:</strong> ${escapeHTML(scopeExcerpt)}</p>`
      : "";

    // Liên kết tới trang chủ chính thức của venue (mở tab mới an toàn với noopener noreferrer)
    const linkHTML = venue.homepage_url
      ? `<a href="${escapeHTML(venue.homepage_url)}" target="_blank" rel="noopener noreferrer" class="result-link result-link--external">
           <span>Trang chủ venue</span>
           ${getRecommenderIcon("external")}
         </a>`
      : "";

    return `
      <article class="result-item" data-level="${matchLevel}" data-venue-id="${escapeHTML(venue.id || "")}">
        <span class="result-rank" aria-label="Hạng ${idx + 1}">${idx + 1}</span>

        <header class="result-header">
          <div>
            <div class="result-name">${escapeHTML(venue.name || "")}</div>
            <div class="result-acronym">${escapeHTML(venue.acronym || "")}${venue.publisher ? ` · ${escapeHTML(venue.publisher)}` : ""}</div>
          </div>
        </header>

        <div class="result-badges">
          ${getBadgeHTML(venue)}
        </div>

        <div class="match-score-section">
          <div class="match-score-header">
            <span class="match-label" title="Điểm so với kết quả cao nhất trong bộ lọc; không phải xác suất phù hợp.">Match Score BM25 (tương đối)</span>
            <span class="match-percent">${matchScore}%</span>
          </div>
          <div class="match-bar-track" role="progressbar" aria-valuenow="${matchScore}" aria-valuemin="0" aria-valuemax="100" aria-label="Độ tương thích ${matchScore}%">
            <div class="match-bar-fill" data-target-width="${matchScore}%"></div>
          </div>
        </div>

        <div class="matched-keywords">
          <p class="result-reason">Venue được gợi ý vì có <strong>${matchedKeywords.length}</strong> từ khóa trùng với bản thảo trong tên, lĩnh vực hoặc scope. BM25 ưu tiên từ hiếm, có xét tần suất và độ dài văn bản.</p>
          ${scopeHTML}
          <span class="matched-keywords__label">${getRecommenderIcon("key")} Từ khóa trùng khớp:</span>
          <div class="keyword-tags">${keywordTagsHTML}</div>
        </div>

        <div class="result-actions">
          <div class="result-links-group">
            <a href="venues.html?id=${encodeURIComponent(venue.id || '')}" class="result-link result-link--internal">
              <span>Chi tiết hồ sơ</span>
              <span aria-hidden="true">&rarr;</span>
            </a>
            ${linkHTML}
          </div>
          <button
            type="button"
            class="btn-icon bookmark-trigger-btn"
            data-id="${escapeHTML(venue.id || '')}"
            data-name="${escapeHTML(venue.name || '')}"
            data-acronym="${escapeHTML(venue.acronym || '')}"
            data-rank="${escapeHTML(venue.scopus_rank || venue.core_rank || '')}"
            title="Lưu vào danh sách mục tiêu"
            aria-label="Lưu ${escapeHTML(venue.name || '')}"
          >
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
            <span>Lưu</span>
          </button>
        </div>
      </article>
    `;
  }).join("");

  container.innerHTML = metaHTML + `<div class="result-list">${itemsHTML}</div>`;

  // Kích hoạt hoạt ảnh thanh progress bar sau khi DOM đã vẽ khung ban đầu (double requestAnimationFrame)
  requestAnimationFrame(() => {
    const fills = container.querySelectorAll(".match-bar-fill");
    fills.forEach(fill => {
      const target = fill.getAttribute("data-target-width");
      // Double rAF để trình duyệt commit width=0% ở frame 1 trước khi chuyển width ở frame 2
      requestAnimationFrame(() => {
        fill.style.width = target;
      });
    });
  });

  // Đồng bộ trạng thái đã lưu (bookmark) trên các nút vừa render
  if (typeof window.updateTriggerButtons === "function") {
    window.updateTriggerButtons();
  }
  window.dispatchEvent(new CustomEvent("venueBookmarkChanged"));
}

/**
 * renderSkeleton()
 *
 * Hiển thị hiệu ứng khung xương (skeleton loading) trong lúc hệ thống đang tính toán BM25.
 *
 * @returns {void}
 */
function renderSkeleton() {
  const placeholder = document.getElementById("recommend-placeholder");
  const container   = document.getElementById("recommend-results-container");
  if (placeholder) placeholder.hidden = true;
  if (!container) return;

  container.hidden = false;
  container.innerHTML = `
    <div class="skeleton-list" aria-label="Đang phân tích..." aria-busy="true">
      <div class="skeleton-item"></div>
      <div class="skeleton-item"></div>
      <div class="skeleton-item"></div>
    </div>
  `;
}

/**
 * renderError(message)
 *
 * Hiển thị thông báo lỗi an toàn (đã escape HTML) trong khung kết quả khuyến nghị.
 *
 * @param {string} message - Nội dung thông báo lỗi
 * @returns {void}
 */
function renderError(message) {
  const placeholder = document.getElementById("recommend-placeholder");
  if (placeholder) placeholder.hidden = true;
  const container = document.getElementById("recommend-results-container");
  if (!container) return;
  container.hidden = false;
  container.innerHTML = `
    <div class="results-error" role="alert">
      <span class="results-error__icon">${getRecommenderIcon("warning")}</span>
      <span>${escapeHTML(message)}</span>
    </div>
  `;
}

/**
 * formatScopeExcerpt(scope, maxLength) -> string
 *
 * Rút gọn mô tả scope của venue gọn gàng theo ranh giới từ để hiển thị trên thẻ kết quả.
 *
 * @param {string} scope - Chuỗi mô tả phạm vi lĩnh vực của venue
 * @param {number} [maxLength=200] - Số ký tự tối đa trước khi cắt
 * @returns {string} Đoạn trích scope đã được chuẩn hóa khoảng trắng và thêm "..." nếu bị cắt
 */
function formatScopeExcerpt(scope, maxLength = 200) {
  // Guard: chỉ xử lý chuỗi hợp lệ và loại bỏ khoảng trắng/xuống dòng thừa
  if (typeof scope !== "string") return "";
  const cleaned = scope.replace(/\s+/g, " ").trim();
  if (!cleaned) return "";
  if (cleaned.length <= maxLength) return cleaned;
  // Tìm khoảng trắng gần cuối để tránh cắt ngang giữa một từ (chỉ áp dụng nếu giữ được >70% độ dài)
  const sliced = cleaned.slice(0, maxLength);
  const lastSpace = sliced.lastIndexOf(" ");
  const cutoff = lastSpace > Math.floor(maxLength * 0.7) ? sliced.slice(0, lastSpace) : sliced;
  return `${cutoff.trimEnd()}...`;
}

/**
 * escapeHTML(str) -> string
 *
 * Mã hóa các ký tự đặc biệt HTML (&, <, >, ", ') để ngăn ngừa lỗ hổng XSS khi chèn vào innerHTML.
 *
 * @param {string} str - Chuỗi đầu vào cần làm sạch
 * @returns {string} Chuỗi đã escape an toàn cho HTML
 */
function escapeHTML(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/* ==============================================================
   KHỞI ĐỘNG SAU KHI DOM SẴN SÀNG
   ============================================================== */
if (typeof document !== "undefined") document.addEventListener("DOMContentLoaded", () => {
  // Khởi tạo engine (tải dữ liệu JSON và lập chỉ mục BM25)
  initRecommender();

  // Tham chiếu các phần tử điều khiển của biểu mẫu khuyến nghị
  const form          = document.getElementById("recommend-form");
  const btnSubmit     = document.getElementById("btn-analyze");
  const selType       = document.getElementById("filter-type");
  const selTopK       = document.getElementById("filter-topk");
  const groupQuartile = document.getElementById("group-quartile-filter");
  const groupCore     = document.getElementById("group-core-filter");

  const titleInput    = document.getElementById("paper-title");
  const abstractInput = document.getElementById("paper-abstract");
  const titleError    = document.getElementById("paper-title-error");
  const abstractError = document.getElementById("paper-abstract-error");

  if (!form) return;

  /**
   * Xóa trạng thái lỗi và thông báo validation trên cả hai trường Tiêu đề và Tóm tắt.
   *
   * @returns {void}
   */
  function clearFieldErrors() {
    if (titleError) {
      titleError.hidden = true;
      titleError.textContent = "";
    }
    if (titleInput) {
      titleInput.classList.remove("has-error");
      titleInput.removeAttribute("aria-invalid");
    }

    if (abstractError) {
      abstractError.hidden = true;
      abstractError.textContent = "";
    }
    if (abstractInput) {
      abstractInput.classList.remove("has-error");
      abstractInput.removeAttribute("aria-invalid");
    }
  }

  // Tự động gỡ thông báo lỗi tiêu đề ngay khi người dùng bắt đầu nhập nội dung hợp lệ
  titleInput?.addEventListener("input", () => {
    if (titleInput.value.trim().length > 0) {
      if (titleError) {
        titleError.hidden = true;
        titleError.textContent = "";
      }
      titleInput.classList.remove("has-error");
      titleInput.removeAttribute("aria-invalid");
    }
  });

  // Tự động gỡ thông báo lỗi tóm tắt ngay khi người dùng bắt đầu nhập nội dung hợp lệ
  abstractInput?.addEventListener("input", () => {
    if (abstractInput.value.trim().length > 0) {
      if (abstractError) {
        abstractError.hidden = true;
        abstractError.textContent = "";
      }
      abstractInput.classList.remove("has-error");
      abstractInput.removeAttribute("aria-invalid");
    }
  });

  /**
   * Đồng bộ trạng thái bật/tắt (enable/disable) của 2 nhóm chip xếp hạng
   * (Scopus Quartile và CORE Rank) khi người dùng thay đổi bộ lọc loại hình.
   *
   * @returns {void}
   */
  function syncFilterTypeState() {
    const val = selType?.value || "all";
    if (val === "journal") {
      // Chỉ tìm Tạp chí -> vô hiệu hóa và bỏ chọn toàn bộ chip CORE (dành cho Hội nghị)
      groupCore?.classList.add("is-disabled");
      document.querySelectorAll('input[name="recommend-core"]').forEach(cb => {
        cb.checked = false;
        cb.disabled = true;
        cb.closest(".rank-chip")?.classList.remove("is-checked");
      });
      groupQuartile?.classList.remove("is-disabled");
      document.querySelectorAll('input[name="recommend-quartile"]').forEach(cb => {
        cb.disabled = false;
      });
    } else if (val === "conference") {
      // Chỉ tìm Hội nghị -> vô hiệu hóa và bỏ chọn toàn bộ chip Scopus Quartile (dành cho Tạp chí)
      groupQuartile?.classList.add("is-disabled");
      document.querySelectorAll('input[name="recommend-quartile"]').forEach(cb => {
        cb.checked = false;
        cb.disabled = true;
        cb.closest(".rank-chip")?.classList.remove("is-checked");
      });
      groupCore?.classList.remove("is-disabled");
      document.querySelectorAll('input[name="recommend-core"]').forEach(cb => {
        cb.disabled = false;
      });
    } else {
      // Tìm cả hai loại hình -> mở khóa cả 2 nhóm chip xếp hạng
      groupQuartile?.classList.remove("is-disabled");
      document.querySelectorAll('input[name="recommend-quartile"]').forEach(cb => {
        cb.disabled = false;
      });
      groupCore?.classList.remove("is-disabled");
      document.querySelectorAll('input[name="recommend-core"]').forEach(cb => {
        cb.disabled = false;
      });
    }
  }

  /**
   * Khởi tạo sự kiện lắng nghe checkbox và đồng bộ class .is-checked trên các .rank-chip.
   *
   * @returns {void}
   */
  function initRankChips() {
    const chips = document.querySelectorAll(".rank-chip");
    chips.forEach(chip => {
      const input = chip.querySelector('input[type="checkbox"]');
      if (!input) return;
      /**
       * Cập nhật class .is-checked khớp với trạng thái checked của checkbox.
       * @returns {void}
       */
      const updateClass = () => {
        chip.classList.toggle("is-checked", input.checked);
      };
      input.addEventListener("change", updateClass);
      updateClass();
    });
  }

  // Gắn lắng nghe thay đổi loại hình và khởi tạo chip bộ lọc ngay khi tải trang
  selType?.addEventListener("change", syncFilterTypeState);
  initRankChips();
  syncFilterTypeState();

  /**
   * Xử lý sự kiện submit form phân tích bản thảo:
   * xác thực đầu vào, thu thập bộ lọc, hiển thị skeleton, gọi BM25Engine.search() và render kết quả.
   *
   * @param {SubmitEvent} e - Sự kiện submit biểu mẫu
   * @returns {Promise<void>}
   */
  form.addEventListener("submit", async (e) => {
    e.preventDefault();

    clearFieldErrors();

    // Kiểm tra bắt buộc nhập tiêu đề bài báo
    const title = (titleInput?.value || "").trim();
    if (!title) {
      if (titleError) {
        titleError.textContent = "Vui lòng nhập tiêu đề bài báo.";
        titleError.hidden = false;
      }
      if (titleInput) {
        titleInput.classList.add("has-error");
        titleInput.setAttribute("aria-invalid", "true");
        titleInput.scrollIntoView({ behavior: "smooth", block: "center" });
        titleInput.focus({ preventScroll: true });
      }
      return;
    }

    // Kiểm tra bắt buộc nhập tóm tắt (Abstract)
    const abstract = (abstractInput?.value || "").trim();
    if (!abstract) {
      if (abstractError) {
        abstractError.textContent = "Vui lòng nhập tóm tắt bài báo (Abstract).";
        abstractError.hidden = false;
      }
      if (abstractInput) {
        abstractInput.classList.add("has-error");
        abstractInput.setAttribute("aria-invalid", "true");
        abstractInput.scrollIntoView({ behavior: "smooth", block: "center" });
        abstractInput.focus({ preventScroll: true });
      }
      return;
    }

    // Đảm bảo dữ liệu venues đã tải xong và engine đã sẵn sàng
    if (!recommenderEngine) {
      renderError("Hệ thống chưa tải xong dữ liệu. Vui lòng thử lại sau vài giây.");
      return;
    }

    // Ghép tiêu đề + tóm tắt + từ khóa bổ sung (nếu có) thành truy vấn hoàn chỉnh
    const keywords = (document.getElementById("paper-keywords")?.value || "").trim();
    const queryText = [title, abstract, keywords].join(" ").trim();

    if (queryText.length < 20) {
      renderError("Vui lòng nhập ít nhất tiêu đề hoặc tóm tắt bài báo để phân tích (tối thiểu 20 ký tự).");
      return;
    }

    // Thu thập các tham số bộ lọc đang được chọn trên giao diện
    const typeFilter = selType?.value || "all";
    const topK       = parseInt(selTopK?.value || "10", 10);
    const selectedQuartiles = Array.from(document.querySelectorAll('input[name="recommend-quartile"]:checked')).map(cb => cb.value);
    const selectedCore      = Array.from(document.querySelectorAll('input[name="recommend-core"]:checked')).map(cb => cb.value);

    // Hiển thị skeleton loading và khóa nút gửi để tránh bấm đúp
    renderSkeleton();
    if (btnSubmit) {
      btnSubmit.disabled = true;
      btnSubmit.classList.add("loading");
    }

    // Nhường luồng UI 100ms để trình duyệt vẽ skeleton trước khi chạy tính toán đồng bộ BM25
    await new Promise(resolve => setTimeout(resolve, 100));

    try {
      const searchResult = recommenderEngine.search(queryText, {
        topK,
        typeFilter,
        selectedQuartiles,
        selectedCore
      });
      renderResults(searchResult);
    } catch (err) {
      console.error("[Recommender] Lỗi khi tìm kiếm:", err);
      renderError(`Đã xảy ra lỗi khi phân tích: ${err.message}`);
    } finally {
      // Luôn mở khóa nút phân tích sau khi hoàn tất hoặc gặp lỗi
      if (btnSubmit) {
        btnSubmit.disabled = false;
        btnSubmit.classList.remove("loading");
      }
    }
  });
});
