#!/usr/bin/env python3
"""Tự cập nhật data/so-lieu.json từ cơ sở dữ liệu PX-Web của Cục Thống kê (pxweb.nso.gov.vn).

- Đọc các bảng "Phụ lục 34 tỉnh, thành phố" (PL.V...).
- Có năm mới, đủ 34 nơi, đủ chỉ tiêu và số khớp nhau thì mới thêm vào ứng dụng.
- Chưa có hoặc chưa khớp: giữ nguyên số cũ. Không bao giờ tự ước lượng số.
"""
import datetime, json, os, re, ssl, subprocess, sys, tempfile, time, unicodedata
from urllib.parse import quote, urljoin
import requests
from bs4 import BeautifulSoup

GOC = os.environ.get("PXWEB", "https://pxweb.nso.gov.vn")
TEP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "so-lieu.json")
NAM_GOC = 2025  # bộ năm 2025 có sẵn trong ứng dụng
VUNG = ["Đồng bằng sông Hồng", "Trung du và miền núi phía Bắc", "Bắc Trung Bộ",
        "Duyên hải Nam Trung Bộ và Tây Nguyên", "Đông Nam Bộ", "Đồng bằng sông Cửu Long"]
DB = {"01": "PLV01Đơn vị hành chính", "02": "PLV02Dân số và lao động", "03": "PLV03Tài khoản quốc gia",
      "04": "PLV04Đầu tư và XD", "06": "PLV06Nông nghiệp, lâm nghiệp và thủy sản", "07": "PLV07Công nghiệp",
      "08": "PLV08Thương mại", "10": "PLV10Du lịch", "13": "PLV13Giáo dục", "14": "PLV14Y tế, văn hóa và MSDC"}
# mã bảng -> tên bảng (để tìm lại nếu Cục Thống kê đánh lại số thứ tự)
TEN = {
    "01.01": "Số đơn vị hành chính có đến 31/12 hàng năm phân theo địa phương",
    "01.02": "Hiện trạng sử dụng đất phân theo địa phương",
    "01.03": "Cơ cấu đất sử dụng phân theo địa phương",
    "02.01": "Diện tích, dân số và mật độ dân số phân theo địa phương",
    "02.02-04": "Dân số trung bình phân theo địa phương, giới tính và thành thị nông thôn",
    "02.13": "Tỷ lệ tăng dân số phân theo địa phương",
    "02.17": "Tuổi thọ trung bình tính từ lúc sinh phân theo địa phương",
    "02.27": "Tỷ lệ lao động từ 15 tuổi trở lên đã qua đào tạo phân theo địa phương",
    "02.31": "Tỷ lệ thất nghiệp trong độ tuổi lao động phân theo địa phương",
    "03.01": "Chỉ số phát triển tổng sản phẩm trong nước theo giá so sánh phân theo địa phương",
    "03.02": "Tổng sản phẩm trên địa bàn bình quân đầu người phân theo địa phương",
    "03.04": "Tỷ lệ người tham gia bảo hiểm y tế phân theo địa phương",
    "04.01": "Đầu tư trực tiếp của nước ngoài được cấp giấy phép phân theo địa phương",
    "06.06": "Diện tích gieo trồng lúa cả năm phân theo địa phương",
    "06.07": "Năng suất gieo trồng lúa cả năm phân theo địa phương",
    "06.08": "Sản lượng lúa cả năm phân theo địa phương",
    "06.20": "Sản lượng ngô phân theo địa phương",
    "06.31": "Số lượng trâu phân theo địa phương",
    "06.32": "Số lượng bò phân theo địa phương",
    "06.33": "Số lượng lợn phân theo địa phương",
    "06.34": "Số lượng gia cầm phân theo địa phương",
    "06.41": "Sản lượng gỗ khai thác phân theo địa phương",
    "06.47": "Sản lượng thủy sản khai thác phân theo địa phương",
    "06.49": "Sản lượng thủy sản nuôi trồng phân theo địa phương",
    "07.01": "Chỉ số sản xuất công nghiệp phân theo địa phương",
    "08.01": "Tổng mức bán lẻ hàng hóa và doanh thu dịch vụ tiêu dùng theo giá hiện hành phân theo địa phương",
    "08.02": "Số lượng chợ có đến 31/12 hằng năm phân theo địa phương",
    "10.01": "Doanh thu du lịch lữ hành theo giá hiện hành phân theo địa phương",
    "13.04": "Số học sinh phổ thông tại thời điểm 30/9 phân theo địa phương",
    "14.14": "Thu nhập bình quân một lao động đang làm việc phân theo địa phương",
    "14.15": "Chỉ số phát triển con người phân theo địa phương",
    "14.24": "Tỷ lệ hộ nghèo phân theo địa phương",
    "14.26": "Tỷ lệ dân số được sử dụng nguồn nước hợp vệ sinh phân theo địa phương"}
