"""Instagram paylaşım robotu. Zamanı gelen kayıtları plan.json'dan paylaşır.

Aynı şeyi iki kez paylaşmamak için her kayıt, yayınlanmadan ÖNCE "deneniyor" olarak
kaydedilip gönderilir (KAYDET_KOMUTU). Yarıda kalan kayıt kendiliğinden yeniden denenmez.
"""
import datetime as dt, json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
API = os.environ.get("IG_API", "https://graph.facebook.com/v27.0")
PLAN = os.environ.get("PLAN", "plan.json")
TR = dt.timezone(dt.timedelta(hours=3))
GECIKME = dt.timedelta(hours=3)   # bundan eski kayıt paylaşılmaz, "kaçtı" olur
BEKLE = int(os.environ.get("BEKLE", "20"))

class Hata(Exception): pass

def cagir(yontem, yol, **p):
    p["access_token"] = os.environ["IG_TOKEN"]
    veri = urllib.parse.urlencode(p)
    url = f"{API}/{yol}"
    if yontem == "GET": istek = urllib.request.Request(f"{url}?{veri}")
    else: istek = urllib.request.Request(url, data=veri.encode(), method="POST")
    try:
        with urllib.request.urlopen(istek, timeout=60) as c: return json.load(c)
    except urllib.error.HTTPError as e:
        # Anahtar adreste geçtiği için yalnız Meta'nın mesajı yazılır
        try: m = json.loads(e.read())["error"].get("message", "")
        except Exception: m = ""
        raise Hata(f"{yontem} {yol}: HTTP {e.code} {m}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise Hata(f"{yontem} {yol}: bağlantı hatası {getattr(e, 'reason', e)}") from None

def hesap():
    # Unified login anahtarı birden çok hesabı kapsayabilir: yalnız beklenen hesap seçilir
    beklenen = os.environ.get("IG_KULLANICI", "pofikomix")
    for h in cagir("GET", "me/assigned_instagram_accounts", fields="id,username").get("data", []):
        if h.get("username") == beklenen: return h["id"]
    raise Hata(f"Anahtar {beklenen} hesabını kapsamıyor")

def hazirla(uid, k):
    url = os.environ["MEDYA_URL"].rstrip("/") + "/" + urllib.parse.quote(k["dosya"])
    if k["tur"] == "reels":
        p = dict(media_type="REELS", video_url=url, caption=k["metin"], share_to_feed="true")
        if k.get("yapay_ses"): p["is_ai_generated"] = "true"
        if k.get("kapak"): p["cover_url"] = os.environ["MEDYA_URL"].rstrip("/") + "/" + urllib.parse.quote(k["kapak"])
    else: p = dict(media_type="STORIES", image_url=url)
    cid = cagir("POST", f"{uid}/media", **p)["id"]
    son = time.time() + 300
    while True:
        d = cagir("GET", cid, fields="status_code").get("status_code")
        if d == "FINISHED": return cid
        if d in ("ERROR", "EXPIRED"): raise Hata(f"Instagram dosyayı işleyemedi: {d}")
        if time.time() > son: raise Hata("Instagram 5 dakikada hazırlayamadı")
        time.sleep(BEKLE)

def kaydet(plan, mesaj):
    with open(PLAN, "w", encoding="utf-8", newline="\n") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1); f.write("\n")
    k = os.environ.get("KAYDET_KOMUTU")
    if k: subprocess.run(k.split() + [mesaj], check=True)

def zaman(k): return dt.datetime.strptime(k["zaman"], "%Y-%m-%d %H:%M").replace(tzinfo=TR)

def paylas(plan, simdi):
    hata = False
    for k in plan:
        if k["durum"] == "bekliyor" and zaman(k) + GECIKME < simdi:
            k["durum"] = "kaçtı"; hata = True; print("KAÇTI", k["id"]); kaydet(plan, f"{k['id']} kaçtı")
    sira = sorted((k for k in plan if k["durum"] == "bekliyor" and zaman(k) <= simdi), key=zaman)
    if not sira: print("Zamanı gelen paylaşım yok."); return hata
    uid = hesap()
    for k in sira:
        try: cid = hazirla(uid, k)
        except Hata as e:   # henüz yayınlanmadı: sonraki turda yeniden denenir
            print("HATA", k["id"], e); hata = True; continue
        k["durum"] = "deneniyor"; kaydet(plan, f"{k['id']} deneniyor")
        try: k["medya_id"] = cagir("POST", f"{uid}/media_publish", creation_id=cid)["id"]
        except Hata as e:
            print("BELİRSİZ, elle bak:", k["id"], e); hata = True; continue
        k["durum"] = "paylaşıldı"; kaydet(plan, f"{k['id']} paylaşıldı"); print("PAYLAŞILDI", k["id"])
    return hata

def dene(plan):
    """Anahtarı ve bir reels + bir hikâyeyi yayınlamadan sınar."""
    uid = hesap(); print("Hesap doğru.")
    for tur in ("reels", "hikaye"):
        k = next((k for k in plan if k["tur"] == tur and k["durum"] == "bekliyor"), None)
        if k: hazirla(uid, k); print("Hazırlandı, YAYINLANMADI:", k["id"])

def oku(): return json.load(open(PLAN, encoding="utf-8"))

def nobet(saat):
    """GitHub zamanlayıcısı seyrek çalıştığı için: uyanınca nöbette kalır, sıradakileri saatinde paylaşır."""
    bitis = dt.datetime.now(TR) + dt.timedelta(hours=saat); hata = False
    while True:
        # Bilgisayardan gelen plan değişikliği alınır; alınamazsa eldeki planla paylaşma, çift paylaşım olmasın
        if subprocess.run(["git", "pull", "-q", "--ff-only"]).returncode == 0:
            hata = paylas(oku(), dt.datetime.now(TR))
        else: hata = True; print("Plan güncellenemedi")
        simdi = dt.datetime.now(TR)
        kalan = [zaman(k) for k in oku() if k["durum"] == "bekliyor"]
        if not kalan or min(kalan) >= bitis or simdi >= bitis: return hata
        time.sleep(max(20, min(600, (min(kalan) - simdi).total_seconds() + 5) if min(kalan) > simdi else 300))

def yakin(saat=6):
    """6 saat içinde bekleyen paylaşım var mı?"""
    return any(k["durum"] == "bekliyor" and zaman(k) <= dt.datetime.now(TR) + dt.timedelta(hours=saat) for k in oku())

if __name__ == "__main__":
    if sys.argv[1:] == ["yakin"]: sys.exit(0 if yakin() else 1)
    plan = json.load(open(PLAN, encoding="utf-8"))
    try:
        if sys.argv[1:] == ["dene"]: dene(plan)
        elif os.environ.get("YAYIN") != "acik": print("Yayın kapalı, hiçbir şey paylaşılmadı.")
        elif sys.argv[1:] == ["nobet"]: sys.exit(1 if nobet(float(os.environ.get("NOBET", "5"))) else 0)
        elif paylas(plan, dt.datetime.now(TR)): sys.exit(1)
    except Hata as e: sys.exit(f"HATA {e}")
