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
