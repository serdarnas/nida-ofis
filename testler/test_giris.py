"""Parola kaba kuvvet koruması (GirisKorumasi) ve HTTP Basic akışı. Ağ dışına çıkmaz; yalnız 127.0.0.1."""
import base64
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sunucu  # noqa: E402

PAROLA = "dogru-parola-12345"


class KorumaTesti(unittest.TestCase):
    def test_esik_asilinca_engellenir_ve_sure_dolunca_acilir(self):
        g = sunucu.GirisKorumasi()
        for i in range(g.MAKS - 1):
            g.hata("1.1.1.1", simdi=100 + i)
        self.assertEqual(g.engel_kalan("1.1.1.1", simdi=110), 0)
        g.hata("1.1.1.1", simdi=111)
        self.assertGreater(g.engel_kalan("1.1.1.1", simdi=112), 0)
        self.assertEqual(g.engel_kalan("2.2.2.2", simdi=112), 0)                 # başka istemci etkilenmez
        self.assertEqual(g.engel_kalan("1.1.1.1", simdi=111 + g.BLOK + 1), 0)

    def test_pencere_disindaki_hatalar_sayilmaz_ve_basari_sifirlar(self):
        g = sunucu.GirisKorumasi()
        for i in range(g.MAKS - 1):
            g.hata("a", simdi=i)
        g.hata("a", simdi=g.PENCERE + 50)                                          # eskiler pencereden düştü
        self.assertEqual(g.engel_kalan("a", simdi=g.PENCERE + 51), 0)
        for i in range(g.MAKS - 1):
            g.hata("b", simdi=1000 + i)
        g.basari("b")
        g.hata("b", simdi=1010)
        self.assertEqual(g.engel_kalan("b", simdi=1011), 0)


class SunucuTesti(unittest.TestCase):
    def setUp(self):
        p1 = mock.patch.object(sunucu, "PAROLA", PAROLA)
        p2 = mock.patch.object(sunucu, "GIRIS_KORUMASI", sunucu.GirisKorumasi())
        p1.start(), p2.start()
        self.addCleanup(p1.stop), self.addCleanup(p2.stop)

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        self.s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.taban = f"http://127.0.0.1:{self.s.server_address[1]}"

    def kod(self, parola=None, xff=None):
        basliklar = {}
        if parola is not None:
            basliklar["Authorization"] = "Basic " + base64.b64encode(f"x:{parola}".encode()).decode()
        if xff:
            basliklar["X-Forwarded-For"] = xff
        try:
            with urllib.request.urlopen(urllib.request.Request(self.taban + "/api/ajanlar", headers=basliklar)) as y:
                return y.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_basliksiz_istek_sayilmaz_dogru_parola_gecer(self):
        for _ in range(sunucu.GirisKorumasi.MAKS + 3):
            self.assertEqual(self.kod(), 401)                                       # tarayıcının ilk isteği: yanlış denemesi sayılmaz
        self.assertEqual(self.kod(PAROLA), 200)

    def test_yanlis_parola_tekrarinda_429_dogru_parola_da_bekler(self):
        for _ in range(sunucu.GirisKorumasi.MAKS):
            self.assertEqual(self.kod("yanlis-parola-123"), 401)
        self.assertEqual(self.kod("yanlis-parola-123"), 429)
        self.assertEqual(self.kod(PAROLA), 429)                                     # engel süresince doğru parola da reddedilir
        self.assertEqual(self.kod(PAROLA, xff="9.9.9.9"), 200)                      # başka istemci (vekil başlığının son değeri) etkilenmez

    def test_dogru_parola_hata_sayacini_sifirlar(self):
        for _ in range(sunucu.GirisKorumasi.MAKS - 1):
            self.kod("yanlis-parola-123")
        self.assertEqual(self.kod(PAROLA), 200)
        for _ in range(sunucu.GirisKorumasi.MAKS - 1):
            self.assertEqual(self.kod("yanlis-parola-123"), 401)


if __name__ == "__main__":
    unittest.main()
