"""The index-head vocabulary of the R-239 veto, one table keyed by concept (R-239 harden).

A noun that numbers a choice, draft, step, part, size or measure ("Take Two", "Chapter
Two", "Size Eight", "ví dụ Hai") makes a number word an index, never a name. Each concept
lists its forms in every covered language, singular and plural, so a language cannot be
left out: ``_row`` takes every language as a required argument, and a tracked parity test
(``tests/unit/test_generation_index_heads.py``) fails on an empty form.

Entry grammar: ``"singular forms | plural forms"``, forms separated by commas, each form
one or two words; ``=`` as the plural means the language does not inflect the noun.
Forms are written with their natural accents; the gate matches their skeletons (accents,
case and confusables folded; German umlaut and eszett forms also by their transliteration).
Two-word forms match as an adjacent pair. A single Vietnamese form with marks matches
exactly (``"lần"`` is a head, ``"Lan"`` is a name); write the unmarked spelling as an extra
form only where the skeleton is not another common word (``"cuon"`` for ``"cuốn"``).

Collisions (attempt 2): the gate matches every language at once, so a form whose
accent-stripped spelling is also a common word or given name elsewhere ("band", "fall",
"lot", "Tomas", "Große") would refuse real prompts. Such a form ends with ``~``: a marked form
then matches only as written (``bände~``), an unmarked one matches nothing. It stays in the
table so every concept keeps a form in every language, and a tracked test requires the flag
exactly where the form equals a word of the collision stoplist. A marked word of the prompt
never matches an unmarked table form ("dễ" is not "de", "Văn" is not "van").

The table is an open list: a noun that is not here, or is flagged ``~``, still passes the
veto (residuals R-10 and R-19).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

COVERED_LANGUAGES: Final = ("en", "es", "de", "fr", "it", "nl", "id", "vi")

# Safety-bound: the German umlauts and eszett written out ("Größe" and "Groesse"); a German
# form matches in both spellings.
_GERMAN_TRANSLITERATION: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def german_transliteration(text: str) -> str:
    return text.casefold().translate(_GERMAN_TRANSLITERATION)


def _row(
    *, en: str, es: str, de: str, fr: str, it: str, nl: str, idn: str, vi: str
) -> Mapping[str, str]:
    return {"en": en, "es": es, "de": de, "fr": fr, "it": it, "nl": nl, "id": idn, "vi": vi}


# Safety-bound (R-239 veto): the concepts that number a supplied or generated thing.
INDEX_CONCEPTS: Final[Mapping[str, Mapping[str, str]]] = {
    "index": _row(
        en="index | indices, indexes",
        es="índice | índices",
        de="index | indizes, indices, indexe",
        fr="indice, index | indices, index",
        it="indice | indici",
        nl="index | indexen, indices",
        idn="indeks | =",
        vi="chỉ số, chỉ mục | =",
    ),
    "number": _row(
        en="number | numbers",
        es="número, numero | números",
        de="nummer, zahl | nummern, zahlen~",
        fr="numéro | numéros",
        it="numero | numeri",
        nl="nummer | nummers",
        idn="nomor, nomer | =",
        vi="số | =",
    ),
    "part": _row(
        en="part | parts",
        es="parte | partes",
        de="teil | teile",
        fr="partie, volet | parties, volets",
        it="parte | parti",
        nl="deel | delen",
        idn="bagian | =",
        vi="phần | =",
    ),
    "chapter": _row(
        en="chapter | chapters",
        es="capítulo | capítulos",
        de="kapitel | kapitel",
        fr="chapitre | chapitres",
        it="capitolo | capitoli",
        nl="hoofdstuk | hoofdstukken",
        idn="bab | =",
        vi="chương | =",
    ),
    "episode": _row(
        en="episode | episodes",
        es="episodio | episodios",
        de="episode, folge | episoden, folgen",
        fr="épisode | épisodes",
        it="episodio, puntata | episodi, puntate",
        nl="aflevering | afleveringen",
        idn="episode | =",
        vi="tập | =",
    ),
    "season": _row(
        en="season | seasons",
        es="temporada | temporadas",
        de="staffel | staffeln",
        fr="saison | saisons",
        it="stagione | stagioni",
        nl="seizoen | seizoenen",
        idn="musim | =",
        vi="mùa | =",
    ),
    "volume": _row(
        en="volume | volumes",
        es="volumen, tomo~ | volúmenes, tomos",
        de="band~ | bände~",
        fr="volume, tome | volumes, tomes",
        it="volume, tomo~ | volumi, tomi",
        nl="boekdeel, volume | boekdelen, volumes",
        idn="jilid | =",
        vi="quyển, cuốn, cuon | =",
    ),
    "act": _row(
        en="act | acts",
        es="acto | actos",
        de="akt | akte",
        fr="acte | actes",
        it="atto | atti",
        nl="bedrijf~ | bedrijven~",
        idn="babak | =",
        vi="hồi | =",
    ),
    "step": _row(
        en="step | steps",
        es="paso | pasos",
        de="schritt | schritte",
        fr="étape | étapes",
        it="passo | passi",
        nl="stap | stappen",
        idn="langkah | =",
        vi="bước, buoc | =",
    ),
    "option": _row(
        en="option | options",
        es="opción | opciones",
        de="option | optionen",
        fr="option | options",
        it="opzione | opzioni",
        nl="optie | opties",
        idn="opsi | =",
        vi="phương án, tùy chọn | =",
    ),
    "choice": _row(
        en="choice | choices",
        es="elección | elecciones",
        de="wahl, auswahl | wahlen",
        fr="choix | choix",
        it="scelta | scelte",
        nl="keuze | keuzes, keuzen",
        idn="pilihan | =",
        vi="lựa chọn | =",
    ),
    "pick": _row(
        en="pick | picks",
        es="selección | selecciones",
        de="auswahl | auswahlen",
        fr="sélection | sélections",
        it="selezione | selezioni",
        nl="selectie | selecties",
        idn="seleksi | =",
        vi="lựa chọn | =",
    ),
    "alternative": _row(
        en="alternative | alternatives",
        es="alternativa | alternativas",
        de="alternative | alternativen",
        fr="alternative | alternatives",
        it="alternativa | alternative",
        nl="alternatief | alternatieven",
        idn="alternatif | =",
        vi="phương án | =",
    ),
    "version": _row(
        en="version | versions",
        es="versión | versiones",
        de="version, fassung | versionen, fassungen",
        fr="version | versions",
        it="versione | versioni",
        nl="versie | versies",
        idn="versi | =",
        vi="phiên bản | =",
    ),
    "variant": _row(
        en="variant | variants",
        es="variante | variantes",
        de="variante | varianten",
        fr="variante | variantes",
        it="variante | varianti",
        nl="variant | varianten",
        idn="varian | =",
        vi="biến thể | =",
    ),
    "variation": _row(
        en="variation | variations",
        es="variación | variaciones",
        de="variation | variationen",
        fr="variation | variations",
        it="variazione | variazioni",
        nl="variatie | variaties",
        idn="variasi | =",
        vi="biến tấu | =",
    ),
    "draft": _row(
        en="draft | drafts",
        es="borrador | borradores",
        de="entwurf | entwürfe",
        fr="brouillon | brouillons",
        it="bozza | bozze",
        nl="ontwerp | ontwerpen",
        idn="draf, rancangan | =",
        vi="bản nháp | =",
    ),
    "take": _row(
        en="take | takes",
        es="toma~, grabación | tomas~, grabaciones",
        de="take, aufnahme | takes, aufnahmen",
        fr="prise | prises",
        it="ripresa | riprese",
        nl="opname | opnames, opnamen",
        idn="pengambilan | =",
        vi="lần quay | =",
    ),
    "attempt": _row(
        en="attempt | attempts",
        es="intento | intentos",
        de="versuch | versuche",
        fr="tentative | tentatives",
        it="tentativo | tentativi",
        nl="poging | pogingen",
        idn="percobaan | =",
        vi="lần, lần thử | =",
    ),
    "edit": _row(
        en="edit | edits",
        es="edición | ediciones",
        de="bearbeitung | bearbeitungen",
        fr="modification | modifications",
        it="modifica | modifiche",
        nl="bewerking | bewerkingen",
        idn="suntingan | =",
        vi="chỉnh sửa | =",
    ),
    "output": _row(
        en="output | outputs",
        es="salida | salidas",
        de="ausgabe | ausgaben",
        fr="sortie | sorties",
        it="uscita | uscite",
        nl="uitvoer | uitvoeren",
        idn="keluaran | =",
        vi="đầu ra | =",
    ),
    "result": _row(
        en="result | results",
        es="resultado | resultados",
        de="ergebnis | ergebnisse",
        fr="résultat | résultats",
        it="risultato | risultati",
        nl="resultaat | resultaten",
        idn="hasil | =",
        vi="kết quả | =",
    ),
    "generation": _row(
        en="generation | generations",
        es="generación | generaciones",
        de="generation | generationen",
        fr="génération | générations",
        it="generazione | generazioni",
        nl="generatie | generaties",
        idn="generasi | =",
        vi="thế hệ | =",
    ),
    "mockup": _row(
        en="mockup | mockups",
        es="maqueta | maquetas",
        de="mockup | mockups",
        fr="maquette | maquettes",
        it="mockup | mockup",
        nl="mockup | mockups",
        idn="mockup | =",
        vi="mockup | =",
    ),
    "sketch": _row(
        en="sketch | sketches",
        es="boceto | bocetos",
        de="skizze | skizzen",
        fr="croquis | croquis",
        it="schizzo | schizzi",
        nl="schets | schetsen",
        idn="sketsa | =",
        vi="phác thảo | =",
    ),
    "scene": _row(
        en="scene | scenes",
        es="escena | escenas",
        de="szene | szenen",
        fr="scène | scènes",
        it="scena | scene",
        nl="scène, scene | scènes, scenes",
        idn="adegan | =",
        vi="cảnh | =",
    ),
    "scenario": _row(
        en="scenario | scenarios",
        es="escenario | escenarios",
        de="szenario | szenarien",
        fr="scénario | scénarios",
        it="scenario | scenari",
        nl="scenario | scenarios",
        idn="skenario | =",
        vi="kịch bản | =",
    ),
    "item": _row(
        en="item | items",
        es="artículo, elemento | artículos, elementos",
        de="artikel, element | artikel, elemente",
        fr="article, élément | articles, éléments",
        it="articolo, elemento | articoli, elementi",
        nl="item, onderdeel | items, onderdelen",
        idn="butir, item | =",
        vi="mục | =",
    ),
    "entry": _row(
        en="entry | entries",
        es="entrada | entradas",
        de="eintrag | einträge",
        fr="entrée | entrées",
        it="voce~ | voci~",
        nl="inzending | inzendingen",
        idn="entri | =",
        vi="mục nhập | =",
    ),
    "tab": _row(
        en="tab | tabs",
        es="pestaña | pestañas",
        de="tab, reiter~ | tabs, reiter~",
        fr="onglet | onglets",
        it="scheda | schede",
        nl="tabblad | tabbladen",
        idn="tab | =",
        vi="tab | =",
    ),
    "card": _row(
        en="card | cards",
        es="tarjeta | tarjetas",
        de="karte | karten",
        fr="carte | cartes",
        it="carta | carte",
        nl="kaart | kaarten",
        idn="kartu | =",
        vi="thẻ | =",
    ),
    "still": _row(
        en="still~ | stills",
        es="fotograma | fotogramas",
        de="standbild | standbilder",
        fr="photogramme | photogrammes",
        it="fotogramma | fotogrammi",
        nl="still~ | stills",
        idn="cuplikan | =",
        vi="khung hình | =",
    ),
    "plate": _row(
        en="plate | plates",
        es="lámina | láminas",
        de="tafel | tafeln",
        fr="planche | planches",
        it="tavola | tavole",
        nl="plaat | platen",
        idn="pelat | =",
        vi="bản in, bản khắc | =",
    ),
    "template": _row(
        en="template | templates",
        es="plantilla | plantillas",
        de="vorlage | vorlagen",
        fr="modèle, gabarit | modèles, gabarits",
        it="modello | modelli",
        nl="sjabloon | sjablonen",
        idn="templat | =",
        vi="mẫu | =",
    ),
    "sample": _row(
        en="sample | samples",
        es="muestra~ | muestras",
        de="muster, probe | muster, proben",
        fr="échantillon | échantillons",
        it="campione~ | campioni~",
        nl="steekproef | steekproeven",
        idn="sampel, contoh | =",
        vi="mẫu vật | =",
    ),
    "example": _row(
        en="example | examples",
        es="ejemplo | ejemplos",
        de="beispiel | beispiele",
        fr="exemple | exemples",
        it="esempio | esempi",
        nl="voorbeeld | voorbeelden",
        idn="contoh | =",
        vi="ví dụ | =",
    ),
    "layout": _row(
        en="layout | layouts",
        es="disposición | disposiciones",
        de="layout | layouts",
        fr="disposition | dispositions",
        it="impaginazione | impaginazioni",
        nl="opmaak | opmaken",
        idn="tata letak | =",
        vi="bố cục | =",
    ),
    "render": _row(
        en="render | renders",
        es="renderizado | renderizados",
        de="rendering | renderings",
        fr="rendu | rendus",
        it="render | render",
        nl="render | renders",
        idn="render | =",
        vi="bản dựng | =",
    ),
    "shot": _row(
        en="shot | shots",
        es="plano | planos",
        de="einstellung | einstellungen",
        fr="plan, cadrage | plans, cadrages",
        it="inquadratura | inquadrature",
        nl="shot | shots",
        idn="bidikan | =",
        vi="cảnh quay, cú máy | =",
    ),
    "panel": _row(
        en="panel | panels",
        es="panel, viñeta | paneles, viñetas",
        de="panel | panels",
        fr="panneau, case | panneaux, cases",
        it="pannello, vignetta | pannelli, vignette",
        nl="paneel | panelen",
        idn="panel | =",
        vi="bảng | =",
    ),
    "row": _row(
        en="row | rows",
        es="fila | filas",
        de="reihe, zeile | reihen, zeilen",
        fr="rangée | rangées",
        it="riga, fila | righe, file",
        nl="rij | rijen",
        idn="baris | =",
        vi="hàng | =",
    ),
    "line": _row(
        en="line | lines",
        es="línea | líneas",
        de="linie | linien",
        fr="ligne | lignes",
        it="linea | linee",
        nl="lijn | lijnen",
        idn="garis | =",
        vi="dòng | =",
    ),
    "column": _row(
        en="column | columns",
        es="columna | columnas",
        de="spalte | spalten",
        fr="colonne | colonnes",
        it="colonna | colonne",
        nl="kolom | kolommen",
        idn="kolom | =",
        vi="cột | =",
    ),
    "slot": _row(
        en="slot | slots",
        es="ranura | ranuras",
        de="slot, steckplatz | slots, steckplätze",
        fr="emplacement | emplacements",
        it="slot, posizione | slot, posizioni",
        nl="slot, sleuf | sloten, sleuven",
        idn="slot | =",
        vi="khe | =",
    ),
    "section": _row(
        en="section | sections",
        es="sección | secciones",
        de="abschnitt | abschnitte",
        fr="section | sections",
        it="sezione | sezioni",
        nl="sectie | secties",
        idn="bagian, seksi~ | =",
        vi="đoạn | =",
    ),
    "round": _row(
        en="round | rounds",
        es="ronda | rondas",
        de="runde | runden",
        fr="manche | manches",
        it="turno, round | turni, round",
        nl="ronde | rondes, ronden",
        idn="putaran, ronde | =",
        vi="vòng | =",
    ),
    "turn": _row(
        en="turn | turns",
        es="turno | turnos",
        de="zug~ | züge",
        fr="tour~ | tours~",
        it="turno | turni",
        nl="beurt | beurten",
        idn="giliran | =",
        vi="lượt, luot | =",
    ),
    "stage": _row(
        en="stage | stages",
        es="etapa | etapas",
        de="stufe | stufen",
        fr="stade~ | stades",
        it="tappa | tappe",
        nl="etappe | etappes, etappen",
        idn="tahap | =",
        vi="giai đoạn | =",
    ),
    "phase": _row(
        en="phase | phases",
        es="fase | fases",
        de="phase | phasen",
        fr="phase | phases",
        it="fase | fasi",
        nl="fase | fases, fasen",
        idn="fase | =",
        vi="pha~ | =",
    ),
    "level": _row(
        en="level | levels",
        es="nivel | niveles",
        de="ebene, level | ebenen, levels",
        fr="niveau | niveaux",
        it="livello | livelli",
        nl="niveau, level | niveaus, levels",
        idn="tingkat, level | =",
        vi="cấp, tầng | =",
    ),
    "tier": _row(
        en="tier | tiers",
        es="escalón | escalones",
        de="rang~ | ränge~",
        fr="palier | paliers",
        it="fascia | fasce",
        nl="laag | lagen",
        idn="jenjang | =",
        vi="bậc | =",
    ),
    "type": _row(
        en="type | types",
        es="tipo | tipos",
        de="typ | typen",
        fr="type | types",
        it="tipo | tipi",
        nl="type, soort | types, soorten",
        idn="tipe, jenis | =",
        vi="loại, loai, kiểu | =",
    ),
    "set": _row(
        en="set | sets",
        es="conjunto | conjuntos",
        de="satz, set | sätze, sets",
        fr="ensemble~ | ensembles",
        it="insieme~, set | insiemi, set",
        nl="set, reeks | sets, reeksen",
        idn="set, kumpulan | =",
        vi="bộ | =",
    ),
    "batch": _row(
        en="batch | batches",
        es="lote | lotes",
        de="charge~ | chargen",
        fr="lot~ | lots~",
        it="lotto | lotti",
        nl="partij, batch | partijen, batches",
        idn="angkatan, batch | =",
        vi="lô, đợt | =",
    ),
    "group": _row(
        en="group | groups",
        es="grupo | grupos",
        de="gruppe | gruppen",
        fr="groupe | groupes",
        it="gruppo | gruppi",
        nl="groep | groepen",
        idn="kelompok, grup | =",
        vi="nhóm | =",
    ),
    "case": _row(
        en="case | cases",
        es="caso | casos",
        de="fall~ | fälle~",
        fr="cas | cas",
        it="caso | casi",
        nl="geval | gevallen",
        idn="kasus | =",
        vi="trường hợp | =",
    ),
    "concept": _row(
        en="concept | concepts",
        es="concepto | conceptos",
        de="konzept | konzepte",
        fr="concept | concepts",
        it="concetto | concetti",
        nl="concept | concepten",
        idn="konsep | =",
        vi="khái niệm | =",
    ),
    "design": _row(
        en="design | designs",
        es="diseño | diseños",
        de="design | designs",
        fr="conception | conceptions",
        it="progetto | progetti",
        nl="ontwerp | ontwerpen",
        idn="desain | =",
        vi="thiết kế | =",
    ),
    "idea": _row(
        en="idea | ideas",
        es="idea | ideas",
        de="idee | ideen",
        fr="idée | idées",
        it="idea | idee",
        nl="idee | ideeen",
        idn="gagasan, ide | =",
        vi="ý tưởng | =",
    ),
    "proposal": _row(
        en="proposal | proposals",
        es="propuesta | propuestas",
        de="vorschlag | vorschläge",
        fr="proposition | propositions",
        it="proposta | proposte",
        nl="voorstel | voorstellen",
        idn="usulan | =",
        vi="đề xuất | =",
    ),
    "revision": _row(
        en="revision | revisions",
        es="revisión | revisiones",
        de="revision, überarbeitung | revisionen, überarbeitungen",
        fr="révision | révisions",
        it="revisione | revisioni",
        nl="revisie | revisies",
        idn="revisi | =",
        vi="bản sửa | =",
    ),
    "iteration": _row(
        en="iteration | iterations",
        es="iteración | iteraciones",
        de="iteration | iterationen",
        fr="itération | itérations",
        it="iterazione | iterazioni",
        nl="iteratie | iteraties",
        idn="iterasi | =",
        vi="vòng lặp | =",
    ),
    "trial": _row(
        en="trial | trials",
        es="prueba | pruebas",
        de="durchlauf | durchläufe",
        fr="essai | essais",
        it="prova | prove",
        nl="proef | proeven",
        idn="uji coba, ujian | =",
        vi="thử nghiệm | =",
    ),
    "test": _row(
        en="test | tests",
        es="test | tests",
        de="test | tests",
        fr="test | tests",
        it="test | test",
        nl="test | testen",
        idn="tes | =",
        vi="kiểm tra | =",
    ),
    "pose": _row(
        en="pose | poses",
        es="postura | posturas",
        de="pose | posen",
        fr="pose | poses",
        it="posa | pose",
        nl="pose | poses",
        idn="pose | =",
        vi="tư thế | =",
    ),
    "size": _row(
        en="size | sizes",
        es="talla, tamaño | tallas, tamaños",
        de="größe~ | größen~",
        fr="taille | tailles",
        it="taglia | taglie",
        nl="maat | maten",
        idn="ukuran | =",
        vi="cỡ, kích cỡ | =",
    ),
    "measure": _row(
        en="measure, measurement | measures, measurements",
        es="medida | medidas",
        de="maß~, messung | maße~, messungen",
        fr="mesure | mesures",
        it="misura | misure",
        nl="meting, afmeting | metingen, afmetingen",
        idn="pengukuran | =",
        vi="kích thước, thước | =",
    ),
    "series": _row(
        en="series | series",
        es="serie | series",
        de="serie | serien",
        fr="série | séries",
        it="serie | serie",
        nl="serie | series",
        idn="seri | =",
        vi="loạt | =",
    ),
    "edition": _row(
        en="edition | editions",
        es="edición | ediciones",
        de="auflage | auflagen",
        fr="édition | éditions",
        it="edizione | edizioni",
        nl="editie | edities",
        idn="edisi | =",
        vi="ấn bản, kỳ | =",
    ),
}


# Safety-bound (R-239 veto, preposition stop): the words that introduce the depicted subject
# of an image or weak noun ("photo of Henry VIII", "ảnh của Hai"); the reach of those nouns
# stops at one, so the number after it belongs to the subject, not to the noun. Index heads
# and markers never stop. One required entry per covered language (singular words only).
# A stop admits, so a word that is also a common word or name of another covered language
# ends with ``~`` and stops nothing ("de" is the Vietnamese "đề/để/dễ", "van" a vehicle,
# "met" an English verb, "con" the Vietnamese classifier): "Foto de Luis XIV" stays refused.
# "cho" (give, for) does not introduce a depicted subject and is not listed.
SUBJECT_PREPOSITIONS: Final[Mapping[str, tuple[str, ...]]] = {
    "en": ("of", "about", "showing", "featuring", "with"),
    "es": ("sobre", "del", "de~", "con~"),
    "de": ("von", "vom", "über~", "mit"),
    "fr": ("des", "sur", "avec", "de~", "du~"),
    "it": ("del", "della", "dello", "dei", "degli", "delle", "di~", "su~", "con~"),
    "nl": ("over", "van~", "met~"),
    "id": ("dari", "tentang", "dengan"),
    "vi": ("về", "của", "với"),
}


@dataclass(frozen=True)
class HeadForm:
    """One table word; ``ambiguous`` is the ``~`` flag (matched only as written, or never)."""

    text: str
    ambiguous: bool = False


def parse_word(raw: str) -> HeadForm:
    text = raw.strip()
    ambiguous = text.endswith("~")
    text = text.removesuffix("~").strip()
    if not text or len(text.split()) > 2:
        raise ValueError(f"table forms are one or two words: {raw!r}")
    if ambiguous and len(text.split()) == 2:
        raise ValueError(f"only a single word can be flagged ambiguous: {raw!r}")
    return HeadForm(text, ambiguous)


def parse_forms(entry: str) -> tuple[tuple[HeadForm, ...], tuple[HeadForm, ...]]:
    """The singular and plural forms of one table entry (``=`` repeats the singular)."""

    parts = [part.strip() for part in entry.split("|")]
    if len(parts) != 2 or not all(parts):
        raise ValueError(f"index head entry needs 'singular | plural': {entry!r}")
    singular = tuple(parse_word(form) for form in parts[0].split(","))
    plural = singular if parts[1] == "=" else tuple(parse_word(f) for f in parts[1].split(","))
    return singular, plural


def all_forms(language: str) -> tuple[HeadForm, ...]:
    """Every singular and plural form of ``language`` across the concepts, in table order."""

    forms: dict[HeadForm, None] = {}
    for row in INDEX_CONCEPTS.values():
        for group in parse_forms(row[language]):
            forms.update(dict.fromkeys(group))
    return tuple(forms)


def subject_prepositions(language: str) -> tuple[HeadForm, ...]:
    return tuple(parse_word(word) for word in SUBJECT_PREPOSITIONS[language])
