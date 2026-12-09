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

# Ventana obligatoria para cron cada 15 min: cubre todos los partidos sin huecos (5 a 20 min antes)
MINUTOS_MIN = 5
MINUTOS_MAX = 20
MAX_ALERTAS_POR_EJECUCION = 3

DOMINIO_LIMPIO = DOMINIO_PRINCIPAL.replace("https://", "").replace("http://", "").strip("/")

# ==========================================================
# 2. FILTROS VIP Y BLOQUEO DE SPAM / CATEGORÍAS MENORES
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

# TIER 1: DISPARAN SIEMPRE (sin depender de rival, torneo ni servidores)
TIER_1 = [
    # Europa Top
    "real madrid", "fc barcelona", "atletico madrid", "atletico de madrid",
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
    "club nacional", "nacional montevideo", "penarol", "colo colo",
    # México Top
    "club america", "chivas", "guadalajara", "cruz azul",
    # Selecciones Top
    "argentina", "brasil", "brazil", "peru", "colombia", "uruguay",
    "mexico", "chile", "ecuador", "espana", "spain", "francia", "france",
    "inglaterra", "england", "alemania", "germany", "portugal", "italia", "italy"
]

# TIER 2: SOLO DISPARAN SI:
#   a) Juegan contra otro TIER 2 (clásico / duelo fuerte)
#   b) Es un TORNEO VIP (Libertadores, Champions, Final, etc.)
#   c) El partido tiene 6 o más servidores activos (demanda alta comprobada)
TIER_2 = [
    # Argentina
    "racing club", "independiente", "san lorenzo", "rosario central", "newells", "estudiantes",
    # Perú
    "sporting cristal", "melgar", "cienciano",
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
    # 1) Intenta campo ISO directo (ej. clima-app: "2026-12-06T20:00:00Z")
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


def clasificar_equipo(equipo_norm, liga_norm):
    """Devuelve 1 si es TIER 1, 2 si es TIER 2, o 0 si no está en listas."""
    eq_limpio = equipo_norm.strip()
    if not eq_limpio:
        return 0

    # 1) Barcelona de Ecuador (TIER 2) vs FC Barcelona de España (TIER 1)
    if " barcelona " in equipo_norm:
        if any(x in equipo_norm for x in (" barcelona sc ", " guayaquil ")) or any(
            x in liga_norm for x in (" ecuador ", " ligapro ")
        ):
            return 2
        return 1

    # 2) Club América de México (TIER 1) sin confundir con América de Cali (TIER 2)
    if eq_limpio == "america" or " america mx " in equipo_norm or " club america " in equipo_norm:
        return 1

    # 3) Nacional de Uruguay (TIER 1) sin confundir con Nacional Potosí o El Nacional
    if eq_limpio == "nacional" and not any(x in liga_norm for x in (" bolivia ", " ecuador ", " paraguay ")):
        return 1

    # 4) Búsqueda estándar en TIER 1 y TIER 2
    if any(f" {club} " in equipo_norm for club in TIER_1):
        return 1
    if any(f" {club} " in equipo_norm for club in TIER_2):
        return 2

    return 0


def evaluar_vip(liga, local, visita, num_servidores):
    """
    Devuelve (es_vip: bool, prioridad: int, motivo: str).
    - TIER 1: SIEMPRE dispara.
    - TIER 2: solo si juega vs otro TIER 2, es TORNEO VIP o tiene 6+ servidores.
    - Otros: solo si es TORNEO VIP con 6+ servidores.
    """
    local_norm = normalizar(local)
    visita_norm = normalizar(visita)
    liga_norm = normalizar(liga)
    todo = local_norm + visita_norm + liga_norm

    if any(f" {b} " in todo for b in PALABRAS_BLOQUEADAS):
        return False, 0, "bloqueado"

    t_local = clasificar_equipo(local_norm, liga_norm)
    t_visita = clasificar_equipo(visita_norm, liga_norm)
    es_torneo_vip = any(f" {t} " in todo for t in TORNEOS_VIP)

    cant_t1 = int(t_local == 1) + int(t_visita == 1)
    cant_t2 = int(t_local == 2) + int(t_visita == 2)

    # REGLA 1: Al menos un equipo TIER 1 -> SIEMPRE envía
    if cant_t1 >= 1:
        prioridad = (cant_t1 * 100) + (cant_t2 * 30) + (25 if es_torneo_vip else 0) + min(num_servidores, 10)
        return True, prioridad, f"TIER_1({cant_t1})"

    # REGLA 2: Equipos TIER 2 -> requieren otro TIER 2, torneo VIP o 6+ servidores
    if cant_t2 >= 2:
        prioridad = 85 + (20 if es_torneo_vip else 0) + min(num_servidores, 10)
        return True, prioridad, "CLASICO_TIER_2"

    if cant_t2 == 1 and es_torneo_vip:
        prioridad = 75 + min(num_servidores, 10)
        return True, prioridad, "TIER_2_TORNEO_VIP"

    if cant_t2 == 1 and num_servidores >= 6:
        prioridad = 70 + min(num_servidores, 10)
        return True, prioridad, f"TIER_2_DEMANDA({num_servidores}srv)"

    # REGLA 3: Partido fuera de listas pero en torneo VIP con alta demanda real
    if es_torneo_vip and num_servidores >= 6:
        prioridad = 65 + min(num_servidores, 10)
        return True, prioridad, f"TORNEO_VIP_DEMANDA({num_servidores}srv)"

    return False, 0, "no_cumple_criterio"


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
        print("[!] Ninguna fuente devolvió partidos.")
        return []

    ahora_utc = datetime.now(timezone.utc)
    partidos_vip = {}
    en_ventana = 0

    for item in datos_json:
        d = item.get("attributes", item) if isinstance(item, dict) else {}
        estado = str(d.get("status", "")).lower()
        if "finalizado" in estado or "terminado" in estado or "finished" in estado:
            continue

        dt_utc = parsear_fecha_utc(d)
        if not dt_utc:
            continue

        min_faltantes = (dt_utc - ahora_utc).total_seconds() / 60.0
        if not (MINUTOS_MIN <= min_faltantes < MINUTOS_MAX):
            continue

        en_ventana += 1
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

        es_vip, prioridad, motivo = evaluar_vip(liga, home, away, num_servidores)
        duelo_log = f"{home} vs {away}" if away else home

        if not es_vip:
            print(f"[-] Descartado ({motivo}): {duelo_log} [{liga}] ({num_servidores} srv, faltan {int(min_faltantes)}m)")
            continue

        print(f"[+] APROBADO ({motivo} | prio {prioridad}): {duelo_log} [{liga}] ({num_servidores} srv, faltan {int(min_faltantes)}m)")

        clave = f"{dt_utc.strftime('%Y%m%d%H%M')}_{re.sub(r'[^a-z0-9]', '', normalizar(home + away))}"
        if clave not in partidos_vip or prioridad > partidos_vip[clave]["priority"]:
            partidos_vip[clave] = {
                "datetime_obj": dt_utc,
                "min_faltantes": int(round(min_faltantes)),
                "league": liga,
                "homeTeam": home,
                "awayTeam": away,
                "servers": num_servidores,
                "priority": prioridad,
                "motivo": motivo,
            }

    print(f"[*] En ventana ({MINUTOS_MIN}-{MINUTOS_MAX} min): {en_ventana} | Aprobados VIP: {len(partidos_vip)}")
    resultado = list(partidos_vip.values())
    resultado.sort(key=lambda x: (-x["priority"], x["datetime_obj"]))
    return resultado


def notificar_telegram(partidos):
    if not BOT_TOKEN_TELEGRAM:
        print("[!] Falta la variable de entorno MI_TOKEN_SECRETO.")
        return

    if not partidos:
        print("[*] Sin partidos VIP en esta franja. Silencio.")
        return

    tz_pe = timezone(timedelta(hours=-5))
    tz_ar = timezone(timedelta(hours=-3))
    tz_mx = timezone(timedelta(hours=-6))

    url_utm = f"https://{DOMINIO_LIMPIO}/?utm_source=telegram&utm_medium=canal&utm_campaign=alerta_vip_10m"

    for p in partidos[:MAX_ALERTAS_POR_EJECUCION]:
        dt = p["datetime_obj"]
        h_pe = dt.astimezone(tz_pe).strftime("%H:%M")
        h_ar = dt.astimezone(tz_ar).strftime("%H:%M")
        h_mx = dt.astimezone(tz_mx).strftime("%H:%M")

        liga = html.escape(p["league"])
        local = html.escape(p["homeTeam"])
        visita = html.escape(p["awayTeam"])
        duelo = f"{local} vs {visita}" if visita else local
        duelo_titulo = f"{local.upper()} vs {visita.upper()}" if visita else local.upper()
        mins = max(1, p["min_faltantes"])

        mensaje = (
            f"🟢 <b>{duelo_titulo} — EN {mins} MIN (HD)</b>\n\n"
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
        print(f"[*] Enviado '{duelo}' ({p['motivo']}) -> HTTP {res.status_code}")
        time.sleep(1)


if __name__ == "__main__":
    vip = extraer_partidos_vip()
    notificar_telegram(vip)
