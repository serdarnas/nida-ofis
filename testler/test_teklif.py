"""B2B teklif sistemi testleri (fiyat, alt sınır, kademe, müşteri/iç ayrımı, API): ağ/model yok, geçici dizinler.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ortak  # noqa: E402
import teklif as t  # noqa: E402
from baglayicilar import temel  # noqa: E402

SIMDI = datetime(2026, 12, 1, 10, 0)
KATALOG = {
    "NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "urun_adi": "Natürel Sızma Zeytinyağı", "hacim": "1 L", "ambalaj": "cam şişe",
                      "birim_maliyet_tl": "60", "ambalaj_maliyet_tl": "8", "desi": "1", "stok_adet": "200", "kdv_orani": "1"},
    "NZ-ZEY-CY-1KG": {"sku": "NZ-ZEY-CY-1KG", "urun_adi": "Çizik Yeşil Zeytin", "hacim": "1 kg", "ambalaj": "vakum",
                       "birim_maliyet_tl": "", "ambalaj_maliyet_tl": "5", "desi": "2", "stok_adet": "10", "kdv_orani": "1"},
    "NZ-YAG-EH-5L": {"sku": "NZ-YAG-EH-5L", "urun_adi": "Natürel Sızma Zeytinyağı", "hacim": "5 L", "ambalaj": "teneke",
                      "birim_maliyet_tl": "250", "ambalaj_maliyet_tl": "20", "desi": "5", "stok_adet": "30", "kdv_orani": ""},
}
AYAR = {"hedef_marj_b2b": 0.18, "min_marj_b2b": 0.10, "fiyat_listesi": {}, "gecerlilik_gun": 15,
        "kademeler": [{"min_adet": 1, "iskonto": 0.0}, {"min_adet": 12, "iskonto": 0.03}, {"min_adet": 120, "iskonto": 0.10}],
        "kargo": {"kdv_orani": 20, "tarife": [[30, 250.0], [100, 450.0]], "ucretsiz_esik_tl": None},
        "sirket": {"unvan": "Olive Edremit Zeytincilik", "marka": "Nida Zeytin", "eposta": "olive@nidazeytin.com"},
        "teslim": "2-3 iş günü", "odeme": "Havale/EFT", "dipnot": "Fiyatlar KDV hariçtir."}


def ayar(**ek):
    a = json.loads(json.dumps(AYAR))
    a.update(ek)
    return a


def istek(**ek):
    return {"musteri": "Otel Zeytin", "yetkili": "Ayşe", "kalemler": [{"sku": "NZ-YAG-EH-1L", "adet": 24}], **ek}


class FiyatTesti(unittest.TestCase):
    def hazirla(self, adet=24, a=None, **ek):
        return t.teklif_hazirla(istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": adet}], **ek), a or ayar(), KATALOG, SIMDI)

    def test_liste_kademe_ve_kdv(self):
        s = self.hazirla(24)["satirlar"][0]
        self.assertAlmostEqual(s["liste_fiyat"], 68 / 0.82, places=2)                # 82,93
        self.assertAlmostEqual(s["birim_fiyat"], round(68 / 0.82 * 0.97, 2), places=2)  # 12+ adet %3
        self.assertAlmostEqual(s["tutar"], s["birim_fiyat"] * 24, places=1)
        self.assertEqual(s["kdv_orani"], 0.01)
        self.assertGreater(s["marj_orani"], 0.10)
        self.assertEqual(self.hazirla(1)["satirlar"][0]["kademe_iskonto"], 0.0)

    def test_kademe_alt_sinirda_kesilir(self):
        s = self.hazirla(120)["satirlar"][0]                                          # %10 iskonto alt sınırı (75,56) deler
        self.assertAlmostEqual(s["birim_fiyat"], round(68 / 0.9, 2), places=2)
        self.assertIn("alt sınırında kesildi", " ".join(s["uyarilar"]))
        self.assertAlmostEqual(s["marj_orani"], 0.10, places=2)

    def test_elle_iskonto_sinirlanmaz_ama_uyarir(self):
        ok = self.hazirla(24, ekstra_iskonto=0.05)["satirlar"][0]
        self.assertEqual(ok["uyarilar"], [])
        kotu = self.hazirla(24, ekstra_iskonto=0.2)
        s = kotu["satirlar"][0]
        self.assertLess(s["birim_fiyat"], 68 / 0.9)
        self.assertTrue(any("ALTINDA" in u for u in s["uyarilar"]))
        self.assertEqual(kotu["ic"]["alt_sinir_uyarisi"], ["NZ-YAG-EH-1L"])

    def test_elle_fiyat_listesi_onceliklidir(self):
        s = self.hazirla(1, ayar(fiyat_listesi={"NZ-YAG-EH-1L": 100.0}))["satirlar"][0]
        self.assertEqual((s["liste_fiyat"], s["birim_fiyat"]), (100.0, 100.0))
        self.assertAlmostEqual(s["marj_orani"], 0.32, places=2)

    def test_eksik_veri_tahmin_edilmez(self):
        for sku, parca in (("NZ-ZEY-CY-1KG", "birim_maliyet_tl"), ("NZ-YAG-EH-5L", "kdv_orani"), ("YOK-1", "katalogda yok")):
            with self.assertRaises(t.TeklifHatasi) as cm:
                t.teklif_hazirla(istek(kalemler=[{"sku": sku, "adet": 5}]), ayar(), KATALOG, SIMDI)
            self.assertIn(sku, str(cm.exception))
            self.assertIn(parca, str(cm.exception))
        # maliyet yok ama elle fiyat var: teklif çıkar, marj hesaplanamaz
        r = t.teklif_hazirla(istek(kalemler=[{"sku": "NZ-ZEY-CY-1KG", "adet": 5}]), ayar(fiyat_listesi={"NZ-ZEY-CY-1KG": 90.0}),
                             KATALOG, SIMDI)
        self.assertEqual(r["ic"]["marj_hesaplanamayan_kalem"], ["NZ-ZEY-CY-1KG"])
        self.assertNotIn("marj_tl", r["satirlar"][0])

    def test_toplamlar_kargo_ve_stok(self):
        r = t.teklif_hazirla(istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 24}, {"sku": "NZ-YAG-EH-1L", "adet": 6}]), ayar(), KATALOG, SIMDI)
        self.assertEqual(len(r["satirlar"]), 1)                                       # aynı SKU birleşir (30 adet)
        self.assertEqual(r["satirlar"][0]["adet"], 30)
        self.assertEqual((r["kargo"]["durum"], r["kargo"]["tl"], r["kargo"]["toplam_desi"]), ("hesaplandi", 250.0, 30))
        kdv = round(r["ara_toplam"] * 0.01 + 250 * 0.20, 2)
        self.assertAlmostEqual(r["toplam_kdv"], kdv, places=1)
        self.assertAlmostEqual(r["genel_toplam"], round(r["ara_toplam"] + 250 + r["toplam_kdv"], 2), places=1)
        self.assertEqual(r["gecerlilik"], "2026-12-16")
        yetersiz = t.teklif_hazirla(istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 500}]), ayar(), KATALOG, SIMDI)
        self.assertEqual(yetersiz["ic"]["stok_yetersiz"], [{"sku": "NZ-YAG-EH-1L", "istenen": 500, "stok": 200.0}])

    def test_kargo_belirsiz_ve_ucretsiz(self):
        a = ayar(); a["kargo"] = {"aciklama": "Nakliye ayrıca."}
        r = t.teklif_hazirla(istek(), a, KATALOG, SIMDI)
        self.assertEqual((r["kargo"]["durum"], r["kargo"]["tl"], r["kargo"]["metin"]), ("belirsiz", 0.0, "Nakliye ayrıca."))
        a["kargo"] = {"ucretsiz_esik_tl": 1000.0, "tarife": [[30, 250.0]]}
        self.assertEqual(t.teklif_hazirla(istek(), a, KATALOG, SIMDI)["kargo"]["durum"], "ucretsiz")
        b = ayar(); b["kargo"]["tarife"] = [[10, 100.0]]                              # tarifenin üstü desi: tahmin yok
        self.assertEqual(t.teklif_hazirla(istek(), b, KATALOG, SIMDI)["kargo"]["durum"], "belirsiz")

    def test_istek_dogrulama(self):
        for kotu in (istek(musteri=""), istek(musteri="x" * 121), istek(kalemler=[]), istek(kalemler="a"),
                     istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 0}]), istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": True}]),
                     istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 1.5}]), istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 10**7}]),
                     istek(kalemler=[{"sku": f"S{i}", "adet": 1} for i in range(41)]),
                     istek(ekstra_iskonto=0.5), istek(ekstra_iskonto=True), "metin"):
            with self.assertRaises(t.TeklifHatasi):
                t.teklif_hazirla(kotu, ayar(), KATALOG, SIMDI)


class PolitikaTesti(unittest.TestCase):
    def test_politika_dosyasi_yoksa_ornek_kullanilmaz(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(t.TeklifHatasi) as cm:
                t.ayar_yukle(os.path.join(d, "yok.json"))
            self.assertIn("Örnek rakamlar bilerek kullanılmaz", str(cm.exception))

    def test_politika_dogrulama(self):
        with tempfile.TemporaryDirectory() as d:
            for i, a in enumerate(({}, {"hedef_marj_b2b": 1.2, "min_marj_b2b": 0.1}, {"hedef_marj_b2b": 0.1, "min_marj_b2b": 0.2},
                                   {"hedef_marj_b2b": .2, "min_marj_b2b": .1, "kademeler": [{"min_adet": "x", "iskonto": 0}]})):
                yol = os.path.join(d, f"{i}.json")
                with open(yol, "w", encoding="utf-8") as f:
                    json.dump(a, f)
                with self.assertRaises(t.TeklifHatasi):
                    t.ayar_yukle(yol)
            yol = os.path.join(d, "ok.json")
            with open(yol, "w", encoding="utf-8") as f:
                json.dump({"hedef_marj_b2b": .2, "min_marj_b2b": .1}, f)
            self.assertEqual(t.ayar_yukle(yol)["kademeler"], [{"min_adet": 1, "iskonto": 0.0}])
            with open(yol, "w") as f:
                f.write("{bozuk")
            with self.assertRaises(t.TeklifHatasi):
                t.ayar_yukle(yol)

    def test_sablon_gecerli_ama_otomatik_yuklenmez(self):
        ornek = os.path.join(ortak.KOK, "veri", "teklif.example.json")
        a = t.ayar_yukle(ornek)                      # yalnız elle verilirse yüklenir; varsayılan yol teklif.json'dur
        self.assertEqual(a["hedef_marj_b2b"], 0.18)
        self.assertEqual(os.path.basename(t.AYAR_DOSYASI), "teklif.json")


class BelgeTesti(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.cikti, self.durum = os.path.join(self.d.name, "cikti"), os.path.join(self.d.name, "durum")

    def olustur(self, simdi=SIMDI, **ek):
        return t.olustur(istek(**ek), ayar(), KATALOG, simdi, self.cikti, self.durum)

    def oku(self, ad):
        with open(os.path.join(self.cikti, ad), encoding="utf-8") as f:
            return f.read()

    def test_musteri_kopyasinda_maliyet_ve_marj_yok_ic_kopyada_var(self):
        r = self.olustur(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 120}], ekstra_iskonto=0.2)
        for ad in (r["dosyalar"]["musteri_html"], r["dosyalar"]["musteri_md"]):
            icerik = self.oku(ad).lower()
            for yasak in ("maliyet", "marj", "alt sınır", "ic analiz", "iç analiz", "uyarı", "68,00", "hedef"):
                self.assertNotIn(yasak, icerik, f"{ad}: {yasak}")
            self.assertNotIn("TR26", icerik.upper())                                    # IBAN teklife yazılmaz
        ic = self.oku(r["dosyalar"]["ic"])
        self.assertIn("müşteriye GÖNDERİLMEZ", ic)
        self.assertIn("ALTINDA", ic)
        self.assertIn("Toplam marj", ic)

    def test_html_kacis_ve_icerik(self):
        r = self.olustur(musteri="<script>alert(1)</script> Otel", yetkili='"><img src=x>', **{"not": "<b>not</b>"})
        h = self.oku(r["dosyalar"]["musteri_html"])
        self.assertNotIn("<script>", h)
        self.assertNotIn("<img", h)
        self.assertIn("&lt;script&gt;", h)
        self.assertIn("Natürel Sızma Zeytinyağı 1 L cam şişe", h)
        self.assertIn("Genel toplam", h)
        self.assertIn("2026-12-16", h)
        self.assertIn("Fiyatlar KDV hariçtir.", h)

    def test_numaralama_dosya_adi_ve_liste(self):
        r1, r2 = self.olustur(musteri="Çiçek Otel & Spa"), self.olustur()
        self.assertEqual((r1["no"], r2["no"]), ("T-20261201-001", "T-20261201-002"))
        self.assertTrue(r1["dosyalar"]["musteri_html"].startswith("T-20261201-001-cicek-otel-spa"))
        r3 = self.olustur(simdi=datetime(2026, 12, 2, 9, 0))
        self.assertEqual(r3["no"], "T-20261202-001")                                    # yeni gün sayacı sıfırlar
        l = t.liste(self.durum)
        self.assertEqual([k["no"] for k in l], [r1["no"], r2["no"], r3["no"]])
        self.assertTrue(t.NO_DESENI.match(r1["no"]))
        self.assertFalse(t.NO_DESENI.match("T-1/../x"))

    def test_katalog_ozeti_maliyet_icermez(self):
        o = json.dumps(t.katalog_ozeti(KATALOG), ensure_ascii=False)
        self.assertNotIn("birim_maliyet", o)
        self.assertNotIn("60", o.replace("200", ""))
        self.assertIn("NZ-YAG-EH-1L", o)


class ApiTesti(unittest.TestCase):
    def setUp(self):
        import sunucu
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        kok = self.d.name
        with open(os.path.join(kok, "urunler.csv"), "w", encoding="utf-8") as f:
            f.write("sku,urun_adi,hacim,ambalaj,birim_maliyet_tl,ambalaj_maliyet_tl,desi,stok_adet,kdv_orani\n"
                    "NZ-YAG-EH-1L,Yağ,1 L,cam,60,8,1,200,1\nNZ-ZEY-CY-1KG,Zeytin,1 kg,vakum,,5,2,10,1\n")
        with open(os.path.join(kok, "teklif.json"), "w", encoding="utf-8") as f:
            json.dump(AYAR, f)
        for obj, ad, deger in ((temel, "URUNLER_CSV", os.path.join(kok, "urunler.csv")),
                               (t, "AYAR_DOSYASI", os.path.join(kok, "teklif.json")),
                               (t, "CIKTI_DIZINI", os.path.join(kok, "cikti")),
                               (ortak, "DURUM_DIZINI", os.path.join(kok, "durum"))):
            p = mock.patch.object(obj, ad, deger)
            p.start()
            self.addCleanup(p.stop)

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        self.s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.taban = f"http://127.0.0.1:{self.s.server_address[1]}"

    def istek(self, yol, govde=None):
        veri = json.dumps(govde).encode() if govde is not None else None
        r = urllib.request.Request(self.taban + yol, data=veri, headers={"Content-Type": "application/json"} if veri else {})
        try:
            with urllib.request.urlopen(r) as y:
                return y.status, y.read().decode("utf-8"), dict(y.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8"), dict(e.headers)

    def test_katalog_teklif_dosya_akisi(self):
        kod, g, _ = self.istek("/api/teklif/katalog")
        self.assertEqual(kod, 200)
        self.assertNotIn("birim_maliyet", g)
        self.assertEqual({u["sku"] for u in json.loads(g)["urunler"]}, {"NZ-YAG-EH-1L", "NZ-ZEY-CY-1KG"})
        kod, g, _ = self.istek("/api/teklif", istek(kalemler=[{"sku": "NZ-YAG-EH-1L", "adet": 24}]))
        self.assertEqual(kod, 200)
        j = json.loads(g)
        self.assertEqual(j["no"][:2], "T-")
        self.assertIn("ic", j)
        kod, h, basliklar = self.istek(f"/api/teklif/dosya?no={j['no']}&tur=musteri")
        self.assertEqual(kod, 200)
        self.assertIn("Fiyat Teklifi", h)
        self.assertNotIn("maliyet", h.lower())
        self.assertIn("default-src 'none'", basliklar.get("Content-Security-Policy", ""))
        kod, ic, _ = self.istek(f"/api/teklif/dosya?no={j['no']}&tur=ic")
        self.assertEqual((kod, "müşteriye GÖNDERİLMEZ" in ic), (200, True))
        self.assertEqual(json.loads(self.istek("/api/teklifler")[1])["teklifler"][0]["no"], j["no"])

    def test_hatalar(self):
        kod, g, _ = self.istek("/api/teklif", istek(kalemler=[{"sku": "NZ-ZEY-CY-1KG", "adet": 5}]))
        self.assertEqual(kod, 422)
        self.assertIn("birim_maliyet_tl", json.loads(g)["hata"])
        self.assertEqual(self.istek("/api/teklif", {"musteri": ""})[0], 422)
        self.assertEqual(self.istek("/api/teklif/dosya?no=../../x&tur=ic")[0], 400)
        self.assertEqual(self.istek("/api/teklif/dosya?no=T-20260101-001&tur=sir")[0], 400)
        self.assertEqual(self.istek("/api/teklif/dosya?no=T-20260101-001&tur=ic")[0], 404)

    def test_politika_yoksa_teklif_yok(self):
        os.remove(t.AYAR_DOSYASI)
        kod, g, _ = self.istek("/api/teklif", istek())
        self.assertEqual(kod, 422)
        self.assertIn("fiyat politikanı yaz", json.loads(g)["hata"])

    def test_teklif_sayfasi_sunulur(self):
        kod, g, _ = self.istek("/teklif.html")
        self.assertEqual((kod, "B2B / HORECA Teklif" in g), (200, True))


if __name__ == "__main__":
    unittest.main()
