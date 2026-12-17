#!/usr/bin/env python3
"""Genera las preguntas del día de Five-Minute Curiosity con Gemini y las añade a contenido/banco.json.

Lo corre GitHub Actions una vez al día (.github/workflows/contenido-diario.yml). La app nunca llama a Gemini: solo
descarga el banco.json que este script publica, así que la clave de la API no sale de los secretos de GitHub.

Pasos:
  1. Pide a Gemini preguntas nuevas por tema, en JSON con un esquema fijo (4 opciones, una correcta, explicación).
  2. Otra llamada responde cada pregunta sin ver la respuesta marcada. Si no coincide, o la marca como dudosa o no apta
     para todas las edades, la pregunta se descarta.
  3. El código revisa todo lo demás: 4 opciones distintas, largos razonables, sin repetir preguntas ya publicadas.
  4. Mezcla la posición de la respuesta correcta y arma el reto diario con las nuevas.

Uso:
  GEMINI_API_KEY=... python herramientas/generar.py            # genera y escribe contenido/banco.json
  python herramientas/generar.py --simular                     # sin red: comprueba el proceso con preguntas de prueba

Variables opcionales: GEMINI_MODEL (modelo), POR_TEMA (preguntas nuevas por tema, 2 por defecto).
Solo usa la biblioteca estándar de Python.
"""
import datetime as dt
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BANCO = RAIZ / "contenido" / "banco.json"
MAX_PREGUNTAS = 3000  # el archivo se mantiene liviano para los teléfonos
TAMANO_RETO = 8

TEMAS = {
    "ciencia": "Ciencia (física, química, biología, experimentos cotidianos)",
    "animales": "Animales (comportamiento, récords, biodiversidad, especialmente de América Latina)",
    "historia": "Historia (universal y de América Latina; fechas y hechos bien establecidos)",
    "geografia": "Geografía (países, capitales, ríos, montañas, récords naturales)",
    "espacio": "Espacio (planetas, estrellas, exploración espacial)",
    "cuerpo": "Cuerpo humano (órganos, sentidos, salud general sin consejos médicos)",
    "arte": "Arte y cultura (pintura, música, literatura y cultura popular latinoamericana)",
    "tecnologia": "Tecnología (inventos, computación, internet, energía)",
    "lenguaje": "Lenguaje (español, ortografía, origen de las palabras, idiomas del mundo)",
    "latam": "América Latina (curiosidades, comida, naturaleza y tradiciones de la región)",
}

# Imágenes 3D que trae la app (assets/ill). Gemini elige una; si no encaja ninguna, se usa la del tema.
IMAGENES = (
    "giraffe bee owl microscope building globe globe_africa rocket heart palette robot memo fire ice trophy party bulb brain "
    "check cross bell books sparkles snowflake star dolphin octopus volcano dna sauropod trex butterfly elephant whale lion "
    "penguin parrot turtle planet sun moon mountain desert wave tooth bone eye lungs music guitar crown scroll compass laptop "
    "phone satellite magnet testtube seedling tree coffee banana avocado bolt rainbow map moai hourglass calendar abc pencil "
    "theater soccer corn flower frog ant bat shark crab snail mushroom cactus gem money camera lightning thermometer drop"
).split()

MODELOS = [m for m in [os.environ.get("GEMINI_MODEL"), "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"] if m]

ESQUEMA_PREGUNTAS = {
    "type": "OBJECT",
    "properties": {
        "preguntas": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "pregunta": {"type": "STRING"},
                    "opciones": {"type": "ARRAY", "items": {"type": "STRING"}, "minItems": 4, "maxItems": 4},
                    "correcta": {"type": "INTEGER"},
                    "explicacion": {"type": "STRING"},
                    "imagen": {"type": "STRING"},
                    "nivel": {"type": "INTEGER"},
                },
                "required": ["pregunta", "opciones", "correcta", "explicacion", "imagen", "nivel"],
            },
        }
    },
    "required": ["preguntas"],
}

