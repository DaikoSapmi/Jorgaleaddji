# Jorgaleaddji & Divvun Studio (Gemini 4 Edition)

Et helhetlig oversettelses-, språkvask- og korrekturverktøy for nordsamisk (*davvisámegiella*), tilpasset Docker (Apple Silicon / Linux) og konfigurert på **port 8090**.

## Støttede arbeidsmåter
1. **Norsk → davvisámegiella:** Oversettelse til nordsamisk.
2. **Svensk → davvisámegiella:** Oversettelse til nordsamisk.
3. **Finsk → davvisámegiella:** Oversettelse til nordsamisk.
4. **Engelsk → davvisámegiella:** Oversettelse til nordsamisk.
5. **Davvisámegiella → davvisámegiella:** Språkvask og korrektur av eksisterende nordsamisk tekst.

Oversettelse går direkte fra kildeteksten til Gemini med DULKA-skillen som oversetter. Ved nordsamisk kildetekst brukes Giellaverdde til språkvask. Divvun grammatikkontroll og TartuNLP er ikke del av pipelinen; Divvun Speller kontrollerer stavemåte til slutt. Forslag endrer ikke teksten automatisk. Vurder alltid resultatet; hvis en tjeneste ikke fullfører, vises advarsler.

## Nytt i Gemini 4 Edition
- **Google GenAI SDK (`google-genai >= 3.2.0`) & Interactions API:** Modellvalget omfatter `gemini-4-hydrogen` (standard), `gemini-4-argon`, `gemini-3.8-flash` og `gemini-3.5-flash-lite`, med valgbar tenkedybde (`low`, `medium`, `high`). Ved utilgjengelig modell eller kvoteproblemer forsøkes Hydrogen, deretter Flash og Flash-Lite, uten å prøve Argon automatisk. Tilgjengelighet, kvoter og priser avhenger av Google og API-prosjektet; sjekk [Googles priser](https://ai.google.dev/gemini-api/docs/pricing). Gemini-forespørsler har en timeout på 10 minutter.
- **Egen ordliste / terminologi & hurtigoppslag i Sátni.org:** Legg inn faste fagtermer (`kildeord = samisk term`) og slå opp markerte ord direkte i Giellagáldus termbase på [Sátni.org](https://satni.org).
- **Endringsvisning (Diff) & samisk spesialtegn-rad:** Se nøyaktig hvilke ord som ble endret i språkvasken, og sett raskt inn `Á á Č č Đ đ Ŋ ŋ Š š Ŧ ŧ Ž ž ” –`.
- **DULKA-oversettelse og Divvun-stavekontroll:** Gemini følger den separate `dulka`-skillen for oversettelse, og bruker `giellaverdde` for nordsamisk korrektur. Divvun Speller kontrollerer kun stavemåte etterpå; grammatikkontroll og TartuNLP brukes ikke.
- **Lange tekster:** Tekster på opptil 50 000 tegn deles automatisk opp ved linjeskift eller mellomrom før behandling og settes sammen igjen. En feil i én tekstdel stopper ikke resten av pipelinen. «Språkvask & råd» viser lokale språkråd, og Divvun Speller kontrollerer stavemåte separat. Fremdriften viser hvilken tekstdel som behandles.
- **Raskt webgrensesnitt:** Ingen ekstern JS-kompilering ved oppstart, tastatur- og skjermleserstøtte, avbryt-knapp (`AbortController`) og nøkkelhåndtering via HTTP-headere. Enkelte nettlesere kan laste polyfills fra eksterne CDN-er; se krediteringene nederst.
- **Språkvalg:** Grensesnitt, fremdrift og lokale språkråd følger valgt kildespråk (norsk, svensk, finsk, engelsk eller nordsamisk). Gemini-genererte råd og merknader fra eksterne tjenester kan foreløpig ha et annet språk.

### Vedlikehold av språkversjoner

Når du skal rette eller forbedre en oversettelse i grensesnittet, oppdater den tilsvarende teksten i alle fem språkene:

- `static/ui-strings.js` inneholder synlige grensesnittstekster, statusmeldinger, tilgjengelighetstekster og de innebygde språkreglene. Nøklene skal være identiske for `nor`, `swe`, `fin`, `eng` og `sme`.
- `static/tips.json` inneholder oversettelsene av lokale, automatiske språkråd. Behold regelenes ID-er og `{plassholdere}` uendret; de kobles til resultatene fra `local_heuristic_checks` i `main.py`.
- `static/server-messages.json` inneholder fremdriftsmeldinger og servergenererte, lokale varsler. Hvert element i en språkoversettelse følger rekkefølgen norsk, svensk, finsk, engelsk og nordsamisk.
- `static/app.js` kobler katalogtekstene til grensesnittet og håndterer språkbytte. Legg nye synlige tekster i katalogen, ikke som enkeltstående strenger i visningslogikken.

Kontroller at plassholdere som `{count}` finnes i alle språkversjoner, og kjør testene etter endringer:

```bash
pytest
```

Gemini-genererte råd og forklaringer direkte fra eksterne tjenester er ikke dekket av disse katalogene ennå.

## Bruk Giellaverdde som egen AI-skill

`skills/giellaverdde/` er en selvstendig skill som kan gjenbrukes utenfor Jorgaleaddji. Den følger den vanlige Agent Skills-strukturen med `SKILL.md` og tilhørende `references/`. Jorgaleaddji leser filene direkte; andre AI-verktøy oppdager ikke nødvendigvis rotmappen `skills/` automatisk, så installer eller kopier skillen til verktøyets støttede plassering.

### Claude Code

Claude Code oppdager prosjektspesifikke skills under `.claude/skills/` og personlige skills under `~/.claude/skills/`. Fra et klonet Jorgaleaddji-repositorium kan du installere skillen for det aktuelle prosjektet slik:

```bash
mkdir -p .claude/skills
cp -R /path/to/Jorgaleaddji/skills/giellaverdde .claude/skills/giellaverdde
```

Bytt ut `/path/to/Jorgaleaddji` med stien til klonen. For personlig bruk på tvers av prosjekter kopierer du den i stedet til `~/.claude/skills/giellaverdde/`. Start Claude Code på nytt ved behov, og kall skillen med `/giellaverdde` eller la Claude velge den ut fra beskrivelsen i `SKILL.md`. Se [Claude Code-dokumentasjonen om skills](https://code.claude.com/docs/en/skills).

### Gemini CLI og andre verktøy

Bruk verktøyets dokumenterte installasjons- eller discovery-mekanisme for Agent Skills. Behold hele `giellaverdde/`-mappen, spesielt `SKILL.md` og `references/`, og plasser den der verktøyet forventer skills. Ikke anta at alle klienter automatisk leser `skills/` fra roten; stier og støtte for referansefiler varierer mellom verktøy.

## Bruk DULKA som egen AI-skill

`skills/dulka/SKILL.md` er oversettelsesskillen. For nordsamisk må den installeres sammen med `skills/giellaverdde/`, som inneholder oppslagsfilene DULKA viser til. Kopier begge mappene til verktøyets støttede Agent Skills-plassering.

Eksempel for Claude Code:

```bash
mkdir -p .claude/skills
cp -R /path/to/Jorgaleaddji/skills/dulka .claude/skills/dulka
cp -R /path/to/Jorgaleaddji/skills/giellaverdde .claude/skills/giellaverdde
```

## Språklig normgrunnlag
1. **Sámediggi & Sámi Giellagáldu: Riektačállinrávvagat (reviderejuvvon 2019)** – Tegnsetting (`”...”`, komma, tankestrek `–`, skråstrek), sammensatte ord og flerordsuttrykk (*Min Áigi -aviisa*), store/små forbokstaver, tall- og datobøyning, fremmedord og laktapartihkkalat.
2. **NRK Sámi Giellagiehtagirji** – Verbspråk mot substantivsyke, aktiv form fremfor unødvendig passiv, refleksivt *iežas* vs. *su*, spørrepartikkel *-go*, *vai* vs. *dahje*, og kasusstyring (rekšuvdna).
3. **Giellaverdde og DULKA** – Språkfaglige retningslinjer for nordsamisk språkvask og oversettelse.

## Oppstart med Docker Compose

```bash
cp .env.example .env
# Legg inn GEMINI_API_KEY i .env (eller legg den rett inn under Innstillinger i nettleseren)
docker compose up -d --build
```

Åpne deretter `http://localhost:8090` i nettleseren.

I Innstillinger finnes en veiledning ved Gemini API-nøkkelfeltet. En nøkkel som legges inn der, lagres i nettleseren; tøm feltet og klikk utenfor for å fjerne den fra nettleseren.

### Feilsøking og logger

Docker Compose lagrer tekniske hendelser i det vedvarende volumet `diagnostic-logs`. Se den løpende loggen med:

```bash
docker compose exec sami-translator tail -f /app/logs/diagnostics.log
```

Loggen har tidsstempel og tilfeldig forespørsels-ID, samt blant annet tekstlengde, språk, tjenestestatus, feiltyper, delnummer og varighet. Den lagrer ikke tekst, ordliste, API-nøkler, IP-adresser eller feiltekster fra tjenestene. Filen roteres ved 5 MB; opptil fire eldre filer beholdes. Volumet beholdes ved vanlig omstart og gjenoppbygging. Beskytt likevel tilgang til loggene og slett dem etter behov. `docker compose down -v` sletter volumet.

Hendelsene `step_start` og `step_end` viser hvilket trinn (`gemini`, `speller`) som pågikk, og hvor lenge. Strømmen sender også en `heartbeat` hvert 15. sekund, slik at proxyer ikke stenger en stille forbindelse.

Ved kjøring uten Compose kan fil-logg aktiveres ved å sette miljøvariabelen `JORGALEADDJI_LOG_DIR` til en skrivbar mappe med begrenset tilgang. Den vanlige konsollloggen vises fortsatt med `docker compose logs -f sami-translator` og kan inneholde mer detaljerte feilmeldinger fra tjenestene.

## Kjøre tester

```bash
docker compose exec sami-translator pytest
# eller lokalt i et virtuelt miljø:
pytest
```

For JavaScript-testene lokalt kreves Node.js:

```bash
node --test test_suggestions.cjs
```

## Eksterne tjenester og kreditering

Takk til utviklerne og språkfagmiljøene bak tjenestene og ressursene prosjektet bruker:

- **[Divvun](https://divvun.no/), UiT Norges arktiske universitet** – stavekontroll gjennom [Divvun API](https://github.com/divvun/divvun-api).
- **[Google Gemini API](https://ai.google.dev/gemini-api/docs)** – kjører DULKA-oversettelse og Giellaverdde-språkvask. [Google Gen AI SDK](https://github.com/googleapis/python-genai) brukes til API-kall; se også [vilkårene for Gemini API](https://ai.google.dev/gemini-api/terms).
- **[Sátni.org](https://satni.org/)** – ord- og termoppslag som åpnes på brukerens initiativ. Se [Sátni.org-prosjektet](https://github.com/divvun/satni-frontend).
- **[esm.sh](https://esm.sh/)** – leverer `@microsoft/focusgroup-polyfill` til nettlesere som trenger den. **[UNPKG](https://unpkg.com/)** leverer [OddBirds popover-polyfill](https://github.com/oddbird/popover-polyfill), med [BSD-3-Clause-lisens](https://github.com/oddbird/popover-polyfill/blob/main/LICENSE), når nettleseren mangler støtte.
- **[Sámediggi](https://samediggi.no) / [Sámi Giellagáldu](https://giella.org) og [NRK Sápmi](https://nrk.no/sapmi)** – språkfaglig normgrunnlag, som beskrevet under «Språklig normgrunnlag». Referansefilene i `skills/giellaverdde/references/` oppgir også kilder for de enkelte språkreglene. Skillen ligger i `skills/giellaverdde/` for deling og gjenbruk i offentlige GitHub-repositorier.

Tjenestene har egne vilkår og personvernregler. Tekst kan sendes til Google og Divvun som del av behandlingen; vurder derfor om teksten kan deles med disse leverandørene. Sjekk gjeldende bruksvilkår, lisens og eventuelle krav om synlig kreditering hos hver leverandør før offentlig drift. Kreditering her er ikke en bekreftelse på at alle slike krav eller rettigheter til referansematerialet er avklart.
