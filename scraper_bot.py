import html
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
import requests

# ==========================================================
# 1. CONFIGURACIÓN PRINCIPAL
# ==========================================================
NOMBRE_MARCA = "Futbolero TV"
DOMINIO_PRINCIPAL = os.environ.get("DOMINIO_WEB", "futbolerotv.live")
BOT_TOKEN_TELEGRAM = os.environ.get("MI_TOKEN_SECRETO", "").strip()
CANAL_ID_TELEGRAM = "@balonlibre"

# Ventana para cron cada 15 min: captura partidos que empiezan entre 5 y 20 min adelante
MINUTOS_MIN = 5
MINUTOS_MAX = 20
UMBRAL_VIP = 75  # Estricto: si no hay partidos VIP, el bot guarda silencio

DOMINIO_LIMPIO = DOMINIO_PRINCIPAL.replace("https://", "").replace("http://", "").strip("/")

# ==========================================================
# 2. FILTROS DE INTELIGENCIA VIP Y BLOQUEO DE SPAM
# ==========================================================
PALABRAS_BLOQUEADAS = [
    # Categorías menores / femeninas
    "femenino", "femenina", "women", "fem", "sub 20", "sub 19", "sub 17",
    "u20", "u19", "u17", "u21", "u23", "reserva", "reserves", "juvenil",
    "youth", "futsal", "playa", "beach", "b team", "castilla", "barca atletic",
    # Bloqueo de apuestas / spam inyectado por APIs externas
    "1xbet", "bet365", "betano", "apuesta", "apuestas", "casino", "bono",
    "promo", "promocion", "registrate", "cuota", "sorteo", "gratis aqui"
]

# TIER 1 (+55 pts c/u): Gigantes globales, efecto Messi/CR7 y líderes de tráfico
TIER_1 = [
    # Europa Top
    "real madrid", "barcelona", "fc barcelona", "atletico madrid", "atletico de madrid",
    "manchester city", "manchester united", "liverpool", "arsenal", "chelsea",
    "psg", "paris saint germain", "bayern munich", "bayern munchen",
    "inter milan", "inter de milan", "ac milan", "juventus",
    # Arabia Saudita (CR7) y MLS (Messi)
    "al nassr", "inter miami",
    # Sudamérica Top
    "boca juniors", "river plate",
    "flamengo", "palmeiras", "corinthians",
    "alianza lima", "universitario",
    "atletico nacional", "millonarios",
    "nacional", "penarol", "colo colo",
    # México Top
    "club america", "chivas", "guadalajara", "cruz azul",
    # Selecciones Top
    "argentina", "brasil", "brazil", "peru", "colombia", "uruguay",
    "mexico", "chile", "ecuador", "espana", "spain", "francia", "france",
    "inglaterra", "england", "alemania", "germany", "portugal", "italia", "italy"
]

# TIER 2 (+35 pts c/u): Grandes por país (disparan en clásicos, copas o con 6+ señales)
TIER_2 = [
    # Argentina
    "racing club", "independiente", "san lorenzo", "rosario central", "newells", "estudiantes",
    # Perú
    "sporting cristal", "melgar",
    # Colombia
    "america de cali", "junior", "santa fe", "deportivo cali", "independiente medellin",
    # Chile
    "universidad de chile", "u de chile", "universidad catolica",
    # Ecuador
    "barcelona sc", "barcelona guayaquil", "ldu quito", "liga de quito", "emelec", "independiente del valle",
    # Brasil
    "sao paulo", "santos", "fluminense", "botafogo", "gremio", "internacional",
    "atletico mineiro", "cruzeiro", "vasco da gama",
    # Paraguay / Bolivia / Venezuela
    "olimpia", "cerro porteno", "libertad",
    "bolivar", "the strongest",
    "caracas", "deportivo tachira",
    # México / Norteamérica / Centroamérica
    "pumas", "tigres", "monterrey", "toluca", "pachuca", "leon",
    "la galaxy", "lafc",
    "saprissa", "alajuelense", "herediano",
    "motagua", "comunicaciones", "municipal",
    # Europa (Resto de grandes)
    "sevilla", "real betis", "athletic bilbao", "athletic club", "real sociedad",
    "tottenham", "newcastle", "aston villa",
    "napoli", "as roma", "roma", "lazio", "atalanta",
    "borussia dortmund", "bayer leverkusen", "rb leipzig",
    "marsella", "marseille", "olympique lyon",
    "benfica", "porto", "sporting cp", "sporting lisboa",
    "ajax", "psv", "feyenoord",
    "galatasaray", "fenerbahce", "celtic", "rangers",
    # Arabia Saudita (Rivales directos de CR7)
    "al hilal", "al ittihad", "al ahli"
]

