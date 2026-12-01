#!/usr/bin/env python3
"""Site denetimi bulgularından KODLA SEO düzeltme çalışma sayfası: yinelenen başlık/açıklama, uzun başlık/açıklama, H1 eksikliği.

python baglayicilar/seo_onerileri.py        # önce site_xml.py ve site_denetim.py çalışmış olmalı -> cikti/seo/seo_onerileri.csv + .md

Bu bir TASLAK çalışma sayfasıdır: siteye hiçbir şey yazmaz. Önerileri Softtr yönetim panelinde ürün adı/SEO alanlarına sen uygularsın.
Kurallar (kural tabanlı; metin uydurmaz, yalnız mevcut ürün verisini düzenler):
- Yinelenen başlık/açıklamanın nedeni çoğu zaman ürün adında/kısa tanımda ayırt edici bilginin (kalibre vb.) EKSİK olmasıdır. Eksik bilgi sayfa adresinden
  ve SKU'dan okunur (`...-m-261-290` -> "Kalibre M / 261-290") ve ürün adına/kısa tanıma eklenir; adreste/SKU'da yoksa satır "ayırt edici bilgi bulunamadı" notuyla işaretlenir.
- SEO başlığı bütçesi: platform her başlığa " | Nida Zeytin - Nida" soneki ekliyorsa ürün adı için yer kalmaz; öneri soneksiz ~46 karaktere (toplam ≤ 60) yaklaşır:
  " - ..." kuyruğu atılır, "(Kalibre X / a-b)" -> "(X a-b)", "Kova" sözcüğü düşer. Hâlâ uzunsa uzun bırakılır ve işaretlenir (kısaltma anlam bozabilir).
- Açıklama ≤ 155 karakter, cümle/sözcük sınırında kesilir.
- H1 eksik sayfalar için öneri: sayfa başlığından sonek atılmış hali.
"""
import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

VERI_KOK = os.path.join(ortak.KOK, "veri")
CIKTI_DIZINI = os.path.join(ortak.CIKTI_DIZINI, "seo")
MARKA_SONEK = " | Nida Zeytin"
BASLIK_ESIK, ACIKLAMA_MAKS = 60, 155
KALIBRE_URL = re.compile(r"-(2xs|xs|s|m|l|xl|2xl|3xl|xxl)-(\d{2,3})-(\d{2,3})$", re.I)
KALIBRE_SKU = re.compile(r"(\d{2,3})-(\d{2,3})$")
KALIBRE_METIN = re.compile(r"\(?\s*Kalibre\s+([A-Za-z0-9]+)\s*/\s*(\d{2,3}-\d{2,3})\s*\)?", re.I)
RENKLER = ("pembe", "yeşil", "siyah", "kırmızı", "mor")
SORUNLAR = {"yinelenen_baslik", "yinelenen_aciklama", "baslik_uzun", "aciklama_uzun", "aciklama_kisa", "h1_yok"}
SUTUNLAR = ["tur", "url", "sorunlar", "mevcut_baslik", "onerilen_urun_adi", "mevcut_aciklama", "onerilen_aciklama", "onerilen_h1", "not"]


def kalibre_bul(url, sku):
    """(boy, aralik) ya da (None, aralik) / None. Adres sonunda `-m-261-290`, yoksa SKU sonunda `261-290`."""
    yol = urlparse(url).path.rstrip("/")
    m = KALIBRE_URL.search(yol)
    if m:
        return m.group(1).upper(), f"{m.group(2)}-{m.group(3)}"
    m = KALIBRE_SKU.search(sku or "")
    if m:
        return None, f"{m.group(1)}-{m.group(2)}"
    return None


def _kucuk(t):
    return (t or "").replace("İ", "i").replace("I", "ı").lower()


