"""Meta Reklam bağlayıcı testleri: sahte Marketing API, gerçek ağ/anahtar yok.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import meta_reklam as m, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import panel  # noqa: E402

SIR = "EAAB-REKLAM-OKUMA-ANAHTARI-777"
SIMDI = datetime(2026, 12, 2, 12, 0, tzinfo=temel.TR)


def kamp(i, harcama, tik=100, gos=5000, adet=None, gelir=None, para="TRY"):
    k = {"campaign_id": f"c{i}", "campaign_name": f"Kampanya {i}", "spend": str(harcama), "clicks": str(tik), "impressions": str(gos), "account_currency": para}
    if adet is not None:
        k["actions"] = [{"action_type": "link_click", "value": "99"}, {"action_type": "omni_purchase", "value": str(adet)}]
    if gelir is not None:
        k["action_values"] = [{"action_type": "omni_purchase", "value": str(gelir)}]
    return k


class Sahte:
    def __init__(self, yanitlar):
        self.yanitlar, self.cagri = yanitlar, []

    def __call__(self, url, basliklar, govde=None):
        self.cagri.append((url, dict(basliklar)))
        for parca, y in self.yanitlar.items():
            if parca in url:
                if isinstance(y, int):
                    raise urllib.error.HTTPError(url, y, "x", {}, None)
                return 200, json.dumps(y).encode()
        raise urllib.error.HTTPError(url, 404, "x", {}, None)


def ist(s):
    return m.Istemci("123456", SIR, http_al=s, uyku=lambda x: None)


class SadeTesti(unittest.TestCase):
    def test_satin_alma_turleri_ve_eksik(self):
        k = m.kampanya_sade(kamp(1, 100, adet=3, gelir=450.5))
        self.assertEqual((k["satin_alma"], k["gelir"], k["harcama"]), (3, 450.5, 100.0))
        k = m.kampanya_sade(kamp(2, 50))
        self.assertEqual((k["satin_alma"], k["gelir"]), (None, None))
        k = m.kampanya_sade({"campaign_id": "x", "actions": [{"action_type": "purchase", "value": "2"}]})
        self.assertEqual(k["satin_alma"], 2)

    def test_roas_tahmin_edilmez(self):
        self.assertIsNone(m._oranlar(m.kampanya_sade(kamp(1, 100)))["roas"])
        self.assertIsNone(m._oranlar(m.kampanya_sade(kamp(1, 100, adet=0, gelir=0)))["roas"])
        self.assertEqual(m._oranlar(m.kampanya_sade(kamp(1, 100, adet=2, gelir=250)))["roas"], 2.5)
        self.assertIsNone(m._oranlar(m.kampanya_sade(kamp(1, 0, gos=0, tik=0)))["ctr"])


class OzetTesti(unittest.TestCase):
    def test_izleme_yoksa_roas_yok(self):
        o = m.ozet_uret([m.kampanya_sade(kamp(1, 100)), m.kampanya_sade(kamp(2, 50))], 30, SIMDI)
        self.assertTrue(o["izleme_yok"])
        self.assertIsNone(o["toplam"]["roas"])
        self.assertEqual(o["dusuk_roas_kampanyalar"], [])
        self.assertIn("ROAS HESAPLANMADI", o["not"])
        self.assertEqual(o["toplam"]["harcama"], 150.0)

    def test_dusuk_roas_ve_sira(self):
        liste = [m.kampanya_sade(kamp(1, 300, adet=1, gelir=150)), m.kampanya_sade(kamp(2, 600, adet=10, gelir=3000)), m.kampanya_sade(kamp(3, 5, adet=0, gelir=0))]
        o = m.ozet_uret(liste, 30, SIMDI)
        self.assertEqual(o["en_cok_harcayan"][0]["id"], "c2")
        self.assertEqual([k["id"] for k in o["dusuk_roas_kampanyalar"]], ["c1"])      # c3 harcama payı küçük
        self.assertEqual(o["toplam"]["roas"], round(3150 / 905, 2))
        self.assertFalse(o["izleme_yok"])

    def test_para_birimi_uyarisi_ve_bos(self):
        self.assertIn("TL değildir", m.ozet_uret([m.kampanya_sade(kamp(1, 10, para="USD"))], 30, SIMDI)["not"])
        o = m.ozet_uret([], 30, SIMDI)
        self.assertEqual((o["kampanya_sayisi"], o["toplam"]["harcama"], o["izleme_yok"]), (0, 0, False))


class CekimTesti(unittest.TestCase):
    def test_anahtar_basliktadir_ve_aralik(self):
        s = Sahte({"/act_123456/insights": {"data": [kamp(1, 10)]}})
        r = m.cek(ist(s), 30, SIMDI)
        self.assertEqual(len(r), 1)
        url, basl = s.cagri[0]
        self.assertNotIn(SIR, url)
        self.assertEqual(basl["Authorization"], "Bearer " + SIR)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(json.loads(q["time_range"][0]), {"since": "2026-11-02", "until": "2026-12-02"})
        self.assertEqual(q["level"], ["campaign"])

    def test_sayfalama_next_izlenmez(self):
        s1 = {"data": [kamp(1, 1)], "paging": {"cursors": {"after": "A"}, "next": "https://graph.facebook.com/x?access_token=SIZINTI"}}
        s2 = {"data": [kamp(2, 2)]}
        s = Sahte({"after=A": s2, "/insights": s1})
        r = m.cek(ist(s), 7, SIMDI)
        self.assertEqual([k["id"] for k in r], ["c1", "c2"])
        self.assertTrue(all("SIZINTI" not in u for u, _ in s.cagri))

    def test_hata_ve_calistir(self):
        with self.assertRaises(BaglayiciHatasi) as cm:
            m.cek(ist(Sahte({"/insights": 400})), 7, SIMDI)
        self.assertIn("kimlik reddedildi", str(cm.exception))
        s = Sahte({"/insights": {"data": [kamp(1, 10, adet=1, gelir=40)]}})
        with tempfile.TemporaryDirectory() as t:
            yazilan, _ = m.calistir(ist(s), 30, t)
            with open(os.path.join(t, "ozet.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["toplam"]["roas"], 4.0)
            self.assertNotIn(SIR, json.dumps(os.listdir(t)))

    def test_kimlik(self):
        eski = {k: os.environ.pop(k, None) for k in ("META_REKLAM_HESAP_ID", "META_REKLAM_ANAHTARI")}
        try:
            with self.assertRaises(BaglayiciHatasi):
                m.kimlik_oku()
            os.environ.update({"META_REKLAM_HESAP_ID": "act_1", "META_REKLAM_ANAHTARI": "k"})
            with self.assertRaises(BaglayiciHatasi):
                m.kimlik_oku()
            os.environ["META_REKLAM_HESAP_ID"] = "12"
            self.assertEqual(m.kimlik_oku(), ("12", "k"))
        finally:
            for k in ("META_REKLAM_HESAP_ID", "META_REKLAM_ANAHTARI"):
                os.environ.pop(k, None)
            os.environ.update({k: v for k, v in eski.items() if v is not None})


class PanelTesti(unittest.TestCase):
    def test_reklam_bolumu_ve_bugun(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(panel.reklam_bolumu(t, SIMDI.replace(tzinfo=None)), {"var": False})
            os.makedirs(os.path.join(t, "veri", "meta_reklam"))
            o = m.ozet_uret([m.kampanya_sade(kamp(1, 300, adet=1, gelir=150)), m.kampanya_sade(kamp(2, 600, adet=10, gelir=3000))], 30, SIMDI)
            with open(os.path.join(t, "veri", "meta_reklam", "ozet.json"), "w", encoding="utf-8") as f:
                json.dump(o, f)
            r = panel.reklam_bolumu(t, SIMDI.replace(tzinfo=None))
            self.assertEqual((r["var"], r["harcama"], len(r["dusuk_roas"])), (True, 900.0, 1))
        isler = panel.bugun({"reklam": r})
        self.assertIn("ROAS", isler[0]["baslik"])
        self.assertEqual(panel.bugun({"reklam": {"var": False}}), [])


if __name__ == "__main__":
    unittest.main()
