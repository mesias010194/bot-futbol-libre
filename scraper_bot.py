import requests
import re
import time
import os
from datetime import datetime, timedelta, timezone

# ==========================================================
# 1. CONFIGURACIÓN RÁPIDA (CAMBIA TU DOMINIO AQUÍ)
# ==========================================================
NOMBRE_MARCA = "Futbolero TV"
DOMINIO_PRINCIPAL = os.environ.get("DOMINIO_WEB", "futbolerotv.live")  # Cambia solo esto si migras
BOT_TOKEN_TELEGRAM = os.environ.get("MI_TOKEN_SECRETO")
CANAL_ID_TELEGRAM = "@balonlibre"

MAX_PARTIDOS_MENSAJE = 8   # Cantidad máxima de partidos por mensaje
PUNTAJE_MINIMO = 10        # Mínimo de puntos para salir en el canal (evita relleno)
VENTANA_HORAS_ADELANTE = 6 # Solo partidos que empiezan en las próximas 6 horas

# Limpia automáticamente el dominio (evita errores de https:// duplicado)
DOMINIO_LIMPIO = DOMINIO_PRINCIPAL.replace("https://", "").replace("http://", "").strip("/")

# ==========================================================
# 2. PRIORIDAD DE TUS 20 LIGAS Y CLUBES IMPORTANTES
# ==========================================================
# Nivel 1 (+15 pts): Torneos internacionales de máxima audiencia
LIGAS_NIVEL_1 = [
    "champions", "campeones de la uefa", "libertadores", "sudamericana",
    "eliminatorias", "conmebol", "copa américa", "copa america", "mundial"
]

# Nivel 2 (+10 pts): Ligas principales de Europa y América
LIGAS_NIVEL_2 = [
    "laliga", "la liga", "españa", "copa del rey",
    "premier league", "fa cup", "liga 1", "perú", "peru",
    "liga profesional", "brasileir", "serie a brasil", "liga mx"
]

# Nivel 3 (+6 pts): Ligas regionales clave y copas
LIGAS_NIVEL_3 = [
    "betplay", "colombia", "campeonato chileno", "chile",
    "ligapro", "ecuador", "campeonato uruguayo", "uruguay",
    "copa argentina", "mls", "concacaf", "leagues cup"
]

# Nivel 4 (+3 pts): Resto de Sudamérica y Centroamérica
LIGAS_NIVEL_4 = [
    "paraguay", "apf", "bolivia", "fbf", "futve", "venezuela",
    "centroamérica", "centroamerica", "costa rica", "guatemala", "honduras", "el salvador"
]

# Clubes y selecciones que disparan la prioridad (+12 pts cada uno)
CLUBES_Y_SELECCIONES_VIP = [
    # Perú
    "universitario", "alianza lima", "sporting cristal", "melgar", "cienciano",
    # España (LaLiga)
    "real madrid", "barcelona", "atlético de madrid", "atletico madrid", "athletic", "sevilla", "betis", "villarreal",
    # Inglaterra (Premier)
    "manchester city", "liverpool", "arsenal", "chelsea", "manchester united", "tottenham", "aston villa", "newcastle",
    # Argentina y Brasil
    "boca juniors", "river plate", "racing", "independiente", "san lorenzo", "estudiantes", "vélez", "velez",
    "flamengo", "palmeiras", "são paulo", "sao paulo", "corinthians", "botafogo", "fluminense", "gremio", "internacional",
    # México, Sudamérica y MLS
    "américa", "america", "chivas", "guadalajara", "cruz azul", "pumas", "tigres", "monterrey", "toluca",
    "atletico nacional", "millonarios", "colo colo", "u de chile", "peñarol", "nacional", "liga de quito", "barcelona sc",
    "olimpia", "cerro porteño", "bolívar", "bolivar", "inter miami",
    # Otros gigantes europeos
    "bayern", "dortmund", "psg", "paris saint", "inter", "milan", "juventus", "napoli",
    # Selecciones
    "perú", "peru", "argentina", "brasil", "colombia", "uruguay", "chile", "ecuador", "paraguay", "bolivia", "venezuela",
    "méxico", "mexico", "españa", "francia", "inglaterra", "alemania", "portugal"
]

