# Ändringsrecept: gäller ändringar av en befintlig app

1. Läs önskan ordagrant. "Filtrera korten på namn" betyder korten, inte datan bakom dem. Gör varje del av önskan.
2. Finns funktionen redan: säg i en mening var den finns och skriv bara om filen om något i önskan saknas. Svara aldrig utan förklaring.
3. Ändra i den fil där koden redan finns (hanteraren, listan eller tillståndet). Skriv hela filen, med alla befintliga funktioner och kommentarer kvar. Ligger en KRAVLISTA överst: behåll den och lägg till den nya önskan som nästa punkt.
4. NAMN I KODEN: behåll namnen som redan finns i appen (byt aldrig namn på samlingar eller fält). Nya namn skrivs på engelska utan å, ä och ö. Samma namn överallt: varje `onClick={x}` och varje nyckel du läser (`r.distribution`) ska finnas definierad med exakt samma stavning.
5. Mörkt läge och teman: byt CSS-variablerna på `document.documentElement` (eller `body`), så att hela sidan byter färg, inte bara en behållare.
6. Svensk text i gränssnittet, med å, ä och ö.
