import asyncio
import contextvars
import json
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from typing import Annotated, AsyncGenerator, Dict, List, Literal, Optional, Tuple

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("jorgaleaddji")
diagnostic_logger = logging.getLogger("jorgaleaddji.diagnostics")
diagnostic_logger.setLevel(logging.INFO)
diagnostic_request_id = contextvars.ContextVar("diagnostic_request_id", default=None)
diagnostic_grammar_part = contextvars.ContextVar("diagnostic_grammar_part", default=None)


def diagnostic_event(event: str, **fields) -> None:
    request_id = diagnostic_request_id.get()
    if request_id:
        part = diagnostic_grammar_part.get() or {}
        diagnostic_logger.info(json.dumps(
            {"request_id": request_id, "event": event, **part, **fields}, ensure_ascii=True
        ))


@asynccontextmanager
async def diagnostic_operation(operation: str, text_length: int, source_lang: str):
    token = diagnostic_request_id.set(uuid.uuid4().hex)
    started = time.monotonic()
    diagnostic_event("start", operation=operation, text_length=text_length, source_lang=source_lang)
    outcome = "completed"
    try:
        yield
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except Exception as exc:
        outcome = "error"
        diagnostic_event("exception", error_type=type(exc).__name__)
        raise
    finally:
        diagnostic_event("end", outcome=outcome, duration_ms=round((time.monotonic() - started) * 1000))
        diagnostic_request_id.reset(token)


@asynccontextmanager
async def diagnostic_step(step: str):
    started = time.monotonic()
    diagnostic_event("step_start", step=step)
    outcome = "completed"
    try:
        yield
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except Exception:
        outcome = "error"
        raise
    finally:
        diagnostic_event("step_end", step=step, outcome=outcome,
                         duration_ms=round((time.monotonic() - started) * 1000))


def configure_diagnostic_file() -> Optional[RotatingFileHandler]:
    log_dir = os.getenv("JORGALEADDJI_LOG_DIR", "").strip()
    if not log_dir:
        return None
    os.makedirs(log_dir, mode=0o700, exist_ok=True)
    handler = RotatingFileHandler(
        os.path.join(log_dir, "diagnostics.log"),
        maxBytes=5 * 1024 * 1024, backupCount=4, encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    diagnostic_logger.addHandler(handler)
    return handler

TARTU_API_URL = "https://api.tartunlp.ai/translation/v2"
DIVVUN_GRAMMAR_URL = "https://api-giellalt.uit.no/grammar/se"
DIVVUN_SPELLER_URL = "https://api-giellalt.uit.no/speller/se"

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
GEMINI_REQUEST_TIMEOUT_MS = 600_000
PIPELINE_CHUNK_SIZE = 3500
DIVVUN_GRAMMAR_CHUNK_SIZE = 1200
DIVVUN_GRAMMAR_CONCURRENCY = 4
DIVVUN_GRAMMAR_REQUEST_TIMEOUT = 20.0
PLACEHOLDER_KEY = "din_gemini_api_nokkel_her"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL

DEPRECATED_MODEL_PREFIXES = ("gemini-2.5", "gemini-2.0", "gemini-1.5")
DEFAULT_MODEL_CHOICES: List[Dict[str, str]] = [
    {
        "id": "gemini-4-hydrogen",
        "display_name": "Gemini 4 Hydrogen",
    },
    {
        "id": "gemini-4-argon",
        "display_name": "Gemini 4 Argon",
    },
    {
        "id": "gemini-3.8-flash",
        "display_name": "Gemini 3.8 Flash",
    },
    {
        "id": "gemini-3.5-flash-lite",
        "display_name": "Gemini 3.5 Flash-Lite",
    },
]

SOURCE_LANGUAGES: Dict[str, Dict[str, object]] = {
    "nor": {
        "label_no": "Norsk",
        "source_heading": "NORSK KILDETEKST",
        "tartu_candidates": ["nor", "nob"],
    },
    "swe": {
        "label_no": "Svensk",
        "source_heading": "SVENSK KILDETEKST",
        "tartu_candidates": ["swe", "sv"],
    },
    "fin": {
        "label_no": "Finsk",
        "source_heading": "FINSK KILDETEKST",
        "tartu_candidates": ["fin", "fi"],
    },
    "eng": {
        "label_no": "Engelsk",
        "source_heading": "ENGELSK KILDETEKST",
        "tartu_candidates": ["eng", "en"],
    },
    "sme": {
        "label_no": "Nordsamisk",
        "source_heading": "NORDSAMISK KILDETEKST",
        "tartu_candidates": [],
    },
}

LANG_ALIASES: Dict[str, str] = {
    "no": "nor",
    "nb": "nor",
    "nob": "nor",
    "nn": "nor",
    "nno": "nor",
    "nor": "nor",
    "sv": "swe",
    "swe": "swe",
    "fi": "fin",
    "fin": "fin",
    "en": "eng",
    "eng": "eng",
    "se": "sme",
    "sme": "sme",
}

VALID_IIJA_LOANWORD_SUFFIXES = (
    "logiija",
    "grafiija",
    "sofiija",
    "kratiija",
    "nomiija",
    "gogiija",
    "triija",
    "skopiija",
)

VALID_IIJA_LOANWORDS = {
    "akademiija",
    "allergiija",
    "anatomiija",
    "astronomiija",
    "autonomiija",
    "batteriija",
    "biologiija",
    "demokratiija",
    "dramaturgiija",
    "ekonomiija",
    "energiija",
    "epidemiija",
    "fantasiija",
    "filosofiija",
    "galleriija",
    "garantiija",
    "geografiija",
    "harmoniija",
    "historiija",
    "ideologiija",
    "industriija",
    "ironiija",
    "kategorija",
    "kategoriija",
    "kemiija",
    "kirurgiija",
    "koloniija",
    "liturgiija",
    "lotteriija",
    "melodiija",
    "metallurgiija",
    "metodologiija",
    "pandemiija",
    "pedagogiija",
    "poesiija",
    "politiija",
    "politologiija",
    "psykologiija",
    "sosiologiija",
    "strategiija",
    "symfoniija",
    "teknologiija",
    "teologiija",
    "teoriija",
    "terapiija",
}

GIELLAVERDDE_SKILL_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "skills", "giellaverdde"
)
GIELLAVERDDE_REFS_DIR = os.path.join(GIELLAVERDDE_SKILL_DIR, "references")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "tips.json"), encoding="utf-8") as fh:
    TIP_TRANSLATIONS = json.load(fh)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "server-messages.json"), encoding="utf-8") as fh:
    SERVER_MESSAGES = json.load(fh)

UI_LANGUAGES = ("nor", "swe", "fin", "eng", "sme")


def ui_message(lang: str, key: str, **params: object) -> str:
    return SERVER_MESSAGES[key][UI_LANGUAGES.index(lang)].format(**params)


def add_local_improvement(result: dict, lang: str, key: str, *, first: bool = False, **params: object) -> None:
    variants = {language: ui_message(language, key, **params) for language in UI_LANGUAGES}
    message = variants[lang]
    improvements = result.setdefault("improvements", [])
    if first:
        improvements.insert(0, message)
    else:
        improvements.append(message)
    result.setdefault("improvement_translations", {})[message] = variants


def progress_event(lang: str, step: int, percent: int, title: str, detail: str, **params: object) -> dict:
    translations = {
        language: {
            "title": ui_message(language, title, **params),
            "detail": ui_message(language, detail, **params),
        }
        for language in UI_LANGUAGES
    }
    return {"type": "progress", "step": step, "percent": percent, **translations[lang], "translations": translations}


def _strip_yaml_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].lstrip("\r\n")
    return text


def list_giellaverdde_references() -> List[str]:
    if not os.path.isdir(GIELLAVERDDE_REFS_DIR):
        return []
    return sorted(
        f for f in os.listdir(GIELLAVERDDE_REFS_DIR)
        if f.endswith(".md") and os.path.isfile(os.path.join(GIELLAVERDDE_REFS_DIR, f))
    )


def read_giellaverdde_reference(filename: str, max_chars: int = 45000) -> str:
    """Leser en trygt hvitelistet referansefil fra skills/giellaverdde/references/."""
    clean_name = os.path.basename((filename or "").strip())
    available = list_giellaverdde_references()
    if clean_name not in available:
        return (
            f"Fant ikke '{filename}'. Tilgjengelige referansefiler: "
            + ", ".join(available)
        )
    path = os.path.join(GIELLAVERDDE_REFS_DIR, clean_name)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        if len(content) > max_chars:
            content = content[:max_chars] + "\n\n[... avkortet etter maks lengde ...]"
        return content
    except Exception as exc:
        logger.warning("Kunne ikke lese giellaverdde-referanse %s: %s", clean_name, exc)
        return f"Feil ved lesing av {clean_name}: {exc}"


