"""Google Merchant besleme üreticisi testleri (ağ yok, sahte istemci, geçici dizin).

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import merchant_feed as m, temel  # noqa: E402

H = "https://www.nidazeytin.com"
INDEKS = f"""<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>{H}/urunler1.xml</loc><lastmod>2026-11-30</lastmod></sitemap>
<sitemap><loc>{H}/kategoriler.xml</loc></sitemap>
<sitemap><loc>https://evil.example.com/urunler9.xml</loc></sitemap></sitemapindex>""".encode()
URUNLER = f"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>{H}/sele-1kg</loc><lastmod>2026-11-03</lastmod></url>
<url><loc>{H}/yag-5l</loc><lastmod>2026-11-04</lastmod></url>
<url><loc>{H}/sabun</loc><lastmod>2026-11-05</lastmod></url>
<url><loc>http://www.nidazeytin.com/http-sayfa</loc></url>
<url><loc>https://evil.example.com/x</loc></url></urlset>""".encode()


def sayfa(sku, fiyat="180.00", uygunluk="InStock", gizle=False):
    ld = {"@context": "https://schema.org", "@type": "Product", "name": "x", "sku": sku,
          "offers": {"@type": "Offer", "price": fiyat, "priceCurrency": "TRY", "availability": f"https://schema.org/{uygunluk}"}}
    return (f'<html><script type="application/ld+json">{{bozuk</script>' if gizle else "<html>") + \
        f'<script type="application/ld+json">{json.dumps(ld)}</script></html>'


class Sahte:
    def __init__(self, sayfalar=None, hata_url=None):
        self.cagrilar, self.hata_url = [], hata_url
        self.d = {f"{H}/sitemap.xml": INDEKS, f"{H}/urunler1.xml": URUNLER,
                  f"{H}/sele-1kg": sayfa("sele1kg"), f"{H}/yag-5l": sayfa("Yağ 5 L/özel", "1561.70"), f"{H}/sabun": sayfa("sabun1", "55.00", "OutOfStock")}
        self.d.update(sayfalar or {})

    def al_ham(self, url, sorgu, etiket):
        self.cagrilar.append(url)
        if url == self.hata_url:
            raise temel.BaglayiciHatasi("sayfa isteği başarısız (HTTP 500)")
        v = self.d[url]
        return v if isinstance(v, bytes) else v.encode("utf-8")


def urun(sku, **ek):
    u = {"sku": sku, "barkod": "4006381333931", "baslik": "Kuru Sele Siyah Zeytin 1 kg", "kisa_tanim": "Kısa tanım", "aciklama_metni": "Uzun açıklama metni.",
         "kategori": "ZEYTİN > Siyah Zeytin", "marka": "Nida Zeytin", "liste_fiyati": 200.0, "satis_fiyati": 200.0, "stok": 10, "arsivli": False,
         "gorsel": "http://www.nidazeytin.com/img/a.jpg", "gorseller": ["http://www.nidazeytin.com/img/a.jpg", "http://www.nidazeytin.com/img/b.jpg"],
         "varyantlar": []}
    u.update(ek)
    return u


def bilgi(url=f"{H}/sele-1kg", uygunluk="InStock", fiyat=200.0):
    return {"url": url, "lastmod": "x", "sayfa": {"sku": "s", "fiyat": fiyat, "para": "TRY", "uygunluk": uygunluk}}


A = m.VARSAYILAN


