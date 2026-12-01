"""Finans bağlayıcısı testleri (ağ yok, geçici dizin).

python -m unittest discover -s testler -v
"""
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import finans as f  # noqa: E402
from baglayicilar import ithal, temel  # noqa: E402

TRENDYOL = (
    "Sipariş No;Ödeme Tarihi;Satış Tutarı;Komisyon Tutarı;Kargo Tutarı;Hizmet Bedeli;Net Hakediş;Ödeme Durumu\n"
    "T1;20.11.2026;1.000,00;180,00;50,00;10,00;760,00;Ödendi\n"
    "T2;20.11.2026;500,00;90,00;30,00;5,00;375,00;Ödendi\n"
    "T3;25.11.2026;300,00;54,00;20,00;3,00;223,00;Ödendi\n"
    "T4;10.12.2026;200,00;36,00;15,00;2,00;147,00;Bekliyor\n"
)
HEPSIBURADA = (
    "Sipariş No;Hakediş Tarihi;Tutar;Komisyon;Kargo;Net\n"
    "H1;21.11.2026;800,00;150,00;40,00;610,00\n"
    "H2;21.11.2026;200,00;30,00;10,00;160,00\n"
)
BANKA = (
    "İşlem Tarihi;Açıklama;Tutar;Bakiye;Hesap No\n"
    "20.11.2026;TRENDYOL HAKEDIS TR330006100519786457841326 ODEMESI;1.135,00;5000,00;1234567890123\n"
    "22.11.2026;D-MARKET HEPSIBURADA ODEME;770,00;6000,00;1234567890123\n"
    "25.11.2026;DSM GRUP ODEME;223,00;7000,00;1234567890123\n"
    "26.11.2026;MARKET ALISVERIS;-250,00;6750,00;1234567890123\n"
    "27.11.2026;BILINMEYEN HAVALE 12345678901;99,99;6850,00;1234567890123\n"
)
BUGUN = date(2026, 11, 30)


class FinansTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.girdi = self.gecici.name
        p = mock.patch.object(ithal, "GIRDI_KOK", self.girdi)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.gecici.cleanup)

    def koy(self, kanal, ad, icerik):
        d = os.path.join(self.girdi, kanal)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ad), "wb") as fh:
            fh.write(icerik.encode("utf-8-sig"))

    def hepsi(self):
        self.koy("trendyol", "hakedis.csv", TRENDYOL)
        self.koy("hepsiburada", "hakedis.csv", HEPSIBURADA)
        self.koy("banka", "ekstre.csv", BANKA)

    def test_tarih_ve_maske(self):
        self.assertEqual(f.tarih_coz("20.11.2026"), date(2026, 11, 20))
        self.assertEqual(f.tarih_coz("2026-11-20 10:30:00"), date(2026, 11, 20))
        self.assertEqual(f.tarih_coz("2026-11-20T10:30:00Z"), date(2026, 11, 20))
        self.assertEqual(f.tarih_coz("46346"), date(2026, 11, 20))  # Excel seri tarihi
        self.assertIsNone(f.tarih_coz("yok"))
        m = f.maskele("ODEME TR33 0006 1005 1978 6457 8413 26 abc 12345678901")
        self.assertNotIn("0006", m)
        self.assertNotIn("12345678901", m)

    def test_hakedis_ozeti_ve_efektif_komisyon(self):
        self.koy("trendyol", "hakedis.csv", TRENDYOL)
        kayitlar, eksik = f.hakedis_oku("trendyol")
        o = f.hakedis_ozeti(kayitlar, eksik)
        self.assertEqual((o["brut"], o["komisyon"], o["kargo"], o["hizmet"], o["net"]), (2000.0, 360.0, 115.0, 20.0, 1505.0))
        self.assertEqual(o["efektif_komisyon_orani"], 0.18)
        self.assertEqual(o["bekliyor_isaretli_net"], 147.0)
        self.assertEqual(o["kontrol"], [])
        gruplar = {g["odeme_tarihi"]: g["net"] for g in o["odeme_gruplari"]}
        self.assertEqual(gruplar["2026-11-20"], 1135.0)

    def test_kesinti_tutarsizligi_yakalanir(self):
        self.koy("trendyol", "hakedis.csv",
                 "Sipariş No;Ödeme Tarihi;Satış Tutarı;Komisyon Tutarı;Net Hakediş\nT1;20.11.2026;100,00;18,00;70,00\n")
        o = f.hakedis_ozeti(*f.hakedis_oku("trendyol"))
        self.assertEqual(len(o["kontrol"]), 1)
        self.assertEqual(o["kontrol"][0]["fark"], -12.0)

    def test_mutabakat_eslestirme(self):
        self.hepsi()
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = f.calistir(dizin=cikti, bugun=BUGUN)
            self.assertEqual(hatalar, {})
            with open(os.path.join(cikti, "mutabakat.json"), encoding="utf-8") as fh:
                m = json.load(fh)
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as fh:
                o = json.load(fh)
        e = {(x["kanal"], x["odeme_tarihi"]): x for x in m["eslesen"]}
        self.assertEqual(e[("trendyol", "2026-11-20")]["banka_tutar"], 1135.0)
        self.assertTrue(e[("trendyol", "2026-11-20")]["aciklama_ipucu_uyuyor"])
        self.assertIn(("trendyol", "2026-11-25"), e)
        # Hepsiburada beklenen 770 = 610+160, banka 22.11 (1 gün fark) 770 -> eşleşir
        self.assertEqual(e[("hepsiburada", "2026-11-21")]["fark"], 0.0)
        self.assertEqual(m["bankada_bulunamayan_hakedis"], [])
        self.assertEqual([x["odeme_tarihi"] for x in m["vadesi_gelmemis"]], ["2026-12-10"])
        self.assertEqual(m["bankada_eslesmeyen_giris_sayisi"], 1)      # 99,99 havale; çıkış (-250) okunmaz
        self.assertEqual(m["toplam_bulunamayan"], 0.0)
        self.assertIn("kodla yapıldı", o["not"])

    def test_bankada_bulunamayan_hakedis(self):
        self.hepsi()
        self.koy("banka", "ekstre.csv", BANKA.replace("770,00", "700,00"))   # Hepsiburada eksik yatmış
        with tempfile.TemporaryDirectory() as cikti:
            f.calistir(dizin=cikti, bugun=BUGUN)
            with open(os.path.join(cikti, "mutabakat.json"), encoding="utf-8") as fh:
                m = json.load(fh)
        self.assertEqual([(x["kanal"], x["beklenen"]) for x in m["bankada_bulunamayan_hakedis"]], [("hepsiburada", 770.0)])
        self.assertEqual(m["toplam_bulunamayan"], 770.0)
        self.assertEqual(m["bankada_eslesmeyen_giris_sayisi"], 2)   # 700,00 ve 99,99

    def test_tolerans_ve_pencere(self):
        girisler = [{"tarih": date(2026, 11, 30), "tutar": 100.4, "aciklama": ""}]
        h = {"amazon": {"odeme_gruplari": [{"odeme_tarihi": "2026-11-20", "net": 100.0}]}}
        self.assertEqual(len(f.mutabakat(h, girisler, BUGUN, 0.5, 15)["eslesen"]), 1)
        self.assertEqual(len(f.mutabakat(h, girisler, BUGUN, 0.5, 5)["eslesen"]), 0)    # tarih penceresi dışı
        self.assertEqual(len(f.mutabakat(h, girisler, BUGUN, 0.1, 15)["eslesen"]), 0)   # tutar toleransı dışı

    def test_birebir_eslesme_bir_giris_iki_kez_kullanilmaz(self):
        girisler = [{"tarih": date(2026, 11, 20), "tutar": 100.0, "aciklama": ""}]
        h = {"trendyol": {"odeme_gruplari": [{"odeme_tarihi": "2026-11-20", "net": 100.0}]},
             "n11": {"odeme_gruplari": [{"odeme_tarihi": "2026-11-20", "net": 100.0}]}}
        m = f.mutabakat(h, girisler, BUGUN, 0.5, 5)
        self.assertEqual((len(m["eslesen"]), len(m["bankada_bulunamayan_hakedis"])), (1, 1))

    def test_pii_ve_iban_cikti_dosyalarinda_yok(self):
        self.hepsi()
        with tempfile.TemporaryDirectory() as cikti:
            f.calistir(dizin=cikti, bugun=BUGUN)
            tum = ""
            for ad in os.listdir(cikti):
                with open(os.path.join(cikti, ad), encoding="utf-8") as fh:
                    tum += fh.read()
        self.assertNotIn("TR330006", tum)
        self.assertNotIn("1234567890123", tum)     # hesap no sütunu hiç okunmaz
        self.assertNotIn("12345678901", tum)

    def test_banka_yoksa_yalniz_hakedis(self):
        self.koy("trendyol", "hakedis.csv", TRENDYOL)
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, _ = f.calistir(dizin=cikti, bugun=BUGUN)
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan), ["hakedis.json", "ozet.json"])
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as fh:
                o = json.load(fh)
        self.assertIsNone(o["mutabakat_ozeti"])
        self.assertIn("Banka ekstresi yok", o["not"])

    def test_hic_dosya_yoksa_hata(self):
        with tempfile.TemporaryDirectory() as cikti:
            with self.assertRaises(temel.BaglayiciHatasi):
                f.calistir(dizin=cikti, bugun=BUGUN)

    def test_eslesmeyen_sutun_baslik_listesiyle_hata_verir(self):
        self.koy("trendyol", "hakedis.csv", "Kod;Miktar\nA1;10\n")
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = f.calistir(dizin=cikti, bugun=BUGUN)
        self.assertIn("trendyol", hatalar)
        self.assertIn("eslesme.json", hatalar["trendyol"])
        self.assertNotIn("A1", hatalar["trendyol"])

    def test_alacak_borc_sutunlu_ekstre(self):
        self.koy("banka", "ekstre.csv", "Tarih;Açıklama;Borç;Alacak\n20.11.2026;X;50,00;\n21.11.2026;Y;;75,50\n")
        g = f.banka_oku()
        self.assertEqual([(x["tarih"], x["tutar"]) for x in g], [(date(2026, 11, 21), 75.5)])

    def test_sema_deger_icermez(self):
        self.hepsi()
        tampon = io.StringIO()
        with mock.patch("sys.stdout", tampon):
            f.sema_goster()
        c = tampon.getvalue()
        self.assertIn("Net Hakediş", c)
        self.assertIn("Hesap No", c)               # başlık görünür...
        self.assertNotIn("1234567890123", c)       # ...değer değil
        self.assertNotIn("TR33", c)


if __name__ == "__main__":
    unittest.main()