ESQUEMA_REVISION = {
    "type": "OBJECT",
    "properties": {
        "respuestas": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "numero": {"type": "INTEGER"},
                    "respuesta": {"type": "INTEGER"},
                    "segura": {"type": "BOOLEAN"},
                    "apta": {"type": "BOOLEAN"},
                    "explicacion_correcta": {"type": "BOOLEAN"},
                },
                "required": ["numero", "respuesta", "segura", "apta", "explicacion_correcta"],
            },
        }
    },
    "required": ["respuestas"],
}

INSTRUCCIONES = """Escribes preguntas para Five-Minute Curiosity, una app gratuita de cultura general en español latinoamericano,
apta para todas las edades (también adolescentes). Reglas:
- Solo hechos bien establecidos y verificables; nada de opiniones, rumores, noticias recientes ni temas polémicos
  (política actual, religión, violencia, sexo, drogas). Nada de consejos médicos.
- Pregunta clara y corta (máximo 120 caracteres). Exactamente 4 opciones distintas, cortas (máximo 40 caracteres),
  una sola correcta. Los distractores deben ser plausibles pero inequívocamente falsos.
- "correcta" es el índice (0 a 3) de la opción correcta.
- Explicación de 20 a 60 palabras: por qué la respuesta es correcta y un dato curioso extra. Tono cercano, sin emojis.
- "nivel": 1 fácil, 2 medio, 3 difícil. Mezcla los niveles.
- "imagen": la palabra de esta lista que mejor ilustre la pregunta: LISTA_IMAGENES.
- Usa español neutro de América Latina y el sistema métrico, con ortografía perfecta: tildes, ñ y signos de apertura
  (la pregunta empieza con ¿).
- Nada de superlativos subjetivos ("obra cumbre", "el mejor", "el más importante") ni etimologías dudosas.
- El dato curioso de la explicación debe ser tan seguro como la respuesta; si dudas, no lo incluyas.""".replace("LISTA_IMAGENES", " ".join(IMAGENES))


def ahora_bogota() -> dt.date:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()