# chỉ tiêu trong kho lấy từ bảng 02.02-04 -> nhóm cột
COT_DS = {"dan": "tongso", "nam": "nam", "nu": "nu", "tthi": "thanhthi", "nthon": "nongthon"}


class Loi(Exception):
    pass


def bo_dau(x):
    x = unicodedata.normalize("NFD", str(x))
    x = re.sub("[\u0300-\u036f]", "", x).replace("đ", "d").replace("Đ", "D").lower()
    return re.sub("[^a-z0-9]", "", re.sub(r"^\s*(thanh pho|tp\.?)\s*", "", x))


def khoa_ten(x):
    """Tên bảng rút gọn để so sánh: bỏ năm, phần trong ngoặc, dấu, chữ số."""
    x = re.sub(r"\([^)]*\)", " ", x)
    x = re.sub(r"\bnăm \d{4}|\d{4}\b", " ", x)
    return re.sub(r"\d", "", bo_dau(x))


def so(c):
    c = re.sub(r"[\s\xa0*]", "", c)
    if re.fullmatch(r"-?\d[\d.]*(,\d+)?", c):
        return float(c.replace(".", "").replace(",", "."))
    return None


def gon(v):
    return None if v is None else int(v) if v == int(v) else v


# ---------------------------------------------------------------- tải trang
PHIEN = requests.Session()
PHIEN.headers.update({"User-Agent": "Mozilla/5.0 (LocaStatEdu; cap nhat so lieu day hoc)", "Accept-Language": "vi"})


def them_chung_chi():
    """Máy chủ gửi thiếu chứng chỉ trung gian: tải chứng chỉ đó về để xác minh (vẫn kiểm tra tới gốc, không bỏ qua bảo mật)."""
    import certifi
    host = re.sub(r"^https://|/.*$", "", GOC)
    c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
    import socket
    with socket.create_connection((host, 443), 30) as s, c.wrap_socket(s, server_hostname=host) as t:
        la = ssl.DER_cert_to_PEM_cert(t.getpeercert(True))
    them = ""
    for _ in range(3):
        tt = subprocess.run(["openssl", "x509", "-noout", "-text"], input=la, capture_output=True, text=True).stdout
        m = re.search(r"CA Issuers - URI:(http://\S+)", tt)
        if not m:
            break
        d = requests.get(m[1], timeout=30).content
        la = d.decode() if d.startswith(b"-----") else ssl.DER_cert_to_PEM_cert(d)
        # không tự tin chứng chỉ gốc tải về: chứng chỉ tự ký thì dừng
        q = subprocess.run(["openssl", "x509", "-noout", "-subject", "-issuer"], input=la, capture_output=True, text=True).stdout.splitlines()
        if len(q) == 2 and q[0].split("=", 1)[1].strip() == q[1].split("=", 1)[1].strip():
            break
        them += la
    if not them:
        raise Loi("không xác minh được chứng chỉ bảo mật của trang Cục Thống kê")
    f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
    f.write(open(certifi.where(), encoding="utf8").read()); f.close()
    # chứng chỉ trung gian chỉ dùng để nối tới gốc đã có trong certifi
    t2 = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False); t2.write(them); t2.close()
    kt = subprocess.run(["openssl", "verify", "-CAfile", f.name, "-untrusted", t2.name, t2.name], capture_output=True, text=True)
    if kt.returncode:
        raise Loi("chứng chỉ trung gian không nối được tới gốc tin cậy: " + kt.stdout[:200])
    with open(f.name, "a", encoding="utf8") as g:
        g.write("\n" + them)
    PHIEN.verify = f.name


