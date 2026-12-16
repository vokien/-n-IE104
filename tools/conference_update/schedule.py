"""Chu ky chay theo lich co dinh theo moc ngay (ke ca giao thang/nam).

Module tinh toan xem ngay hien tai co den ky cap nhat 3 ngay mot lan
hay khong, thay vi dung cron */3 de tranh lech moc qua thang/nam.
"""
import argparse
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ANCHOR = date(2026, 11, 6)


def is_due(day):
    """Kiem tra ngay truyen vao co trung chu ky 3 ngay tu moc ANCHOR.

    Args:
        day (date): Ngay can kiem tra theo lich duong.

    Returns:
        bool: True neu day >= ANCHOR va so ngay chenh lech chia het cho 3.
    """
    # Tinh so ngay da troi qua ke tu moc co dinh ANCHOR.
    elapsed = (day - ANCHOR).days
    # Chi chap nhan ngay tu moc tro di va dung boi so cua 3 ngay.
    return elapsed >= 0 and elapsed % 3 == 0


if __name__ == '__main__':
    # Phan tich tham so dong lenh cho workflow GitHub Actions.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--event', default='schedule')
    parser.add_argument('--github-output', type=Path)
    args = parser.parse_args()
    # Lay ngay hien tai theo mui gio Viet Nam (UTC+7).
    today = datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()
    # Cho phep chay ngay neu kich hoat thu cong (workflow_dispatch).
    due = args.event == 'workflow_dispatch' or is_due(today)
    output = f'due={str(due).lower()}\ndate={today.isoformat()}\n'
    # Ghi bien dau ra cho GitHub Actions neu duoc chi dinh duong dan.
    if args.github_output:
        with args.github_output.open('a', encoding='utf-8') as stream:
            stream.write(output)
    print(output, end='')