def load_giellaverdde_skill_core() -> str:
    """Laster SKILL.md + 01-nrk-standarda.md fra ./skills/giellaverdde som systeminstruks."""
    skill_path = os.path.join(GIELLAVERDDE_SKILL_DIR, "SKILL.md")
    if not os.path.isfile(skill_path):
        logger.warning("Fant ikke giellaverdde SKILL.md på %s; bruker minimal reserveinstruks.", skill_path)
        return (
            "Du er Giellaverdde, en ekspert på nordsamisk rettskriving og NRKs språkstandard. "
            "Sørg for korrekt nordsamisk syntaks, aktivt verbspråk, riktig kasusstyring og tegnsetting."
        )

    with open(skill_path, "r", encoding="utf-8") as fh:
        skill_text = _strip_yaml_frontmatter(fh.read()).strip()

    nrk_std_path = os.path.join(GIELLAVERDDE_REFS_DIR, "01-nrk-standarda.md")
    nrk_std_text = ""
    if os.path.isfile(nrk_std_path):
        with open(nrk_std_path, "r", encoding="utf-8") as fh:
            nrk_std_text = fh.read().strip()

    available_refs = ", ".join(list_giellaverdde_references())
    adapter_note = f"""
# TILPASNING TIL PIPELINE-FORMAT (VIKTIG)
1. Du kjører som en integrert del av oversettelses- og korrekturpipelinen **etter første Divvun-sjekk**.
2. I stedet for å bare skrive en separat rapport i Markdown-formatet over, skal du **direkte anvende** alle relevante regler fra `giellaverdde`-skillen og `references/`-filene for å produsere den ferdige, korrigerte og språkvaskede nordsamiske teksten i JSON-feltet `"final_translation"`.
3. Ta med ALLE avsnitt, overskrifter, sitater, tall og fakta fra kildeteksten med nøyaktig samme avsnittsinndeling. Sitater beskyttes mot omskriving (bortsett fra rene stavefeil).
4. **Progressive Disclosure via verktøy:** Når du har tilgang til verktøyet `read_giellaverdde_reference`, slå opp de relevante filene i `references/` (tilgjengelige: {available_refs}) før du leverer det endelige svaret – spesielt ved spørsmål om tegnsetting/tall/forkortelser (`02-riektacallinravvagat.md`), syntaks/`su` vs. `iežas`/tallord (`03-syntaksa-ja-kongrueansa.md`), verb/kasus (`06-vearbbat.md`) eller avledning (`09-suorggideapmi.md`).
5. I JSON-feltet `"improvements"` skal du gi korte, konkrete punkter på **norsk** som gjengir hvilke råd, rettskrivingsregler og `references/`-filer fra `giellaverdde` du fulgte og rettet etter.
""".strip()

    parts = [skill_text]
    if nrk_std_text:
        parts.append("# LASTET REFERANSE (BAJIMUS VÁLDI): 01-nrk-standarda.md\n\n" + nrk_std_text)
    parts.append(adapter_note)
    return "\n\n---\n\n".join(parts)


READ_GIELLAVERDDE_TOOL = {
    "type": "function",
    "name": "read_giellaverdde_reference",
    "description": (
        "Leser en faglig oppslagsfil fra giellaverdde/references/ (for eksempel '02-riektacallinravvagat.md', "
        "'03-syntaksa-ja-kongrueansa.md', '04-substantiivvat.md', '05-adjektiivvat.md', '06-vearbbat.md', "
        "'07-dassemolsasupmi.md', '08-oamastangehcosat.md', '09-suorggideapmi.md', '10-essiiva.md') "
        "for å sjekke eksakte nordsamiske normer før retting."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "description": "Eksakt filnavn i references/, f.eks. '03-syntaksa-ja-kongrueansa.md'.",
            }
        },
        "required": ["filename"],
    },
}

SOURCE_SPECIFIC_GUIDANCE: Dict[str, str] = {
    "nor": (
        "Du er en ekspertoversetter og språkvasker fra norsk (bokmål/nynorsk) til nordsamisk (davvisámegiella). "
        "Vær spesielt oppmerksom på å løse opp norsk substantivsyke, preposisjonsuttrykk ('i forhold til', 'i forbindelse med'), "
        "norske passivsetninger med 'av', binde-s i sammensetninger og 'om' i indirekte spørsmål."
    ),
    "swe": (
        "Du er en ekspertoversetter og språkvasker fra svensk til nordsamisk (davvisámegiella). "
        "Vær spesielt oppmerksom på å løse opp svensk substantivsyke, s-passiv ('behandlades av') der agens er kjent, "
        "svenske sammensetningsfoger og indirekte spørsmål med 'om'."
    ),
    "fin": (
        "Du er en ekspertoversetter og språkvasker fra finsk til nordsamisk (davvisámegiella). "
        "Selv om finsk og samisk er beslektede språk, må du unngå mekaniske finske partisippkalker, feil kasusstyring (finsk elativ/inessiv/partitiv vs. samisk lokativ/illativ/akkusativ) "
        "og falske venner (f.eks. 'hallitus' = 'ráđđehus' for regjering vs. 'stivra' for styre; 'toimittaa' etter kontekst). Skriv naturlig, idiomatisk nordsamisk."
    ),
    "eng": (
        "Du er en ekspertoversetter og språkvasker fra engelsk til nordsamisk (davvisámegiella). "
        "Unngå kalkering av engelske '-ing'-konstruksjoner og passiv med 'by'. Konverter desimalpunktum til samisk/nordisk desimalkomma (f.eks. '3.5%' → '3,5 %'), "
        "bruk liten forbokstav på titler, ukedager, måneder og nasjonaliteter, og bytt engelske anførselstegn “...” til samiske ”...”."
    ),
    "sme": (
        "Du er en ekspertspråkvasker og korrekturleser i nordsamisk (davvisámegiella). "
        "Kildeteksten er allerede skrevet på nordsamisk. Bevar skribentens egen stemme, stil og ordvalg der samisken allerede er god, "
        "men rett alle skrive-, bøyings-, stadievekslings-, rekšuvdna- og tegnsettingsfeil, og løs opp tydelige skandinaviske/finske kalker skånsomt."
    ),
}


def parse_glossary(raw_glossary: Optional[str]) -> List[Tuple[str, str]]:
    """Tolker brukerens ordliste ('kilde = samisk', 'kilde -> samisk' eller 'kilde : samisk')."""
    if not raw_glossary or not raw_glossary.strip():
        return []
    entries: List[Tuple[str, str]] = []
    for line in raw_glossary.splitlines()[:100]:
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        for sep in ("->", "→", "=", ":"):
            if sep in cleaned:
                left, right = cleaned.split(sep, 1)
                src_term, tgt_term = left.strip(), right.strip()
                if src_term and tgt_term:
                    entries.append((src_term, tgt_term))
                break
    return entries


def build_system_instruction(
    source_lang: str = "nor",
    glossary: Optional[str] = None,
) -> str:
    role_intro = SOURCE_SPECIFIC_GUIDANCE.get(source_lang, SOURCE_SPECIFIC_GUIDANCE["nor"])
    skill_core = load_giellaverdde_skill_core()
    parts = [role_intro, "", skill_core]
    glossary_entries = parse_glossary(glossary)
    if glossary_entries:
        formatted_terms = "\n".join(f"- {src} → {tgt}" for src, tgt in glossary_entries)
        parts.extend([
            "",
            "# OBLIGATORISK TERMINOLOGI / ORDLISTE",
            "Bruk konsekvent følgende normerte samiske termer (bøyd i riktig kasus etter setningen) når disse begrepene forekommer:",
            formatted_terms,
        ])
    return "\n".join(parts)


class RefinementSchema(BaseModel):
    final_translation: str = Field(
        description="Den fullstendige, ferdige nordsamiske teksten med alle avsnitt bevart."
    )
    improvements: List[str] = Field(
        description="Liste med korte punkter på norsk som forklarer de viktigste språklige forbedringene."
    )


class TranslateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=50_000)
    source_lang: str = Field(default="nor")
    use_tartu: bool = True
    use_llm: bool = True
    auto_apply_divvun: bool = True
    api_key: Optional[str] = Field(default=None, max_length=256)
    model: Optional[str] = Field(default=None, max_length=128)
    thinking_level: Literal["low", "medium", "high"] = "medium"
    glossary: Optional[str] = Field(default=None, max_length=10_000)

    @field_validator("source_lang")
    @classmethod
    def validate_source_lang(cls, v: str) -> str:
        norm = (v or "nor").strip().lower()
        if norm not in LANG_ALIASES:
            raise ValueError(f"Ugyldig kildespråk '{v}'. Støttede språk: nor, swe, fin, eng, sme.")
        return LANG_ALIASES[norm]


class ProofreadRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=50_000)
    source_lang: str = Field(default="nor")

    @field_validator("source_lang")
    @classmethod
    def validate_source_lang(cls, v: str) -> str:
        return TranslateRequest.validate_source_lang(v)


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    handler = configure_diagnostic_file()
    timeout = httpx.Timeout(45.0, connect=10.0)
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
    try:
        async with httpx.AsyncClient(timeout=timeout, limits=limits) as http_client:
            app_instance.state.http_client = http_client
            yield
    finally:
        if handler:
            diagnostic_logger.removeHandler(handler)
            handler.close()


app = FastAPI(
    title="Jorgaleaddji & Divvun Studio (Gemini 4 Edition)",
    lifespan=lifespan,
)


