"""Datamodellen: én stillingsannonse.

Alle kildene (scraper/sources/) returnerer en liste med Annonse-objekter,
slik at resten av programmet ikke trenger å vite hvor annonsen kom fra.
"""

from dataclasses import dataclass, field

# Feltene som skrives til docs/jobs.json, i fast rekkefølge (se CLAUDE.md).
DATAMODELL_FELT = (
    "id", "tittel", "selskap", "stillingstype", "kategori", "omrade", "sted", "oppstart",
    "frist", "lopende_frist", "kilde", "url", "forst_sett", "publisert",
    "sjekk_krav", "sjekk_krav_forklaring", "relevans",
    "detaljer_url", "detaljer_kilde", "sjekk_frist",
)


# @dataclass lager __init__ automatisk ut fra feltene under.
# Felt uten standardverdi (tittel, kilde, url) må alltid oppgis.
@dataclass
class Annonse:
    tittel: str
    kilde: str                       # f.eks. «Internship Norge»
    url: str                         # lenke til den originale annonsen
    selskap: str | None = None
    stillingstype: str | None = None # f.eks. «Sommerinternship» (slik kilden skriver det)
    kategori: str | None = None      # «internship» eller «deltid» (scraper/kategori.py), til filteret på siden
    omrade: str | None = None        # fagområdet (vurder_fag i filtrering.py)
    sted: str | None = None
    oppstart: str | None = None      # fritekst, f.eks. «Juni 2027»
    # Frist i ISO 8601: «2026-12-21» (bare dato) eller «2026-12-21T12:00:00+01:00».
    # Bare dato betyr at klokkeslett ikke er oppgitt (regnes som kl. 23:59).
    frist: str | None = None
    lopende_frist: bool = False
    forst_sett: str | None = None    # når vi så annonsen første gang (ISO 8601)
    publisert: str | None = None     # kildens publiseringsdato «2026-11-21», hvis kilden oppgir den
    sjekk_krav: bool = False
    # Lesbare grunner til «Sjekk krav», vises i tooltipet på nettsiden.
    sjekk_krav_forklaring: list[str] = field(default_factory=list)
    relevans: int = 0
    id: str = ""                     # settes ved dedup (fase 6)
    # Stillinger fra e-postvarslene: hvor frist, oppstart og beskrivelse er hentet fra.
    detaljer_url: str | None = None      # arbeidsgiverens (eller NAVs/Jobindex') egen annonse
    detaljer_kilde: str | None = None    # «NAV / arbeidsplassen.no», «Jobindex» eller «Arbeidsgiverens nettside»
    sjekk_frist: bool = False            # fristen er ikke funnet noe sted -> merket «Sjekk frist»

    # --- Interne felt: brukes underveis, men skrives ikke til jobs.json ---
    tekst: str = ""                  # hele annonseteksten, brukes til filtrering
    # Usikkerhet som kilden selv har oppdaget (f.eks. at stedet er gjettet).
    # filtrering.vurder() gjør dem om til «Sjekk krav»-grunner.
    kildemerknader: list[str] = field(default_factory=list)
    # Studieårene annonsen passer for, hvis kilden oppgir det (f.eks. [3, 4, 5]).
    trinn: list[int] = field(default_factory=list)
    # Kildens versjon av annonsen (f.eks. «sist endret»). Endres den, hentes
    # annonsesiden på nytt i stedet for fra cachen.
    versjon: str = ""
    # Kildens bransje (f.eks. «Økonomi og finans», «Consulting»). Brukes til område
    # og til unntaket for internships – aldri vist direkte.
    bransje: str | None = None
    # Kilden oppgir selv at stillingen er fast (NAV: engagementtype «Fast»).
    fast_stilling: bool = False
    # Hvorfor annonsen fikk «Sjekk krav» (til filterloggen).
    # default_factory gir hver annonse sin egen liste (ikke én felles).
    sjekk_krav_grunner: list[str] = field(default_factory=list)
    # E-postvarsler: adressen til samme stilling hos en annen kilde (NAV/Jobindex). Finnes den
    # annonsen i lista, fjernes e-poststillingen som duplikat selv om titlene er litt ulike.
    samme_som: str | None = None

    def til_dict(self) -> dict:
        """Gjør annonsen om til en ordbok med bare de offentlige feltene."""
        return {navn: getattr(self, navn) for navn in DATAMODELL_FELT}

    # @classmethod: kalles på klassen, Annonse.fra_dict(...), og lager en ny annonse.
    @classmethod
    def fra_dict(cls, d: dict) -> "Annonse":
        """Motsatt av til_dict(): lager en annonse fra en rad i docs/jobs.json."""
        return cls(**{navn: d.get(navn) for navn in DATAMODELL_FELT
                      if d.get(navn) is not None})
