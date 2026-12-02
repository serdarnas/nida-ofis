"""Meta (Facebook/Instagram) bağlayıcı testleri: sahte Graph API, gerçek ağ/anahtar yok.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import meta  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402

SIR = "EAAB-GIZLI-SAYFA-ANAHTARI-123"
SIMDI = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def fb(i, gun_once, tepki=10, yorum=2, paylasim=1, metin="Zeytinyağı"):
    t = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc).timestamp() - gun_once * 86400
    return {"id": f"p{i}", "created_time": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"), "message": metin, "permalink_url": f"https://fb/{i}",
            "status_type": "added_photos", "shares": {"count": paylasim}, "reactions": {"summary": {"total_count": tepki}}, "comments": {"summary": {"total_count": yorum}}}


class Sahte:
    def __init__(self, yanitlar):
        self.yanitlar, self.cagri = yanitlar, []

    def __call__(self, url, basliklar, govde=None):
        self.cagri.append((url, dict(basliklar), govde))
        for parca, y in self.yanitlar.items():
            if parca in url:
                if isinstance(y, int):
                    raise urllib.error.HTTPError(url, y, "x", {}, None)
                return 200, json.dumps(y).encode()
        raise urllib.error.HTTPError(url, 404, "x", {}, None)


def ist(sahte, ig=""):
    return meta.Istemci("111", SIR, ig, http_al=sahte, uyku=lambda s: None)


class SadelestirmeTesti(unittest.TestCase):
    def test_fb_sade(self):
        k = meta.fb_sade(fb(1, 0, tepki=5, yorum=3, paylasim=2, metin="a\n  b" + "x" * 300))
        self.assertEqual((k["etkilesim"], k["tepki"], k["yorum"], k["paylasim"]), (10, 5, 3, 2))
        self.assertEqual(len(k["metin"]), 200)
        self.assertNotIn("\n", k["metin"])

    def test_ig_sade_ve_eksik_alanlar(self):
        k = meta.ig_sade({"id": "i", "media_type": "REEL", "timestamp": "2026-12-01T10:00:00+0000", "like_count": 7})
        self.assertEqual((k["tur"], k["etkilesim"], k["yorum"]), ("reel", 7, 0))
        self.assertEqual(meta.fb_sade({"id": "x"})["etkilesim"], 0)


class CekimTesti(unittest.TestCase):
    def test_anahtar_basliktadir_adreste_degil(self):
        s = Sahte({"/111?": {"name": "Nida", "followers_count": 1000}, "published_posts": {"data": [fb(1, 1)]}})
        meta.facebook_cek(ist(s), 90, SIMDI)
        for url, basl, _ in s.cagri:
            self.assertNotIn(SIR, url)
            self.assertNotIn("access_token", url)
            self.assertEqual(basl["Authorization"], "Bearer " + SIR)

    def test_pencere_ve_sayfalama(self):
        sayfa1 = {"data": [fb(1, 1), fb(2, 5)], "paging": {"cursors": {"after": "C1"}, "next": "https://graph.facebook.com/x?access_token=SIZINTI"}}
        sayfa2 = {"data": [fb(3, 10), fb(4, 200)], "paging": {"cursors": {"after": "C2"}, "next": "x"}}
        s = Sahte({"/111?": {"name": "N", "followers_count": 10}, "after=C1": sayfa2, "published_posts": sayfa1})
        r = meta.facebook_cek(ist(s), 30, SIMDI)
        self.assertEqual([g["id"] for g in r["gonderiler"]], ["p1", "p2", "p3"])      # 200 gün önceki pencere dışı
        self.assertTrue(all("SIZINTI" not in u for u, _, _ in s.cagri))               # paging.next izlenmez
        self.assertEqual(r["profil"]["takipci"], 10)

    def test_400_kimlik_hatasi_olarak_bildirilir(self):
        s = Sahte({"/111": 400})
        with self.assertRaises(BaglayiciHatasi) as cm:
            ist(s).graf("111", {"fields": "name"}, "facebook_profil")
        self.assertIn("kimlik reddedildi", str(cm.exception))
        self.assertNotIn(SIR, str(cm.exception))

    def test_instagram(self):
        s = Sahte({"/222?": {"username": "nida", "followers_count": 50},
                   "/222/media": {"data": [{"id": "i1", "media_type": "IMAGE", "timestamp": "2026-12-01T10:00:00+0000", "like_count": 4, "comments_count": 1}]}})
        r = meta.instagram_cek(ist(s, "222"), 90, SIMDI)
        self.assertEqual((r["profil"]["ad"], r["gonderiler"][0]["etkilesim"]), ("nida", 5))


class OzetTesti(unittest.TestCase):
    def veri(self, n=8, aralik=3):
        return {"profil": {"ad": "Nida", "takipci": 200}, "gonderiler": [meta.fb_sade(fb(i, 1 + i * aralik, tepki=i * 5)) for i in range(n)]}

    def test_ozet_alanlari(self):
        o = meta.ozet_uret({"facebook": self.veri()}, 90, SIMDI)["facebook"]
        self.assertEqual(o["gonderi_sayisi"], 8)
        self.assertEqual(o["haftalik_gonderi"], round(8 / (90 / 7), 2))
        self.assertEqual(o["en_iyi"][0]["id"], "p7")
        self.assertEqual(len(o["en_iyi"]), 5)
        self.assertEqual(len(o["en_zayif"]), 3)
        self.assertFalse(o["sessiz"])
        self.assertIsNotNone(o["etkilesim_orani"])
        self.assertIn("added_photos", o["tur_ortalama"])

    def test_sessiz_ve_bos(self):
        eski = {"profil": {"ad": "N", "takipci": 5}, "gonderiler": [meta.fb_sade(fb(1, 20))]}
        self.assertTrue(meta.ozet_uret({"facebook": eski}, 90, SIMDI)["facebook"]["sessiz"])
        o = meta.ozet_uret({"facebook": {"profil": {"ad": "N", "takipci": 0}, "gonderiler": []}}, 90, SIMDI)["facebook"]
        self.assertEqual((o["gonderi_sayisi"], o["ortalama_etkilesim"], o["etkilesim_orani"], o["sessiz"]), (0, None, None, True))

    def test_calistir_dosya_yazar_ve_yorum_metni_yok(self):
        s = Sahte({"/111?": {"name": "N", "followers_count": 10}, "published_posts": {"data": [fb(1, 1)]}})
        with tempfile.TemporaryDirectory() as t:
            yazilan, hatalar = meta.calistir(ist(s), 90, "hepsi", t)
            self.assertEqual(hatalar, {})
            with open(os.path.join(t, "ozet.json"), encoding="utf-8") as f:
                oz = json.load(f)
            self.assertEqual(oz["facebook"]["gonderi_sayisi"], 1)
            self.assertNotIn(SIR, json.dumps(oz))
            self.assertIn("yazma", oz["desteklenmeyen"])
        with self.assertRaises(BaglayiciHatasi):
            meta.calistir(ist(s), 90, "instagram", tempfile.gettempdir())            # IG ID yok

    def test_kimlik(self):
        eski = {k: os.environ.pop(k, None) for k in ("META_SAYFA_ID", "META_SAYFA_ANAHTARI", "META_INSTAGRAM_ID")}
        try:
            with self.assertRaises(BaglayiciHatasi):
                meta.kimlik_oku()
            os.environ.update({"META_SAYFA_ID": "1", "META_SAYFA_ANAHTARI": "k"})
            self.assertEqual(meta.kimlik_oku(), ("1", "k", ""))
        finally:
            for k in ("META_SAYFA_ID", "META_SAYFA_ANAHTARI", "META_INSTAGRAM_ID"):
                os.environ.pop(k, None)
            os.environ.update({k: v for k, v in eski.items() if v is not None})


if __name__ == "__main__":
    unittest.main()
