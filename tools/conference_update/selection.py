"""Bo loc kiem tra va loai bo ban ghi thieu truong bat buoc."""
from cleaning import missing


def filter_required(rows, required_fields=()):
    """Loc danh sach ban ghi, giu lai ban ghi du cac truong bat buoc.

    Args:
        rows (list[dict]): Danh sach ban ghi hoi nghi/tap chi dau vao.
        required_fields (iterable[str]): Cac ten truong bat buoc phai co
            du lieu hop le.

    Returns:
        tuple[list[dict], list[dict]]: Cap (retained, dropped), trong do
            retained la cac ban ghi dat chuan va dropped la thong tin
            tom tat id cung cac truong bi thieu cua ban ghi bi loai.
    """
    # Khu trung danh sach truong bat buoc nhung van giu thu tu goc.
    fields = list(dict.fromkeys(required_fields or ()))
    # Chan truong hop dau vao rong hoac ten truong khong ton tai.
    if not rows or any(field not in rows[0] for field in fields):
        raise ValueError('Unknown required field or empty input')
    retained, dropped = [], []
    for row in rows:
        # Voi submission_deadlines, kiem tra it nhat mot moc co ngay han;
        # cac truong khac kiem tra bang ham missing().
        absent = [field for field in fields if (
            not any(t.get('deadline') or t.get('deadline_dates', {}).get('deadline')
                    for t in (row[field] or []))
            if field == 'submission_deadlines' else missing(row[field]))]
        if absent:
            # Ghi nhan ban ghi bi loai kem danh sach truong thieu.
            dropped.append({'id': row['id'], 'missing_fields': absent})
        else:
            retained.append(row)
    # Bao ve du lieu dau ra: tu choi ghi de neu tat ca ban ghi bi loai.
    if not retained:
        raise ValueError('No venue remains after filtering; refuse to replace output')
    return retained, dropped

