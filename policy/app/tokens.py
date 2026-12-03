"""Designtokens för de server-renderade sidorna — Exempelby kommuns palett.

Samma tokens som forma-ui (`forma-ui/src/index.css`), samma roller, samma namn.
Skälet att de finns på två ställen är att ytorna är två: SPA:n byggs av Vite och
policy-sidorna är HTML-strängar i Python. Ändras en färg ska BÅDA ändras — det är
priset för att sidorna inte delar byggsteg.

 Uppmätta kontrastvärden står i kommentaren efter varje rad;
tjänsten omfattas av DOS-lagen och ska nå WCAG 2.1 AA.

Regler ur identiteten som styr hur de får användas:
  * Bara Vitsippa, Bris, Sommar, Rhododendron och Kuling får tonas.
  * Max tre färger per enhet.
  * Sol, Raps, Sommarsund, Storm, Rhododendron, Bris, Sommar, Vitsippa och Kuling
    klarar INTE 4,5:1 mot vitt och kan därför aldrig bära brödtext. De är ytor,
    med Vintersund eller Tegel som text ovanpå.

De gamla variabelnamnen (--navy, --teal, --muted, --bg, --amber) ligger kvar som
alias längst ned. De var i bruk på ett dussin sidor; att byta namn på alla samtidigt
hade gjort ändringen omöjlig att granska. Nya sidor ska använda rollnamnen.
"""
from __future__ import annotations

# Unik markör för att se om blocket redan är injicerat. MÅSTE vara något som inte
# kan förekomma i en sidas egen CSS — ett variabelNAMN duger inte, sidorna använder
# ju samma namn (`var(--tegel-line)`), och den vakten hoppade tyst över fyra sidor
# som därmed stod helt utan tokens.
MARKOR = "formai-tokens-v1"

TOKENS_CSS = "\n  /* " + MARKOR + " */" + """
    :root{
    /* Ytor */
    --paper:#F6F5F2;        /* Kuling 22 %        varm sidbakgrund            */
    --surface:#FFFFFF;      /* vit                paneler och kort            */
    --surface-2:#EEEDE8;    /* Kuling 38 %        nedsänkt yta                */

    /* Text */
    --ink:#1B365D;          /* Vintersund         11,1:1 mot papper           */
    --ink-2:#526682;        /* Vintersund 75 %     5,4:1 mot papper           */
    --ink-3:#61738D;        /* Vintersund 68 %     4,4:1 — EJ brödtext        */

    /* Linjer */
    --line:#E5E0DA;         /* Storm 45 %         avdelare                    */
    --line-2:#D5CCC3;       /* Storm 72 %         fältkanter                  */

    /* Primär handling */
    --accent:#1B365D;       /* Vintersund         vit text 12,1:1             */
    --accent-dk:#12243D;    /* Vintersund mörkad  ENDAST hover                */
    --bris:#EAF1F9;         /* Bris 35 %          info, text 10,7:1           */
    --bris-solid:#C3D7EE;   /* Bris 100 %         chips, vald mall            */

    /* Pågår */
    --sommar-bg:#FCF9D0;    /* Sommar 30 %        botten                      */
    --sommar-dot:#E35205;   /* Sol                prick/kant, 3,8:1 som UI    */
    --sommar-line:#EFD9A8;  /* Sommar-ton         kant på gul yta             */

    /* Klart */
    --gran:#00843D;         /* Pålsjö             4,6:1 mot sin botten        */
    --gran-bg:#F6FBE6;      /* Vitsippa 22 %      botten                      */
    --gran-line:#B8E0C8;    /* Vitsippa-ton       kant på grön yta            */

    /* Fel och stopp */
    --tegel:#76232F;        /* Tegel  8,9:1 mot sin botten        */
    --tegel-bg:#FEEBEF;     /* Rhododendron 30 %  botten                      */
    --tegel-line:#FABBCB;   /* Rhododendron       kant på röd yta             */
    --farled:#DA291C;       /* Farled             radera, vit text 4,9:1      */

    /* Markering i användarens text */
    --mark:#FAF3A0;         /* Sommar 60 %        text ovanpå 10,6:1          */
    --mark-stop:#FCDAE2;    /* Rhododendron 55 %  text ovanpå 9,4:1           */

    /* Form */
    --r-sm:3px; --r-md:6px; --r-lg:10px;

    /* ── Alias: de gamla namnen, så att sidor som ännu inte skrivits om följer
       med i bytet. Namnen ljuger om kulören (--teal är inte turkos längre) och
       ska fasas ut — de finns för att göra ändringen granskningsbar, inte för
       att stanna. ────────────────────────────────────────────────────────── */
    --navy:var(--ink);
    --teal:var(--accent);
    --teal-d:var(--accent-dk);
    --muted:var(--ink-2);
    --bg:var(--bris);
    --amber:var(--ink);     /* varningstext på gul yta = Vintersund, 11,3:1 */
  }

  /* Typografi: Roboto för brödtext, ett eget rubriktypsnitt för rubriker. Sans finns
     installerat på organisationens datorer och används då automatiskt; Roboto hämtas i
     <head> på sidor som laddar den. Faller båda bort håller layouten ändå. */
  body{font-family:Roboto,'Segoe UI',system-ui,Arial,sans-serif}
  h1,h2,h3{font-family:Archivo,Roboto,'Segoe UI',sans-serif}

  /* Inaktiva knappar: genomskinlighet på en fylld knapp ger ~2:1 mot papperet.
     En egen dämpad yta klarar 3:1-kravet för grafiska objekt och syns som
     inaktiv utan att bli oläslig. */
  button:disabled{background:var(--surface-2);color:var(--ink-3);cursor:not-allowed}
"""

# Länken till Roboto. Läggs i <head> på sidorna; ett eget rubriktypsnitt hämtas inte.
FONT_LINK = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700'
    '&display=swap" rel="stylesheet">'
)
