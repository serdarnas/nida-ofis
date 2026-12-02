"""Yayın kuyruğu testleri: akış, doğrulama, ajan çıktısı ayrıştırma, API. Ağ/model yok.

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
import kuyruk as k  # noqa: E402

SIMDI = datetime(2026, 12, 2, 10, 0, 0)


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = self.t.name

    def ekle(self, **kw):
        a = {"platform": "facebook", "metin": "Edremit zeytinyağı", "hashtag": "#zeytin #nida"}
        a.update(kw)
        return k.ekle(a["platform"], a["metin"], a.get("gorsel_notu", ""), a["hashtag"], a.get("planlanan"), simdi=SIMDI, dizin=self.d)


class AkisTesti(Temel):
    def test_tam_akis(self):
        gid = self.ekle()
        g = k.liste(self.d)[0]
        self.assertEqual((g["durum"], g["hashtag"], g["ajan"]), ("taslak", ["zeytin", "nida"], "kullanici"))
        k.durum_degistir(gid, "onaylandi", dizin=self.d)
        self.assertEqual(k.hazir_metin(k.liste(self.d)[0]), "Edremit zeytinyağı\n\n#zeytin #nida")
        g = k.durum_degistir(gid, "yayinlandi", baglanti="https://www.facebook.com/x/posts/1", simdi=SIMDI, dizin=self.d)
        self.assertEqual((g["durum"], g["yayin_baglantisi"]), ("yayinlandi", "https://www.facebook.com/x/posts/1"))
        with self.assertRaises(ValueError):
            k.durum_degistir(gid, "taslak", dizin=self.d)                      # yayınlanan geri dönmez
        with self.assertRaises(ValueError):
            k.guncelle(gid, {"metin": "x"}, dizin=self.d)

    def test_gecersiz_gecisler_ve_baglanti(self):
        gid = self.ekle()
        with self.assertRaises(ValueError):
            k.durum_degistir(gid, "yayinlandi", dizin=self.d)                  # onaysız yayınlanamaz
        with self.assertRaises(ValueError):
            k.durum_degistir(gid, "uçtu", dizin=self.d)
        k.durum_degistir(gid, "onaylandi", dizin=self.d)
        for kotu in ("javascript:alert(1)", "http://x.com", "ftp://x"):
            with self.assertRaises(ValueError):
                k.durum_degistir(gid, "yayinlandi", baglanti=kotu, dizin=self.d)
        self.assertEqual(k.liste(self.d)[0]["durum"], "onaylandi")
        with self.assertRaises(KeyError):
            k.durum_degistir("g-yok", "iptal", dizin=self.d)

    def test_duzenleme_onayi_sifirlar(self):
        gid = self.ekle()
        k.durum_degistir(gid, "onaylandi", dizin=self.d)
        g = k.guncelle(gid, {"metin": "Yeni metin", "hashtag": ["a", "#b", "a"], "planlanan": "2026-12-10 18:30"}, dizin=self.d)
        self.assertEqual((g["durum"], g["metin"], g["hashtag"], g["planlanan"]), ("taslak", "Yeni metin", ["a", "b"], "2026-12-10 18:30"))
        self.assertIsNone(k.guncelle(gid, {"planlanan": "dün"}, dizin=self.d)["planlanan"])
        self.assertIsNone(k.guncelle(gid, {"planlanan": "2026-13-45"}, dizin=self.d)["planlanan"])
        with self.assertRaises(ValueError):
            k.guncelle(gid, {"metin": "  "}, dizin=self.d)
        with self.assertRaises(ValueError):
            k.guncelle(gid, {"platform": "tiktok"}, dizin=self.d)

    def test_ekle_dogrulama(self):
        with self.assertRaises(ValueError):
            k.ekle("tiktok", "x", dizin=self.d)
        with self.assertRaises(ValueError):
            k.ekle("facebook", "   ", dizin=self.d)
        self.assertEqual(k.liste(self.d), [])

    def test_uyarilar(self):
        gid = self.ekle(platform="instagram", metin="x" * 2300)
        u = k.uyarilar(k.liste(self.d)[0])
        self.assertTrue(any("çok uzun" in x for x in u))
        self.assertTrue(any("görsel" in x for x in u))
        self.assertEqual(k.yanit(self.d)["sayim"]["taslak"], 1)


class CiktiTesti(Temel):
    def test_blok_ayrilir_ve_kuyruga_duser(self):
        blok = json.dumps([{"platform": "instagram", "metin": "Yeni hasat!", "gorsel_notu": "şişe", "hashtag": ["zeytin"], "planlanan": "2026-12-05"},
                           {"platform": "tiktok", "metin": "x"}, {"metin": ""}, "bozuk"], ensure_ascii=False)
        temiz, idler = k.cikti_kaydi("sosyal-medya", "kosu1", f"Özet.\n<gonderiler>{blok}</gonderiler>", SIMDI, self.d)
        self.assertEqual(temiz, "Özet.")
        self.assertEqual(len(idler), 2)
        l = {g["metin"]: g for g in k.liste(self.d)}
        self.assertEqual((l["Yeni hasat!"]["platform"], l["x"]["platform"]), ("instagram", "diger"))
        self.assertEqual(l["Yeni hasat!"]["ajan"], "sosyal-medya")
        _, tekrar = k.cikti_kaydi("sosyal-medya", "kosu1", f"<gonderiler>{blok}</gonderiler>", SIMDI, self.d)
        self.assertEqual(tekrar, [])                                           # aynı koşu+metin tekrarlanmaz

    def test_bozuk_veya_yok(self):
        for m in ("düz metin", "<gonderiler>{bozuk</gonderiler>", "<gonderiler>[]</gonderiler>", "<gonderiler>{}</gonderiler>"):
            self.assertEqual(k.cikti_kaydi("a", "k", m, SIMDI, self.d)[1], [])
        self.assertEqual(k.liste(self.d), [])

    def test_kosucu_prompt_blogu_ve_baglanti(self):
        import kosucu
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kosucu.py"), encoding="utf-8") as f:
            kaynak = f.read()
        self.assertIn("<gonderiler>", kaynak)
        self.assertIs(kosucu.kuyruk, k)


class ApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu
        import oneriler

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        p = mock.patch.object(oneriler.ortak, "DURUM_DIZINI", self.d)
        p.start()
        self.addCleanup(p.stop)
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
                ham = y.read().decode("utf-8")
                return y.status, (json.loads(ham) if "json" in y.headers.get("Content-Type", "") else ham)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_akis(self):
        kod, j = self.istek("/api/kuyruk/ekle", {"platform": "facebook", "metin": "Merhaba", "hashtag": "zeytin"})
        self.assertEqual((kod, j["sayim"]["taslak"]), (200, 1))
        gid = j["gonderiler"][0]["id"]
        self.assertEqual(self.istek("/api/kuyruk/durum", {"id": gid, "durum": "yayinlandi"})[0], 409)
        kod, j = self.istek("/api/kuyruk/durum", {"id": gid, "durum": "onaylandi"})
        self.assertEqual(j["gonderiler"][0]["hazir_metin"], "Merhaba\n\n#zeytin")
        kod, j = self.istek("/api/kuyruk/guncelle", {"id": gid, "alanlar": {"metin": "Yeni"}})
        self.assertEqual(j["gonderiler"][0]["durum"], "taslak")
        self.assertEqual(self.istek("/api/kuyruk")[1]["sayim"]["taslak"], 1)

    def test_hatalar(self):
        self.assertEqual(self.istek("/api/kuyruk/ekle", {"platform": "tiktok", "metin": "x"})[0], 409)
        self.assertEqual(self.istek("/api/kuyruk/durum", {"id": "kotu", "durum": "iptal"})[0], 400)
        self.assertEqual(self.istek("/api/kuyruk/durum", {"id": "g-20260101-000000-abcd", "durum": "iptal"})[0], 404)

    def test_sayfa(self):
        kod, ham = self.istek("/kuyruk.html")
        self.assertEqual(kod, 200)
        self.assertIn("Sistem hiçbir şey paylaşmaz", ham)


if __name__ == "__main__":
    unittest.main()