def tai(kieu, url, **k):
    loi = None
    for lan in range(4):
        try:
            r = PHIEN.request(kieu, url, timeout=60, **k)
            r.raise_for_status(); r.encoding = "utf-8"
            time.sleep(float(os.environ.get("NGHI", "1")))
            return r
        except requests.exceptions.SSLError as e:
            loi = e
            if PHIEN.verify is True:
                them_chung_chi()
        except requests.RequestException as e:
            loi = e
            if getattr(e.response, "status_code", 0) == 404:
                break
            time.sleep(5 * (lan + 1) if "NGHI" not in os.environ else 0)
    raise Loi(f"không mở được {url}: {type(loi).__name__} {str(loi)[:160]}")


def dia_chi(db, ma=""):
    d = quote(DB[db])
    return f"{GOC}/pxweb/vi/{d}/{d}/" + (f"PL.V{ma}.px/" if ma else "?tablelist=true")


def ten_trang(D):
    """Tên bảng nằm ở đầu trang chọn biến."""
    e = D.select_one(".hierarchical_tableinformation_title") or D.select_one("h1") or D.select_one("[id*=TableTitle]")
    return e.get_text(" ", strip=True) if e else ""


def mo_trang(ma):
    db = ma[:2]; mong = khoa_ten(TEN[ma])
    try:
        r = tai("GET", dia_chi(db, ma)); D = BeautifulSoup(r.text, "lxml")
        if khoa_ten(ten_trang(D)) == mong:
            return r.url, D, ten_trang(D)
    except Loi as e:
        if "404" not in str(e):
            raise
    # số thứ tự bảng đã đổi: tìm theo tên trong danh sách
    r = tai("GET", dia_chi(db))
    for a in BeautifulSoup(r.text, "lxml").select('a[href*=".px"]'):
        if khoa_ten(a.get_text(" ", strip=True)) == mong:
            r = tai("GET", urljoin(r.url, a["href"])); D = BeautifulSoup(r.text, "lxml")
            return r.url, D, ten_trang(D) or a.get_text(" ", strip=True)
    raise Loi(f"không tìm thấy bảng “{TEN[ma]}”")


def bieu_mau(D):
    """Chọn tất cả giá trị rồi bấm “Tiếp tục”, giống thao tác trên trang."""
    f = D.find("form"); q = []
    if not f:
        raise Loi("trang chọn biến không có biểu mẫu")
    for i in f.find_all("input"):
        if i.get("name") and (i.get("type") or "text") in ("hidden", "text"):
            q.append((i["name"], i.get("value", "")))
    for s in f.find_all("select"):
        o = s.find_all("option")
        if s.has_attr("multiple"):
            q += [(s["name"], x.get("value", x.get_text())) for x in o]
        elif o:
            c = next((x for x in o if x.has_attr("selected")), o[0]); q.append((s["name"], c.get("value", c.get_text())))
    b = next((i for i in f.find_all("input", type="submit") if "Tiếp tục" in i.get("value", "")), None)
    if not b:
        raise Loi("trang chọn biến không có nút Tiếp tục")
    return q + [(b["name"], b["value"])]


