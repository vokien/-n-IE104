"""Bo phan tich robots.txt ho tro wildcard, neo cuoi va longest-match."""
import re
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser


class Robots(RobotFileParser):
    """Bo phan tich quy tac robots.txt theo chuan RFC 9309 muc 2.2.

    Mo rong RobotFileParser chuan de ho tro ky tu dai dien '*', neo
    cuoi '$' va quy tac uu tien duong dan khop dai nhat.
    """

    def parse(self, lines):
        """Phan tich tung dong noi dung robots.txt thanh cac nhom quy tac.

        Args:
            lines (iterable[str]): Danh sach cac dong van ban tu file
                robots.txt.

        Returns:
            None: Cap nhat trang thai noi bo self.groups.
        """
        super().parse(lines)
        self.groups = []
        agents, rules, delays = [], [], []
        directives = False
        for line in lines:
            # Loai bo phan chu thich sau dau '#' va khoang trang du.
            line = line.split("#", 1)[0].strip()
            key, colon, value = line.partition(":")
            if not colon:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                # Khi gap user-agent moi sau khi da co chi thi, dong nhom cu.
                if directives:
                    self.groups.append((agents, rules, delays))
                    agents, rules, delays, directives = [], [], [], False
                agents.append(value.casefold())
            elif agents and key in {"allow", "disallow"}:
                directives = True
                if value:
                    # Luu cap (mau duong dan, True neu allow / False neu disallow).
                    rules.append((value, key == "allow"))
            elif agents and key == "crawl-delay":
                directives = True
                try:
                    delays.append(float(value))
                except ValueError:
                    # Bo qua gia tri crawl-delay khong phai so hop le.
                    pass
        # Luu nhom cuoi cung neu con user-agent chua duoc day vao danh sach.
        if agents:
            self.groups.append((agents, rules, delays))

    def selected(self, useragent):
        """Chon cac nhom quy tac ap dung cho user-agent cu the.

        Args:
            useragent (str): Chuoi User-Agent cua client.

        Returns:
            list[tuple]: Danh sach nhom khop truc tiep voi ten san pham,
                hoac roi ve nhom dai dien '*' neu khong co nhom rieng.
        """
        # Tach ten san pham truoc dau '/' va chuan hoa chu thuong.
        product = useragent.split("/", 1)[0].casefold()
        explicit = [g for g in self.groups if product in g[0]]
        # Uu tien nhom dinh danh ro; neu khong co moi dung nhom '*'.
        return explicit or [g for g in self.groups if "*" in g[0]]

    @staticmethod
    def normalized(value):
        """Chuan hoa ma hoa phan tram cua duong dan theo RFC 9309.

        Args:
            value (str): Duong dan hoac mau quy tac trong robots.txt.

        Returns:
            str: Chuoi da chuan hoa ky tu an toan va chu hoa hex.
        """
        from urllib.parse import quote
        value = quote(value, safe="/:?=&!$'()*+,;@[]%~-._")

        def octet(match):
            """Giai ma byte unreserved va viet hoa hex cac byte con lai.

            Args:
                match (re.Match): Ket qua khop chuoi %XX.

            Returns:
                str: Ky tu goc neu unreserved, nguoc lai la %XX chu hoa.
            """
            c = chr(int(match[1], 16))
            return c if c.isascii() and (c.isalnum() or c in "-._~") else match[0].upper()

        return re.sub(r"%([0-9a-fA-F]{2})", octet, value)

    def can_fetch(self, useragent, url):
        """Kiem tra URL co duoc phep thu thap theo quy tac dai nhat khong.

        Args:
            useragent (str): Chuoi User-Agent gui kem request.
            url (str): URL day du can kiem tra quyen truy cap.

        Returns:
            bool: True neu duoc phep thu thap, False neu bi cam.
        """
        p = urlsplit(url)
        # Ghep path va query da chuan hoa de doi chieu voi quy tac.
        path = self.normalized(p.path or "/") + (("?" + self.normalized(p.query)) if p.query else "")
        matches = []
        for _, rules, _ in self.selected(useragent):
            for pattern, allowed in rules:
                normalized = self.normalized(pattern)
                # Kiem tra neo ket thuc '$' theo quy uoc robots.txt.
                end = normalized.endswith("$")
                if end:
                    normalized = normalized[:-1]
                # Chuyen wildcard '*' thanh '.*' va thoat cac ky tu regex khac.
                regex = "^" + ".*".join(re.escape(part) for part in normalized.split("*")) + ("$" if end else "")
                if re.search(regex, path):
                    # Luu do dai mau (khong tinh '*') de uu tien longest-match.
                    matches.append((len(normalized.replace("*", "").encode("utf-8")), allowed))
        # Khi do dai bang nhau, True (allow) thang False (disallow) nho max().
        return max(matches)[1] if matches else True

    def crawl_delay(self, useragent):
        """Lay thoi gian tre toi thieu (giay) giua cac request cho agent.

        Args:
            useragent (str): Chuoi User-Agent cua client.

        Returns:
            float: Gia tri crawl-delay lon nhat ap dung, hoac 0 neu khong co.
        """
        return max((d for _, _, delays in self.selected(useragent) for d in delays), default=0)

