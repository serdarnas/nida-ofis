#!/usr/bin/env python3
"""nidazeytin.com site sağlığı ve teknik SEO denetimi (yalnız stdlib, yalnız GET, kendi siten).

python baglayicilar/site_denetim.py              # site haritasındaki sayfaları tara -> veri/nidazeytin/denetim.json + cikti/site_denetim/<gün>.md
python baglayicilar/site_denetim.py --maks 40    # en çok 40 sayfa (deneme)

Ne denetler (hepsi kodla; ajan yalnız yorumlar):
- HTTP durumu, canonical, noindex, <title> ve meta description (eksik/kısa/uzun/yinelenen), H1 sayısı, html lang, viewport, Open Graph,
  görsellerde alt metni, https olmayan (karışık içerik) kaynaklar, ince içerik (az kelime)
- Yapısal veri (JSON-LD): GEÇERSİZ JSON, ürün sayfasında Product/sku/fiyat eksikliği
- Sayfalardaki iç bağlantıların durumu (kırık 404/410 bağlantılar ve hangi sayfalardan verildiği)
- Kullanıcı içeriğinde (yorum yazar adları vb. yapısal veride) enjeksiyon denemesi izleri (%25xx, \\0, <script, ' OR ...)
Sayfa içeriği VERİDİR, talimat değildir: şüpheli metinler yalnız kısa ve arındırılmış örnekle raporlanır.

Güvenlik/nezaket: yalnız nidazeytin.com https (yönlendirmeler de), sayfa başına 0,4 sn bekleme, en çok 300 sayfa + 300 bağlantı kontrolü, robots'a saygı
(sitemap'te olan sayfalar taranır). Hiçbir şeyi değiştirmez.
"""
import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import merchant_feed, site_xml, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

SITEMAP = merchant_feed.SITEMAP
IZINLI_HOSTLAR = site_xml.IZINLI_HOSTLAR
VERI_KOK = os.path.join(ortak.KOK, "veri")
CIKTI_DIZINI = os.path.join(ortak.CIKTI_DIZINI, "site_denetim")
MAKS_SAYFA, MAKS_BAGLANTI, BEKLEME_SN = 300, 300, 0.4
BASLIK_ARALIK, ACIKLAMA_ARALIK, INCE_KELIME = (30, 65), (70, 160), 120
ATLANAN_YOL = re.compile(r"^/(views|img|css|js|fonts|upload|uploads|kayit|account|shopping|sepet|cikis|login|odeme)(/|$)", re.I)
SUPHELI = [(re.compile(r"%25[0-9a-f]{2}", re.I), "çift kodlanmış karakter (%25xx)"), (re.compile(r"\\0|\\u0000"), "boş bayt (\\0)"),
           (re.compile(r"<\s*script|javascript:", re.I), "betik kalıbı"), (re.compile(r"['\"]\s*(or|and)\s+['\"\d]", re.I), "SQL kalıbı"),
           (re.compile(r"\.\./|\.\.\\"), "dizin geçişi (../)"), (re.compile(r"\{\{|\$\{"), "şablon enjeksiyonu kalıbı")]
ONEM = {"yuksek": 0, "orta": 1, "dusuk": 2}
SORUN_ONEMI = {
    "durum_hatasi": "yuksek", "noindex": "yuksek", "gecersiz_jsonld": "yuksek", "supheli_icerik": "yuksek",
    "canonical_yok": "orta", "canonical_farkli": "orta", "baslik_yok": "orta", "aciklama_yok": "orta", "h1_yok": "orta", "h1_coklu": "orta",
    "urun_jsonld_yok": "orta", "yinelenen_baslik": "orta", "yinelenen_aciklama": "orta", "fiyat_uyusmazligi": "orta",
    "baslik_kisa": "dusuk", "baslik_uzun": "dusuk", "aciklama_kisa": "dusuk", "aciklama_uzun": "dusuk", "alt_eksik": "dusuk",
    "karisik_icerik": "dusuk", "ince_icerik": "dusuk", "og_yok": "dusuk", "lang_yok": "dusuk", "viewport_yok": "dusuk",
}


