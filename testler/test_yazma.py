"""Yazma yetkisi testleri: sahte Facebook, gerçek ağ/anahtar yok. Varsayılan kapalı, iki adımlı onay, belirsiz sonuç, günlük, izolasyon.

python -m unittest discover -s testler -v
"""
import json
import os
import re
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
import kuyruk  # noqa: E402
import yazma  # noqa: E402

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
YAZ = "EAAB-YAZMA-ANAHTARI-SIR-999"
ORTAM = {"META_SAYFA_ID": "111", "META_YAZMA_ANAHTARI": YAZ, "META_SAYFA_ANAHTARI": "okuma-anahtari-123"}
SIMDI = datetime(2026, 12, 2, 10, 0, 0)


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = self.t.name
        self.cagri = []

    def onayli(self, platform="facebook", metin="Taze hasat", etiket="zeytin"):
        gid = kuyruk.ekle(platform, metin, "", etiket, None, simdi=SIMDI, dizin=self.d)
        kuyruk.durum_degistir(gid, "onaylandi", dizin=self.d)
        return gid

    def http(self, kod=200, govde=b'{"id": "111_222"}', hata=None):
        def f(url, basliklar, veri):
            self.cagri.append((url, dict(basliklar), veri))
            if hata:
                raise hata
            return kod, govde
        return f

    def yayinla(self, gid, **kw):
        o = yazma.onizle(gid, ORTAM, self.d, SIMDI)
        return yazma.yayinla(gid, kw.pop("jeton", o["jeton"]), ORTAM, self.d, SIMDI, http_post=kw.pop("http", self.http()), **kw)


class KapaliTesti(Temel):
    def test_anahtar_yoksa_kapali(self):
        gid = self.onayli()
        self.assertFalse(yazma.durum({"META_SAYFA_ID": "1"}, self.d)["acik"])
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            yazma.onizle(gid, {"META_SAYFA_ID": "1", "META_SAYFA_ANAHTARI": "okuma"}, self.d)
        self.assertIn("Yazma kapalı", str(cm.exception))
        self.assertEqual(self.cagri, [])

    def test_okuma_anahtari_yazmaya_kullanilmaz(self):
        gid = self.onayli()
        with self.assertRaises(yazma.YazmaHatasi):
            yazma.onizle(gid, {"META_SAYFA_ID": "1", "META_SAYFA_ANAHTARI": "okuma"}, self.d)

    def test_ag_acik_sunucuda_kapali(self):
        gid = self.onayli()
        self.assertFalse(yazma.durum(ORTAM, self.d, loopback=False)["acik"])
        with self.assertRaises(yazma.YazmaHatasi):
            yazma.onizle(gid, ORTAM, self.d, loopback=False)

    def test_kosullar(self):
        taslak = kuyruk.ekle("facebook", "x", "", None, None, simdi=SIMDI, dizin=self.d)
        for gid, parca in ((taslak, "onaylı"), (self.onayli("instagram"), "Yalnız Facebook"), (self.onayli("linkedin"), "Yalnız Facebook")):
            with self.assertRaises(yazma.YazmaHatasi) as cm:
                yazma.onizle(gid, ORTAM, self.d, SIMDI)
            self.assertIn(parca, str(cm.exception))
        with self.assertRaises(KeyError):
            yazma.onizle("g-yok", ORTAM, self.d)


