// Cloudflare Email Worker "formai-inkorg" — tar emot nyhetsbrev till *@inkorg.formai.example och
// lämnar dem till FormA(I):s omvärldsbevakning (policy/app/bevakning_inkorg.py).
//
// Kedjan: avsändare → Cloudflare Email Routing (catch-all på inkorg.formai.example) → den här
// Workern → POST https://formaapi.formai.example/inkorg/bevakning med hemlig nyckel.
//   * Ingen e-postserver och inga öppna portar på vår server.
//   * Okänd adress (404 från policy) → brevet studsar hos avsändaren.
//   * Tillfälligt fel hos oss → Workern kastar; Cloudflare svarar avsändaren med ett
//     tillfälligt fel så att brevet kan försökas igen.
//
// Bindningar (sätts av deploy/cloudflare/deploy_inkorg.py — aldrig i koden):
//   NYCKEL  secret_text  samma värde som INKORG_NYCKEL i serverns .env
//   MAL     plain_text   https://formaapi.formai.example/inkorg/bevakning
const MAX_BYTE = 10 * 1024 * 1024;

export default {
  async email(message, env) {
    if (message.rawSize > MAX_BYTE) {
      message.setReject("Brevet är för stort för FormA(I):s inkorg.");
      return;
    }
    const raw = await new Response(message.raw).arrayBuffer();
    const svar = await fetch(env.MAL, {
      method: "POST",
      headers: {
        "Content-Type": "message/rfc822",
        "X-Inkorg-Nyckel": env.NYCKEL,
        "X-Till": message.to,
      },
      body: raw,
    });
    if (svar.status === 404) {
      message.setReject("Adressen finns inte.");
      return;
    }
    if (svar.status === 422) {
      message.setReject("Brevet togs inte emot: " + (await svar.text()).slice(0, 200));
      return;
    }
    if (!svar.ok) {
      throw new Error("FormA(I) svarade " + svar.status);
    }
  },
};