class AlanTesti(unittest.TestCase):
    def test_sayfa_bilgisi(self):
        b = m.sayfa_bilgisi(sayfa("K1", "1,561.70"))
        self.assertEqual((b["sku"], b["fiyat"], b["para"], b["uygunluk"]), ("K1", 1561.70, "TRY", "InStock"))
        self.assertEqual(m.sayfa_bilgisi(sayfa("K2", gizle=True))["sku"], "K2")                 # bozuk blok atlanır
        graf = {"@graph": [{"@type": "BreadcrumbList"}, {"@type": "Product", "sku": "G1", "offers": [{"price": "5", "priceCurrency": "TRY"}]}]}
        self.assertEqual(m.sayfa_bilgisi(f'<script type="application/ld+json">{json.dumps(graf)}</script>')["sku"], "G1")
        self.assertIsNone(m.sayfa_bilgisi('<script type="application/ld+json">{"@type": "Product"}</script>'))   # sku yok
        self.assertIsNone(m.sayfa_bilgisi("<html></html>"))

    def test_bozuk_json_ld_yedegi(self):
        bozuk = ('<script type="application/ld+json">{"@type": "Product", "sku": "B1", "offers": {"price": "55.00", '
                 '"priceCurrency": "TRY", "availability": "https://schema.org/InStock"}, "review": {"name": "1\0%2527"}}</script>')
        b = m.sayfa_bilgisi(bozuk)
        self.assertEqual((b["sku"], b["fiyat"], b["para"], b["uygunluk"], b["bozuk_json"]), ("B1", 55.0, "TRY", "InStock", True))
        self.assertIsNone(m.sayfa_bilgisi('<script type="application/ld+json">{"@type": "Product", "name": "x" \q}</script>'))  # sku yok
        g, u = m.besleme_ogesi(urun("B1"), {"url": f"{H}/b", "lastmod": "", "sayfa": b}, A)
        self.assertTrue(any("GEÇERSİZ JSON" in x for x in u))

    def test_gtin(self):
        self.assertTrue(m.gtin_gecerli("4006381333931"))
        self.assertTrue(m.gtin_gecerli("8683628230008"))
        for kotu in ("4006381333932", "123", "abcdefghijklm", "", None, "40063813339311"):
            self.assertFalse(m.gtin_gecerli(kotu), str(kotu))

    def test_id_kararli_ve_gecerli(self):
        self.assertEqual(m.urun_id("edremitselejumbo"), "edremitselejumbo")
        k = "Edremit Yeşil Cizik Zeytin 10 kg kova kalibre 230-260"
        i1, i2 = m.urun_id(k), m.urun_id(k.replace("230", "231"))
        self.assertEqual(i1, m.urun_id(k))
        self.assertNotEqual(i1, i2)
        for i in (i1, i2, m.urun_id("özel şey"), m.urun_id("x" * 80)):
            self.assertRegex(i, r"^[A-Za-z0-9_\-.]{1,50}$")

    def test_baslik_ve_metin(self):
        b = m.baslik_kirp("Natürel Sızma Zeytinyağı " * 12)
        self.assertLessEqual(len(b), 150)
        self.assertFalse(b.endswith(" "))
        self.assertEqual(m.duz_metin("<p>Edremit&amp;#39;in <b>zeytini</b></p>"), "Edremit'in zeytini")
        self.assertEqual(m.duz_metin("", None, "yedek"), "yedek")
        self.assertEqual(len(m.duz_metin("a" * 9000)), 5000)


class OgeTesti(unittest.TestCase):
    def test_normal_oge(self):
        g, u = m.besleme_ogesi(urun("sele1kg"), bilgi(), A)
        self.assertEqual((g["id"], g["availability"], g["price"], g["brand"], g["mpn"], g["gtin"], g["condition"]),
                         ("sele1kg", "in_stock", "200.00 TRY", "Nida Zeytin", "sele1kg", "4006381333931", "new"))
        self.assertEqual(g["link"], f"{H}/sele-1kg")
        self.assertEqual(g["image_link"], "https://www.nidazeytin.com/img/a.jpg")              # http -> https
        self.assertEqual(g["additional_image_link"], ["https://www.nidazeytin.com/img/b.jpg"])
        self.assertEqual((g["product_type"], g["description"]), ("ZEYTİN > Siyah Zeytin", "Uzun açıklama metni."))
        self.assertNotIn("sale_price", g)
        self.assertNotIn("google_product_category", g)                                         # tahmin edilmez
        self.assertEqual(u, [])

    def test_indirim_kategori_esleme_ve_https_kapali(self):
        a = {**A, "kategori_esleme": {"ZEYTİN": "Food > Olives"}, "https_gorsel": False}
        g, _ = m.besleme_ogesi(urun("x", satis_fiyati=180.0), bilgi(fiyat=180.0), a)
        self.assertEqual((g["price"], g["sale_price"], g["google_product_category"]), ("200.00 TRY", "180.00 TRY", "Food > Olives"))
        self.assertTrue(g["image_link"].startswith("http://"))

    def test_haric_nedenleri(self):
        for u, b, neden in ((urun("a", arsivli=True), bilgi(), "arşivli"), (urun("a"), None, "URL"), (urun("a", gorsel=None), bilgi(), "görsel"),
                            (urun("a", liste_fiyati=0.0), bilgi(), "fiyat yok"), (urun("a", baslik=""), bilgi(), "başlık")):
            g, n = m.besleme_ogesi(u, b, A)
            self.assertIsNone(g)
            self.assertIn(neden, n)
        g, n = m.besleme_ogesi(urun("gizli"), bilgi(), {**A, "haric_sku": ["gizli"]})
        self.assertEqual((g, "haric_sku" in n), (None, True))
        g, n = m.besleme_ogesi(urun("a", stok=0), bilgi(), {**A, "yalniz_stokta": True})
        self.assertIsNone(g)

    def test_stok_ve_uyarilar(self):
        g, u = m.besleme_ogesi(urun("a", stok=0), bilgi(), A)
        self.assertEqual(g["availability"], "out_of_stock")
        self.assertIn("stok 0: out_of_stock", u)
        g, u = m.besleme_ogesi(urun("a", stok=50), bilgi(uygunluk="OutOfStock"), A)
        self.assertEqual(g["availability"], "out_of_stock")
        self.assertTrue(any("OutOfStock ama XML stok" in x for x in u))
        g, u = m.besleme_ogesi(urun("a"), bilgi(fiyat=250.0), A)
        self.assertTrue(any("fiyat uyuşmazlığı" in x for x in u))
        g, u = m.besleme_ogesi(urun("a", barkod="123"), bilgi(), A)
        self.assertNotIn("gtin", g)
        self.assertTrue(any("barkod geçersiz" in x for x in u))
        g, u = m.besleme_ogesi(urun("a", barkod=""), bilgi(), A)
        self.assertNotIn("gtin", g)
        g, u = m.besleme_ogesi(urun("a", varyantlar=[{"ad": "K"}] * 3), bilgi(), A)
        self.assertTrue(any("3 varyantı var" in x for x in u))

    def test_xml_cikti(self):
        g, _ = m.besleme_ogesi(urun("ab", baslik="Zeytin <özel> & \"tuz\"", aciklama_metni="x" * 10), bilgi(), A)
        kok = ET.fromstring(m.besleme_xml([g]))
        self.assertEqual(kok.tag, "rss")
        it = kok.find("channel/item")
        ns = "{http://base.google.com/ns/1.0}"
        self.assertEqual(it.findtext(ns + "title"), "Zeytin <özel> & \"tuz\"")
        self.assertEqual(it.findtext(ns + "id"), "ab")
        self.assertEqual(len(it.findall(ns + "additional_image_link")), 1)
        self.assertIn(b"xmlns:g=", m.besleme_xml([g]))


class HaritaTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.onb = os.path.join(self.t.name, "nidazeytin", "urun_url.json")

    def harita(self, ist, **k):
        return m.url_haritasi(ist, self.onb, bekle=0, uyku=lambda x: None, **k)

    def test_sitemap_yalniz_izinli_urunler(self):
        ist = Sahte()
        l = m.sitemap_urunleri(ist)
        self.assertEqual([u for u, _ in l], [f"{H}/sele-1kg", f"{H}/yag-5l", f"{H}/sabun"])      # http ve evil atlandı
        self.assertNotIn(f"{H}/kategoriler.xml", ist.cagrilar)                                     # yalnız /urunler* izlenir
        self.assertNotIn("https://evil.example.com/urunler9.xml", ist.cagrilar)
        dogrudan = Sahte({f"{H}/sitemap.xml": URUNLER})
        self.assertEqual(len(m.sitemap_urunleri(dogrudan)), 3)

    def test_xxe_sitemap_reddedilir(self):
        kotu = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset><url><loc>&a;</loc></url></urlset>'
        with self.assertRaises(temel.BaglayiciHatasi):
            m.sitemap_urunleri(Sahte({f"{H}/sitemap.xml": kotu}))
        with self.assertRaises(temel.BaglayiciHatasi):
            m.sitemap_urunleri(Sahte({f"{H}/sitemap.xml": b"<baska/>"}))

    def test_eslesme_onbellek_ve_lastmod(self):
        ist = Sahte()
        h, hata, cekilen = self.harita(ist)
        self.assertEqual((sorted(h), hata, cekilen), (sorted(["sabun1", "sele1kg", "Yağ 5 L/özel"]), {}, 3))
        self.assertEqual(h["sele1kg"]["url"], f"{H}/sele-1kg")
        ist2 = Sahte()
        h2, _, c2 = self.harita(ist2)
        self.assertEqual((c2, sorted(h2) == sorted(h)), (0, True))                                 # önbellek: sayfa çekilmedi
        self.assertEqual([c for c in ist2.cagrilar if c.endswith(("sele-1kg", "yag-5l", "sabun"))], [])
        yeni = Sahte({f"{H}/urunler1.xml": URUNLER.replace(b"2026-11-03", b"2026-12-01")})
        _, _, c3 = self.harita(yeni)
        self.assertEqual(c3, 1)                                                                    # yalnız değişen sayfa

    def test_hatalar_kaydedilir_sinir_ve_tekrar(self):
        ist = Sahte({f"{H}/sabun": "<html>jsonld yok</html>"}, hata_url=f"{H}/yag-5l")
        h, hata, _ = self.harita(ist)
        self.assertEqual(sorted(h), ["sele1kg"])
        self.assertIn("HTTP 500", hata[f"{H}/yag-5l"])
        self.assertIn("JSON-LD", hata[f"{H}/sabun"])
        h, hata, c = self.harita(Sahte(), maks=1)
        self.assertEqual((c, len(hata)), (1, 1))                                                   # sele1kg önbellekte; kalan iki sayfadan biri sınır nedeniyle ertelendi
        ayni = Sahte({f"{H}/yag-5l": sayfa("sele1kg")})
        temiz = m.url_haritasi(ayni, os.path.join(self.t.name, "temiz", "onb.json"), bekle=0, uyku=lambda x: None)    # önbelleksiz
        self.assertTrue(any("aynı sku" in v for v in temiz[1].values()))


class CalistirTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = os.path.join(self.t.name, "veri")
        os.makedirs(os.path.join(self.kok, "nidazeytin"))
        self.cikti = os.path.join(self.t.name, "cikti")

    def urunler(self, liste):
        with open(os.path.join(self.kok, "nidazeytin", "urunler.json"), "w", encoding="utf-8") as f:
            json.dump(liste, f)

    def kos(self, ist=None, **k):
        return m.calistir(ist or Sahte(), self.cikti, self.kok, A, None, bekle=0, uyku=lambda x: None, **k)

    def test_uctan_uca(self):
        self.urunler([urun("sele1kg"), urun("Yağ 5 L/özel", baslik="Yağ 5 L", barkod="", liste_fiyati=1561.70, satis_fiyati=1561.70),
                      urun("sabun1", stok=0, barkod="123"), urun("yok-sayfa"), urun("pasif", arsivli=True)])
        yol, r = self.kos()
        kok = ET.fromstring(open(yol, "rb").read())
        ns = "{http://base.google.com/ns/1.0}"
        kimlikler = [i.findtext(ns + "id") for i in kok.findall("channel/item")]
        self.assertEqual(len(kimlikler), 3)
        self.assertEqual(len(set(kimlikler)), 3)
        self.assertEqual((r["urun_xml"], r["beslemede"]), (5, 3))
        self.assertEqual(sorted(r["haric"]), ["pasif", "yok-sayfa"])
        self.assertIn("URL", r["haric"]["yok-sayfa"])
        self.assertEqual(len(r["gtin_yok"]), 2)
        self.assertEqual(len(r["stokta_degil"]), 1)
        self.assertEqual(r["kategori_eslemesi_yok"], 3)
        self.assertIn("yayınlanmadı", r["not"])
        self.assertTrue(os.path.isfile(os.path.join(self.cikti, "rapor.json")))

    def test_kuru_mod_agsiz_onbellekle(self):
        self.urunler([urun("sele1kg")])
        self.kos()                                                         # önbelleği doldurur
        ist = Sahte()
        yol, r = m.calistir(None, self.cikti, self.kok, A, None, kuru=True)
        self.assertEqual((r["beslemede"], r["cekilen_sayfa"]), (1, 0))
        self.assertEqual(ist.cagrilar, [])

    def test_hatalar(self):
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            self.kos()
        self.assertIn("site_xml.py", str(cm.exception))
        a, b = "Aynı özel ad 1", "Aynı özel ad 2"
        self.urunler([urun(a), urun(b)])
        ist = Sahte({f"{H}/sele-1kg": sayfa(a), f"{H}/yag-5l": sayfa(b)})
        yol, r = self.kos(ist)                                              # farklı kodlar farklı id üretir
        self.assertEqual(r["beslemede"], 2)

    def test_ayar_yukleme(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(m.ayar_yukle(os.path.join(d, "yok.json"))["https_gorsel"], True)
            yol = os.path.join(d, "merchant.json")
            with open(yol, "w", encoding="utf-8") as f:
                json.dump({"haric_sku": ["x"], "_not": "yok sayılır"}, f)
            a = m.ayar_yukle(yol)
            self.assertEqual((a["haric_sku"], a["para"]), (["x"], "TRY"))
            with open(yol, "w") as f:
                f.write("{bozuk")
            with self.assertRaises(temel.BaglayiciHatasi):
                m.ayar_yukle(yol)


if __name__ == "__main__":
    unittest.main()