PALABRAS_EXCLUIR = [
    "femenino", "femenina", "women", "reserva", "sub-20", "sub 20", "u20",
    "u19", "u21", "u23", "juvenil", "amistoso"
]

# ==========================================================
# 3. FUENTES DE AGENDA
# ==========================================================
FUENTES_AGENDA = [
    "https://api.wqxag.com/diaries.json",
    "https://la18hd.su/eventos/json/agenda123.json",
    "https://agenda18.com/agenda.json",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}

def procesar_fecha(fecha_str, hora_str):
    try:
        hora_str = str(hora_str)[:5] if hora_str else "00:00"
        fecha_obj = datetime.strptime(f"{fecha_str} {hora_str}", "%Y-%m-%d %H:%M")
        tz_origen = timezone(timedelta(hours=-5))
        utc_obj = fecha_obj.replace(tzinfo=tz_origen).astimezone(timezone.utc)
        return utc_obj.strftime("%Y-%m-%dT%H:%M:%SZ"), utc_obj
    except Exception:
        now_utc = datetime.now(timezone.utc)
        return now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc

def calcular_importancia(liga, local, visita):
    t_liga = liga.lower()
    t_local = local.lower()
    t_visita = visita.lower()
    t_total = f"{t_liga} {t_local} {t_visita}"

    puntaje = 0

    if any(p in t_total for p in PALABRAS_EXCLUIR):
        puntaje -= 18

    if any(l in t_liga for l in LIGAS_NIVEL_1):
        puntaje += 15
    elif any(l in t_liga for l in LIGAS_NIVEL_2):
        puntaje += 10
    elif any(l in t_liga for l in LIGAS_NIVEL_3):
        puntaje += 6
    elif any(l in t_liga for l in LIGAS_NIVEL_4):
        puntaje += 3

    for club in CLUBES_Y_SELECCIONES_VIP:
        if club in t_local:
            puntaje += 12
            break
    for club in CLUBES_Y_SELECCIONES_VIP:
        if club in t_visita:
            puntaje += 12
            break

    return puntaje

def extraer_partidos():
    timestamp = int(time.time() * 1000)
    datos_json = None

    for url_fuente in FUENTES_AGENDA:
        try:
            res = requests.get(f"{url_fuente}?_={timestamp}", headers=HEADERS, timeout=10)
            res.raise_for_status()
            data = res.json()
            if isinstance(data, dict):
                data = data.get("data", data.get("record", data.get("response", [])))
            if isinstance(data, list) and len(data) > 0:
                datos_json = data
                break
        except Exception:
            continue

    if not datos_json:
        return []

    partidos_agrupados = {}
    ahora_utc = datetime.now(timezone.utc)
    limite_adelante_min = -(VENTANA_HORAS_ADELANTE * 60)

    for item in datos_json:
        d = item.get("attributes", item)
        titulo = d.get("title", d.get("diary_description", "")).strip()
        fecha = d.get("date", d.get("diary_date", d.get("date_diary", "")))
        hora = d.get("time", d.get("diary_time", d.get("diary_hour", "")))
        estado = str(d.get("status", "")).lower()

        if not titulo or "finalizado" in estado or "terminado" in estado:
            continue

        dt_str, dt_utc = procesar_fecha(fecha, hora)
        min_transcurridos = (ahora_utc - dt_utc).total_seconds() / 60

        # Solo partidos en vivo (hasta 90 min) o que empiecen en las próximas 6 horas
        if min_transcurridos > 90 or min_transcurridos < limite_adelante_min:
            continue

        liga = "Fútbol"
        encuentro = titulo
        if ":" in titulo:
            liga, encuentro = [p.strip() for p in titulo.split(":", 1)]

        home_team, away_team = encuentro, ""
        if " vs " in encuentro.lower():
            equipos = re.split(r'\s+vs\s+', encuentro, flags=re.IGNORECASE)
            home_team, away_team = equipos[0].strip(), equipos[1].strip()

        puntaje = calcular_importancia(liga, home_team, away_team)
        if puntaje < PUNTAJE_MINIMO:
            continue

        clave = f"{dt_str}_{re.sub(r'[^a-z0-9]', '', encuentro.lower())}"
        if clave not in partidos_agrupados:
            partidos_agrupados[clave] = {
                "datetime_obj": dt_utc,
                "league": liga,
                "homeTeam": home_team,
                "awayTeam": away_team,
                "score": puntaje
            }

    partidos = list(partidos_agrupados.values())
    partidos.sort(key=lambda x: (-x["score"], x["datetime_obj"]))
    return partidos