def luoi(html):
    """Bảng HTML -> (các cột: danh sách chữ tiêu đề, hàng: {địa phương: [số]})"""
    T = BeautifulSoup(html, "lxml")
    t = next((x for x in T.find_all("table") if len(x.find_all("tr")) > 20 and not x.find("table")), None)
    if t is None:
        raise Loi("trang kết quả không có bảng số liệu")
    dau, hang, treo = [], {}, {}
    for tr in t.find_all("tr"):
        o = tr.find_all(["td", "th"]); chu = [c.get_text(" ", strip=True) for c in o]
        la_so = len(chu) > 1 and chu[0] and not re.match(r"^\d{4}$", chu[0]) and all(so(c) is not None or c in ("..", "...", "-", "–", "", ":") for c in chu[1:])
        if la_so and dau:
            hang.setdefault(bo_dau(chu[0]), [so(c) for c in chu[1:]]); continue
        if hang:
            continue
        r, c = [], 0; i = 0
        while i < len(o) or c in treo:
            if c in treo:
                v, n = treo[c]; r.append(v)
                if n > 1: treo[c] = (v, n - 1)
                else: del treo[c]
                c += 1; continue
            x = o[i]; i += 1; v = x.get_text(" ", strip=True); rs = int(x.get("rowspan") or 1)
            for _ in range(int(x.get("colspan") or 1)):
                r.append(v)
                if rs > 1: treo[c] = (v, rs - 1)
                c += 1
        dau.append(r)
    n = max((len(v) for v in hang.values()), default=0)
    if not n:
        raise Loi("bảng không đọc được số")
    dau = [r[-n:] for r in dau if len(r) >= n and len(set(r)) > 0]
    return [[r[j] for r in dau] for j in range(n)], hang


def nam_cua(cot):
    for c in cot:
        m = re.search(r"(?<!\d)(20\d\d)(?!\d)", c) if len(c) < 40 else None
        if m:
            return int(m[1])
    return None


NHO = {}


def bang(ma):
    if ma not in NHO:
        u, D, ten = mo_trang(ma)
        r = tai("POST", u, data=bieu_mau(D))
        cot, hang = luoi(r.text)
        NHO[ma] = (cot, hang, ten)
    return NHO[ma]


def hang_cua(ma, n):
    h = bang(ma)[1]; v = h.get(bo_dau(n)) or (h.get("canuoc") or h.get("tongso") if n == "CẢ NƯỚC" else None)
    if v is None:
        raise Loi(f"bảng {ma} thiếu {n}")
    return v


def cot_nam(ma, nam, loc=None):
    r = [j for j, c in enumerate(bang(ma)[0]) if nam_cua(c) == nam and (loc is None or loc in [bo_dau(x) for x in c])]
    return r