TORNEOS_VIP = [
    "champions league", "libertadores", "sudamericana", "europa league",
    "eliminatorias", "mundial", "world cup", "copa america", "eurocopa",
    "final", "semifinal", "cuartos de final", "clasico", "superclasico"
]

# ==========================================================
# 3. FUENTES DE AGENDA (TU WORKER PRIMERO)
# ==========================================================
FUENTES_AGENDA = [
    "https://clima-app.vilma199474.workers.dev/",
    "https://api.wqxag.com/diaries.json",
    "https://la18hd.su/eventos/json/agenda123.json",
    "https://agenda18.com/agenda.json",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return f" {t} "


def parsear_fecha_utc(d):
    # 1) Intenta campo ISO directo (ej. clima-app: "2026-12-05T20:00:00Z")
    for campo in ("datetime", "dateTime", "start", "startTime", "utcDate"):
        val = d.get(campo)
        if isinstance(val, str) and "T" in val:
            try:
                iso = val.strip().replace("Z", "+00:00")
                dt = datetime.fromisoformat(iso)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass

    # 2) Respaldo: fecha + hora separadas (asume UTC-5 Perú)
    fecha = d.get("date") or d.get("diary_date") or d.get("date_diary") or ""
    hora = d.get("time") or d.get("diary_time") or d.get("diary_hour") or ""
    if fecha and hora:
        try:
            hora_limpia = str(hora).strip()[:5]
            dt_local = datetime.strptime(f"{str(fecha).strip()[:10]} {hora_limpia}", "%Y-%m-%d %H:%M")
            return dt_local.replace(tzinfo=timezone(timedelta(hours=-5))).astimezone(timezone.utc)
        except Exception:
            pass

    return None


def evaluar_vip(liga, local, visita, num_servidores):
    texto = normalizar(f"{local} {visita}")
    liga_norm = normalizar(liga)
    todo = texto + liga_norm

    # Descarte inmediato por spam, apuestas o categorías menores
    if any(f" {b} " in todo for b in PALABRAS_BLOQUEADAS):
        return 0

    puntos = 0
    hits_t1 = {eq for eq in TIER_1 if f" {eq} " in texto}
    hits_t2 = {eq for eq in TIER_2 if f" {eq} " in texto}

    # Caso especial: "America" en Liga MX (sin confundir con Copa America)
    if " america " in texto and (" mx " in liga_norm or " mexico " in liga_norm):
        hits_t1.add("club america")

    puntos += min(len(hits_t1), 2) * 55
    puntos += min(len(hits_t2), 2) * 35

    if num_servidores >= 6:
        puntos += 30
    elif num_servidores >= 4:
        puntos += 20

    if any(f" {t} " in todo for t in TORNEOS_VIP):
        puntos += 30

    return puntos


def extraer_partidos_vip():
    timestamp = int(time.time() * 1000)
    datos_json = None

    for url_fuente in FUENTES_AGENDA:
        try:
            sep = "&" if "?" in url_fuente else "?"
            res = requests.get(f"{url_fuente}{sep}_={timestamp}", headers=HEADERS, timeout=12)
            res.raise_for_status()
            data = res.json()
            if isinstance(data, dict):
                data = data.get("data") or data.get("record") or data.get("response") or []
            if isinstance(data, list) and len(data) > 0:
                datos_json = data
                print(f"[*] Fuente activa: {url_fuente} ({len(data)} registros)")
                break
        except Exception as e:
            print(f"[!] Fallo fuente {url_fuente}: {e}")
            continue

    if not datos_json:
        return []

    ahora_utc = datetime.now(timezone.utc)
    partidos_vip = {}

    for item in datos_json:
        d = item.get("attributes", item) if isinstance(item, dict) else {}
        estado = str(d.get("status", "")).lower()
        if "finalizado" in estado or "terminado" in estado or "finished" in estado:
            continue

        dt_utc = parsear_fecha_utc(d)
        if not dt_utc:
            continue

        # Minutos que faltan para el pitazo inicial
        min_faltantes = (dt_utc - ahora_utc).total_seconds() / 60.0
        if not (MINUTOS_MIN <= min_faltantes < MINUTOS_MAX):
            continue

        # Extraer liga y equipos
        home = str(d.get("homeTeam") or "").strip()
        away = str(d.get("awayTeam") or "").strip()
        liga = str(d.get("league") or d.get("competition") or "Fútbol").strip()
        titulo = str(d.get("title") or d.get("diary_description") or "").strip()

        if not home and titulo:
            encuentro = titulo
            if ":" in titulo:
                liga, encuentro = [p.strip() for p in titulo.split(":", 1)]
            if " vs " in encuentro.lower():
                partes = re.split(r"\s+vs\s+", encuentro, flags=re.IGNORECASE)
                home, away = partes[0].strip(), partes[1].strip()
            else:
                home = encuentro

        if not home:
            continue

        servers = d.get("servers") or d.get("embeds") or []
        num_servidores = len(servers) if isinstance(servers, list) else 0

        puntaje = evaluar_vip(liga, home, away, num_servidores)
        if puntaje < UMBRAL_VIP:
            continue

        clave = f"{dt_utc.strftime('%Y%m%d%H%M')}_{re.sub(r'[^a-z0-9]', '', normalizar(home + away))}"
        if clave not in partidos_vip or puntaje > partidos_vip[clave]["score"]:
            partidos_vip[clave] = {
                "datetime_obj": dt_utc,
                "min_faltantes": int(round(min_faltantes)),
                "league": liga,
                "homeTeam": home,
                "awayTeam": away,
                "servers": num_servidores,
                "score": puntaje,
            }

    resultado = list(partidos_vip.values())
    resultado.sort(key=lambda x: (-x["score"], x["datetime_obj"]))
    return resultado


def notificar_telegram(partidos):
    if not BOT_TOKEN_TELEGRAM:
        print("[!] Falta la variable de entorno MI_TOKEN_SECRETO.")
        return

    if not partidos:
        print("[*] Sin partidos VIP en la ventana de 5-20 minutos. Silencio.")
        return

    tz_pe = timezone(timedelta(hours=-5))
    tz_ar = timezone(timedelta(hours=-3))
    tz_mx = timezone(timedelta(hours=-6))

    url_utm = f"https://{DOMINIO_LIMPIO}/?utm_source=telegram&utm_medium=canal&utm_campaign=alerta_vip_10m"

    for p in partidos[:3]:  # Máximo 3 alertas simultáneas para evitar spam
        dt = p["datetime_obj"]
        h_pe = dt.astimezone(tz_pe).strftime("%H:%M")
        h_ar = dt.astimezone(tz_ar).strftime("%H:%M")
        h_mx = dt.astimezone(tz_mx).strftime("%H:%M")

        liga = html.escape(p["league"])
        local = html.escape(p["homeTeam"])
        visita = html.escape(p["awayTeam"])
        duelo = f"{local} vs {visita}" if visita else local
        mins = max(1, p["min_faltantes"])

        mensaje = (
            f"🔴 <b>¡EN {mins} MINUTOS! · PARTIDO VIP</b>\n\n"
            f"🏆 <b>{liga}</b>\n"
            f"⚽ <b>{duelo}</b>\n"
            f"⏰ {h_pe} PE/CO · {h_ar} AR/UY · {h_mx} MX\n\n"
            f"⚡ <i>Señales HD activas y enlaces de respaldo sin cortes</i>\n"
            f"👇 <b>Entra ahora antes de que inicie:</b>"
        )

        res = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN_TELEGRAM}/sendMessage",
            json={
                "chat_id": CANAL_ID_TELEGRAM,
                "text": mensaje,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "📺 VER PARTIDO EN VIVO HD", "url": url_utm}]
                    ]
                },
            },
            timeout=10,
        )
        print(f"[*] Enviado '{duelo}' (Score {p['score']}) -> HTTP {res.status_code}")
        time.sleep(1)


if __name__ == "__main__":
    vip = extraer_partidos_vip()
    print(f"[*] Partidos VIP detectados: {len(vip)}")
    notificar_telegram(vip)
