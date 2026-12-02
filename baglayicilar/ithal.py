#!/usr/bin/env python3
"""Panel dışa aktarımı (CSV / XLSX) içe aktarıcı: API'si doğrulanamayan kanallar için (PttAVM, Akıllı Esnaf, Temu).

Neden: PttAVM'nin resmi API belgesine erişilemedi, üçüncü taraf kaynaklar birbiriyle çelişiyor (HMAC mi, Api-Key +
Access-Token mı). Uydurma uç noktalarla canlı hesaba istek atmak yerine, panelden indirdiğin raporu okuruz:
ağ yok, kimlik yok, canlı hesaba sıfır risk. Çıktı şeması API bağlayıcılarıyla AYNIDIR (ozet.json).

Kullanım:
  1) Panelden sipariş ve ürün raporunu indir; `veri/ithal/pttavm/` içine koy:
       siparisler.csv | siparisler.xlsx      ürünler: urunler.csv | urunler.xlsx
  2) python baglayicilar/ithal.py pttavm              # veri/pttavm/{siparisler,urunler,ozet}.json
     python baglayicilar/ithal.py pttavm --sema       # yalnız SÜTUN BAŞLIKLARI ve eşleşme durumu (değer yok)
  3) Sütun adları uymazsa kodu değiştirme: `veri/ithal/pttavm.eslesme.json` yaz:
       {"siparis": {"siparis_no": "Sipariş Kodu", "tutar": "Satır Toplamı"}, "urun": {"stok": "Mevcut Stok"}}

Gizlilik: yalnız eşlenen sütunlar okunur; müşteri adı/adres/telefon/e-posta sütunları hiç alınmaz.
Veri tazeliği: ozet.json `dosya_tarihleri` alanı dosyaların son değişme zamanıdır (ajan eskiliği buradan anlar).
Soru-cevap: dışa aktarım yok -> `bekleyen_soru: null`.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

KANALLAR = ("pttavm", "akilliesnaf", "temu")  # sütun adı takma adları ortak; gerçek panel raporuyla HİÇBİRİ denenmedi
GIRDI_KOK = os.path.join(ortak.VERI_DIZINI, "ithal")
MAKS_DOSYA_BAYT = 50 * 1024 * 1024
MAKS_SATIR = 200_000
UZANTILAR = (".csv", ".xlsx")

# alan -> olası sütun adları (normalize edilmiş: küçük harf, Türkçe karakter sadeleştirilmiş).
# Türkçe (PttAVM/Akıllı Esnaf) ve İngilizce (Temu) başlıklar birlikte; gerçek rapor başlığı tutmazsa .eslesme.json kullan.
SIPARIS_ALANLARI = {
    "siparis_no": ["siparis no", "siparis numarasi", "siparis kodu", "siparis id", "order number", "order id",
                   "order no", "order sn", "parent order number"],
    "tarih": ["siparis tarihi", "tarih", "olusturma tarihi", "order date", "order time", "created time"],
    "durum": ["durum", "siparis durumu", "satir durumu", "status", "order status", "order item status"],
    "sku": ["stok kodu", "satici stok kodu", "urun kodu", "sku", "merchant sku", "sku contribution", "contribution sku",
            "seller sku"],
    "barkod": ["barkod", "barcode", "gtin", "sku id", "product id"],
    "urun": ["urun adi", "urun basligi", "baslik", "urun", "product name", "item name", "goods name"],
    "adet": ["adet", "miktar", "quantity", "qty", "quantity purchased"],
    "birim_fiyat": ["birim fiyat", "birim fiyati", "satis fiyati", "urun fiyati", "fiyat", "unit price", "base price",
                    "item price", "price"],
    "tutar": ["satir toplami", "toplam tutar", "toplam", "tutar", "line total", "total", "item total", "total price"],
    "kargo": ["kargo firmasi", "kargo", "tasiyici", "carrier"],
    "komisyon": ["komisyon orani", "komisyon", "commission rate"],
}
SIPARIS_ZORUNLU = ["siparis_no", "adet"]
URUN_ALANLARI = {
    "sku": ["stok kodu", "satici stok kodu", "urun kodu", "sku", "seller sku", "sku contribution", "contribution sku"],
    "barkod": ["barkod", "barcode", "gtin", "sku id", "product id"],
    "baslik": ["urun adi", "urun basligi", "baslik", "urun", "title", "product name"],
    "stok": ["stok", "stok adedi", "stok miktari", "mevcut stok", "quantity", "inventory", "available stock"],
    "liste_fiyati": ["liste fiyati", "piyasa fiyati", "list price"],
    "satis_fiyati": ["satis fiyati", "indirimli fiyat", "fiyat", "price", "sale price"],
    "durum": ["durum", "yayin durumu", "onay durumu", "status"],
    "kdv": ["kdv", "kdv orani", "vat"],
}
URUN_ZORUNLU = ["stok"]

_TR = str.maketrans({"İ": "i", "I": "i", "ı": "i", "Ş": "s", "ş": "s", "Ğ": "g", "ğ": "g", "Ü": "u", "ü": "u",
                     "Ö": "o", "ö": "o", "Ç": "c", "ç": "c"})


def normalize(baslik):
    t = str(baslik or "").translate(_TR).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", t)).strip()


def tr_sayi(x):
    """1.234,56 / 1234,56 / 1,234.56 / 12 TL / ₺12 -> float; çözülemezse 0.0."""
    if isinstance(x, bool):
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    s = re.sub(r"[^\d,.\-]", "", str(x or ""))
    if not s or s in "-.,":
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


# ---------- dosya okuma ----------

def _csv_oku(ham):
    for kodlama in ("utf-8-sig", "cp1254"):
        try:
            metin = ham.decode(kodlama)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise BaglayiciHatasi("CSV kodlaması tanınmadı (utf-8 / windows-1254 bekleniyor)")
    ilk_satir = metin.split("\n", 1)[0]
    ayrac = max((";", ",", "\t"), key=ilk_satir.count)
    okuyucu = csv.reader(io.StringIO(metin), delimiter=ayrac)
    return [satir for satir in okuyucu]


def _xlsx_oku(ham):
    z = zipfile.ZipFile(io.BytesIO(ham))
    if sum(i.file_size for i in z.infolist()) > 10 * MAKS_DOSYA_BAYT:
        raise BaglayiciHatasi("xlsx açıldığında çok büyük")
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    ortak_metin = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            ortak_metin.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sayfalar = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    if not sayfalar:
        raise BaglayiciHatasi("xlsx içinde çalışma sayfası yok")
    satirlar = []
    for r in ET.fromstring(z.read(sayfalar[0])).iter("{%s}row" % ns["m"]):
        satir = {}
        for c in r.findall("m:c", ns):
            sutun = re.match(r"[A-Z]+", c.get("r", "")).group(0)
            idx = 0
            for ch in sutun:
                idx = idx * 26 + ord(ch) - 64
            tip, v = c.get("t"), c.find("m:v", ns)
            if tip == "s" and v is not None:
                deger = ortak_metin[int(v.text)]
            elif tip == "inlineStr":
                deger = "".join(t.text or "" for t in c.iter("{%s}t" % ns["m"]))
            else:
                deger = v.text if v is not None else ""
            satir[idx - 1] = deger
        if satir:
            satirlar.append([satir.get(i, "") for i in range(max(satir) + 1)])
    return satirlar


def tablo_oku(yol):
    if os.path.getsize(yol) > MAKS_DOSYA_BAYT:
        raise BaglayiciHatasi("dosya çok büyük")
    with open(yol, "rb") as f:
        ham = f.read()
    try:
        satirlar = _xlsx_oku(ham) if yol.lower().endswith(".xlsx") else _csv_oku(ham)
    except (zipfile.BadZipFile, ET.ParseError, csv.Error, KeyError, ValueError) as e:
        raise BaglayiciHatasi(f"{os.path.basename(yol)} okunamadı ({type(e).__name__})") from e
    satirlar = [s for s in satirlar if any(str(h).strip() for h in s)]
    if len(satirlar) < 1:
        raise BaglayiciHatasi(f"{os.path.basename(yol)} boş")
    if len(satirlar) > MAKS_SATIR:
        raise BaglayiciHatasi(f"{os.path.basename(yol)} çok fazla satır (> {MAKS_SATIR})")
    return [str(h).strip() for h in satirlar[0]], satirlar[1:]


def dosya_bul(kanal, ad):
    for uz in UZANTILAR:
        yol = os.path.join(GIRDI_KOK, kanal, ad + uz)
        if os.path.isfile(yol) and not os.path.islink(yol):
            return yol
    raise BaglayiciHatasi(f"dosya yok: veri/ithal/{kanal}/{ad}.csv veya .xlsx (panelden indirip koy)")


def eslesme_oku(kanal):
    yol = os.path.join(GIRDI_KOK, f"{kanal}.eslesme.json")
    if not os.path.isfile(yol):
        return {}
    try:
        with open(yol, encoding="utf-8") as f:
            veri = json.load(f)
    except (OSError, ValueError) as e:
        raise BaglayiciHatasi(f"{kanal}.eslesme.json okunamadı: {e}") from e
    return veri if isinstance(veri, dict) else {}


def sutunlari_eslestir(basliklar, alanlar, zorunlu, ozel):
    """alan -> sütun indeksi. `ozel` {alan: tam başlık} varsa önceliklidir."""
    norm = [normalize(b) for b in basliklar]
    harita = {}
    for alan, adaylar in alanlar.items():
        if alan in ozel:
            hedef = normalize(ozel[alan])
            if hedef in norm:
                harita[alan] = norm.index(hedef)
                continue
        for aday in adaylar:
            if aday in norm:
                harita[alan] = norm.index(aday)
                break
    eksik = [a for a in zorunlu if a not in harita]
    return harita, eksik


def _hata_eksik(dosya, eksik, basliklar, kanal, bolum):
    raise BaglayiciHatasi(
        f"{os.path.basename(dosya)}: zorunlu alan(lar) eşlenemedi: {', '.join(eksik)}. "
        f"Dosyadaki sütunlar: {basliklar}. Çözüm: veri/ithal/{kanal}.eslesme.json içine "
        f'{{"{bolum}": {{"{eksik[0]}": "<sütun adı>"}}}} yaz.')


def _hucre(satir, harita, alan):
    i = harita.get(alan)
    if i is None or i >= len(satir):
        return ""
    v = satir[i]
    return v.strip() if isinstance(v, str) else v


# ---------- sade şemaya çevirme ----------

def siparisleri_oku(kanal):
    yol = dosya_bul(kanal, "siparisler")
    basliklar, satirlar = tablo_oku(yol)
    harita, eksik = sutunlari_eslestir(basliklar, SIPARIS_ALANLARI, SIPARIS_ZORUNLU, eslesme_oku(kanal).get("siparis", {}))
    if not eksik and not (set(harita) & {"sku", "barkod", "urun"}):
        eksik = ["sku"]
    if not eksik and not (set(harita) & {"birim_fiyat", "tutar"}):
        eksik = ["tutar"]
    if eksik:
        _hata_eksik(yol, eksik, basliklar, kanal, "siparis")
    siparisler = {}
    for s in satirlar:
        no = str(_hucre(s, harita, "siparis_no")).strip()
        if not no:
            continue
        adet = int(tr_sayi(_hucre(s, harita, "adet")))
        birim = tr_sayi(_hucre(s, harita, "birim_fiyat"))
        tutar = tr_sayi(_hucre(s, harita, "tutar")) or birim * adet
        durum = str(_hucre(s, harita, "durum")).strip() or None
        komisyon = _hucre(s, harita, "komisyon")
        p = siparisler.setdefault(no, {
            "siparis_no": no, "paket_id": no, "tarih": str(_hucre(s, harita, "tarih")).strip() or None,
            "durum": durum, "brut_tutar": 0.0, "toplam_indirim": 0.0, "odenen_tutar": 0.0,
            "kargo_firmasi": str(_hucre(s, harita, "kargo")).strip() or None, "desi": None, "satirlar": []})
        p["durum"] = p["durum"] or durum
        p["satirlar"].append({
            "sku": str(_hucre(s, harita, "sku")).strip(), "barkod": str(_hucre(s, harita, "barkod")).strip(),
            "urun": str(_hucre(s, harita, "urun")).strip(), "adet": adet, "liste_fiyati": birim, "indirim": 0.0,
            "tutar": tutar, "komisyon_orani": tr_sayi(komisyon) if str(komisyon).strip() else None,
            "durum": durum})
        p["brut_tutar"] += tutar
        p["odenen_tutar"] += tutar
    return list(siparisler.values())


def urunleri_oku(kanal):
    yol = dosya_bul(kanal, "urunler")
    basliklar, satirlar = tablo_oku(yol)
    harita, eksik = sutunlari_eslestir(basliklar, URUN_ALANLARI, URUN_ZORUNLU, eslesme_oku(kanal).get("urun", {}))
    if not eksik and not (set(harita) & {"sku", "barkod"}):
        eksik = ["sku"]
    if eksik:
        _hata_eksik(yol, eksik, basliklar, kanal, "urun")
    sonuc = []
    for s in satirlar:
        sku, barkod = str(_hucre(s, harita, "sku")).strip(), str(_hucre(s, harita, "barkod")).strip()
        if not (sku or barkod):
            continue
        d = normalize(_hucre(s, harita, "durum"))
        sonuc.append({
            "sku": sku, "barkod": barkod, "baslik": str(_hucre(s, harita, "baslik")).strip(),
            "stok": int(tr_sayi(_hucre(s, harita, "stok"))),
            "liste_fiyati": tr_sayi(_hucre(s, harita, "liste_fiyati")),
            "satis_fiyati": tr_sayi(_hucre(s, harita, "satis_fiyati")),
            "onayli": not any(k in d for k in ("red", "onay bekl", "askida", "incelen")),
            "satista": not any(k in d for k in ("pasif", "yayinda degil", "kapali", "satisa kapali", "stokta yok")),
            "arsivli": any(k in d for k in ("arsiv", "silin")),
            "durum": d or None, "kdv_orani": tr_sayi(_hucre(s, harita, "kdv")) or None})
    return sonuc


def iptal_mi(d):
    return isinstance(d, str) and any(k in normalize(d) for k in ("iptal", "cancel"))


def iade_mi(d):
    return isinstance(d, str) and any(k in normalize(d) for k in ("iade", "return", "refund"))


def ozet_uret(siparisler, urunler, katalog=None, simdi=None, kanal=None):
    o = temel.ozet_uret(siparisler, urunler, [], katalog, iptal_mi, iade_mi, simdi)
    o["bekleyen_soru"] = None
    if kanal == "temu":  # rapor para birimi taşımaz; Temu hesapları TL dışı para birimiyle çalışabilir
        o["not"] += (" UYARI: Temu raporunda para birimi sütunu okunmaz; tutarların TL olduğu doğrulanmadı. "
                     "Ciroyu/fiyatı TL diye raporlama, TL marjı hesaplamadan önce kullanıcıdan para birimini sor.")
        o["para_birimi_dogrulanmadi"] = True
    return o


def calistir(kanal, dizin=None, sadece="hepsi", katalog=None):
    if kanal not in KANALLAR:
        raise BaglayiciHatasi(f"bilinmeyen kanal: {kanal} ({', '.join(KANALLAR)})")
    kaynaklar = {"siparis": ("siparisler.json", lambda: siparisleri_oku(kanal)),
                 "urun": ("urunler.json", lambda: urunleri_oku(kanal))}
    yazilan, hatalar = temel.calistir_kaynaklar(
        kaynaklar, sadece, dizin or os.path.join(ortak.VERI_DIZINI, kanal), katalog,
        lambda v, k: ozet_uret(v.get("siparis", []), v.get("urun", []), k, kanal=kanal),
        desteklenmeyen={"soru": "Panel dışa aktarımında soru-cevap yok; panelden kontrol et.",
                        "kaynak": "API değil, elle indirilen rapor: veri dosya tarihi kadar günceldir."})
    if sadece == "hepsi":  # dosya tarihlerini özete ekle (ajan tazeliği buradan anlar)
        d = dizin or os.path.join(ortak.VERI_DIZINI, kanal)
        yol = os.path.join(d, "ozet.json")
        with open(yol, encoding="utf-8") as f:
            ozet = json.load(f)
        tarihler = {}
        for ad in ("siparisler", "urunler"):
            try:
                tarihler[ad] = datetime.fromtimestamp(os.path.getmtime(dosya_bul(kanal, ad)), temel.TR) \
                    .isoformat(timespec="seconds")
            except BaglayiciHatasi:
                tarihler[ad] = None
        ozet["dosya_tarihleri"] = tarihler
        temel.yaz("ozet.json", ozet, d)
    return yazilan, hatalar


def sema_goster(kanal):
    """Yalnız sütun BAŞLIKLARI ve hangi alanın hangi sütuna eşlendiği; hücre değeri basılmaz."""
    sonuc = {}
    for ad, alanlar, zorunlu, bolum in (("siparisler", SIPARIS_ALANLARI, SIPARIS_ZORUNLU, "siparis"),
                                        ("urunler", URUN_ALANLARI, URUN_ZORUNLU, "urun")):
        try:
            basliklar, _ = tablo_oku(dosya_bul(kanal, ad))
            harita, eksik = sutunlari_eslestir(basliklar, alanlar, zorunlu, eslesme_oku(kanal).get(bolum, {}))
            sonuc[ad] = {"sutunlar": basliklar,
                         "eslesen": {a: basliklar[i] for a, i in harita.items()},
                         "eslesmeyen_alanlar": sorted(set(alanlar) - set(harita)),
                         "zorunlu_eksik": eksik}
        except BaglayiciHatasi as e:
            sonuc[ad] = {"hata": str(e)}
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description="Panel dışa aktarımı (CSV/XLSX) içe aktarıcı")
    ap.add_argument("kanal", choices=KANALLAR)
    ap.add_argument("--sadece", choices=("hepsi", "siparis", "urun"), default="hepsi")
    ap.add_argument("--sema", action="store_true", help="yalnız sütun başlıkları ve eşleşme durumu")
    a = ap.parse_args()
    try:
        if a.sema:
            return sema_goster(a.kanal)
        yazilan, hatalar = calistir(a.kanal, sadece=a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"{a.kanal}: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