# ---------------------------------------------------------------- dựng bộ một năm
def dung_bo(N, tinh):
    noi = ["CẢ NƯỚC"] + tinh

    def nhieu(ma, n, k, tre=0, le=None, trong_la_0=False):   # k cột của năm N (hoặc N-1 khi cho phép trễ)
        for y in range(N, N - tre - 1, -1):
            c = cot_nam(ma, y)
            if c: break
        if len(c) != k: raise Loi(f"bảng {ma} chưa có đủ số liệu năm {N}")
        v = [hang_cua(ma, n)[j] for j in c]
        if trong_la_0 and v[0] is not None:   # nơi không có phường hoặc đặc khu thì ô để trống; soat() kiểm tra lại tổng
            v = [x or 0 for x in v]
        if None in v: raise Loi(f"bảng {ma}: {n} thiếu số")
        return [int(round(x)) if le == 0 else round(x, le) for x in v]

    def day(ma, n, le, loc=None):   # 6 năm N-5..N
        r = []
        for y in range(N - 5, N + 1):
            c = cot_nam(ma, y, loc)
            if len(c) != 1: raise Loi(f"bảng {ma} chưa có số liệu năm {y}")
            v = hang_cua(ma, n)[c[0]]
            if v is None: raise Loi(f"bảng {ma}: {n} thiếu năm {y}")
            r.append(round(v, le))
        return r

    m = re.search(r"31/12/(20\d\d)", bang("04.01")[2])
    if not m or int(m[1]) != N:
        raise Loi(f"bảng đầu tư nước ngoài chưa cập nhật đến 31/12/{N}")
    bo = {"nam": N, "nguon": f"Cục Thống kê, cơ sở dữ liệu PX-Web, Phụ lục 34 tỉnh, thành phố, số liệu năm {N}"}
    m = re.search(r"so sánh\s*(?:năm\s*)?(20\d\d)", bang("03.01")[2])
    if m: bo["gia_so_sanh"] = int(m[1])

    def mot(n):
        # đơn vị hành chính, đất đai thường được ghi theo năm trước đó
        dt, ds, md = nhieu("02.01", n, 3, 0, 4)
        dat = nhieu("01.02", n, 4, 1, 1); f = hang_cua("04.01", n)
        if len(f) != 2 or None in f: raise Loi(f"bảng 04.01: {n} thiếu số")
        pt = hang_cua("01.03", n)   # cột năm của bảng này có lúc bị ghi nhầm nên đối chiếu bằng phép chia
        if len(pt) != 4 or None in pt or any(abs(pt[i] - dat[i] / dat[0] * 100) > 0.25 for i in (1, 2, 3)):
            raise Loi(f"cơ cấu đất của {n} không khớp hiện trạng sử dụng đất")
        return {"dv": nhieu("01.01", n, 4, 1, 0, True), "dt": round(dt, 1), "ds": round(ds, 1), "md": int(round(md)),
                "dat": dat, "datp": [round(x, 1) for x in pt[1:]], "gi": day("03.01", n, 2), "gb": day("03.02", n, 1),
                "iip": nhieu("07.01", n, 1, 0, 1)[0], "fdi": [int(f[0]), round(f[1], 1)]}

    bo["cn"] = mot("CẢ NƯỚC"); bo["p"] = {n: mot(n) for n in tinh}
    bo["cn"].update(hs=nhieu("13.04", "CẢ NƯỚC", 4, 0, 0), ds6=day("02.02-04", "CẢ NƯỚC", 1, "tongso"), tt6=day("02.17", "CẢ NƯỚC", 1))
    bo["vung"] = {v: {"ds": day("02.02-04", v, 1, "tongso"), "tt": day("02.17", v, 1), "hs": nhieu("13.04", v, 4, 0, 0)} for v in VUNG}
    soat(bo)
    return bo


def soat(b):
    E = []; P = b["p"]; cn = b["cn"]; gan = lambda a, c, r: abs(a - c) <= max(1, abs(c)) * r
    for n, o in list(P.items()) + [("cả nước", cn)]:
        if o["dv"][0] != sum(o["dv"][1:]): E.append(f"{n}: tổng đơn vị hành chính")
        if not gan(o["ds"] * 1000 / o["dt"], o["md"], 0.015): E.append(f"{n}: mật độ dân số")
        if not gan(o["dat"][0], o["dt"] / 10, 0.02): E.append(f"{n}: diện tích đất")
        if any(not 70 <= v <= 140 for v in o["gi"]): E.append(f"{n}: chỉ số GRDP")
        if any(not 0 < v <= 3000 for v in o["gb"]): E.append(f"{n}: GRDP bình quân")
        if not 50 <= o["iip"] <= 200: E.append(f"{n}: chỉ số công nghiệp")
    for c in ("ds", "dt"):
        if not gan(sum(o[c] for o in P.values()), cn[c], 0.003): E.append(f"tổng {c} 34 tỉnh khác cả nước")
    if sum(o["dv"][0] for o in P.values()) != cn["dv"][0]: E.append("tổng đơn vị hành chính 34 tỉnh khác cả nước")
    if not gan(sum(v["ds"][5] for v in b["vung"].values()), cn["ds"], 0.003): E.append("tổng dân số 6 vùng khác cả nước")
    for v, o in b["vung"].items():
        if o["hs"][0] != sum(o["hs"][1:]): E.append(f"{v}: tổng học sinh")
    if E: raise Loi("số không khớp: " + "; ".join(E[:6]))