def renk_celiskisi(baslik, aciklama):
    """Ürün adındaki tür/renk ile açıklamadaki farklıysa (ör. ad 'Pembe', açıklama 'yeşil çizik zeytin') o sözcüğü döndürür; yoksa None."""
    b, a = _kucuk(baslik), _kucuk(aciklama)
    adtaki = [r for r in RENKLER if r in b]
    if len(adtaki) != 1:
        return None
    digerleri = [r for r in RENKLER if r != adtaki[0] and r in a]
    return digerleri[0] if digerleri and adtaki[0] not in a else None


def kalibre_etiketi(k):
    boy, aralik = k
    return f"Kalibre {boy} / {aralik}" if boy else f"Kalibre {aralik}"


def kalibre_var_mi(metin):
    return bool(KALIBRE_METIN.search(metin or ""))


def ayirt_edici_ekle(metin, k):
    """Metinde kalibre yoksa uygun yere '(Kalibre X / a-b)' ekler: '... 10 Kg Kova' / '... 10 Kg Kova.' sonuna ya da ilk cümlenin sonuna."""
    if not metin or kalibre_var_mi(metin):
        return metin
    etiket = f"({kalibre_etiketi(k)})"
    m = re.search(r"(\d+\s*(?:kg|lt|litre|l|ml|gr|g)\b(?:\s+\w+)?)(?=[.,]|\s*-|$)", metin, re.I)   # ölçü + isteğe bağlı kap sözcüğü
    if m:
        return metin[:m.end()] + " " + etiket + metin[m.end():]
    return metin.rstrip(" .") + " " + etiket


def baslik_kisalt(ad, butce=BASLIK_ESIK - len(MARKA_SONEK)):
    """Soneksiz ürün adını bütçeye yaklaştırır; (ad, kisaldi_mi, yeterli_mi)."""
    k = re.split(r"\s+-\s+", ad.strip())[0]
    adimlar = (lambda s: re.sub(r"\(\s*Kalibre\s+([A-Za-z0-9]+)\s*/\s*(\d{2,3}-\d{2,3})\s*\)", r"(\1 \2)", s, flags=re.I),
               lambda s: re.sub(r"\s+Kova\b", "", s))
    for f in adimlar:
        if len(k) <= butce:
            break
        k = f(k)
    return k, k != ad.strip(), len(k) <= butce


def metin_kes(metin, maks=ACIKLAMA_MAKS):
    t = re.sub(r"\s+", " ", metin).strip()
    if len(t) <= maks:
        return t
    kes = t[:maks]
    cumle = max(kes.rfind(". "), kes.rfind("! "), kes.rfind("? "))
    if cumle >= int(maks * 0.6):
        return kes[:cumle + 1]
    return kes.rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def h1_onerisi(baslik):
    return re.sub(r"\s*[|\-–]\s*(Nida Zeytin\s*-?\s*Nida?|Nida)\s*$", "", baslik or "").strip()


