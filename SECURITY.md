# Rapportera sårbarheter

Hittar du en säkerhetsbrist i FormA(I): **skapa inte ett publikt ärende.** Använd GitHubs
privata rapportering i det här repot: fliken *Security* → *Report a vulnerability*.

Beskriv:
- vad som går att göra och vilken del det gäller (tjänst, fil, version/commit),
- hur det återskapas, så kort som möjligt,
- vilken påverkan du ser (läsa andras data, ta sig ur ett bygge, komma förbi inloggningen …).

Vi läser rapporterna, men vi lovar ingen svarstid och ingen rättning (se "Inga åtaganden" i
[README.md](README.md)). När vi rättar en brist publiceras rättningen med en post i
`CHANGELOG.md` och, när det behövs, en säkerhetsrådgivning här.
Tala gärna om ifall du vill bli nämnd.

## Driver ni en egen installation?

Sårbarheter i **er** installation (konfiguration, er server, era nycklar) rapporteras till er egen
organisations informationssäkerhet. Är bristen i koden och gäller alla installationer: rapportera
den också här, så att andra kommuner får rättningen.

## Omfattning

Med: allt i det här repot – tjänsterna, compose-filerna, `install.sh`, byggkedjan, standardkonfigurationen.
Utanför: tredjepartskomponenter (rapportera till respektive projekt), och appar som användare byggt.