class AkisTesti(Temel):
    def test_basarili_yayin(self):
        gid = self.onayli()
        r = self.yayinla(gid)
        self.assertEqual((r["durum"], r["yayin_id"]), ("tamam", "111_222"))
        url, basl, veri = self.cagri[0]
        self.assertEqual(url, "https://graph.facebook.com/v21.0/111/feed")
        self.assertEqual(basl["Authorization"], "Bearer " + YAZ)
        self.assertNotIn(YAZ, url)
        self.assertEqual(veri.decode(), "message=Taze+hasat%0A%0A%23zeytin")
        g = kuyruk.liste(self.d)[0]
        self.assertEqual((g["durum"], g["yayin_baglantisi"]), ("yayinlandi", "https://www.facebook.com/111_222"))
        gl = yazma.gunluk_oku(self.d)
        self.assertEqual((len(gl), gl[0]["sonuc"], gl[0]["gonderi"]), (1, "tamam", gid))
        self.assertNotIn(YAZ, json.dumps(gl))
        self.assertNotIn("Taze hasat", json.dumps(gl))               # günlükte metin yok, yalnız özeti
        with self.assertRaises(yazma.YazmaHatasi):
            yazma.onizle(gid, ORTAM, self.d, SIMDI)                    # yayınlanan tekrar yayınlanmaz

    def test_jeton_kurallari(self):
        gid = self.onayli()
        o = yazma.onizle(gid, ORTAM, self.d, SIMDI)
        for kotu in ("", "abc", "123.zzz", o["jeton"] + "0"):
            with self.assertRaises(yazma.YazmaHatasi):
                yazma.yayinla(gid, kotu, ORTAM, self.d, SIMDI, http_post=self.http())
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            yazma.yayinla(gid, o["jeton"], ORTAM, self.d, SIMDI, http_post=self.http(), zaman_fn=lambda: 9e12)
        self.assertIn("süresi doldu", str(cm.exception))
        kuyruk.durum_degistir(gid, "taslak", dizin=self.d)            # metin/durum değişti: eski jeton geçersiz
        kuyruk.guncelle(gid, {"metin": "Başka metin"}, dizin=self.d)
        kuyruk.durum_degistir(gid, "onaylandi", dizin=self.d)
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            yazma.yayinla(gid, o["jeton"], ORTAM, self.d, SIMDI, http_post=self.http())
        self.assertIn("değişmiş", str(cm.exception))
        self.assertEqual(self.cagri, [])

    def test_kimlik_reddi_kesin_hata(self):
        gid = self.onayli()
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            self.yayinla(gid, http=self.http(403, b"{}"))
        self.assertIn("Hiçbir şey yayınlanmadı", str(cm.exception))
        self.assertNotIn(YAZ, str(cm.exception))
        self.assertEqual(kuyruk.liste(self.d)[0]["durum"], "onaylandi")
        self.assertNotIn("yayin_denemesi", kuyruk.liste(self.d)[0])    # kesin hata: tekrar denenebilir
        self.assertEqual(yazma.gunluk_oku(self.d)[0]["sonuc"], "reddedildi")

    def test_belirsiz_sonuc_otomatik_tekrar_yok(self):
        gid = self.onayli()
        for h in (dict(hata=ConnectionError("TimeoutError")), dict(kod=502, govde=b"")):
            with self.assertRaises(yazma.YazmaHatasi):
                self.yayinla(gid, http=self.http(**h))
            break
        g = kuyruk.liste(self.d)[0]
        self.assertEqual((g["durum"], g["yayin_denemesi"]), ("onaylandi", "belirsiz"))
        self.assertEqual(len(self.cagri), 1)                           # yeniden deneme yok
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            yazma.onizle(gid, ORTAM, self.d, SIMDI)
        self.assertIn("belirsiz", str(cm.exception))
        kuyruk.durum_degistir(gid, "yayinlandi", dizin=self.d)         # kullanıcı sayfayı kontrol edip elle işaretleyebilir

    def test_5xx_de_belirsiz(self):
        gid = self.onayli()
        with self.assertRaises(yazma.YazmaHatasi):
            self.yayinla(gid, http=self.http(502, b""))
        self.assertEqual(kuyruk.liste(self.d)[0]["yayin_denemesi"], "belirsiz")

    def test_gunluk_sinir(self):
        for i in range(yazma.GUNLUK_SINIR):
            self.yayinla(self.onayli(metin=f"gonderi {i}"))
        gid = self.onayli(metin="altıncı")
        with self.assertRaises(yazma.YazmaHatasi) as cm:
            yazma.onizle(gid, ORTAM, self.d, SIMDI)
        self.assertIn("sınır", str(cm.exception))
        self.assertEqual(yazma.durum(ORTAM, self.d, SIMDI)["bugun_yayin"], yazma.GUNLUK_SINIR)
        self.assertEqual(yazma.durum(ORTAM, self.d, datetime(2026, 12, 3))["bugun_yayin"], 0)

    def test_varsayilan_http_yeniden_denemez(self):
        calls = []
        def sahte(istek, timeout=None):
            calls.append(1)
            raise urllib.error.URLError("kesildi")
        with mock.patch.object(yazma.urllib.request, "urlopen", sahte):
            with self.assertRaises(ConnectionError):
                yazma._http_post("https://graph.facebook.com/x", {}, b"")
        self.assertEqual(len(calls), 1)


class IzolasyonTesti(unittest.TestCase):
    def test_ajanlar_ve_zamanlayici_yazmayi_iceri_almaz(self):
        for ad in ("kosucu.py", "zamanlayici.py", "kuyruk.py", "oneriler.py", "evren_istemci.py", "panel.py"):
            with open(os.path.join(KOK, ad), encoding="utf-8") as f:
                kaynak = f.read()
            self.assertIsNone(re.search(r"^\s*(import|from)\s+yazma\b", kaynak, re.M), ad)
        with open(os.path.join(KOK, "baglayicilar", "meta.py"), encoding="utf-8") as f:
            self.assertNotIn("META_YAZMA_ANAHTARI", f.read())          # okuma bağlayıcısı yazma anahtarına dokunmaz

    def test_yalniz_yazma_modulu_post_atar(self):
        with open(os.path.join(KOK, "yazma.py"), encoding="utf-8") as f:
            self.assertIn("/feed", f.read())


class ApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu
        import oneriler

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        for p in (mock.patch.object(oneriler.ortak, "DURUM_DIZINI", self.d), mock.patch.dict(os.environ, {k: v for k, v in ORTAM.items() if k != "META_SAYFA_ANAHTARI"})):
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
                return y.status, json.loads(y.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_durum_ve_onizleme_yazmaz(self):
        gid = self.onayli()
        kod, j = self.istek("/api/kuyruk")
        self.assertTrue(j["yazma"]["acik"])
        self.assertNotIn(YAZ, json.dumps(j))
        kod, o = self.istek("/api/kuyruk/yayinla", {"id": gid})
        self.assertEqual(kod, 200)
        self.assertIn("jeton", o)
        self.assertEqual(kuyruk.liste(self.d)[0]["durum"], "onaylandi")          # önizleme hiçbir şey değiştirmez
        self.assertEqual(self.istek("/api/kuyruk/yayinla", {"id": gid, "jeton": "1.x"})[0], 409)
        self.assertEqual(self.istek("/api/kuyruk/yayinla", {"id": "kotu"})[0], 400)
        self.assertEqual(self.istek("/api/kuyruk/yayinla", {"id": "g-20260101-000000-abcd"})[0], 404)


if __name__ == "__main__":
    unittest.main()