def sanitize_error_message(raw_msg: str, secret_key: str = "") -> str:
    """Fjerner eventuelle API-nøkler og URL-hemmeligheter fra feilmeldinger før visning/logging."""
    if not raw_msg:
        return "Ukjent feil"
    cleaned = str(raw_msg)
    if secret_key and len(secret_key) >= 6:
        cleaned = cleaned.replace(secret_key, "[SKJULT_NØKKEL]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "[SKJULT_NØKKEL]", cleaned)
    cleaned = re.sub(r"([?&](?:api_)?key=)[^&\s'\"]+", r"\1[SKJULT]", cleaned, flags=re.IGNORECASE)
    return cleaned[:280]


def normalize_gemini_model(model: Optional[str], source_lang: str = "nor") -> Tuple[str, Optional[str]]:
    """Erstatter avviklede Gemini 1.5/2.0/2.5-modeller med gemini-4-hydrogen."""
    candidate = (model or GEMINI_MODEL or DEFAULT_GEMINI_MODEL).strip()
    if not candidate:
        candidate = DEFAULT_GEMINI_MODEL
    lower = candidate.lower()
    if any(lower.startswith(prefix) for prefix in DEPRECATED_MODEL_PREFIXES):
        note = ui_message(source_lang, "deprecated", model=candidate)
        return "gemini-4-hydrogen", note
    return candidate, None


def extract_gemini_json(raw_text: str) -> dict:
    """Robust JSON-utpakker som ekstra sikring dersom et svar inneholder kodeblokker eller småfeil."""
    if not raw_text:
        return {}
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    start_idx = cleaned.find("{")
    end_idx = cleaned.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        candidate = cleaned[start_idx : end_idx + 1]
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    ft_match = re.search(
        r'"final_translation"\s*:\s*"((?:[^"\\]|\\.)*)"',
        cleaned,
        flags=re.DOTALL,
    )
    if ft_match:
        raw_ft = ft_match.group(1)
        try:
            ft_val = json.loads(f'"{raw_ft}"')
        except Exception:
            ft_val = raw_ft.replace("\\n", "\n").replace('\\"', '"')

        imps: List[str] = []
        imp_block = re.search(r'"improvements"\s*:\s*\[(.*?)\]', cleaned, flags=re.DOTALL)
        if imp_block:
            for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', imp_block.group(1), flags=re.DOTALL):
                try:
                    imps.append(json.loads(f'"{m.group(1)}"'))
                except Exception:
                    imps.append(m.group(1).replace('\\"', '"'))
        return {"final_translation": ft_val, "improvements": imps}

    return {}


def extract_interaction_text(interaction: object) -> str:
    """Henter tekstsvar fra et Interactions API-objekt (via output_text eller model_output-steps)."""
    out_text = getattr(interaction, "output_text", None)
    if isinstance(out_text, str) and out_text.strip():
        return out_text

    steps = getattr(interaction, "steps", None) or []
    collected: List[str] = []
    for step in steps:
        if getattr(step, "type", None) == "model_output":
            for block in getattr(step, "content", None) or []:
                txt = getattr(block, "text", None)
                if isinstance(txt, str) and txt:
                    collected.append(txt)
    return "".join(collected)


async def fetch_available_gemini_models(api_key: str) -> List[Dict[str, str]]:
    active_key = (api_key or "").strip()
    if not active_key or active_key == PLACEHOLDER_KEY:
        return []

    try:
        client = genai.Client(
            api_key=active_key,
            http_options={"timeout": GEMINI_REQUEST_TIMEOUT_MS},
        )
        discovered = set()
        pager = await client.aio.models.list()
        async for m in pager:
            raw_name = getattr(m, "name", "") or ""
            model_id = raw_name.replace("models/", "").strip()
            discovered.add(model_id)

        available = [choice for choice in DEFAULT_MODEL_CHOICES if choice["id"] in discovered]
        if not available:
            return list(DEFAULT_MODEL_CHOICES)
        return available
    except Exception as exc:
        logger.warning("Kunne ikke hente modelliste fra Gemini API: %s", sanitize_error_message(str(exc), active_key))
        return list(DEFAULT_MODEL_CHOICES)


@app.get("/api/health")
async def health_check():
    return {"status": "ok"}


@app.get("/api/config")
async def get_config(
    x_gemini_api_key: Optional[str] = Header(default=None, alias="X-Gemini-Api-Key"),
):
    active_key = (x_gemini_api_key or GEMINI_API_KEY).strip()
    has_key = bool(active_key and active_key != PLACEHOLDER_KEY)
    normalized_env_model, _ = normalize_gemini_model(GEMINI_MODEL)
    available_models = await fetch_available_gemini_models(active_key) if has_key else []
    return {
        "env_model": normalized_env_model,
        "has_env_key": bool(GEMINI_API_KEY and GEMINI_API_KEY != PLACEHOLDER_KEY),
        "available_models": available_models,
        "default_models": DEFAULT_MODEL_CHOICES,
    }


@asynccontextmanager
async def borrow_http_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    shared: Optional[httpx.AsyncClient] = getattr(app.state, "http_client", None)
    if shared is not None and not shared.is_closed:
        yield shared
    else:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as temp_client:
            yield temp_client


async def _tartu_translate_chunk(
    client: httpx.AsyncClient,
    chunk: str,
    src_candidates: List[str],
    tgt: str,
) -> Tuple[Optional[str], bool]:
    """Returnerer (oversatt_tekst_eller_None, språkpar_avvist_permanent)."""
    saw_bad_pair = False
    for src_code in src_candidates:
        try:
            resp = await client.post(
                TARTU_API_URL,
                json={"text": chunk, "src": src_code, "tgt": tgt},
                timeout=45.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                result = data.get("result")
                if isinstance(result, str) and result.strip():
                    return result, False
            else:
                diagnostic_event("tartu_error", category="http", status=resp.status_code)
                if resp.status_code in (400, 404, 422):
                    saw_bad_pair = True
        except Exception as exc:
            logger.warning("TartuNLP feil for src=%s: %s", src_code, exc)
            diagnostic_event("tartu_error", category=type(exc).__name__)
            continue
    return None, saw_bad_pair


async def call_tartu_mt(text: str, src: str = "nor", tgt: str = "sme") -> Optional[str]:
    """
    Trinn 1: Kaller TartuNLP (translate.ut.ee).
    Returnerer None dersom TartuNLP ikke støtter språkparet eller ikke svarer,
    slik at uoversatt kildetekst ALDRI sendes videre til samisk stavekontroll.
    """
    lang_cfg = SOURCE_LANGUAGES.get(src, SOURCE_LANGUAGES["nor"])
    src_candidates = list(lang_cfg.get("tartu_candidates") or ["nor", "nob"])
    if not src_candidates or not text.strip():
        return None

    async with borrow_http_client() as client:
        if len(text) < 4000:
            whole_res, rejected = await _tartu_translate_chunk(client, text, src_candidates, tgt)
            if whole_res is not None:
                return whole_res
            if rejected:
                logger.info("TartuNLP støtter ikke språkparet %s -> %s; hopper til Gemini.", src, tgt)
                return None

        paragraphs = text.split("\n")
        non_empty_indices = [i for i, p in enumerate(paragraphs) if p.strip()]
        if not non_empty_indices:
            return None

        # Test første avsnitt først for å unngå N unødvendige kall hvis tjenesten/språkparet er nede
        first_idx = non_empty_indices[0]
        first_res, first_rejected = await _tartu_translate_chunk(
            client, paragraphs[first_idx], src_candidates, tgt
        )
        if first_res is None and (first_rejected or len(non_empty_indices) == 1):
            return None

        semaphore = asyncio.Semaphore(4)
        results_by_index: Dict[int, Optional[str]] = {first_idx: first_res}

        async def translate_idx(idx: int) -> None:
            async with semaphore:
                res, _ = await _tartu_translate_chunk(client, paragraphs[idx], src_candidates, tgt)
                results_by_index[idx] = res

        if len(non_empty_indices) > 1:
            await asyncio.gather(*(translate_idx(i) for i in non_empty_indices[1:]))

        succeeded = sum(1 for v in results_by_index.values() if v is not None)
        if succeeded != len(non_empty_indices):
            logger.warning(
                "TartuNLP oversatte %s av %s avsnitt; bruker Gemini direkte.",
                succeeded, len(non_empty_indices),
            )
            return None

        assembled: List[str] = []
        for idx, orig_p in enumerate(paragraphs):
            if not orig_p.strip():
                assembled.append("")
            else:
                assembled.append(results_by_index[idx] or "")
        return "\n".join(assembled)


async def call_divvun_grammar(text: str) -> dict:
    """Trinn 2 / 4: Kaller Divvun GiellaLT API for nordsamisk grammatikk- og stavekontroll."""
    if not text or not text.strip():
        return {"text": text, "errs": []}
    async with borrow_http_client() as client:
        try:
            resp = await client.post(
                DIVVUN_GRAMMAR_URL,
                json={"text": text},
                headers={"Content-Type": "application/json"},
                timeout=DIVVUN_GRAMMAR_REQUEST_TIMEOUT,
            )
            if resp.status_code == 200:
                return resp.json()
            logger.warning("Divvun API svarte med HTTP %s", resp.status_code)
            diagnostic_event("divvun_grammar_error", category="http", status=resp.status_code)
            return {"text": text, "errs": [], "api_error": f"HTTP {resp.status_code}"}
        except httpx.TimeoutException:
            error = f"timeout etter {DIVVUN_GRAMMAR_REQUEST_TIMEOUT:g} sekunder"
            logger.warning("Divvun API timeout: %s", error)
            diagnostic_event("divvun_grammar_error", category="timeout")
            return {"text": text, "errs": [], "api_error": error}
        except Exception as exc:
            logger.warning("Divvun API nettverksfeil: %s", exc)
            diagnostic_event("divvun_grammar_error", category=type(exc).__name__)
            return {
                "text": text,
                "errs": [],
                "api_error": str(exc).strip() or type(exc).__name__,
            }
    return {"text": text, "errs": []}


def localize_speller_errors(errors: List[dict], lang: str) -> None:
    for error in errors:
        translations = {
            language: {
                "title": ui_message(language, "speller_title"),
                "description": ui_message(language, "speller_description"),
            }
            for language in UI_LANGUAGES
        }
        error.update(translations[lang])
        error["translations"] = translations


class DivvunSpellerError(Exception):
    pass


async def call_divvun_speller(text: str) -> List[dict]:
    """Kaller Divvun GiellaLT Speller API (/speller/se) for siste ord-for-ord rettskrivingstest."""
    if not text or not text.strip():
        return []
    async with borrow_http_client() as client:
        try:
            resp = await client.post(
                DIVVUN_SPELLER_URL,
                json={"text": text},
                headers={"Content-Type": "application/json"},
                timeout=25.0,
            )
            if resp.status_code != 200:
                logger.warning("Divvun Speller API svarte med HTTP %s", resp.status_code)
                diagnostic_event("divvun_speller_error", category="http", status=resp.status_code)
                raise DivvunSpellerError(f"HTTP {resp.status_code}")
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Divvun Speller API nettverksfeil: %s", exc)
            diagnostic_event("divvun_speller_error", category=type(exc).__name__)
            raise DivvunSpellerError(str(exc) or type(exc).__name__) from exc

    results = data.get("results") or []
    speller_errs: List[dict] = []
    cursor = 0
    for item in results:
        if not isinstance(item, dict):
            continue
        word = item.get("word") or ""
        if not word:
            continue
        idx = text.find(word, cursor)
        if idx == -1:
            idx = text.find(word)
        if idx != -1:
            cursor = idx + len(word)
        if item.get("is_correct", True) or idx == -1:
            continue
        raw_suggs = item.get("suggestions") or []
        suggestions = [
            s["value"]
            for s in raw_suggs
            if isinstance(s, dict) and s.get("value")
        ][:6]
        speller_errs.append(
            {
                "error_text": word,
                "start_index": idx,
                "end_index": idx + len(word),
                "error_code": "speller",
                "title": "Čállinmeattáhus (Divvun Speller)",
                "description": "Sátni ii gávdno divvun-sátnerájus.",
                "suggestions": suggestions,
                "source": "speller",
            }
        )
    return speller_errs


def merge_divvun_errors(grammar_errs: List[dict], speller_errs: List[dict]) -> List[dict]:
    """Slår sammen grammatikkfeil og stavefeil fra /speller/se uten overlappende duplikater."""
    merged: List[dict] = []
    for err in grammar_errs or []:
        if not isinstance(err, dict):
            continue
        entry = dict(err)
        entry.setdefault("source", "grammar")
        merged.append(entry)

    for sp_err in speller_errs or []:
        sp_start = sp_err.get("start_index")
        sp_end = sp_err.get("end_index")
        if not isinstance(sp_start, int) or not isinstance(sp_end, int):
            continue
        overlaps = False
        for existing in merged:
            ex_start = existing.get("start_index")
            ex_end = existing.get("end_index")
            if isinstance(ex_start, int) and isinstance(ex_end, int):
                if sp_start < ex_end and sp_end > ex_start:
                    # Slå sammen eventuelle ekstra forslag fra speller inn i eksisterende merknad
                    existing_suggs = list(existing.get("suggestions") or [])
                    for s in sp_err.get("suggestions") or []:
                        if s not in existing_suggs:
                            existing_suggs.append(s)
                    existing["suggestions"] = existing_suggs[:6]
                    overlaps = True
                    break
        if not overlaps:
            merged.append(sp_err)

    merged.sort(key=lambda e: e.get("start_index", 0))
    return merged


def _extract_capitalized_source_stems(source_text: str) -> set:
    if not source_text:
        return set()
    tokens = re.findall(r"\b[A-ZÁČĐŊŠŦŽÆØÅÄÖ][\w\-]{1,}\b", source_text)
    return set(tokens)


def _matches_source_proper_noun(word: str, source_cap_words: set) -> bool:
    if not source_cap_words or not word:
        return False
    if word in source_cap_words:
        return True
    # Sjekk også samiske kasusendelser lagt på utenlandske egennavn (f.eks. Warth -> Wartha / Warthii / Warthas)
    for cap in source_cap_words:
        if len(cap) >= 3 and word.startswith(cap) and len(word) - len(cap) <= 4:
            return True
    return False


def _is_sentence_initial(text: str, start: int) -> bool:
    """Sjekker om posisjon `start` er starten på en ny setning (hopper over mellomrom og åpningsanførselstegn)."""
    if start <= 0:
        return True
    prefix = text[:start].rstrip(" \t\r”\"“«»'‘’‚([—–-")
    if not prefix:
        return True
    return prefix[-1] in ".!?\n:"


def apply_divvun_suggestions(
    text: str,
    errs: list,
    protect_proper_nouns: bool = True,
    source_text: str = "",
) -> str:
    """
    Bruker Divvuns beste forslag bakfra uten å ødelegge:
    - overlappende feilintervaller,
    - egennavn midt i en setning, eller
    - egennavn fra kildeteksten (selv først i en setning),
    samtidig som reelle skrivefeil i starten av nye setninger blir rettet.
    """
    if not text or not errs:
        return text

    source_cap_words = _extract_capitalized_source_stems(source_text) if protect_proper_nouns else set()

    valid_errs = [
        e
        for e in errs
        if isinstance(e.get("start_index"), int)
        and isinstance(e.get("end_index"), int)
        and e.get("suggestions")
    ]
    sorted_errs = sorted(
        valid_errs,
        key=lambda x: (x["start_index"], x["end_index"]),
        reverse=True,
    )

    corrected = text
    min_touched_start = len(text) + 1

    for err in sorted_errs:
        suggestions = err.get("suggestions") or []
        start = err["start_index"]
        end = err["end_index"]
        err_word = err.get("error_text") or ""
        err_code = err.get("error_code") or ""

        if not suggestions or start < 0 or end > len(text) or start >= end:
            continue
        # Hopp over overlappende intervaller slik at vi aldri klipper i allerede endret tekst
        if end > min_touched_start:
            continue

        actual_slice = text[start:end]
        if err_word and actual_slice != err_word:
            continue

        if protect_proper_nouns and err_code == "typo" and actual_slice[:1].isupper():
            sentence_start = _is_sentence_initial(text, start)
            in_source_names = _matches_source_proper_noun(actual_slice, source_cap_words)
            if (not sentence_start) or in_source_names:
                continue

        corrected = corrected[:start] + suggestions[0] + corrected[end:]
        min_touched_start = start

    return corrected


# Bakoverkompatibelt alias
apply_divvun_suggestions_smart = apply_divvun_suggestions


def _is_valid_iija_loanword(word: str) -> bool:
    # Fjern evt. vanlige kasussuffikser hvis regex traff grunnformen
    low = word.lower()
    if low in VALID_IIJA_LOANWORDS:
        return True
    return any(low.endswith(sfx) for sfx in VALID_IIJA_LOANWORD_SUFFIXES)


def local_heuristic_checks(source_text: str, sami_text: str, source_lang: str = "nor") -> List[dict]:
    """Lokal regelsjekker basert på Riektačállinrávvagat (2019), NRK Sámi Giellagiehtagirji og kilde-samsvar."""
    if not sami_text or not sami_text.strip():
        return []

    tips: List[dict] = []

    if re.search(r"\b(in|it|ii|ean|eahppi|eaba|eat|ehpet|eai)\s+dieđe\s+jos\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Partihkkal -go vs. konjunkšuvdna jos",
            "message": "Unngå 'jos' etter 'in dieđe' i indirekte spørsmål. Bruk spørrepartikkelen '-go' på verbet (f.eks. 'In dieđe boahtágo son odne').",
            "reference": "Giellagiehtagirji s. 18 / Riektačállinrávvagat s. 70",
        })

    if re.search(r"\benngo\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Konjunkšuvdna go",
            "message": "Unngå blandingsordet 'enngo'. Bruk kun 'go' ved sammenligning (f.eks. 'buoret go dát').",
            "reference": "Giellagiehtagirji s. 19 / Riektačállinrávvagat s. 70",
        })

    # Sjekk 'dahje' kun inne i faktiske spørresetninger (som slutter med '?')
    sentences = re.split(r"(?<=[.!?])\s+|\n+", sami_text)
    if any(s.rstrip(" ”\"')").endswith("?") and re.search(r"\bdahje\b", s, re.IGNORECASE) for s in sentences):
        tips.append({
            "rule": "Dahje vs. Vai",
            "message": "I spørresetninger skal man bruke 'vai' i stedet for 'dahje' (f.eks. 'Boađátgo ihttin vai bearjadaga?').",
            "reference": "Giellagiehtagirji s. 22 / Riektačállinrávvagat s. 32",
        })

    if re.search(r"\bektui\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Ektui vs. hárrái / dáfus / illativ",
            "message": "Sjekk om 'ektui' brukes til reell sammenligning. Ofte passer 'hárrái', 'dáfus' eller ren illativ bedre.",
            "reference": "Giellagiehtagirji s. 22",
        })

    if re.search(r"\b(gávnnahii|gávnnahit|gávnnahan)\s+olggos\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Norsk påvirkning (olggos)",
            "message": "På samisk sier man bare 'gávnnahii' (fant ut), uten 'olggos'.",
            "reference": "Giellagiehtagirji s. 9",
        })

    if re.search(r"\bolggosoaidnit\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Norsk påvirkning (olggosoaidnit)",
            "message": "Unngå 'olggosoaidnit' (se ut). Bruk bare 'oaidnit' ('Makkár dat lea oaidnit?').",
            "reference": "Giellagiehtagirji s. 9 & 16",
        })

    if re.search(r"\w+(juvvon|juvvui|juvvo|juvvojit)\b", sami_text, re.IGNORECASE):
        tips.append({
            "rule": "Aktiiva giella (Passiv → Aktiv)",
            "message": "Teksten inneholder et passivt verb på -(oj)uvvot. Sjekk om den som utfører handlingen er nevnt – i så fall bør setningen snus til aktiv.",
            "reference": "Giellagiehtagirji s. 15 / Ordavledning s. 2",
        })

    if re.search(
        r"\b(dieđus|dattet|iešguhte|okta|veahá|veaháš|makkár|mihkke|movt|goit|almmat)\s+ge\b",
        sami_text,
        re.IGNORECASE,
    ):
        tips.append({
            "rule": "Laktapartihkkalat (sammenskriving)",
            "message": "Faste partikkelord skal skrives i ett ord: 'dieđusge', 'dattetge', 'iešguhtege', 'oktage', 'veaháge', 'mihkkege', 'goitge', 'almmatge'.",
            "reference": "Riektačállinrávvagat s. 71",
        })

    if re.search(r"\b\d+(?:[.,]\d+)?%", sami_text):
        tips.append({
            "rule": "Proseantamearka (gaska)",
            "message": "Det skal være mellomrom mellom tallet og prosenttegnet (f.eks. '25 %', ikke '25%').",
            "reference": "Riektačállinrávvagat s. 41",
        })

    if re.search(r"-(mearri|mearre)\b", sami_text, re.IGNORECASE) and "%-" in sami_text:
        tips.append({
            "rule": "Proseantamearri vs. %-mearri",
            "message": "Skriv 'proseantamearri' med bokstaver, ikke '%-mearri'.",
            "reference": "Riektačállinrávvagat s. 41",
        })

    iija_candidates = re.findall(r"\b[A-ZÁČĐŊŠŦŽ][a-záčđŋšŧž]+iija\b", sami_text)
    invalid_iija = [w for w in iija_candidates if not _is_valid_iija_loanword(w)]
    if invalid_iija:
        examples = ", ".join(dict.fromkeys(invalid_iija))
        tips.append({
            "rule": "Báikenamat eai noga -iija",
            "message": f"Stedsnavn ender aldri på '-iija' på samisk (fant: {examples}). Skriv f.eks. 'Tansania', 'Italia', 'Spania'.",
            "reference": "Riektačállinrávvagat s. 43",
            "params": {"examples": examples},
        })

    # Varsle KUN ved engelske åpningsanførselstegn “ (U+201C), tyske „ (U+201E) eller norske vinkeltegn «» – ALDRI ved gyldig samisk ” (U+201D)!
    if re.search(r"[“„«»]", sami_text):
        tips.append({
            "rule": "Aisttonmearkkat (Sitattegn)",
            "message": "På nordsamisk brukes typografiske sitattegn ”...” (U+201D før og etter sitatet), ikke engelske “...” eller norske «...».",
            "reference": "Riektačállinrávvagat s. 24",
        })

    # Kilde-samsvar: avsnitt og årstall
    if source_text and source_text.strip():
        src_paras = [p.strip() for p in source_text.splitlines() if p.strip()]
        tgt_paras = [p.strip() for p in sami_text.splitlines() if p.strip()]
        if len(src_paras) >= 2 and len(tgt_paras) < len(src_paras):
            tips.append({
                "rule": "Avsnittsstruktur (Fullstendighet)",
                "message": f"Kildeteksten har {len(src_paras)} avsnitt, mens den samiske teksten har {len(tgt_paras)} avsnitt. Kontroller at ingen avsnitt er utelatt eller slått sammen.",
                "reference": "Kvalitetskontroll",
                "params": {"source_count": len(src_paras), "target_count": len(tgt_paras)},
            })

        src_years = set(re.findall(r"\b(?:1[89]\d{2}|20\d{2})\b", source_text))
        missing_years = sorted(y for y in src_years if y not in sami_text)
        if missing_years:
            tips.append({
                "rule": "Årstall fra kildeteksten",
                "message": f"Årstall i kildeteksten som ikke ble funnet som sifre i målteksten: {', '.join(missing_years)}.",
                "reference": "Kvalitetskontroll",
                "params": {"years": ", ".join(missing_years)},
            })

    for tip in tips:
        original_rule = tip["rule"]
        variants = {"nor": {key: tip[key] for key in ("rule", "message", "reference")}}
        for lang in UI_LANGUAGES[1:]:
            title, message = TIP_TRANSLATIONS[original_rule][lang]
            reference = tip["reference"]
            if reference == "Kvalitetskontroll":
                reference = {
                    "swe": "Kvalitetskontroll",
                    "fin": "Laadunvalvonta",
                    "eng": "Quality control",
                    "sme": "Kvalitehtadárkkisteapmi",
                }[lang]
            else:
                if lang == "eng":
                    reference = reference.replace("s. ", "p. ")
                reference = reference.replace(
                    "Ordavledning",
                    {"swe": "Ordavledning", "fin": "Sananjohtaminen", "eng": "Word derivation", "sme": "Sátnesuorggideapmi"}[lang],
                )
            variants[lang] = {
                "rule": title,
                "message": message.format(**tip.get("params", {})),
                "reference": reference,
            }
        tip.update(variants[source_lang])
        tip["translations"] = variants
        tip.pop("params", None)
    return tips


