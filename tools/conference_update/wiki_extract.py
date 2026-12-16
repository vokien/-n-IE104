"""Trich xuat cac moc thoi gian duoc gan nhan ro rang va chu de tu WikiCFP."""
import re
from datetime import datetime
from bs4 import BeautifulSoup

MONTH = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
DATE = re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|' + MONTH + r'\.?\s+\d{1,2}(?:st|nd|rd|th)?[,]?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+' + MONTH + r'[,]?\s+\d{4})\b', re.I)
FIELDS = {'deadline', 'abstract_deadline', 'decision_deadline', 'camera_ready_deadline', 'rebuttal_deadline'}


def clock_zone(text):
    """Trich xuat gio (HH:MM:SS) va ten mui gio tu chuoi van ban neu co.

    Args:
        text (str): Doan van ban chua thong tin han chot.

    Returns:
        tuple[str, str] | None: Cap (gio 24h HH:MM:SS, ma mui gio), hoac
            None neu thieu gio hoac mui gio hoac gia tri khong hop le.
    """
    # Tim mau gio (12h co am/pm hoac 24h) va mau mui gio di kem.
    clock = re.search(r'\b(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?\b', text, re.I)
    zone = re.search(r'\bUTC\s*([+-]\s*\d{1,2}(?::\d{2})?)?\b|\bAoE\b|Anywhere on Earth|Pacific Time|\bPT\b', text, re.I)
    if not clock or not zone:
        return None
    hour, minute, second = int(clock[1]), int(clock[2]), int(clock[3] or 0)
    # Quy doi gio dang 12h (am/pm) sang he 24h.
    if clock[4]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if clock[4].lower() == 'pm' else 0)
    # Kiem tra bien hop le cua gio, phut, giay.
    if hour > 23 or minute > 59 or second > 59:
        return None
    # Chuan hoa ten mui gio (AoE, PT, hoac UTC+X).
    name = zone.group().casefold()
    tz = 'AoE' if name in ('aoe', 'anywhere on earth') else 'PT' if name in ('pt', 'pacific time') else re.sub(r'\s+', '', zone.group()).upper()
    return f'{hour:02}:{minute:02}:{second:02}', tz


def calendar_date(text):
    """Phan tich chuoi ngay thang tieng Anh thanh dinh dang ISO YYYY-MM-DD.

    Args:
        text (str): Chuoi ngay duoc trich xuat tu regex DATE.

    Returns:
        str | None: Chuoi ngay ISO YYYY-MM-DD hoac None neu khong khop.
    """
    # Loai bo hau to thu tu (st, nd, rd, th), dau phay/cham va chuan hoa Sept.
    value = re.sub(r'(\d)(st|nd|rd|th)\b', r'\1', text, flags=re.I).replace(',', '').replace('.', '')
    value = re.sub(r'\bSept\b', 'Sep', value, flags=re.I)
    for fmt in ('%Y-%m-%d', '%b %d %Y', '%B %d %Y', '%d %b %Y', '%d %B %Y'):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def deadline_kind(label):
    """Phan loai nhan moc thoi gian thanh ten truong deadline chuan.

    Args:
        label (str): Chuoi nhan mo ta moc thoi gian trong van ban CFP.

    Returns:
        str | None: Ten truong chuan trong FIELDS hoac None neu khong ro.
    """
    label = label.casefold()
    # Kiem tra cac cum tu khoa theo thu tu uu tien tu dac thu den chung.
    if 'abstract' in label and re.search(r'due|deadline|submission|registration', label):
        return 'abstract_deadline'
    if re.search(r'camera[ -]?ready|final version|final paper', label):
        return 'camera_ready_deadline'
    if re.search(r'rebuttal|author response', label):
        return 'rebuttal_deadline'
    if re.search(r'notification|acceptance|decision', label):
        return 'decision_deadline'
    if re.search(r'submission|papers? due', label):
        return 'deadline'
    return None


def _truncate_scope(text_val, limit=480):
    """Cat ngan mo ta scope theo ranh gioi cau hoac tu trong gioi han ky tu.

    Args:
        text_val (str): Doan mo ta scope da gop.
        limit (int): Do dai toi da cho phep (mac dinh 480 ky tu).

    Returns:
        str: Chuoi mo ta da duoc rut gon gon gang.
    """
    text_val = re.sub(r'\s+', ' ', text_val).strip()
    if len(text_val) <= limit:
        return text_val
    # Uu tien cat tai dau ket thuc cau gan nhat nam trong nguong [120, limit].
    window = text_val[:limit + 1]
    sentence_ends = [m.end() for m in re.finditer(r'[.!?](?=\s|$)', window)]
    best_sentence = max((pos for pos in sentence_ends if 120 <= pos <= limit), default=0)
    if best_sentence:
        return text_val[:best_sentence].strip()
    # Neu khong co diem ket cau phu hop, cat theo ranh gioi tu va them '...'.
    cut = text_val[:limit - 3].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return (cut or text_val[:limit - 3]).strip() + '...'