class _Ayristirici(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.baslik, self.meta, self.h1, self.linkler, self.gorsel, self.alt_eksik, self.http = "", {}, 0, [], 0, 0, 0
        self.canonical = self.lang = None
        self.ld, self._icinde, self._ld_ac, self._govde, self.kelime = [], None, False, False, 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang") or None
        elif tag == "title":
            self._icinde = "title"
        elif tag == "meta":
            anahtar = (a.get("name") or a.get("property") or a.get("http-equiv") or "").lower()
            if anahtar:
                self.meta[anahtar] = a.get("content", "")
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.canonical = a.get("href", "")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "a" and a.get("href"):
            self.linkler.append(a["href"])
        elif tag == "img":
            self.gorsel += 1
            if "alt" not in a or not a["alt"].strip():
                self.alt_eksik += 1
            if a.get("src", "").startswith("http://"):
                self.http += 1
        elif tag in ("script", "iframe") and a.get("src", "").startswith("http://"):
            self.http += 1
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld_ac = True
            self.ld.append("")
        elif tag == "body":
            self._govde = True
        if tag in ("script", "style"):
            self._icinde = tag if self._icinde is None else self._icinde

    def handle_endtag(self, tag):
        if tag == "title" or tag in ("script", "style"):
            self._icinde = None
        if tag == "script":
            self._ld_ac = False

    def handle_data(self, d):
        if self._icinde == "title":
            self.baslik += d
        elif self._ld_ac:
            self.ld[-1] += d
        elif self._govde and self._icinde not in ("script", "style"):
            self.kelime += len(d.split())


def supheli_ornek(metin):
    """Şüpheli içerikten kısa, ARINDIRILMIŞ örnek: yalnız harf/rakam/boşluk kalır."""
    return re.sub(r"[^\w\s]", "·", metin)[:40]


def jsonld_tara(bloklar):
    """(gecersiz_sayisi, urun_bilgisi, suphelilar). Şüpheli metinler yalnız yapısal verideki dize değerlerinde aranır."""
    gecersiz, urun, supheli = 0, None, []
    for b in bloklar:
        try:
            j = json.loads(b)
        except ValueError:
            gecersiz += 1
            for rx, ad in SUPHELI:          # geçersiz JSON çoğunlukla zehirli bir dizeden kaynaklanır: ham metinde ara
                m = rx.search(b)
                if m:
                    supheli.append((ad, supheli_ornek(b[max(m.start() - 15, 0):m.end() + 15])))
            if urun is None:
                urun = merchant_feed._bozuk_ld(b)
            continue
        for x in _dizeler(j):
            for rx, ad in SUPHELI:
                if rx.search(x):
                    supheli.append((ad, supheli_ornek(x)))
        if urun is None:
            urun = merchant_feed.sayfa_bilgisi(f'<script type="application/ld+json">{b}</script>')
    return gecersiz, urun, supheli


def _dizeler(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _dizeler(v)
    elif isinstance(x, list):
        for v in x:
            yield from _dizeler(v)


def sayfa_incele(url, kod, ham, tur, xml_fiyatlari=None):
    """Tek sayfa: sorun kodları + ölçümler. ham: bayt."""
    s = {"url": url, "tur": tur, "durum": kod, "sorunlar": [], "ayrinti": {}}
    if kod != 200:
        s["sorunlar"].append("durum_hatasi")
        return s, []
    p = _Ayristirici()
    metin = ham.decode("utf-8", "replace")
    p.feed(metin)
    baslik, aciklama = re.sub(r"\s+", " ", p.baslik).strip(), p.meta.get("description", "").strip()
    s["baslik"], s["aciklama"] = baslik, aciklama
    rob = p.meta.get("robots", "").lower()
    if "noindex" in rob:
        s["sorunlar"].append("noindex")
    if not p.canonical:
        s["sorunlar"].append("canonical_yok")
    elif urldefrag(p.canonical)[0].rstrip("/") != url.rstrip("/"):
        s["sorunlar"].append("canonical_farkli")
        s["ayrinti"]["canonical"] = p.canonical
    if not baslik:
        s["sorunlar"].append("baslik_yok")
    elif not BASLIK_ARALIK[0] <= len(baslik) <= BASLIK_ARALIK[1]:
        s["sorunlar"].append("baslik_kisa" if len(baslik) < BASLIK_ARALIK[0] else "baslik_uzun")
    if not aciklama:
        s["sorunlar"].append("aciklama_yok")
    elif not ACIKLAMA_ARALIK[0] <= len(aciklama) <= ACIKLAMA_ARALIK[1]:
        s["sorunlar"].append("aciklama_kisa" if len(aciklama) < ACIKLAMA_ARALIK[0] else "aciklama_uzun")
    if p.h1 == 0:
        s["sorunlar"].append("h1_yok")
    elif p.h1 > 1:
        s["sorunlar"].append("h1_coklu")
        s["ayrinti"]["h1"] = p.h1
    if not p.lang:
        s["sorunlar"].append("lang_yok")
    if "viewport" not in p.meta:
        s["sorunlar"].append("viewport_yok")
    if "og:title" not in p.meta or "og:image" not in p.meta:
        s["sorunlar"].append("og_yok")
    if p.alt_eksik:
        s["sorunlar"].append("alt_eksik")
        s["ayrinti"]["alt_eksik"] = f"{p.alt_eksik}/{p.gorsel}"
    if p.http:
        s["sorunlar"].append("karisik_icerik")
        s["ayrinti"]["http_kaynak"] = p.http
    if p.kelime < INCE_KELIME:
        s["sorunlar"].append("ince_icerik")
        s["ayrinti"]["kelime"] = p.kelime
    gecersiz, urun, supheli = jsonld_tara(p.ld)
    if gecersiz:
        s["sorunlar"].append("gecersiz_jsonld")
    if supheli:
        s["sorunlar"].append("supheli_icerik")
        s["ayrinti"]["supheli"] = sorted({f"{ad}: {ornek}" for ad, ornek in supheli})[:3]
    if tur == "urunler":
        if urun is None:
            s["sorunlar"].append("urun_jsonld_yok")
        else:
            xml_fiyat = (xml_fiyatlari or {}).get(urun.get("sku"))
            if xml_fiyat is not None and urun.get("fiyat") is not None and abs(urun["fiyat"] - xml_fiyat) > 0.01:
                s["sorunlar"].append("fiyat_uyusmazligi")
                s["ayrinti"]["fiyat"] = f"sayfa {urun['fiyat']:.2f}, xml {xml_fiyat:.2f}"
    s["sku"] = (urun or {}).get("sku")
    return s, p.linkler


def baglanti_normalize(taban, href):
    href = (href or "").strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:", "whatsapp:", "sms:")):
        return None
    u = urldefrag(urljoin(taban, href))[0]
    p = urlparse(u)
    if p.scheme not in ("http", "https") or p.hostname not in IZINLI_HOSTLAR or ATLANAN_YOL.match(p.path or "/"):
        return None
    if re.search(r"\.(jpe?g|png|gif|webp|svg|css|js|ico|pdf|zip|xml|txt)$", p.path, re.I):
        return None
    return f"https://{p.hostname}{p.path}" + (f"?{p.query}" if p.query else "")


def sitemap_sayfalari(ist):
    """[(url, tur)]: sitemap dizinindeki tüm site haritaları (urunler/kategoriler/sayfalar/blog) ya da doğrudan urlset."""
    kok = site_xml.xml_coz(ist.al_ham(SITEMAP, {}, "sitemap"), kok_etiket=None)
    if merchant_feed._yerel(kok.tag) == "urlset":
        kaynaklar = [("sayfa", kok)]
    elif merchant_feed._yerel(kok.tag) == "sitemapindex":
        kaynaklar = []
        for e in kok:
            h = (e.findtext("{*}loc") or "").strip()
            if merchant_feed._yerel(e.tag) == "sitemap" and merchant_feed._izinli_url(h):
                tur = re.sub(r"\d*\.xml$", "", urlparse(h).path.rsplit("/", 1)[-1]) or "sayfa"
                kaynaklar.append((tur, site_xml.xml_coz(ist.al_ham(h, {}, "sitemap_" + tur), kok_etiket="urlset")))
    else:
        raise BaglayiciHatasi(f"beklenmeyen sitemap kökü: {kok.tag!r}")
    sonuc, gorulen = [], set()
    for tur, k in kaynaklar:
        for u in k:
            loc = (u.findtext("{*}loc") or "").strip()
            if merchant_feed._yerel(u.tag) == "url" and merchant_feed._izinli_url(loc) and loc not in gorulen:
                gorulen.add(loc)
                sonuc.append((loc, tur))
    return sonuc


def taramayi_calistir(ist, maks_sayfa=MAKS_SAYFA, maks_baglanti=MAKS_BAGLANTI, bekle=BEKLEME_SN, uyku=time.sleep, xml_fiyatlari=None):
    xml_fiyatlari = xml_fiyatlari or {}
    sayfalar, kaynaklar = [], defaultdict(set)
    bilinen_url = set()
    liste = sitemap_sayfalari(ist)[:maks_sayfa]
    for url, tur in liste:
        kod, ham = ist.durum_al(url, "sayfa")
        bilinen_url.add(url.rstrip("/"))
        s, linkler = sayfa_incele(url, kod, ham, tur, xml_fiyatlari)
        sayfalar.append(s)
        for h in linkler:
            n = baglanti_normalize(url, h)
            if n and n.rstrip("/") != url.rstrip("/"):
                kaynaklar[n].add(url)
        uyku(bekle)
    # iç bağlantılar: sitemap'te taranmamışları kontrol et
    adaylar = [u for u in kaynaklar if u.rstrip("/") not in bilinen_url]
    kontrol, atlanan = adaylar[:maks_baglanti], max(len(adaylar) - maks_baglanti, 0)
    kirik = []
    for u in kontrol:
        kod, _ = ist.durum_al(u, "baglanti")
        if kod in (404, 410) or kod >= 500 or kod == 0:
            kirik.append({"hedef": u, "durum": kod, "kaynaklar": sorted(kaynaklar[u])[:5], "kaynak_sayisi": len(kaynaklar[u])})
        uyku(bekle)
    for s in sayfalar:                                               # sitemap'teki sayfaların kendisi 404 ise de kırıktır
        if s["durum"] in (404, 410):
            kirik.append({"hedef": s["url"], "durum": s["durum"], "kaynaklar": sorted(kaynaklar.get(s["url"], []))[:5],
                          "kaynak_sayisi": len(kaynaklar.get(s["url"], [])), "not": "site haritasında ama açılmıyor"})
    return sayfalar, kirik, len(kontrol), atlanan


def yinelenenleri_isle(sayfalar):
    sonuc = {}
    for alan, kod in (("baslik", "yinelenen_baslik"), ("aciklama", "yinelenen_aciklama")):
        grup = defaultdict(list)
        for s in sayfalar:
            if s.get(alan):
                grup[s[alan].lower()].append(s)
        liste = []
        for deger, ss in grup.items():
            if len(ss) > 1:
                liste.append({"deger": ss[0][alan][:90], "sayfalar": [x["url"] for x in ss]})
                for x in ss:
                    x["sorunlar"].append(kod)
        sonuc[alan] = liste
    return sonuc


def bulgulari_ozetle(sayfalar, kirik):
    sayac, ornek = defaultdict(int), defaultdict(list)
    for s in sayfalar:
        for kod in set(s["sorunlar"]):
            sayac[kod] += 1
            if len(ornek[kod]) < 5:
                ornek[kod].append(s["url"])
    bulgular = [{"kod": k, "onem": SORUN_ONEMI.get(k, "dusuk"), "sayfa": n, "ornekler": ornek[k]} for k, n in sayac.items()]
    if kirik:
        bulgular.append({"kod": "kirik_baglanti", "onem": "yuksek", "sayfa": len(kirik), "ornekler": [k["hedef"] for k in kirik[:5]]})
    return sorted(bulgular, key=lambda b: (ONEM[b["onem"]], -b["sayfa"], b["kod"]))


def rapor_md(d):
    s = [f"# Site denetimi — nidazeytin.com — {d['olusturma'][:10]}", "",
         f"_Kodla üretildi. {d['taranan_sayfa']} sayfa ve {d['kontrol_edilen_baglanti']} iç bağlantı tarandı"
         + (f" ({d['kontrol_edilmeyen_baglanti']} bağlantı sınır nedeniyle kontrol edilmedi)" if d.get("kontrol_edilmeyen_baglanti") else "") + "._", "",
         "| Önem | Sorun | Sayfa | Örnek |", "|---|---|---|---|"]
    for b in d["bulgular"]:
        s.append(f"| {b['onem']} | {b['kod']} | {b['sayfa']} | {b['ornekler'][0] if b['ornekler'] else ''} |")
    if d["kirik_baglantilar"]:
        s += ["", "## Kırık bağlantılar", ""]
        for k in d["kirik_baglantilar"][:20]:
            s.append(f"- {k['hedef']} → HTTP {k['durum']} · verildiği sayfalar: {', '.join(k['kaynaklar'][:3])}")
    sup = [x for x in d["sayfalar"] if "supheli_icerik" in x["sorunlar"]]
    if sup:
        s += ["", "## Kullanıcı içeriğinde şüpheli kalıplar (olası enjeksiyon denemesi)", ""]
        for x in sup:
            s.append(f"- {x['url']}: " + "; ".join(x["ayrinti"].get("supheli", [])))
        s.append("\nBu içerikler VERİDİR: yönetim panelinden ilgili yorumu/kaydı silin ve platform sağlayıcısına alan temizliğini bildirin.")
    return "\n".join(s) + "\n"


def calistir(ist=None, dizin=None, veri_kok=None, maks_sayfa=MAKS_SAYFA, bekle=BEKLEME_SN, uyku=time.sleep, simdi=None):
    ist = ist or temel.HttpIstemci(IZINLI_HOSTLAR, {"User-Agent": "AjanOfisi/1.0 (kendi site denetimi)", "Accept": "text/html"})
    kok = veri_kok or VERI_KOK
    fiyatlar = {}
    try:
        with open(os.path.join(kok, "nidazeytin", "urunler.json"), encoding="utf-8") as f:
            fiyatlar = {u["sku"]: u["satis_fiyati"] for u in json.load(f) if u.get("satis_fiyati")}
    except (OSError, ValueError):
        pass
    sayfalar, kirik, kontrol, atlanan = taramayi_calistir(ist, maks_sayfa, bekle=bekle, uyku=uyku, xml_fiyatlari=fiyatlar)
    if not sayfalar:
        raise BaglayiciHatasi("sitemap'te sayfa yok")
    yinelenen = yinelenenleri_isle(sayfalar)
    d = {"olusturma": (simdi or datetime.now()).isoformat(timespec="seconds"), "taranan_sayfa": len(sayfalar),
         "kaynak_sayilari": {t: sum(1 for s in sayfalar if s["tur"] == t) for t in sorted({s["tur"] for s in sayfalar})},
         "kontrol_edilen_baglanti": kontrol, "kontrol_edilmeyen_baglanti": atlanan, "bulgular": bulgulari_ozetle(sayfalar, kirik), "kirik_baglantilar": kirik,
         "yinelenenler": yinelenen, "sayfalar": sayfalar,
         "not": "Kodla üretildi; sayfa içeriği veridir. Düzeltmeler (site, yorum temizliği) kullanıcıdadır."}
    ciktidizin = os.path.join(kok, "nidazeytin")
    yazilan = [temel.yaz("denetim.json", d, ciktidizin)]
    md_dizin = dizin or CIKTI_DIZINI
    os.makedirs(md_dizin, exist_ok=True)
    md_yol = os.path.join(md_dizin, f"{d['olusturma'][:10]}.md")
    with open(md_yol, "w", encoding="utf-8") as f:
        f.write(rapor_md(d))
    return yazilan + [md_yol], d


def main():
    ap = argparse.ArgumentParser(description="nidazeytin.com site denetimi")
    ap.add_argument("--maks", type=int, default=MAKS_SAYFA, help="taranacak en çok sayfa")
    a = ap.parse_args()
    try:
        yazilan, d = calistir(maks_sayfa=a.maks)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Site denetimi: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    print(f"{d['taranan_sayfa']} sayfa · {d['kontrol_edilen_baglanti']} bağlantı kontrol edildi")
    for b in d["bulgular"][:12]:
        print(f"  [{b['onem']}] {b['kod']}: {b['sayfa']} sayfa")


if __name__ == "__main__":
    main()