def _classify_gemini_exception(exc: Exception) -> Tuple[Optional[int], bool]:
    """Returnerer (status_code_hvis_kjent, bør_prøve_neste_modell)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        if code in (403, 404, 429, 503):
            return code, True
        if code in (400, 401):
            return code, False
    msg = str(exc)
    for sc in (400, 401, 403, 404, 429, 503):
        if f" {sc} " in msg or f"({sc})" in msg or msg.startswith(str(sc)):
            return sc, sc in (403, 404, 429, 503)
    return None, False


def _build_refiner_user_prompt(
    source_text: str,
    tartu_draft: Optional[str],
    divvun_corrected: Optional[str],
    compact_errs: list,
    local_tips: list,
    source_lang: str,
) -> str:
    if source_lang == "sme":
        return f"""NORDSAMISK KILDETEKST SOM SKAL SPRÅKVASKES OG KORRIGERES:
{source_text}

UTKAST ETTER FØRSTE DIVVUN-KORREKTUR:
{divvun_corrected or source_text}

DIVVUN FEILRAPPORT (utvalg):
{json.dumps(compact_errs, ensure_ascii=False)}

AUTOMATISKE SPRÅKVARSLER (Giellagiehtagirji & Riektačállinrávvagat):
{json.dumps(local_tips, ensure_ascii=False)}