def extract_scope(cfp):
    """Trich xuat 1-2 doan van gioi thieu/pham vi ngan tu khoi div.cfp.

    Chi su dung HTML co san trong div.cfp, khong gui them HTTP request.

    Args:
        cfp (bs4.element.Tag | None): Phan tu div.cfp cua trang WikiCFP.

    Returns:
        str | None: Doan mo ta scope da lam sach va cat ngan, hoac None.
    """
    if not cfp:
        return None
    raw_html = str(cfp).replace('\r\n', '\n').replace('\r', '\n')
    # Xuong dong trong ma nguon HTML quanh <br/> la dinh dang, khong phai ngat doan.
    raw_html = re.sub(r'[ \t]*\n[ \t]*', ' ', raw_html)
    clone = BeautifulSoup(raw_html, 'html.parser')
    # Xoa noi dung gach ngang (da huy) va the script/style nhieu.
    for node in clone.select('s, strike, del, script, style'):
        node.decompose()
    for br in clone.find_all('br'):
        br.replace_with('\n')
    for block in clone.find_all(['li', 'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'tr']):
        block.insert_before('\n\n')
        block.insert_after('\n\n')

    raw_lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in clone.get_text('', strip=False).splitlines()]

    # Tieu de cac muc khong phai mo ta scope (ngay quan trong, ban to chuc...).
    exclude_heading = re.compile(
        r'^(?:#+\s*)?(?:important dates|key dates|submission(?:\s+guidelines|\s+instructions)?|'
        r'paper submission|author guidelines|formatting|camera[- ]?ready|registration|'
        r'organizing|program(?:me)? committee|steering committee|committees?|chairs?|'
        r'publication|proceedings|copyright|contact|venue|accommodation|keynotes?|'
        r'invited speakers|best paper|topics?(?:\s+of\s+interest|\s+include|\s*:)|'
        r'areas?\s+(?:include|covered))\b',
        re.I,
    )
    # Tieu de cac muc gioi thieu/pham vi hoi nghi.
    scope_heading = re.compile(
        r'^(?:#+\s*)?(?:[\d.]+\s+)?(?:.*\b(?:aims?\s*(?:&|and)?\s*scope|scope|overview|synopsis|'
        r'about(?:\s+the\s+(?:conference|symposium|workshop|track))?|background|'
        r'introduction|motivation)\b|welcome\b|call\s+for\s+papers\b)',
        re.I,
    )
    meta_prefix = re.compile(
        r'^(?:important dates|submission|abstract|notification|camera[- ]?ready|'
        r'rebuttal|when|where|date|location|venue|contact|chair|email|website|url)\s*[:\-]',
        re.I,
    )
    noise_phrase = re.compile(
        r'(?:\bcopyright\b|©|\ball rights reserved\b|^call\s+for\s+papers\b|\bin\s+conjunction\s+with\b)',
        re.I,
    )

    paragraphs = []
    buffer = []
    skip_section = False
    in_explicit_scope = False

    def flush_paragraph():
        """Lam sach, kiem tra chat luong van xuoi va luu doan trong buffer.

        Returns:
            None: Day doan hop le vao danh sach paragraphs neu dat chuan.
        """
        if not buffer or skip_section:
            buffer.clear()
            return
        joined = ' '.join(buffer)
        buffer.clear()
        # Go bo URL, email, chuoi ngay va dau ngoac rong khoi doan van.
        joined = re.sub(r'https?://\S+|www\.\S+', ' ', joined)
        joined = re.sub(r'\b[\w.+-]+@[\w-]+\.[\w.-]+\b', ' ', joined)
        joined = DATE.sub(' ', joined)
        joined = re.sub(r'\(\s*\)', ' ', joined)
        joined = re.sub(r'\s+([,.;:!?])', r'\1', joined)
        joined = re.sub(r'\s+', ' ', joined).strip(' -:;,*#')
        if len(joined) < 50 or noise_phrase.search(joined):
            return
        words = re.findall(r'[A-Za-z]{2,}', joined)
        if len(words) < 8:
            return
        # Bat buoc co it nhat mot dau ket thuc cau de tranh nhan tieu de ngan.
        if not re.search(r'[.!?](?:\s|$)', joined):
            return
        # Loc bo chuoi chua qua nhieu ky hieu/so lieu khong phai van xuoi.
        alpha_ratio = sum(c.isalpha() or c.isspace() for c in joined) / max(1, len(joined))
        if alpha_ratio < 0.7:
            return
        paragraphs.append((in_explicit_scope, joined))

    for line in raw_lines:
        if not line or re.fullmatch(r'[=\-*_~#.:]{3,}', line):
            flush_paragraph()
            continue
        cleaned_heading = re.sub(r'^#+\s*', '', line).strip()
        if len(cleaned_heading) <= 95 and exclude_heading.match(cleaned_heading):
            flush_paragraph()
            skip_section = True
            in_explicit_scope = False
            continue
        if len(cleaned_heading) <= 95 and scope_heading.match(cleaned_heading):
            flush_paragraph()
            skip_section = False
            in_explicit_scope = not re.match(r'^call\s+for\s+papers\b', cleaned_heading, re.I)
            continue
        if skip_section:
            continue
        # Ngat doan khi gap gach dau dong, metadata hoac dong chi chua URL/ngay.
        if re.match(r'^\s*[-*•▪●]+\s+', line) or meta_prefix.match(line):
            flush_paragraph()
            continue
        if re.fullmatch(r'(?:https?://\S+|www\.\S+|\S+@\S+\.\S+)', line):
            flush_paragraph()
            continue
        if len(line) < 90 and DATE.search(line) and len(DATE.sub('', line).strip(' ,.-:;()')) < 25:
            flush_paragraph()
            continue
        buffer.append(line)

    flush_paragraph()
    if not paragraphs:
        return None

    # Uu tien doan nam duoi tieu de scope ro rang, toi da 2 doan.
    explicit = [p for is_exp, p in paragraphs if is_exp]
    chosen = (explicit if explicit else [p for _, p in paragraphs])[:2]
    combined = ' '.join(chosen)
    if len(combined) < 50:
        return None
    return _truncate_scope(combined, limit=480)


def extract(html, structured):
    """Trich xuat lich nop bai, scope, tu khoa chu de va bang chung tu HTML.

    Args:
        html (str): Ma HTML day du cua trang chi tiet su kien WikiCFP.
        structured (dict): Cac truong ngay co cau truc doc tu bang HTML.

    Returns:
        dict: Gom timeline cac vong, scope, scope_keywords, bang chung
            tu khoa, bang chung ngay va danh sach xung dot ngay.
    """
    soup = BeautifulSoup(html, 'html.parser')
    cfp = soup.select_one('div.cfp')
    scope_text = extract_scope(cfp)
    # Loai bo the gach ngang (ngay cu bi thay the) nhung van giu file cache goc.
    if cfp:
        for node in cfp.select('s, strike, del, script, style'):
            node.decompose()
        for br in cfp.find_all('br'):
            br.replace_with('\n')
        for block in cfp.find_all(['li', 'p', 'h1', 'h2', 'h3', 'h4', 'tr']):
            block.insert_before('\n'); block.insert_after('\n')
    lines = [re.sub(r'\s+', ' ', t).strip() for t in cfp.get_text(' ', strip=False).splitlines()] if cfp else []
    keywords, evidence = [], []
    # Trich xuat danh muc chu de co san tu phan Categories cua WikiCFP.
    for heading in soup.find_all(['h5', 'h4']):
        if 'Categories' in heading.get_text(' ', strip=True):
            for a in heading.select('a[href*="conference="]'):
                term = a.get_text(' ', strip=True)
                if term:
                    keywords.append(term); evidence.append({'term': term, 'method': 'wikicfp_category'})
    # Trich xuat danh sach chu de sau cac tieu de Topics of interest.
    active = False
    for line in lines:
        if re.search(r'topics?\s+of\s+interest|(?:^|\b)(?:topics|areas)\s+(?:include|covered)|^topics\s*:', line, re.I):
            active = True
            continue
        if not active:
            continue
        if re.search(r'important dates|submission|notification|camera.ready|registration|organizing|programme committee|program committee|publication|^contact|^key dates', line, re.I):
            active = False
            continue
        term = re.sub(r'^\s*[-*•–▪]+\s*', '', line).strip()
        if not term:
            continue
        if len(term) > 180 or len(term.split()) > 25 or DATE.search(term) or re.search(r'https?://|@', term):
            active = False
            continue
        if term.endswith(':'):
            active = False
            continue
        if not term.endswith(('.', '!', '?')):
            keywords.append(term); evidence.append({'term': term, 'method': 'literal_cfp_topic_list', 'line': line})

    # Trich xuat bo sung cac muc bullet ngan tu noi dung CFP (bo qua dong nhieu).
    noise_pattern = re.compile(
        r'(?:https?://|www\.|\S+@\S+|\b(?:deadline|due|notification|camera[ -]?ready|submission|'
        r'registration|rebuttal|dates?|when|where|venue|location|hotel|city|campus|convention|'
        r'contact|chair|committee|organizer|sponsor|editors?|page limit|double[- ]blind|'
        r'formatting|template|latex|copyright|proceedings|springer|ieee format|all rights reserved)\b)',
        re.I
    )

    for line in lines:
        bullet_match = re.match(r'^\s*[-*•–▪+]\s+(.+)', line)
        if bullet_match:
            cand = bullet_match.group(1).strip()
            if (len(cand) >= 3 and len(cand) <= 120 and len(cand.split()) <= 12
                    and not DATE.search(cand) and not noise_pattern.search(cand)
                    and not cand.endswith(':') and not re.search(r'[.!?]$', cand)):
                keywords.append(cand)
                evidence.append({'term': cand, 'method': 'bullet_cfp_topic_term', 'line': line})
    # Khu trung tu khoa khong phan biet hoa thuong nhung giu nguyen chuoi goc dau tien.
    unique = {}
    for term in keywords:
        unique.setdefault(term.casefold(), term)
    # Tim mui gio/gio chung neu co dong "all deadlines ..." chi dinh duy nhat mot moc.
    globals_found = {value for line in lines if re.search(r'\ball\b.*\bdeadlines?\b', line, re.I) and (value := clock_zone(line))}
    global_clock = next(iter(globals_found)) if len(globals_found) == 1 else None
    rounds, pending, context, date_evidence, conflicts, uncertain = [], {}, None, [], [], set()

    def flush():
        """Dong goi mot vong deadline dang thu thap vao danh sach rounds.

        Returns:
            None: Cap nhat rounds, pending va reset tap truong uncertain.
        """
        nonlocal pending, uncertain
        if any(k in pending for k in FIELDS):
            pending['comment'] = 'WikiCFP CFP text' + (': ' + context if context else '')
            rounds.append(pending)
            pending = {}
        uncertain = set()

    for line in lines:
        # Tieu de vong/ky ro rang giup tach rieng cac dot nop bai khac nhau.
        if len(line) < 100 and not DATE.search(line) and re.search(r'\b(?:round|cycle)\b', line, re.I) and re.search(r'\d|first|second|third|spring|summer|fall|autumn|winter', line, re.I):
            flush(); context = line
            continue
        for piece in line.split(';'):
            matches = list(DATE.finditer(piece))
            kind = deadline_kind(piece)
            if not kind or not matches:
                continue
            if kind in uncertain:
                continue
            values = list(dict.fromkeys(calendar_date(m.group()) for m in matches))
            values = [v for v in values if v]
            # Bo qua va ghi nhan xung dot neu mot nhan chua nhieu ngay khac nhau.
            if len(values) != 1:
                conflicts.append({'field': kind, 'line': piece, 'reason': 'multiple_dates_in_one_label'})
                continue
            value = values[0]
            timing = clock_zone(piece) or global_clock
            if timing:
                value += ' ' + timing[0]
            # Neu trung loai deadline nhung khac ngay ma khong co tieu de vong moi, danh dau khong chac chan.
            if kind in pending and pending[kind] != value:
                conflicts.append({'field': kind, 'line': piece, 'reason': 'conflicting_dates_without_cycle_heading'})
                pending.pop(kind); uncertain.add(kind)
                pending.get('source_timezones', {}).pop(kind, None)
                continue
            pending[kind] = value
            if timing:
                pending.setdefault('source_timezones', {})[kind] = timing[1]
            date_evidence.append({'field': kind, 'value': value, 'line': piece, 'cycle': context, 'timezone': timing[1] if timing else None, 'method': 'labelled_cfp_text'})
    flush()
    # Doi chieu va bo sung cac moc tu bang tom tat (structured) cua WikiCFP.
    summary = {k: v for k, v in structured.items() if k in FIELDS}
    if global_clock:
        summary = {k: v + ' ' + global_clock[0] if v else v for k, v in summary.items()}
    if summary:
        matched = [r for r in rounds if summary.get('deadline') and str(r.get('deadline', ''))[:10] == summary['deadline'][:10]]
        if len(matched) == 1:
            r = matched[0]
            for k, v in summary.items():
                if k not in r:
                    r[k] = v
                    if global_clock and v:
                        r.setdefault('source_timezones', {})[k] = global_clock[1]
                elif str(r[k])[:10] != str(v)[:10]:
                    conflicts.append({'field': k, 'summary_value': v, 'text_value': r[k], 'reason': 'summary_text_conflict'})
        elif not rounds:
            rounds.append(dict(summary, comment='WikiCFP labelled date table'))
            if global_clock:
                rounds[-1]['source_timezones'] = {k: global_clock[1] for k, v in summary.items() if v}
        else:
            # Khong tu tao them vong nop bai khi bang tom tat khong khop vong duy nhat.
            conflicts.append({'summary': summary, 'reason': 'summary_not_assigned_to_unique_text_cycle'})
    return {'timeline': rounds, 'scope': scope_text, 'scope_keywords': list(unique.values()),
            'keyword_evidence': evidence, 'date_evidence': date_evidence, 'date_conflicts': conflicts}
