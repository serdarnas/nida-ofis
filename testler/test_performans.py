"""Gönderi performans geri bildirimi + Meta çekiminin zamanlayıcıya bağlanması testleri. Ağ/model yok.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kuyruk as k  # noqa: E402
import ortak  # noqa: E402
import zamanlayici  # noqa: E402

YAYIN = datetime(2026, 11, 20, 10, 0, 0)
SIMDI = datetime(2026, 12, 2, 10, 0, 0)


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = os.path.join(self.t.name, "durum")
        self.v = os.path.join(self.t.name, "veri")
        os.makedirs(os.path.join(self.v, "meta"))
        p = mock.patch.object(ortak, "HAFIZA_DIZINI", os.path.join(self.t.name, "hafiza"))
        p.start()
        self.addCleanup(p.stop)

    def yayinli(self, metin="Yeni hasat zeytinyağı geldi!", ajan="sosyal-medya", platform="facebook", yayin=YAYIN):
        gid = k.kaydet(ajan, "kosu1", [{"platform": platform, "metin": metin, "hashtag": ["zeytin"]}], YAYIN - timedelta(days=1), self.d)[0]
        k.durum_degistir(gid, "onaylandi", dizin=self.d)
        k.durum_degistir(gid, "yayinlandi", simdi=yayin, dizin=self.d)
        return gid

    def meta(self, post_metin, etkilesim, ort=10.0, n=12, platform="facebook", tarih="2026-11-20T10:05:00+0000"):
        with open(os.path.join(self.v, "meta", f"{platform}.json"), "w", encoding="utf-8") as f:
            json.dump({"profil": {}, "gonderiler": [{"id": "p", "metin": post_metin, "tarih": tarih, "etkilesim": etkilesim, "tepki": etkilesim - 2, "yorum": 1, "paylasim": 1}]}, f)
        with open(os.path.join(self.v, "meta", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({platform: {"ortalama_etkilesim": ort, "gonderi_sayisi": n}}, f)

    def olc(self, **kw):
        return k.performans_olc(SIMDI, self.d, self.v, **kw)

    def hafiza(self, ajan="sosyal-medya"):
        try:
            with open(os.path.join(ortak.HAFIZA_DIZINI, f"{ajan}.md"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""


class PerformansTesti(Temel):
    def test_iyi_gonderi_eslesir_ve_hafizaya_yazilir(self):
        gid = self.yayinli()
        self.meta("Yeni   HASAT zeytinyağı geldi! #zeytin", 20)
        self.assertEqual(self.olc(), [gid])
        p = k.liste(self.d)[0]["performans"]
        self.assertEqual((p["hukum"], p["oran"], p["etkilesim"]), ("iyi", 2.0, 20))
        self.assertIn("Yayın sonucu", self.hafiza())
        self.assertIn("nedensellik değil", self.hafiza())
        self.assertEqual(self.olc(), [])                                       # tekrar ölçülmez

    def test_zayif_ortalama_ve_az_veri(self):
        for etk, ort, n, beklenen in ((5, 10.0, 12, "zayif"), (10, 10.0, 12, "ortalama"), (50, 10.0, 3, "belirsiz")):
            with self.subTest(beklenen=beklenen):
                self.setUp()
                self.yayinli()
                self.meta("Yeni hasat zeytinyağı geldi!", etk, ort, n)
                self.olc()
                self.assertEqual(k.liste(self.d)[0]["performans"]["hukum"], beklenen)
        self.assertEqual(self.hafiza(), "")                                    # belirsiz sonuç hafızaya yazılmaz

    def test_beklenmesi_gereken_ve_eslesmeyen(self):
        self.yayinli()
        self.meta("Yeni hasat zeytinyağı geldi!", 20)
        self.assertEqual(k.performans_olc(YAYIN + timedelta(days=1), self.d, self.v), [])        # 3 gün dolmadı
        self.meta("Tamamen başka bir gönderi", 20)
        self.assertEqual(self.olc(), [])
        self.meta("Yeni hasat zeytinyağı geldi!", 20, tarih="2026-10-01T10:00:00+0000")         # taslaktan ESKİ aynı metin
        self.assertEqual(self.olc(), [])
        self.assertNotIn("performans", k.liste(self.d)[0])

    def test_kullanici_ve_diger_platform_hafizaya_yazmaz_ve_veri_yoksa_cokmez(self):
        self.yayinli(ajan="kullanici")
        self.meta("Yeni hasat zeytinyağı geldi!", 20)
        self.assertEqual(len(self.olc()), 1)
        self.assertEqual(self.hafiza("kullanici"), "")
        self.setUp()
        self.yayinli(platform="linkedin")
        self.assertEqual(self.olc(), [])
        self.setUp()
        self.yayinli()
        self.assertEqual(self.olc(), [])                                       # Meta verisi hiç yok

    def test_hafizaya_false(self):
        self.yayinli()
        self.meta("Yeni hasat zeytinyağı geldi!", 20)
        self.olc(hafizaya=False)
        self.assertEqual(self.hafiza(), "")


class ZamanlayiciTesti(unittest.TestCase):
    def kom(self, ortam, kapali=()):
        with tempfile.TemporaryDirectory() as t:
            z = zamanlayici.Zamanlayici(ayar_fn=lambda: {"cekim": {"kapali_kanallar": list(kapali), "saatler": []}}, veri_kok=t,
                                        durum_dosyasi=os.path.join(t, "d.json"), gunluk_dizin=t, ortam=ortam, olay_yaz=lambda o: None)
            return {kanal: komut for kanal, komut in z.cekim_komutlari({"cekim": {"kapali_kanallar": list(kapali)}})}

    def test_meta_anahtar_varsa_cekilir(self):
        o = {"META_SAYFA_ID": "1", "META_SAYFA_ANAHTARI": "k", "META_REKLAM_HESAP_ID": "2", "META_REKLAM_ANAHTARI": "k"}
        k_ = self.kom(o)
        self.assertTrue(k_["meta"][-1].endswith("meta.py"))
        self.assertTrue(k_["meta_reklam"][-1].endswith("meta_reklam.py"))
        self.assertNotIn("meta", self.kom({}))
        self.assertNotIn("meta", self.kom({"META_SAYFA_ID": "1"}))
        self.assertNotIn("meta_reklam", self.kom(o, kapali=("meta_reklam",)))
        self.assertIn("meta", self.kom(o, kapali=("meta_reklam",)))

    def test_yazma_anahtari_cekime_gecmez_ve_satis_kanallari_ayri(self):
        self.assertNotIn("meta", zamanlayici.API_KANALLARI)                    # satış kuralları sosyal kanalı görmez
        self.assertNotIn("meta", zamanlayici.KANALLAR)


if __name__ == "__main__":
    unittest.main()