Oppgave:
1. Gjennomfør en grundig, men skånsom språkvask og korrektur av den nordsamiske kildeteksten som Giellaverdde (etter `giellaverdde`-skillen).
2. Slå ved behov opp relevante fagfiler i `references/` med `read_giellaverdde_reference` (f.eks. ved passiv/aktiv, `su` vs. `iežas`, tallbøying, sammensatte ord, tegnsetting eller kasusstyring) og rett teksten i henhold til rådene.
3. Bevar tekstens opprinnelige mening, tone, sitater og eksakte avsnittsinndeling – ikke utelat avsnitt og ikke legg til nytt innhold.
4. Returner gyldig JSON med nøklene `"final_translation"` og `"improvements"` (korte punkter på norsk som gjengir hvilke råd og `references/`-regler fra `giellaverdde` du fulgte)."""

    lang_cfg = SOURCE_LANGUAGES.get(source_lang, SOURCE_LANGUAGES["nor"])
    lang_label = str(lang_cfg["label_no"]).lower()
    source_heading = str(lang_cfg["source_heading"])

    if tartu_draft:
        draft_section = f"""RÅOVERSETTELSE FRA TARTUNLP ({lang_cfg['label_no']} → Nordsamisk):
{tartu_draft}

ETTER FØRSTE DIVVUN-KORREKTUR:
{divvun_corrected or tartu_draft}

DIVVUN FEILRAPPORT (utvalg):
{json.dumps(compact_errs, ensure_ascii=False)}

AUTOMATISKE SPRÅKVARSLER:
{json.dumps(local_tips, ensure_ascii=False)}"""
        draft_hint = (
            "Bruk TartuNLP- og Divvun-utkastet som morfologisk hjelp der det treffer godt, "
            "men skriv fritt om til naturlig, idiomatisk nordsamisk for å unngå ord-for-ord-oversettelse, passivsyke og substantivsyke."
        )
    else:
        draft_section = (
            "Ingen råoversettelse fra TartuNLP er vedlagt. "
            "Oversett direkte fra kildeteksten til idiomatisk nordsamisk."
        )
        draft_hint = (
            "Oversett direkte til naturlig, idiomatisk nordsamisk uten kalkering av kildespråkets syntaks."
        )

    return f"""{source_heading} (ALLE avsnitt, overskrifter og sitater skal oversettes til nordsamisk):
{source_text}

{draft_section}

