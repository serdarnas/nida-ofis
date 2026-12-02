"""Ajan Ofisi ortak yardımcıları: yollar, ajan tablosu, olay günlüğü, durum dosyaları."""
from contextlib import contextmanager
import json
import os
import re
import shutil
import time
from datetime import datetime, timezone

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

KOK = os.path.dirname(os.path.abspath(__file__))


def dotenv_yukle(env_yolu=None):
    """Standart kütüphane ile .env dosyasını os.environ'a yükler (mevcut değişkenleri ezmez: ortam/Coolify değişkeni önceliklidir)."""
    env_yolu = env_yolu or os.path.join(KOK, ".env")
    if not os.path.isfile(env_yolu):
        return
    try:
        with open(env_yolu, encoding="utf-8") as f:
            for satir in f:
                s = satir.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                anahtar, _, deger = s.partition("=")
                anahtar = anahtar.strip()
                deger = deger.strip()
                if len(deger) >= 2 and deger[0] == deger[-1] and deger[0] in ('"', "'"):
                    deger = deger[1:-1]
                if anahtar and anahtar not in os.environ:
                    os.environ[anahtar] = deger
    except OSError:
        pass


dotenv_yukle()

# Kalıcı depolama kökü: OFIS_DATA_DIR veya DATA_DIR tanımlıysa orayı kullanır (Docker volume: /app/data).
DATA_KOK = os.environ.get("OFIS_DATA_DIR") or os.environ.get("DATA_DIR")
if DATA_KOK:
    DATA_KOK = os.path.abspath(DATA_KOK)
else:
    DATA_KOK = KOK
if DATA_KOK != KOK:
    dotenv_yukle(os.path.join(DATA_KOK, ".env"))   # Bağlantılar sayfasından girilen anahtarlar kalıcı diskte durur

# Yapılandırma: ajanlar.example.json'ı ajanlar.json olarak kopyala (ajanlar.json .gitignore'dadır).
AJANLAR_DOSYASI = os.environ.get("OFIS_AJANLAR", os.path.join(KOK, "ajanlar.json"))
AJANLAR_ORNEK = os.path.join(KOK, "ajanlar.example.json")

# Değişken çalışma verileri (Kalıcı Volume içinde yaşar)
OLAYLAR = os.path.join(DATA_KOK, "olaylar.jsonl")
DURUM_DIZINI = os.path.join(DATA_KOK, "durum")
KOSU_DIZINI = os.path.join(DATA_KOK, "kosular")
CIKTI_DIZINI = os.path.join(DATA_KOK, "cikti")
HAFIZA_DIZINI = os.path.join(DATA_KOK, "hafiza")
VERI_DIZINI = os.path.join(DATA_KOK, "veri")
DOCS_DIZINI = os.path.join(DATA_KOK, "docs")
TAKVIM_DOSYASI = os.path.join(VERI_DIZINI, "takvim.json")


def veri_dizinlerini_hazirla():
    """Tüm çalışma dizinlerini oluşturur; harici DATA_KOK varsa repo şablonlarını güvenle aktarır."""
    for d in (DURUM_DIZINI, KOSU_DIZINI, CIKTI_DIZINI, HAFIZA_DIZINI, VERI_DIZINI, DOCS_DIZINI):
        os.makedirs(d, exist_ok=True)

    if DATA_KOK != KOK:
        kaynak_veri = os.path.join(KOK, "veri")
        if os.path.isdir(kaynak_veri):
            for ad in os.listdir(kaynak_veri):
                kaynak_dosya = os.path.join(kaynak_veri, ad)
                hedef_dosya = os.path.join(VERI_DIZINI, ad)
                if os.path.isfile(kaynak_dosya) and not os.path.exists(hedef_dosya):
                    try:
                        shutil.copy2(kaynak_dosya, hedef_dosya)
                    except Exception:
                        pass
        kaynak_hafiza = os.path.join(KOK, "hafiza")
        if os.path.isdir(kaynak_hafiza):
            for ad in os.listdir(kaynak_hafiza):
                kaynak_dosya = os.path.join(kaynak_hafiza, ad)
                hedef_dosya = os.path.join(HAFIZA_DIZINI, ad)
                if os.path.isfile(kaynak_dosya) and not os.path.exists(hedef_dosya):
                    try:
                        shutil.copy2(kaynak_dosya, hedef_dosya)
                    except Exception:
                        pass
        kaynak_docs = os.path.join(KOK, "docs")
        if os.path.isdir(kaynak_docs):
            for ad in os.listdir(kaynak_docs):
                kaynak_dosya = os.path.join(kaynak_docs, ad)
                hedef_dosya = os.path.join(DOCS_DIZINI, ad)
                if os.path.isfile(kaynak_dosya) and not os.path.exists(hedef_dosya):
                    try:
                        shutil.copy2(kaynak_dosya, hedef_dosya)
                    except Exception:
                        pass