def satir_uret(s, urun, yinelenen_baslik, yinelenen_aciklama):
    """Bir sayfa için çalışma sayfası satırı (öneri gerekmiyorsa None)."""
    sorunlar = [x for x in s["sorunlar"] if x in SORUNLAR]
    if not sorunlar:
        return None
    satir = {"tur": s["tur"], "url": s["url"], "sorunlar": ", ".join(sorunlar), "mevcut_baslik": s.get("baslik", ""),
             "mevcut_aciklama": s.get("aciklama", ""), "onerilen_urun_adi": "", "onerilen_aciklama": "", "onerilen_h1": "", "not": ""}
    notlar = []
    if "h1_yok" in sorunlar:
        satir["onerilen_h1"] = h1_onerisi(s.get("baslik", ""))
    if s["tur"] == "urunler" and urun:
        ad, kisa = urun["baslik"], urun.get("kisa_tanim") or ""
        kal = kalibre_bul(s["url"], s.get("sku") or urun["sku"])
        if (s["url"] in yinelenen_baslik or "baslik_uzun" in sorunlar) or (s["url"] in yinelenen_aciklama):
            yeni_ad = ad
            if s["url"] in yinelenen_baslik and kal and not kalibre_var_mi(ad):
                yeni_ad = ayirt_edici_ekle(ad, kal)
                notlar.append(f"ürün adında kalibre eksikti: adresten/SKU'dan '{kalibre_etiketi(kal)}' eklendi (ürün verisini de düzelt)")
            elif s["url"] in yinelenen_baslik and not kal and not kalibre_var_mi(ad):
                notlar.append("yinelenen başlık: ayırt edici bilgi bulunamadı (adreste/SKU'da kalibre yok); ürün adına elle ekle")
            kisa_ad, kisaldi, yeterli = baslik_kisalt(yeni_ad)
            satir["onerilen_urun_adi"] = kisa_ad
            if kisaldi:
                notlar.append("ad SEO bütçesine kısaltıldı")
            if not yeterli:
                notlar.append(f"hâlâ {len(kisa_ad) + len(MARKA_SONEK)} karakter (> {BASLIK_ESIK}): kısaltma anlamı bozabilir, elle karar ver")
        if "yinelenen_aciklama" in sorunlar or "aciklama_uzun" in sorunlar or "aciklama_kisa" in sorunlar:
            temel_metin = kisa or (urun.get("aciklama_metni") or "")
            celiski = renk_celiskisi(ad, temel_metin)
            if celiski:      # içerik hatası: tahminle düzeltme yok, öneri boş bırakılır
                notlar.append(f"İÇERİK ÇELİŞKİSİ: ürün adı '{ad[:40]}…' ama açıklama '{celiski}' diyor (kopyala-yapıştır hatası olabilir): açıklamayı elle yaz")
            else:
                if kal and not kalibre_var_mi(temel_metin) and (s["url"] in yinelenen_aciklama):
                    temel_metin = ayirt_edici_ekle(temel_metin, kal)
                    notlar.append("açıklamaya kalibre eklendi")
                satir["onerilen_aciklama"] = metin_kes(temel_metin)
                if not temel_metin:
                    notlar.append("kısa tanım ve açıklama boş: açıklama elle yazılmalı")
    elif "aciklama_uzun" in sorunlar:
        satir["onerilen_aciklama"] = metin_kes(s.get("aciklama", ""))
        notlar.append("kesilmiş açıklama: anlamı kontrol et")
    satir["not"] = "; ".join(notlar)
    return satir


def tekillik_kontrolu(satirlar):
    """Önerilen ürün adları/açıklamalar kendi aralarında hâlâ aynıysa uyar."""
    for alan in ("onerilen_urun_adi", "onerilen_aciklama"):
        grup = defaultdict(list)
        for s in satirlar:
            if s[alan]:
                grup[s[alan].lower()].append(s)
        for ss in grup.values():
            if len(ss) > 1:
                for s in ss:
                    s["not"] = (s["not"] + "; " if s["not"] else "") + f"UYARI: öneri hâlâ {len(ss)} sayfada aynı ({alan})"


def sablon_soneki(sayfalar, en_az=20):
    """Çoğu sayfa başlığında yinelenen sonek (ör. ' | Nida Zeytin - Nida'): (sonek, sayfa_sayisi) ya da None."""
    sayac = defaultdict(int)
    for s in sayfalar:
        b = s.get("baslik") or ""
        if " | " in b:
            sayac[" | " + b.rsplit(" | ", 1)[-1]] += 1
    if not sayac:
        return None
    sonek, n = max(sayac.items(), key=lambda x: x[1])
    return (sonek, n) if n >= en_az else None