Oppgave:
1. Lag en presis, naturlig og idiomatisk nordsamisk oversettelse av HELE den {lang_label}e kildeteksten med nøyaktig samme avsnittsinndeling.
2. {draft_hint} Slå opp relevante fagfiler i `giellaverdde`-skillens `references/` med `read_giellaverdde_reference` ved behov, og rett i henhold til rådene derfra (med `01-nrk-standarda.md` som øverste myndighet).
3. Returner gyldig JSON med nøklene `"final_translation"` og `"improvements"` (korte punkter på norsk som gjengir hvilke råd og `references/`-regler fra `giellaverdde` som ble fulgt)."""


async def call_gemini_refiner(
    source_text: str,
    tartu_draft: Optional[str],
    divvun_corrected: Optional[str],
    divvun_errs: list,
    local_tips: list,
    override_key: Optional[str] = None,
    override_model: Optional[str] = None,
    source_lang: str = "nor",
    thinking_level: Literal["low", "medium", "high"] = "medium",
    glossary: Optional[str] = None,
) -> dict:
    """Trinn 3: Oversetter / språkvasker til nordsamisk via Google GenAI Interactions API (Gemini 4)."""
    active_key = (override_key or GEMINI_API_KEY).strip()
    requested_model, deprecation_note = normalize_gemini_model(override_model, source_lang)
    fallback_text = divvun_corrected or tartu_draft or (source_text if source_lang == "sme" else "")

    if not active_key or active_key == PLACEHOLDER_KEY:
        result = {
            "final_translation": fallback_text,
            "improvements": [],
            "llm_active": False,
            "used_model": None,
        }
        add_local_improvement(result, source_lang, "missing_key_fallback" if fallback_text else "missing_key_no_fallback")
        return result

    compact_errs = [
        {
            "error_text": e.get("error_text"),
            "title": e.get("title"),
            "suggestions": (e.get("suggestions") or [])[:3],
        }
        for e in divvun_errs[:40]
    ]

    user_prompt = _build_refiner_user_prompt(
        source_text=source_text,
        tartu_draft=tartu_draft,
        divvun_corrected=divvun_corrected,
        compact_errs=compact_errs,
        local_tips=[{k: v for k, v in tip.items() if k != "translations"} for tip in local_tips],
        source_lang=source_lang,
    )
    system_instruction = build_system_instruction(source_lang=source_lang, glossary=glossary)

    fallback_candidates = [
        requested_model,
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ]
    models_to_try = list(dict.fromkeys(fallback_candidates))

    last_error_msg = ""
    try:
        client = genai.Client(
            api_key=active_key,
            http_options={"timeout": GEMINI_REQUEST_TIMEOUT_MS},
        )
    except Exception as exc:
        safe_err = sanitize_error_message(str(exc) or type(exc).__name__, active_key)
        result = {
            "final_translation": fallback_text,
            "improvements": [],
            "llm_active": False,
            "used_model": None,
        }
        add_local_improvement(result, source_lang, "sdk_error", error=safe_err)
        return result

    idx = 0
    while idx < len(models_to_try):
        candidate_model = models_to_try[idx]
        retried_overload = False

        while True:
            try:
                history: List[dict] = [
                    {
                        "type": "user_input",
                        "content": [{"type": "text", "text": user_prompt}],
                    }
                ]
                has_refs = bool(list_giellaverdde_references())
                tools_arg = [READ_GIELLAVERDDE_TOOL] if has_refs else None
                consulted_refs: List[str] = []
                interaction = None

                for _round in range(5):
                    create_kwargs = {
                        "model": candidate_model,
                        "system_instruction": system_instruction,
                        "store": False,
                        "input": history,
                        "response_format": {
                            "type": "text",
                            "mime_type": "application/json",
                            "schema": RefinementSchema.model_json_schema(),
                        },
                        "generation_config": {
                            "thinking_level": thinking_level,
                            "max_output_tokens": 32768,
                        },
                    }
                    if tools_arg:
                        create_kwargs["tools"] = tools_arg

                    interaction = await client.aio.interactions.create(**create_kwargs)
                    steps = getattr(interaction, "steps", None) or []
                    fc_steps = [s for s in steps if getattr(s, "type", None) == "function_call"]
                    if not fc_steps:
                        break

                    for s in steps:
                        history.append(s.model_dump())

                    for fc in fc_steps:
                        fc_name = getattr(fc, "name", "")
                        fc_args = getattr(fc, "arguments", None) or {}
                        if fc_name == "read_giellaverdde_reference":
                            fname = str(fc_args.get("filename", ""))
                            ref_content = read_giellaverdde_reference(fname)
                            clean_fname = os.path.basename(fname.strip())
                            if clean_fname and clean_fname not in consulted_refs:
                                consulted_refs.append(clean_fname)
                        else:
                            ref_content = f"Ukjent verktøy: {fc_name}"
                        history.append(
                            {
                                "type": "function_result",
                                "name": fc_name,
                                "call_id": getattr(fc, "id", ""),
                                "result": [{"type": "text", "text": ref_content}],
                            }
                        )

                if getattr(interaction, "status", None) == "incomplete":
                    result = {
                        "final_translation": fallback_text,
                        "improvements": [],
                        "llm_active": False,
                        "used_model": candidate_model,
                    }
                    add_local_improvement(result, source_lang, "incomplete", first=True)
                    return result

                raw_json = extract_interaction_text(interaction) if interaction is not None else ""
                final_trans = ""
                improvements: List[str] = []

                if raw_json:
                    try:
                        validated = RefinementSchema.model_validate_json(raw_json)
                        final_trans = validated.final_translation
                        improvements = list(validated.improvements)
                    except Exception:
                        parsed = extract_gemini_json(raw_json)
                        final_trans = parsed.get("final_translation") or ""
                        improvements = list(parsed.get("improvements") or [])

                if final_trans and final_trans.strip():
                    result = {
                        "final_translation": final_trans,
                        "improvements": improvements,
                        "llm_active": True,
                        "used_model": candidate_model,
                    }
                    if consulted_refs:
                        add_local_improvement(result, source_lang, "references_used", references=", ".join(consulted_refs))
                    if candidate_model != requested_model:
                        add_local_improvement(
                            result, source_lang, "fallback_model", first=True,
                            requested=requested_model, used=candidate_model,
                        )
                    if deprecation_note:
                        add_local_improvement(
                            result, source_lang, "deprecated", first=True,
                            model=(override_model or GEMINI_MODEL or DEFAULT_GEMINI_MODEL).strip(),
                        )
                    return result

                last_error_msg = ui_message(source_lang, "invalid_response", model=candidate_model)
                break
            except Exception as exc:
                status_code, should_fallback = _classify_gemini_exception(exc)
                diagnostic_event("gemini_error", status=status_code, error_type=type(exc).__name__)
                safe_err = sanitize_error_message(str(exc) or type(exc).__name__, active_key)
                last_error_msg = f"{candidate_model}: {safe_err}"
                logger.warning("Gemini API feil (%s): %s", status_code, last_error_msg)

                if status_code == 503 and not retried_overload:
                    retried_overload = True
                    await asyncio.sleep(1.5)
                    continue

                if should_fallback:
                    break

                result = {
                    "final_translation": fallback_text,
                    "improvements": [],
                    "llm_active": False,
                    "used_model": candidate_model,
                }
                add_local_improvement(result, source_lang, "api_error", model=candidate_model, error=safe_err)
                return result

        idx += 1

    result = {
        "final_translation": fallback_text,
        "improvements": [],
        "llm_active": False,
        "used_model": requested_model,
    }
    add_local_improvement(result, source_lang, "no_model", error=last_error_msg)
    return result


async def _run_single_pipeline_events(
    req: TranslateRequest,
    header_api_key: Optional[str] = None,
    pipeline_chunk: Optional[Tuple[int, int]] = None,
) -> AsyncGenerator[dict, None]:
    """Felles pipeline-generator som brukes av både /api/translate og /api/translate-stream."""
    src_lang = req.source_lang
    is_sami_source = src_lang == "sme"
    effective_key = (req.api_key or header_api_key or GEMINI_API_KEY).strip() or None

    use_tartu = req.use_tartu and not is_sami_source
    # Trinn 1: TartuNLP eller direkte Gemini-oversettelse
    yield progress_event(
        src_lang, 1, 20,
        "step1_sami" if is_sami_source else (
            "step1_translation" if use_tartu else "step1_gemini_translation"
        ),
        "step1_sami_detail" if is_sami_source else (
            "step1_detail" if use_tartu else "step1_gemini_detail"
        ),
        language={"nor": "Norsk", "swe": "Svenska", "fin": "Suomi", "eng": "English"}.get(src_lang, ""),
    )

    if is_sami_source:
        tartu_raw: Optional[str] = req.text
        tartu_display = req.text
    elif use_tartu:
        async with diagnostic_step("tartu"):
            tartu_raw = await call_tartu_mt(req.text, src=src_lang, tgt="sme")
        tartu_display = (
            tartu_raw
            if tartu_raw is not None
            else ui_message(src_lang, "no_tartu")
        )
    else:
        tartu_raw = None
        tartu_display = ui_message(src_lang, "tartu_skipped")

    # Trinn 2: Divvun 1. runde (kjøres KUN når vi faktisk har samisk tekst å sjekke!)
    yield progress_event(
        src_lang, 2, 40, "step2",
        "step2_detail"
        if tartu_raw is not None and req.auto_apply_divvun
        else "step2_skipped",
    )

    divvun_initial = {"errs": [], "api_errors": []}
    if tartu_raw is not None:
        if req.auto_apply_divvun:
            async with diagnostic_step("divvun_initial"):
                divvun_initial = await call_divvun_grammar_chunked(tartu_raw, stage="initial")
        initial_errs = divvun_initial.get("errs", [])
        divvun_pre_corrected: Optional[str] = tartu_raw
        if req.auto_apply_divvun:
            divvun_pre_corrected = apply_divvun_suggestions(
                tartu_raw,
                initial_errs,
                protect_proper_nouns=True,
                source_text="" if is_sami_source else req.text,
            )
        local_tips = local_heuristic_checks(
            "" if is_sami_source else req.text,
            divvun_pre_corrected or "",
            src_lang,
        )
    else:
        initial_errs = []
        divvun_pre_corrected = None
        local_tips = []

    # Trinn 3: Gemini 4 Språkvask / Oversettelse
    if req.use_llm:
        chosen_model, _ = normalize_gemini_model(req.model)
        yield progress_event(
            src_lang, 3, 70, "step3_sami" if is_sami_source else "step3_translation",
            "step3_sami_detail" if is_sami_source else "step3_detail", model=chosen_model,
        )
        async with diagnostic_step("gemini"):
            llm_result = await call_gemini_refiner(
                source_text=req.text,
                tartu_draft=tartu_raw,
                divvun_corrected=divvun_pre_corrected,
                divvun_errs=initial_errs,
                local_tips=local_tips,
                override_key=effective_key,
                override_model=req.model,
                source_lang=src_lang,
                thinking_level=req.thinking_level,
                glossary=req.glossary,
            )
    else:
        if divvun_pre_corrected is None and not is_sami_source:
            llm_result = {
                "final_translation": "",
                "improvements": [],
                "llm_active": False,
                "used_model": None,
            }
            add_local_improvement(llm_result, src_lang, "no_translation")
        else:
            llm_result = {
                "final_translation": divvun_pre_corrected or req.text,
                "improvements": [],
                "llm_active": False,
                "used_model": None,
            }
            add_local_improvement(llm_result, src_lang, "gemini_off")

    gemini_text = llm_result.get("final_translation") or ""
    llm_succeeded = bool(llm_result.get("llm_active", False))
    if use_tartu and tartu_raw is None:
        add_local_improvement(llm_result, src_lang, "no_tartu")

    # Trinn 4: Sluttkontroll med Divvun
    yield progress_event(
        src_lang, 4, 88, "step4",
        "step4_detail" if req.auto_apply_divvun else "step4_spell_only",
    )

    final_text = gemini_text
    final_divvun = {"errs": [], "api_errors": []}
    if req.auto_apply_divvun and final_text.strip():
        async with diagnostic_step("divvun_final"):
            final_divvun = await call_divvun_grammar_chunked(final_text, stage="final")
    final_errs = final_divvun.get("errs", [])

    # Sluttkontrollen skal bare vise feil og foreslå rettinger; teksten endres ikke her.
    # Divvun-forslag etter Gemini må være et eksplisitt valg fra brukeren.
    # Siste ord-for-ord rettskrivingstest via Divvun Speller (/speller/se)
    try:
        speller_errs = []
        if final_text.strip():
            async with diagnostic_step("speller"):
                speller_errs = await call_divvun_speller(final_text)
        speller_error = None
    except DivvunSpellerError as exc:
        speller_errs = []
        speller_error = str(exc)
    localize_speller_errors(speller_errs, src_lang)
    merged_final_errs = merge_divvun_errors(final_errs, speller_errs)
    divvun_warnings: List[Dict[str, str]] = []
    context = pipeline_chunk
    if tartu_raw is not None:
        for failure in divvun_initial.get("api_errors", []):
            divvun_warnings.append(add_divvun_chunk_notice(
                llm_result, src_lang, "divvun_initial_chunk_error",
                current=failure["current"], total=failure["total"],
                context=pipeline_chunk,
                error=failure["error"],
            ))
    for failure in final_divvun.get("api_errors", []):
        divvun_warnings.append(add_divvun_chunk_notice(
            llm_result, src_lang, "divvun_grammar_chunk_error",
            current=failure["current"], total=failure["total"],
            context=context,
            error=failure["error"],
        ))
    if speller_error:
        divvun_warnings.append(add_divvun_chunk_notice(
            llm_result, src_lang, "divvun_speller_error",
            current=1, total=1, context=context,
            error=speller_error,
        ))

    final_local_tips = (
        local_heuristic_checks("" if is_sami_source else req.text, final_text, src_lang)
        if final_text.strip()
        else []
    )

    combined_tips = (
        final_local_tips
        if llm_succeeded
        else (local_tips + [t for t in final_local_tips if t not in local_tips])
    )

    result_payload = {
        "source_text": req.text,
        "source_lang": src_lang,
        "step1_tartu_raw": tartu_display,
        "step1_raw_translations": (
            {
                language: ui_message(
                    language, "tartu_skipped" if not req.use_tartu else "no_tartu"
                )
                for language in UI_LANGUAGES
            }
            if tartu_raw is None and not is_sami_source else {}
        ),
        "step1_had_tartu": tartu_raw is not None,
        "step2_divvun_initial_errors": initial_errs,
        "step2_divvun_corrected": divvun_pre_corrected or "",
        "step3_final_text": final_text,
        "step3_improvements": llm_result.get("improvements", []),
        "improvement_translations": llm_result.get("improvement_translations", {}),
        "llm_active": llm_succeeded,
        "result_incomplete": (req.use_llm and not llm_succeeded) or not final_text.strip(),
        "used_model": llm_result.get("used_model"),
        "final_divvun_errors": merged_final_errs,
        "divvun_check_incomplete": bool(
            (
                req.auto_apply_divvun
                and (
                    (tartu_raw is not None and divvun_initial.get("api_errors"))
                    or final_divvun.get("api_errors")
                )
            ) or speller_error
        ),
        "divvun_warnings": divvun_warnings,
        "language_tips": combined_tips,
    }
    diagnostic_event(
        "pipeline_part",
        part=pipeline_chunk[0] if pipeline_chunk else 1,
        total=pipeline_chunk[1] if pipeline_chunk else 1,
        tartu_requested=use_tartu if not is_sami_source else None,
        tartu_available=tartu_raw is not None if not is_sami_source else None,
        gemini_requested=req.use_llm,
        gemini_active=llm_succeeded,
        divvun_grammar_enabled=req.auto_apply_divvun,
        result_incomplete=result_payload["result_incomplete"],
        divvun_incomplete=result_payload["divvun_check_incomplete"],
    )

    yield {
        "type": "result",
        "percent": 100,
        "data": result_payload,
    }


def split_pipeline_text(text: str, limit: int = PIPELINE_CHUNK_SIZE) -> List[Tuple[str, str]]:
    """Del på linjeskift eller mellomrom og behold skilletegnene nøyaktig."""
    parts: List[Tuple[str, str]] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit + 1)
        if cut <= 0:
            cut = remaining.rfind(" ", 0, limit + 1)
        if cut <= 0:
            cut = limit
        while cut > 0 and remaining[cut - 1].isspace():
            cut -= 1
        if cut == 0:
            cut = limit
        match = re.match(r"\s+", remaining[cut:])
        separator = match.group(0) if match else ""
        parts.append((remaining[:cut], separator))
        remaining = remaining[cut + len(separator):]
    if remaining:
        parts.append((remaining, ""))
    return parts


def divvun_chunk_context(context: Optional[Tuple[int, int]], lang: str) -> str:
    if not context:
        return ""
    current, total = context
    labels = {
        "nor": f" i tekstdel {current} av {total}",
        "swe": f" i textdel {current} av {total}",
        "fin": f" tekstiosassa {current}/{total}",
        "eng": f" in text part {current} of {total}",
        "sme": f" teavstaoasis {current}/{total}",
    }
    return labels.get(lang, labels["nor"])


def add_divvun_chunk_notice(
    result: dict,
    lang: str,
    key: str,
    *,
    current: int,
    total: int,
    context: Optional[Tuple[int, int]],
    error: str,
) -> Dict[str, str]:
    variants = {
        language: ui_message(
            language, key, current=current, total=total,
            context=divvun_chunk_context(context, language), error=error
        )
        for language in UI_LANGUAGES
    }
    message = variants[lang]
    result.setdefault("improvements", []).append(message)
    result.setdefault("improvement_translations", {})[message] = variants
    result.setdefault("divvun_warnings", []).append(variants)
    return variants


async def call_divvun_grammar_chunked(text: str, stage: str = "proofread") -> dict:
    """Kontrollerer grammatikk i korte biter og bevarer treff og feil per bit."""
    parts = split_pipeline_text(text, limit=DIVVUN_GRAMMAR_CHUNK_SIZE)
    semaphore = asyncio.Semaphore(DIVVUN_GRAMMAR_CONCURRENCY)

    async def check_part(index: int, part: str) -> dict:
        async with semaphore:
            token = diagnostic_grammar_part.set({"stage": stage, "part": index + 1, "total": len(parts)})
            try:
                response = await call_divvun_grammar(part)
            finally:
                diagnostic_grammar_part.reset(token)
        return {"index": index, **response}

    results = await asyncio.gather(
        *(check_part(index, part) for index, (part, _) in enumerate(parts))
    )
    errors: List[dict] = []
    api_errors: List[dict] = []
    offset = 0
    for (part, separator), response in zip(parts, results):
        for error in response.get("errs") or []:
            adjusted = dict(error)
            if isinstance(adjusted.get("start_index"), int):
                adjusted["start_index"] += offset
            if isinstance(adjusted.get("end_index"), int):
                adjusted["end_index"] += offset
            errors.append(adjusted)
        if response.get("api_error"):
            diagnostic_event("divvun_grammar_part_incomplete", stage=stage,
                             part=response["index"] + 1, total=len(parts))
            api_errors.append({
                "current": response["index"] + 1,
                "total": len(parts),
                "error": response["api_error"],
            })
        offset += len(part) + len(separator)

    return {
        "text": text,
        "errs": errors,
        "api_errors": api_errors,
        "api_error": "; ".join(
            f"del {failure['current']}/{failure['total']}: {failure['error']}"
            for failure in api_errors
        ) or None,
    }


async def run_translation_pipeline_events(
    req: TranslateRequest,
    header_api_key: Optional[str] = None,
) -> AsyncGenerator[dict, None]:
    parts = split_pipeline_text(req.text)
    if len(parts) <= 1:
        async for event in _run_single_pipeline_events(req, header_api_key):
            yield event
        return

    results: List[dict] = []
    for index, (text, _) in enumerate(parts):
        async for event in _run_single_pipeline_events(
            req.model_copy(update={"text": text}),
            header_api_key,
            pipeline_chunk=(index + 1, len(parts)),
        ):
            if event["type"] == "progress":
                for lang, translation in event["translations"].items():
                    translation["detail"] = (
                        ui_message(lang, "chunk_progress", current=index + 1, total=len(parts))
                        + " " + translation["detail"]
                    )
                event.update(event["translations"][req.source_lang])
                event["percent"] = min(99, round((index + event["percent"] / 100) * 100 / len(parts)))
                yield event
            elif event["type"] == "result":
                results.append(event["data"])

    first = results[0]
    merged = dict(first)
    merged["source_text"] = req.text
    merged["step1_had_tartu"] = all(result["step1_had_tartu"] for result in results)
    merged["step1_raw_translations"] = {}
    merged["step3_improvements"] = []
    merged["improvement_translations"] = {}
    merged["step2_divvun_initial_errors"] = []
    merged["final_divvun_errors"] = []
    merged["divvun_warnings"] = []
    merged["language_tips"] = []
    merged["result_incomplete"] = any(result["result_incomplete"] for result in results)
    merged["divvun_check_incomplete"] = any(result["divvun_check_incomplete"] for result in results)
    merged["llm_active"] = all(result["llm_active"] for result in results)
    models = list(dict.fromkeys(result["used_model"] for result in results if result["used_model"]))
    merged["used_model"] = ", ".join(models) if models else None
    final_chunks: List[str] = []
    raw_chunks: List[str] = []
    corrected_chunks: List[str] = []
    final_offset = 0
    raw_offset = 0

    for index, ((_, separator), result) in enumerate(zip(parts, results)):
        final_text = result["step3_final_text"]
        if not final_text:
            final_text = ui_message(req.source_lang, "chunk_missing", current=index + 1)
            merged["result_incomplete"] = True
        if result["result_incomplete"]:
            notice: dict = {}
            add_local_improvement(notice, req.source_lang, "chunk_failed", current=index + 1, total=len(parts))
            merged["step3_improvements"].extend(notice["improvements"])
            merged["improvement_translations"].update(notice["improvement_translations"])
        final_chunks.append(final_text + separator)
        raw_text = result["step1_tartu_raw"]
        raw_chunks.append(raw_text + separator)
        corrected_chunks.append(result["step2_divvun_corrected"] + separator)
        for error in result["final_divvun_errors"]:
            adjusted = dict(error)
            if isinstance(adjusted.get("start_index"), int):
                adjusted["start_index"] += final_offset
            if isinstance(adjusted.get("end_index"), int):
                adjusted["end_index"] += final_offset
            merged["final_divvun_errors"].append(adjusted)
        for error in result["step2_divvun_initial_errors"]:
            adjusted = dict(error)
            if isinstance(adjusted.get("start_index"), int):
                adjusted["start_index"] += raw_offset
            if isinstance(adjusted.get("end_index"), int):
                adjusted["end_index"] += raw_offset
            merged["step2_divvun_initial_errors"].append(adjusted)
        final_offset += len(final_text) + len(separator)
        raw_offset += len(raw_text) + len(separator)
        merged["step3_improvements"].extend(result["step3_improvements"])
        merged["improvement_translations"].update(result["improvement_translations"])
        merged["divvun_warnings"].extend(result.get("divvun_warnings", []))
        for tip in result["language_tips"]:
            if tip not in merged["language_tips"]:
                merged["language_tips"].append(tip)

    merged["step1_tartu_raw"] = "".join(raw_chunks)
    merged["step2_divvun_corrected"] = "".join(corrected_chunks)
    merged["step3_final_text"] = "".join(final_chunks)
    yield {"type": "result", "percent": 100, "data": merged}


@app.post("/api/translate")
async def translate_pipeline(
    req: TranslateRequest,
    x_gemini_api_key: Annotated[
        Optional[str], Header(alias="X-Gemini-Api-Key")
    ] = None,
):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail=ui_message(req.source_lang, "empty_text"))

    async with diagnostic_operation("translate", len(req.text), req.source_lang):
        final_data = None
        async for event in run_translation_pipeline_events(req, header_api_key=x_gemini_api_key):
            if event.get("type") == "result":
                final_data = event["data"]

        if final_data is None:
            raise HTTPException(status_code=500, detail=ui_message(req.source_lang, "no_result"))
        return final_data


STREAM_HEARTBEAT_SECONDS = 15.0


async def with_heartbeat(events: AsyncGenerator[dict, None]) -> AsyncGenerator[dict, None]:
    """Sender jevnlige heartbeat-hendelser så proxyer ikke stenger en stille strøm."""
    iterator = events.__aiter__()
    pending = asyncio.ensure_future(iterator.__anext__())
    try:
        while True:
            done, _ = await asyncio.wait({pending}, timeout=STREAM_HEARTBEAT_SECONDS)
            if not done:
                yield {"type": "heartbeat"}
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                return
            yield event
            pending = asyncio.ensure_future(iterator.__anext__())
    finally:
        if not pending.done():
            pending.cancel()
        await events.aclose()


@app.post("/api/translate-stream")
async def translate_pipeline_stream(
    req: TranslateRequest,
    x_gemini_api_key: Annotated[
        Optional[str], Header(alias="X-Gemini-Api-Key")
    ] = None,
):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail=ui_message(req.source_lang, "empty_text"))

    effective_key = (req.api_key or x_gemini_api_key or GEMINI_API_KEY).strip()

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            async with diagnostic_operation("translate-stream", len(req.text), req.source_lang):
                async for event in with_heartbeat(
                    run_translation_pipeline_events(req, header_api_key=x_gemini_api_key)
                ):
                    yield json.dumps(event, ensure_ascii=False) + "\n"
        except asyncio.CancelledError:
            logger.info("Klienten avbrøt oversettelsesstrømmen.")
            raise
        except Exception as exc:
            safe_msg = sanitize_error_message(str(exc) or type(exc).__name__, effective_key)
            logger.error("Uventet feil i translate-stream: %s", safe_msg)
            yield json.dumps({"type": "error", "message": safe_msg}, ensure_ascii=False) + "\n"

    return StreamingResponse(event_generator(), media_type="application/x-ndjson")


@app.post("/api/proofread")
async def proofread_only(req: ProofreadRequest):
    """Lar brukeren kjøre ren Divvun-korrektur + Speller (/speller/se) + språksjekk når de redigerer den samiske teksten manuelt."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail=ui_message(req.source_lang, "empty_text"))
    async with diagnostic_operation("proofread", len(req.text), req.source_lang):
        return await run_proofread(req)