# ---------------------------------------------------------------- kho chỉ tiêu nhiều năm
def cap_nhat_kho(kho, N):
    """Thêm năm mới vào kho và thay số sơ bộ bằng số chính thức. Trả về (kho mới, ghi chú)."""
    kho = json.loads(json.dumps(kho)); ghi = []; moi = {}; nams = kho["nam"]
    for c in kho["ct"]:
        ma = c["bang"].replace("PL.V", ""); loc = COT_DS.get(c["id"])
        try:
            B = {y: cot_nam(ma, y, loc) for y in range(nams[0], N + 1)}
            B = {y: j[0] for y, j in B.items() if len(j) == 1}
            if not B: raise Loi(f"bảng {ma} không có cột năm")
            moi[c["id"]] = {n: {y: hang_cua(ma, n)[j] for y, j in B.items()} for n in ["CẢ NƯỚC"] + kho["tinh"]}
        except Loi as e:
            ghi.append(f"{c['t']}: giữ số cũ ({e})")
    if N not in nams:
        co = sum(1 for d in moi.values() if d["CẢ NƯỚC"].get(N) is not None)
        if co >= 0.8 * len(kho["ct"]):
            nams2 = nams + [N]
        else:
            nams2 = nams; ghi.append(f"mới có {co}/{len(kho['ct'])} chỉ tiêu năm {N}, chưa thêm năm này vào danh sách nhiều năm")
    else:
        nams2 = nams
    sua = 0
    for c in kho["ct"]:
        d = moi.get(c["id"])
        for n, cu, dat in [("CẢ NƯỚC", c["cn"], lambda v: c.__setitem__("cn", v))] + [(t, c["v"][i], lambda v, i=i: c["v"].__setitem__(i, v)) for i, t in enumerate(kho["tinh"])]:
            r = []
            for i, y in enumerate(nams2):
                a = cu[i] if i < len(cu) else None; b = gon(d[n].get(y)) if d else None
                if b is not None and a not in (None, 0) and i < len(cu) and abs(b / a - 1) > 0.6 and abs(b - a) > 5:
                    ghi.append(f"{c['t']}, {n}, năm {y}: số mới {b} khác xa số cũ {a}, giữ số cũ"); b = None
                if b is not None and i < len(cu) and a != b: sua += 1
                r.append(a if b is None else b)
            dat(r)
    kho["nam"] = nams2
    if sua: ghi.append(f"đã thay {sua} số sơ bộ bằng số cập nhật")
    kho["trang_thai"] = {str(nams2[-1]): "sơ bộ hoặc ước tính"}
    return kho, ghi


def ghi_tep(d):
    s = json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace('{"id"', '\n{"id"')
    with open(TEP, "w", encoding="utf8") as f:
        f.write(s + "\n")


def main():
    d = json.load(open(TEP, encoding="utf8")); tinh = d["kho"]["tinh"]; tin = []; ma_loi = 0
    try:
        N = max(y for y in (nam_cua(c) for c in bang("02.01")[0]) if y)
        dang = max([NAM_GOC] + [b["nam"] for b in d["nam"]])
        tin.append(f"Năm mới nhất ở Cục Thống kê: {N}. Năm mới nhất trong ứng dụng: {dang}.")
        if N > dang:
            try:
                d["nam"].append(dung_bo(N, tinh)); tin.append(f"✅ Đã thêm bộ số liệu đầy đủ năm {N}.")
                d["moi"] = [m for m in d["moi"] if m["nam"] > N]
            except Loi as e:
                tin.append(f"⏳ Chưa thêm được bộ năm {N}: {e}. Lần chạy sau sẽ thử lại.")
        else:
            tin.append("Chưa có bộ số liệu năm mới, giữ nguyên số đang dùng.")
        d["kho"], g = cap_nhat_kho(d["kho"], N); tin += ["- " + x for x in g[:20]]
        d["kiem_tra"] = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=7)).strftime("%Y-%m-%d")
        ghi_tep(d)
    except Loi as e:
        tin.append(f"❌ Không cập nhật được: {e}. Trang web vẫn dùng số liệu cũ."); ma_loi = 1
    print("\n".join(tin))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8").write("## Kết quả cập nhật số liệu\n\n" + "\n\n".join(tin) + "\n")
    sys.exit(ma_loi)


if __name__ == "__main__":
    main()