def rapor_md(satirlar, d):
    sayac = defaultdict(int)
    for s in satirlar:
        for k in s["sorunlar"].split(", "):
            sayac[k] += 1
    m = [f"# SEO düzeltme çalışma sayfası — {d.get('olusturma', '')[:10]}", "",
         "_Kodla üretilen TASLAKTIR: siteye bir şey yazılmaz; Softtr panelinde sen uygularsın. Denetim sonuçlarına ve ürün XML'ine dayanır._", "",
         f"- Satır: **{len(satirlar)}** · " + " · ".join(f"{k}: {v}" for k, v in sorted(sayac.items())), ""]
    sk = sablon_soneki(d.get("sayfalar", []))
    if sk:
        m += [f"- **Şablon sonekü:** {sk[1]} sayfanın başlığı `{sk[0]}` ({len(sk[0])} karakter) ile bitiyor. Marka adı iki kez geçiyorsa şablonda kısaltmak "
              "(ör. yalnız ` | Nida Zeytin`) çok sayıda 'başlık uzun' bulgusunu tek hamlede azaltır.", ""]
    cel = [x for x in satirlar if "İÇERİK ÇELİŞKİSİ" in x["not"]]
    if cel:
        m += [f"- **İçerik çelişkisi:** {len(cel)} ürün sayfasında açıklama ürün adındaki türle (ör. Pembe) çelişiyor; bu muhtemelen kopyala-yapıştır hatasıdır, "
              "öneri üretilmedi: " + ", ".join(urlparse(x["url"]).path for x in cel[:6]) + ("…" if len(cel) > 6 else ""), ""]
    m += [
         "| Sayfa | Sorun | Önerilen ürün adı / H1 | Not |", "|---|---|---|---|"]
    for s in satirlar[:40]:
        yol = urlparse(s["url"]).path
        m.append(f"| {yol} | {s['sorunlar']} | {s['onerilen_urun_adi'] or s['onerilen_h1']} | {s['not']} |")
    if len(satirlar) > 40:
        m.append(f"| … | | | (+{len(satirlar) - 40} satır: CSV'ye bak) |")
    return "\n".join(m) + "\n"


def calistir(veri_kok=None, dizin=None):
    kok = veri_kok or VERI_KOK
    try:
        with open(os.path.join(kok, "nidazeytin", "denetim.json"), encoding="utf-8") as f:
            d = json.load(f)
        with open(os.path.join(kok, "nidazeytin", "urunler.json"), encoding="utf-8") as f:
            urunler = {u["sku"]: u for u in json.load(f)}
    except (OSError, ValueError) as e:
        raise BaglayiciHatasi("veri/nidazeytin/denetim.json ya da urunler.json yok: önce site_xml.py ve site_denetim.py çalıştır") from e
    yb = {u for g in d["yinelenenler"]["baslik"] for u in g["sayfalar"]}
    ya = {u for g in d["yinelenenler"]["aciklama"] for u in g["sayfalar"]}
    satirlar = []
    for s in d["sayfalar"]:
        satir = satir_uret(s, urunler.get(s.get("sku")), yb, ya)
        if satir:
            satirlar.append(satir)
    tekillik_kontrolu(satirlar)
    dizin = dizin or CIKTI_DIZINI
    os.makedirs(dizin, exist_ok=True)
    csv_yol, md_yol = os.path.join(dizin, "seo_onerileri.csv"), os.path.join(dizin, "seo_onerileri.md")
    with open(csv_yol, "w", encoding="utf-8-sig", newline="") as f:          # BOM: Excel'de Türkçe karakterler doğru açılsın
        w = csv.DictWriter(f, fieldnames=SUTUNLAR)
        w.writeheader()
        w.writerows(satirlar)
    with open(md_yol, "w", encoding="utf-8") as f:
        f.write(rapor_md(satirlar, d))
    return [csv_yol, md_yol], satirlar


def main():
    argparse.ArgumentParser(description="SEO düzeltme çalışma sayfası (taslak)").parse_args()
    try:
        yazilan, satirlar = calistir()
    except BaglayiciHatasi as e:
        raise SystemExit(f"SEO önerileri: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    print(f"{len(satirlar)} satır · öneri üretilen ürün adı: {sum(1 for s in satirlar if s['onerilen_urun_adi'])} · "
          f"açıklama: {sum(1 for s in satirlar if s['onerilen_aciklama'])} · H1: {sum(1 for s in satirlar if s['onerilen_h1'])}")


if __name__ == "__main__":
    main()
