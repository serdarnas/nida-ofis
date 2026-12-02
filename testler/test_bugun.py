"""'Bugün yapılacaklar' listesi testleri: saf fonksiyon, ağ/dosya yok.

python -m unittest discover -s testler -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import panel  # noqa: E402


def d(**k):
    return k


class BugunTesti(unittest.TestCase):
    def test_bos_veri_cokmez(self):
        self.assertEqual(panel.bugun({}), [])
        self.assertEqual(panel.bugun({"analiz": {"hata": "x"}, "kanallar": {"hata": "x"}, "kurulum": {"hata": "x"}}), [])

    def test_onem_sirasi_ve_kesme(self):
        veri = d(analiz={"zarar": [{"sku": "A"}]}, bulgular={"ilk": [{"onem": "yuksek"}, {"onem": "orta"}]},
                 karar_defteri={"sayim": {"bekliyor": 3}},
                 site={"denetim": {"kirik_baglanti": 2, "onem_sayimi": {"yuksek": 1}}, "merchant": {"bozuk_jsonld": 1}},
                 kanallar=[{"kanal": "trendyol", "var": True, "tur": "api", "dusuk_stok": 4, "yas_saat": 100}],
                 kurulum={"maddeler": [{"ad": "Maliyet", "tamam": False, "adim": "gir"}, {"ad": "Stok", "tamam": False, "adim": "gir"}]})
        r = panel.bugun(veri)
        self.assertEqual(len(r), 7)
        self.assertIn("zarar", r[0]["baslik"])
        self.assertIn("yüksek önemli", r[1]["baslik"])
        self.assertIn("kırık", r[2]["baslik"])
        self.assertTrue(all("puan" not in x for x in r))
        self.assertEqual(len(panel.bugun(veri, en_cok=3)), 3)

    def test_tek_tek_kurallar(self):
        self.assertEqual(panel.bugun(d(karar_defteri={"sayim": {"bekliyor": 2}}))[0]["baglanti"], "/kararlar.html")
        r = panel.bugun(d(kanallar=[{"kanal": "n11", "var": True, "tur": "api", "yas_saat": 60}, {"kanal": "x", "var": False}]))
        self.assertIn("n11", r[0]["baslik"])
        self.assertEqual(panel.bugun(d(kanallar=[{"kanal": "n11", "var": True, "tur": "api", "yas_saat": 5, "dusuk_stok": 0}])), [])
        r = panel.bugun(d(kurulum={"maddeler": [{"ad": "A", "tamam": True}, {"ad": "B", "tamam": False, "adim": "yap", "baglanti": "/kurulum.html"}]}))
        self.assertEqual((len(r), r[0]["baglanti"]), (1, "/kurulum.html"))

    def test_durum_icinde(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            o = panel.durum(kok=t, ortam={})
        self.assertIsInstance(o["bugun"], list)
        self.assertTrue(o["bugun"])   # boş projede kurulum işleri çıkar


if __name__ == "__main__":
    unittest.main()


class OrtamTesti(unittest.TestCase):
    def ortam(self, ortam, **kw):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            kalici = os.path.join(t, "data")
            os.makedirs(kalici)
            return panel.ortam_bolumu(ortam, veri_kok=kalici, kod_kok=kw.pop("kod_kok", t + "-kod"), **kw)

    def test_yerel_sorunsuz(self):
        o = self.ortam({}, ag_acik=False)
        self.assertEqual((o["calisma"], o["veri_yazilabilir"], o["uyarilar"]), ("yerel", True, []))

    def test_canli_tehlikeler(self):
        o = self.ortam({"OFIS_HOST": "0.0.0.0"}, kod_kok="/ayni")
        self.assertEqual(o["calisma"], "ağa açık")
        metinler = " ".join(u["metin"] for u in o["uyarilar"])
        self.assertIn("OFIS_PAROLA yok", metinler)
        self.assertIn("EVREN_API_KEY", metinler)
        self.assertEqual(o["uyarilar"][0]["onem"], "yuksek")

    def test_canli_saglikli_ve_https(self):
        o = self.ortam({"OFIS_HOST": "0.0.0.0", "OFIS_PAROLA": "cok-guclu-parola-1", "EVREN_API_KEY": "k", "SOURCE_COMMIT": "abcdef123456"}, https=True)
        self.assertEqual((o["uyarilar"], o["https"], o["surum"], o["parola_yeterli"]), ([], True, "abcdef12", True))
        o = self.ortam({"OFIS_HOST": "0.0.0.0", "OFIS_PAROLA": "kisa", "EVREN_API_KEY": "k"}, https=False)
        metinler = " ".join(u["metin"] for u in o["uyarilar"])
        self.assertIn("kısa", metinler)
        self.assertIn("https değil", metinler)

    def test_sir_degeri_sizmaz_ve_bugun_listesine_girer(self):
        o = self.ortam({"OFIS_HOST": "0.0.0.0", "OFIS_PAROLA": "gizli-parola-123456", "EVREN_API_KEY": "gizli-anahtar-999", "SMTP_PASSWORD": "smtp-sir-1"})
        import json
        dump = json.dumps(o)
        for sir in ("gizli-parola-123456", "gizli-anahtar-999", "smtp-sir-1"):
            self.assertNotIn(sir, dump)
        isler = panel.bugun({"ortam": {"uyarilar": [{"onem": "yuksek", "metin": "Kalıcı disk yok"}]}})
        self.assertTrue(isler[0]["baslik"].startswith("Ortam:"))
