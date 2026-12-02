"""Güncelleme paketi testleri (stok/fiyat öneri CSV): ağ yok, geçici dizin.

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
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paket  # noqa: E402
from baglayicilar import analiz as a  # noqa: E402

KATALOG = (
    "sku,urun_adi,hacim,birim_maliyet_tl,ambalaj_maliyet_tl,desi,stok_adet,min_stok,kdv_orani,barkod,trendyol_kodu,hepsiburada_kodu\n"
    "NZ-YAG-1L,Yağ 1L,1 L,60,8,1,20,5,1,869001,TY-1,HB-1\n"
    "NZ-ZEY-1KG,=Zeytin,1 kg,,5,2,10,3,1,869002,,\n"
    "NZ-YAG-5L,Yağ 5L,5 L,250,20,5,,1,1,869003,,\n"
)
AYAR = a.ayar_yukle(os.path.join(tempfile.gettempdir(), "yok-analiz.json"), os.path.join(tempfile.gettempdir(), "yok2.json"))
AYAR["komisyon_orani"] = {"trendyol": 18}
AYAR["kargo_tarifesi"] = {"trendyol": [[1, 45.0], [3, 60.0], [5, 90.0]]}


def urun(sku, fiyat, stok=10, **ek):
    return {"sku": sku, "barkod": "", "baslik": "Nida Zeytin Edremit Natürel Sızma Zeytinyağı", "stok": stok, "satis_fiyati": fiyat,
            "satista": True, "onayli": True, "arsivli": False, **ek}


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = os.path.join(self.t.name, "veri")
        os.makedirs(self.kok)
        self.csv = os.path.join(self.kok, "urunler.csv")
        with open(self.csv, "w", encoding="utf-8") as f:
            f.write(KATALOG)

    def kanal(self, ad, urunler):
        d = os.path.join(self.kok, ad)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "urunler.json"), "w", encoding="utf-8") as f:
            json.dump(urunler, f)

    def hazirla(self):
        return paket.hazirla(self.kok, self.csv, AYAR)


class PaketTesti(Temel):
    def test_stok_onerileri(self):
        self.kanal("trendyol", [urun("NZ-YAG-1L", 300, stok=50), urun("NZ-ZEY-1KG", 100, stok=0), urun("NZ-YAG-5L", 900, stok=9)])
        p = self.hazirla()
        satirlar = {r["sku"]: r for r in p["stok"]["trendyol"]}
        self.assertEqual(satirlar["NZ-YAG-1L"]["en_fazla_stok"], 20)
        self.assertEqual(satirlar["NZ-YAG-1L"]["kanal_stogu"], 50)
        self.assertIn("stoksuz satış", satirlar["NZ-YAG-1L"]["neden"])
        self.assertIn("NZ-ZEY-1KG", satirlar)                                  # kanalda 0, ana 10
        self.assertNotIn("NZ-YAG-5L", satirlar)                                # ana stok boş: tahmin yok
        self.assertEqual(p["eksik"]["ana_stok_bos_sku"], ["NZ-YAG-5L"])

    def test_fiyat_onerisi_yalniz_hesaplanabilirse(self):
        self.kanal("trendyol", [urun("NZ-YAG-1L", 100), urun("NZ-ZEY-1KG", 100)])
        p = self.hazirla()
        sku = {r["sku"]: r for r in p["fiyat"]["trendyol"]}
        self.assertIn("NZ-YAG-1L", sku)
        self.assertGreater(sku["NZ-YAG-1L"]["hedef_fiyat_tl"], 100)
        self.assertEqual(sku["NZ-YAG-1L"]["fark_tl"], round(sku["NZ-YAG-1L"]["hedef_fiyat_tl"] - 100, 2))
        self.assertNotIn("NZ-ZEY-1KG", sku)                                    # maliyeti boş: hesaplanmaz

    def test_yeterli_fiyat_ve_stok_satir_uretmez(self):
        self.kanal("trendyol", [urun("NZ-YAG-1L", 5000, stok=20)])
        p = self.hazirla()
        self.assertEqual((p["stok"], p["fiyat"]), ({}, {}))
        self.assertIsNone(paket.csv_uret("stok", "trendyol", p))

    def test_veri_yoksa_hata(self):
        with self.assertRaises(a.BaglayiciHatasi):
            self.hazirla()

    def test_csv_bicimi_ve_formul_enjeksiyonu(self):
        self.kanal("trendyol", [urun("NZ-ZEY-1KG", 100, stok=0)])
        b = paket.csv_uret("stok", "trendyol", self.hazirla())
        self.assertTrue(b.startswith("\ufeff".encode("utf-8")))
        metin = b.decode("utf-8-sig")
        satir = metin.split("\r\n")
        self.assertEqual(satir[0], ";".join(paket.STOK_KOLON))
        self.assertIn("'=Zeytin", satir[1])                                    # '=' ile başlayan dış veri ön ekle kaçırılır
        self.assertIsNone(paket.csv_uret("yok", "trendyol", self.hazirla()))
        self.assertIsNone(paket.csv_uret("stok", "n11", self.hazirla()))

    def test_ozet(self):
        self.kanal("trendyol", [urun("NZ-YAG-1L", 100, stok=50)])
        o = paket.ozet(self.hazirla())
        self.assertEqual((o["stok"]["trendyol"], o["fiyat"]["trendyol"]), (1, 1))


class ApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu
        import baglayicilar.temel as bt

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *x):
                pass

        self.kanal("trendyol", [urun("NZ-YAG-1L", 100, stok=50)])
        gercek = paket.hazirla
        for p in (mock.patch.object(paket, "hazirla", lambda *x, **k: gercek(self.kok, self.csv, AYAR)),):
            p.start()
            self.addCleanup(p.stop)
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.taban = f"http://127.0.0.1:{self.s.server_address[1]}"

    def al(self, yol):
        try:
            with urllib.request.urlopen(self.taban + yol) as y:
                return y.status, dict(y.headers), y.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_ozet_ve_indirme(self):
        kod, _, b = self.al("/api/paket")
        j = json.loads(b)
        self.assertEqual((kod, j["stok"]["trendyol"]), (200, 1))
        kod, basl, b = self.al("/api/paket/indir?tur=stok&kanal=trendyol")
        self.assertEqual(kod, 200)
        self.assertIn("text/csv", basl["Content-Type"])
        self.assertIn('filename="stok_trendyol.csv"', basl["Content-Disposition"])
        self.assertIn("NZ-YAG-1L", b.decode("utf-8-sig"))
        self.assertEqual(self.al("/api/paket/indir?tur=stok&kanal=n11")[0], 404)
        self.assertEqual(self.al("/api/paket/indir?tur=stok&kanal=../x")[0], 404)
        self.assertEqual(self.al("/api/paket/indir?tur=sil&kanal=trendyol")[0], 404)


if __name__ == "__main__":
    unittest.main()