veri_dizinlerini_hazirla()

MAKS_GIRDI = 4000
MAKS_HAFIZA_EKI = 1200
AJAN_ID_DESENI = re.compile(r"^[a-z0-9-]{1,40}$")
# Oda id'si serbest (sahnede yoksa otomatik açılır) ama prompt'a ve olaylara girdiği için harf/rakam/_/- ve en çok 40 karakter.
ODA_ID_DESENI = re.compile(r"[\w-]{1,40}")


def simdi_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def bugun():
    return datetime.now().strftime("%Y-%m-%d")


class YapilandirmaHatasi(Exception):
    pass


def ajanlari_yukle():
    if not os.path.exists(AJANLAR_DOSYASI) and os.path.exists(AJANLAR_ORNEK):
        shutil.copyfile(AJANLAR_ORNEK, AJANLAR_DOSYASI)
    try:
        with open(AJANLAR_DOSYASI, encoding="utf-8") as f:
            veri = json.load(f)
    except FileNotFoundError as e:
        raise YapilandirmaHatasi(
            f"{os.path.basename(AJANLAR_DOSYASI)} yok. Önce: cp ajanlar.example.json ajanlar.json") from e
    if not isinstance(veri, dict) or not isinstance(veri.get("ajanlar"), list):
        raise YapilandirmaHatasi("ajanlar.json içinde 'ajanlar' listesi olmalı")
    tablo = {}
    for ajan in veri["ajanlar"]:
        if not AJAN_ID_DESENI.match(ajan["id"]):
            raise ValueError(f"geçersiz ajan id: {ajan['id']!r}")
        oda = ajan.get("oda") or "genel"
        if not isinstance(oda, str) or not ODA_ID_DESENI.fullmatch(oda):
            raise ValueError(f"geçersiz oda id: {oda!r} (ajan {ajan['id']})")
        kurulu = os.path.isdir(os.path.expanduser(ajan.get("cwd") or ""))
        tablo[ajan["id"]] = {**ajan, "oda": oda, "cwd": os.path.expanduser(ajan.get("cwd") or ""), "kurulu": kurulu}
    return veri, tablo


def ayarlar(veri):
    """Arayüz ayarları: kullanıcı adı (selamlama) ve marka. İkisi de isteğe bağlı."""
    a = veri.get("ayarlar") if isinstance(veri.get("ayarlar"), dict) else {}
    return {"kullanici": str(a.get("kullanici") or "")[:40], "marka": str(a.get("marka") or "Ajan Ofisi")[:40]}


@contextmanager
def dosya_kilidi(f):
    """Platform bağımsız dosya kilidi (Unix fcntl / Windows msvcrt)."""
    if fcntl is not None:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    else:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            pass
        try:
            yield
        finally:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass


def olay_yaz(olay):
    """olaylar.jsonl'e tek satır ekler (süreçler arası kilitli)."""
    satir = json.dumps({"zaman": simdi_iso(), **olay}, ensure_ascii=False)
    with open(OLAYLAR, "a", encoding="utf-8") as f:
        with dosya_kilidi(f):
            f.write(satir + "\n")
            f.flush()


def durum_yolu(ajan_id):
    return os.path.join(DURUM_DIZINI, f"{ajan_id}.json")


def durum_oku(ajan_id):
    try:
        with open(durum_yolu(ajan_id), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def durum_yaz(ajan_id, durum):
    gecici = durum_yolu(ajan_id) + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(durum, f, ensure_ascii=False, indent=1)
    os.replace(gecici, durum_yolu(ajan_id))


def surec_yasiyor(pid):
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError, OSError):
        return False
    except PermissionError:
        return True


def ajan_mesgul(ajan_id):
    """Ajan şu an koşuyor mu? Ölü süreçten kalan 'calisiyor' kaydını meşgul saymaz."""
    d = durum_oku(ajan_id)
    if not d or d.get("durum") not in ("basliyor", "calisiyor"):
        return False
    if surec_yasiyor(d.get("pid")):
        return True
    # tmux penceresi açılırken pid henüz yazılmamış olabilir
    return d.get("durum") == "basliyor" and time.time() - d.get("baslangic_ts", 0) < 30