def notificar_telegram(partidos):
    if not partidos:
        print("[*] Sin partidos importantes en esta franja. No se envía mensaje.")
        return

    tz_pe = timezone(timedelta(hours=-5))  # Perú / Colombia / Ecuador
    tz_ar = timezone(timedelta(hours=-3))  # Argentina / Uruguay / Brasil
    tz_mx = timezone(timedelta(hours=-6))  # México (CDMX)

    hora_actual_pe = datetime.now(timezone.utc).astimezone(tz_pe).hour

    if hora_actual_pe < 12:
        encabezado = f"⚽ <b>{NOMBRE_MARCA.upper()} ▷ Agenda de la Mañana</b>\n"
        campana = "agenda_manana"
    elif hora_actual_pe < 17:
        encabezado = f"🔴 <b>{NOMBRE_MARCA.upper()} ▷ Partidos de la Tarde</b>\n"
        campana = "agenda_tarde"
    else:
        encabezado = f"🔥 <b>{NOMBRE_MARCA.upper()} ▷ Jornada Estelar de Noche</b>\n"
        campana = "agenda_noche"

    url_utm = (
        f"https://{DOMINIO_LIMPIO}/"
        f"?utm_source=telegram&utm_medium=canal&utm_campaign={campana}"
    )

    mensaje = encabezado + "<i>Señales en vivo HD y Modo Multipantallas</i>\n\n"

    for p in partidos[:MAX_PARTIDOS_MENSAJE]:
        dt = p["datetime_obj"]
        h_pe = dt.astimezone(tz_pe).strftime("%H:%M")
        h_ar = dt.astimezone(tz_ar).strftime("%H:%M")
        h_mx = dt.astimezone(tz_mx).strftime("%H:%M")

        liga = str(p["league"]).replace("<", "").replace(">", "").replace("&", "y")
        local = str(p["homeTeam"]).replace("<", "").replace(">", "").replace("&", "y")
        visita = str(p["awayTeam"]).replace("<", "").replace(">", "").replace("&", "y")
        duelo = f"{local} vs {visita}" if visita else local

        mensaje += f"🏆 <b>{liga}</b>\n"
        mensaje += f"⚽ {duelo}\n"
        mensaje += f"⏰ {h_pe} PE/CO · {h_ar} AR · {h_mx} MX\n\n"

    mensaje += f"👇 <b>Toca el botón para entrar directo a {DOMINIO_LIMPIO}</b>"

    res = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN_TELEGRAM}/sendMessage",
        json={
            "chat_id": CANAL_ID_TELEGRAM,
            "text": mensaje,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": {
                "inline_keyboard": [
                    [
                        {
                            "text": "📺 VER PARTIDOS EN VIVO AQUÍ",
                            "url": url_utm
                        }
                    ]
                ]
            }
        },
        timeout=10
    )
    print(f"[*] Respuesta Telegram: {res.status_code} | {res.text}")

if __name__ == "__main__":
    partidos_vip = extraer_partidos()
    print(f"[*] Partidos seleccionados: {len(partidos_vip)}")
    notificar_telegram(partidos_vip)