def normal(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", "", t).strip()


# ── Gemini ──────────────────────────────────────────────────────────────────

def gemini(prompt: str, esquema: dict, temperatura: float) -> dict:
    clave = os.environ.get("GEMINI_API_KEY")
    if not clave:
        sys.exit("Falta GEMINI_API_KEY (en GitHub: Settings > Secrets and variables > Actions).")
    cuerpo = {
        "systemInstruction": {"parts": [{"text": INSTRUCCIONES}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": esquema, "temperature": temperatura},
    }
    ultimo_error = None
    for modelo in MODELOS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
        for intento in range(4):
            req = urllib.request.Request(
                url, data=json.dumps(cuerpo).encode(), method="POST",
                headers={"Content-Type": "application/json", "x-goog-api-key": clave},
            )
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    datos = json.load(r)
                texto = datos["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(texto)
            except urllib.error.HTTPError as e:
                ultimo_error = f"{modelo}: HTTP {e.code} {e.read()[:300]!r}"
                if e.code == 404:
                    break  # ese modelo no existe: prueba el siguiente
                if e.code in (429, 500, 503):
                    time.sleep(20 * (intento + 1))  # límite del plan gratuito o servidor ocupado
                    continue
                raise SystemExit(ultimo_error)
            except (KeyError, IndexError, json.JSONDecodeError, urllib.error.URLError, TimeoutError) as e:
                ultimo_error = f"{modelo}: {e}"
                time.sleep(5)
    raise SystemExit(f"Gemini no respondió: {ultimo_error}")


def pedir_preguntas(tema: str, cuantas: int, existentes: list[str]) -> list[dict]:
    ejemplos = "\n".join(f"- {t}" for t in existentes[-60:]) or "(ninguna)"
    prompt = (
        f"Escribe {cuantas} preguntas nuevas sobre: {TEMAS[tema]}.\n"
        f"No repitas ni parafrasees estas preguntas ya publicadas:\n{ejemplos}"
    )
    return gemini(prompt, ESQUEMA_PREGUNTAS, 0.9).get("preguntas", [])


def revisar(preguntas: list[dict]) -> list[dict]:
    """Otra pasada responde sin ver la respuesta marcada; solo quedan las que coinciden, seguras y aptas."""
    if not preguntas:
        return []
    lista = "\n\n".join(
        f"{i}. {p['pregunta']}\n" + "\n".join(f"   {j}) {o}" for j, o in enumerate(p["opciones"]))
        + f"\n   Explicación propuesta: {p['explicacion']}"
        for i, p in enumerate(preguntas)
    )
    prompt = (
        "Responde cada pregunta con el índice (0 a 3) de la opción correcta. 'segura' es true solo si estás seguro de que "
        "hay exactamente una opción correcta y es un hecho bien establecido. 'apta' es true si la pregunta es adecuada para "
        f"todas las edades y no toca temas polémicos. 'explicacion_correcta' es false solo si la explicación propuesta "
        "contiene algún dato que sabes que es falso o muy dudoso; si todo lo que dice es correcto, true.\n\n{lista}"
    )
    lista_r = gemini(prompt, ESQUEMA_REVISION, 0.0).get("respuestas", [])
    numeros = sorted(r["numero"] for r in lista_r)
    if numeros == list(range(len(preguntas))):
        respuestas = {r["numero"]: r for r in lista_r}
    elif numeros == list(range(1, len(preguntas) + 1)):  # Gemini a veces numera desde 1
        respuestas = {r["numero"] - 1: r for r in lista_r}
    elif len(lista_r) == len(preguntas):  # numeración rara: se usa el orden
        respuestas = dict(enumerate(lista_r))
    else:
        print(f"  revisión incompleta: {numeros}")
        respuestas = {r["numero"]: r for r in lista_r}
    buenas = []
    for i, p in enumerate(preguntas):
        r = respuestas.get(i)
        if r and r["respuesta"] == p["correcta"] and r["segura"] and r["apta"] and r.get("explicacion_correcta"):
            buenas.append(p)
        else:
            motivo = "sin revisión" if not r else ", ".join(
                m for m, mal in [
                    (f"respondió {r['respuesta']} y no {p['correcta']}", r["respuesta"] != p["correcta"]),
                    ("no segura", not r["segura"]), ("no apta", not r["apta"]),
                    ("explicación dudosa", not r.get("explicacion_correcta")),
                ] if mal
            )
            print(f"  descartada ({motivo}): {p['pregunta']}")
    return buenas


# ── Validación ──────────────────────────────────────────────────────────────

def bien_escrita(p: dict) -> bool:
    """Descarta textos sin tildes ni ñ (Gemini a veces escribe 'Cual', 'Espanol') y preguntas sin '¿'."""
    pregunta = p["pregunta"].strip()
    if pregunta.endswith("?") and "¿" not in pregunta:
        return False
    texto = pregunta + " " + p["explicacion"]
    return any(c in texto for c in "áéíóúñÁÉÍÓÚÑü")


def valida(p: dict, vistas: set[str]) -> bool:
    try:
        opciones = [str(o).strip() for o in p["opciones"]]
        return (
            5 <= len(p["pregunta"].strip()) <= 160
            and len(opciones) == 4
            and all(0 < len(o) <= 60 for o in opciones)
            and len({normal(o) for o in opciones}) == 4
            and 0 <= int(p["correcta"]) <= 3
            and 60 <= len(p["explicacion"].strip()) <= 600
            and normal(p["pregunta"]) not in vistas
            and bien_escrita(p)
        )
    except (KeyError, TypeError, ValueError):
        return False


def a_formato_app(p: dict, tema: str, ident: str, rnd: random.Random) -> dict:
    opciones = [str(o).strip() for o in p["opciones"]]
    correcta = opciones[int(p["correcta"])]
    if not opciones[0][:1].isdigit():  # los números se dejan en orden
        rnd.shuffle(opciones)
    imagen = p.get("imagen") if p.get("imagen") in IMAGENES else ""
    return {
        "id": ident, "topic": tema, "q": p["pregunta"].strip(), "options": opciones, "answer": opciones.index(correcta),
        "explanation": p["explicacion"].strip(), "ill": imagen, "level": min(3, max(1, int(p.get("nivel", 1)))),
    }


# ── Simulación (sin red) ────────────────────────────────────────────────────

def simuladas(tema: str, cuantas: int, n0: int) -> list[dict]:
    return [{
        "pregunta": f"Pregunta de prueba {n0 + i} sobre {tema}?", "opciones": ["Uno", "Dos", "Tres", "Cuatro"], "correcta": 1,
        "explicacion": "Esta es una explicación de prueba lo bastante larga como para pasar la validación del generador.",
        "imagen": "bulb", "nivel": 1 + i % 3,
    } for i in range(cuantas)]


# ── Principal ───────────────────────────────────────────────────────────────

def main() -> None:
    simular = "--simular" in sys.argv
    por_tema = int(os.environ.get("POR_TEMA", "2"))
    hoy = ahora_bogota()
    rnd = random.Random(hoy.toordinal())

    banco = json.loads(BANCO.read_text(encoding="utf-8")) if BANCO.exists() else {"version": 1, "questions": []}
    preguntas = banco.get("questions", [])
    quitar = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--quitar=")), os.environ.get("QUITAR", ""))
    quitar_ids = {x.strip() for x in quitar.split(",") if x.strip()}
    if quitar_ids:
        preguntas = [p for p in preguntas if p["id"] not in quitar_ids]
        print(f"Quitadas: {sorted(quitar_ids)}")
    vistas = {normal(p["q"]) for p in preguntas}
    sello = hoy.strftime("%Y%m%d")

    nuevas: list[dict] = []
    for tema in TEMAS:
        textos = [p["q"] for p in preguntas if p["topic"] == tema]
        print(f"{tema}: pidiendo {por_tema}...")
        crudas = simuladas(tema, por_tema, len(textos)) if simular else pedir_preguntas(tema, por_tema + 1, textos)
        crudas = [p for p in crudas if valida(p, vistas)]
        if not simular:
            crudas = revisar(crudas)
        for p in crudas[:por_tema]:
            usados = {q["id"] for q in preguntas} | {q["id"] for q in nuevas}
            n = 1
            while f"g{sello}-{tema[:3]}-{n}" in usados:
                n += 1
            ident = f"g{sello}-{tema[:3]}-{n}"
            q = a_formato_app(p, tema, ident, rnd)
            vistas.add(normal(q["q"]))
            nuevas.append(q)
        print(f"  {len([n for n in nuevas if n['topic'] == tema])} aceptadas")

    # Reto del día: preferir preguntas nuevas, de temas distintos, de fácil a difícil.
    candidatas = nuevas[:] if len(nuevas) >= TAMANO_RETO else nuevas + rnd.sample(preguntas, min(len(preguntas), TAMANO_RETO))
    rnd.shuffle(candidatas)
    reto, temas_usados = [], set()
    for q in candidatas:
        if q["topic"] not in temas_usados or len(temas_usados) >= len(TEMAS):
            reto.append(q); temas_usados.add(q["topic"])
        if len(reto) == TAMANO_RETO:
            break
    for q in candidatas:
        if len(reto) == TAMANO_RETO:
            break
        if q not in reto:
            reto.append(q)
    reto.sort(key=lambda q: q["level"])

    todas = (preguntas + nuevas)[-MAX_PREGUNTAS:]
    banco = {
        "version": 1,
        "generated": hoy.isoformat(),
        "daily": {"date": hoy.isoformat(), "ids": [q["id"] for q in reto]},
        "questions": todas,
    }
    if simular:
        print(json.dumps(banco["daily"], ensure_ascii=False), f"{len(nuevas)} nuevas, {len(todas)} en total (simulado, no se escribe)")
        return
    BANCO.write_text(json.dumps(banco, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Listo: {len(nuevas)} preguntas nuevas, {len(todas)} en el banco, reto del {hoy.isoformat()} con {len(reto)}.")


if __name__ == "__main__":
    main()