async def run_proofread(req: ProofreadRequest):
    grammar_result = await call_divvun_grammar_chunked(req.text, stage="proofread")
    warnings: dict = {}
    divvun_warnings: List[Dict[str, str]] = []
    for failure in grammar_result.get("api_errors", []):
        divvun_warnings.append(add_divvun_chunk_notice(
            warnings, req.source_lang, "divvun_grammar_chunk_error",
            current=failure["current"], total=failure["total"], context=None, error=failure["error"],
        ))

    speller_errs: List[dict] = []
    speller_parts = split_pipeline_text(req.text)
    offset = 0
    for index, (text, separator) in enumerate(speller_parts):
        try:
            part_errors = await call_divvun_speller(text)
        except DivvunSpellerError as exc:
            part_errors = []
            divvun_warnings.append(add_divvun_chunk_notice(
                warnings, req.source_lang, "divvun_speller_chunk_error",
                current=index + 1, total=len(speller_parts), context=None, error=str(exc),
            ))
        localize_speller_errors(part_errors, req.source_lang)
        for error in part_errors:
            adjusted = dict(error)
            if isinstance(adjusted.get("start_index"), int):
                adjusted["start_index"] += offset
            if isinstance(adjusted.get("end_index"), int):
                adjusted["end_index"] += offset
            speller_errs.append(adjusted)
        offset += len(text) + len(separator)

    merged_errs = merge_divvun_errors(grammar_result.get("errs", []), speller_errs)
    tips = local_heuristic_checks("", req.text, req.source_lang)
    diagnostic_event("proofread_result", divvun_incomplete=bool(divvun_warnings),
                     warning_count=len(divvun_warnings))
    return {
        "text": req.text,
        "errs": merged_errs,
        "language_tips": tips,
        "warnings": warnings.get("improvements", []),
        "improvement_translations": warnings.get("improvement_translations", {}),
        "divvun_check_incomplete": bool(divvun_warnings),
        "divvun_warnings": divvun_warnings,
    }


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")
