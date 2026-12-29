// English for the Dominican league's video titles on the homepage. The titles follow set patterns, and a translation
// service gets the baseball wrong ("doblete productor" is an RBI double, not a "stunt double"), so this is a phrasebook.
// lidomEnglish(title) returns "" for a title it doesn't fully know; the page then shows the Spanish alone.
const LIDOM_HITS = { "grand slam": "grand slam", "gran slam": "grand slam", cuadrangular: "home run", "jonrón": "home run",
  hr: "home run", doblete: "double", doble: "double", triple: "triple", sencillo: "single", hit: "hit" };
const LIDOM_NTH = { primer: 1, segundo: 2, tercer: 3, cuarto: 4, quinto: 5, sexto: 6, "séptimo": 7, octavo: 8, noveno: 9,
  "décimo": 10, "1er": 1, "2do": 2, "3er": 3, "4to": 4, "5to": 5, "6to": 6, "7mo": 7, "8vo": 8, "9no": 9 };
const LIDOM_FIELDS = { derecho: "right", izquierdo: "left", central: "center" };

const lidomHit = (size, hit, rbi) => `${size ? "big " : ""}${rbi ? "RBI " : ""}${LIDOM_HITS[hit]}`;

// NAME and TEAM are captured as written; SIZE, NTH, HIT, RBI and FIELD are the Spanish words, in lower case.
const LIDOM_PHRASES = [
  ["NAME dejan? en el terreno TEAM", (name, team) => `${name} walk off the ${team}`],
  ["(?:SIZE )?HITRBI?(?: SIZE)? de NAME", (size, hit, rbi, size2, name) => `${name}'s ${lidomHit(size || size2, hit, rbi)}`],
  ["NTH HIT de la (temporada|noche) (?:de|para) NAME", (nth, hit, when, name) =>
    `${name}'s ${LIDOM_HITS[hit]} No. ${LIDOM_NTH[nth]} of the ${when === "noche" ? "night" : "season"}`],
  ["NAME (?:conecta|dispara|pega) (?:una? )?(?:SIZE )?HITRBI?", (name, size, hit, rbi) => `${name} ${hit === "hit" ? "has" : "hits"} a${rbi && !size ? "n" : ""} ${lidomHit(size, hit, rbi)}`],
  ["NAME (?:conecta|dispara|pega) su NTH HIT", (name, nth, hit) => `${name} hits ${LIDOM_HITS[hit]} No. ${LIDOM_NTH[nth]}`],
  ["NAME debuta con HIT", (name, hit) => `${name} debuts with a ${LIDOM_HITS[hit]}`],
  ["NAME (?:remolca|produce|impulsa|trae) (?:la )?carrera", (name) => `${name} drives in a run`],
  ["NAME (?:remolca|produce|impulsa|trae) carreras", (name) => `${name} drives in runs`],
  ["NAME (?:remolca|produce|impulsa|trae) la primera", (name) => `${name} drives in the first run`],
  ["NAME (?:remolca|produce|impulsa|trae) dos", (name) => `${name} drives in two`],
  ["NAME (?:remolca|produce|impulsa|trae|conecta) (?:la|carrera|la carrera) del desempate", (name) => `${name} drives in the go-ahead run`],
  ["NAME (?:remolca|produce|impulsa|trae|conecta) (?:la|carrera|la carrera) del empate", (name) => `${name} drives in the tying run`],
  ["NAME (?:remolca el desempate|desempata|desempata el partido) con (?:un )?HIT", (name, hit) => `${name} breaks the tie with a ${LIDOM_HITS[hit]}`],
  ["NAME produce", (name) => `${name} comes through`],
  ["NAME (?:desempata|rompe el empate|rompe la igualdad)", (name) => `${name} breaks the tie`],
  ["NAME abre (?:el juego|el partido) con (?:un )?HITRBI?", (name, hit, rbi) => `${name} opens the game with a${rbi ? "n" : ""} ${lidomHit("", hit, rbi)}`],
  ["NAME abre (?:el marcador|la pizarra)", (name) => `${name} opens the scoring`],
  ["NAME (?:empata|iguala) (?:el juego|el partido|el marcador|la pizarra)", (name) => `${name} ties the game`],
  ["NAME (?:voltea el marcador|voltea la pizarra|cambia el rumbo del partido)", (name) => `${name} turns the game around`],
  ["NAME pone a?delante TEAM", (name, team) => `${name} puts the ${team} ahead`],
  ["NAME le da la victoria TEAM", (name, team) => `${name} gives the ${team} the win`],
  ["NAME la (?:manda para la calle|desaparece)", (name) => `${name} hits it out of the park`],
  ["NAME decide el partido", (name) => `${name} decides the game`],
];
// What can follow a phrase, in this order
const LIDOM_ENDINGS = [
  ["a (\\d+) pies", (feet) => `, ${feet} feet`],
  ["por el (?:prado|jardín|bosque) FIELD", (field) => ` to ${LIDOM_FIELDS[field]} field`],
  ["de la temporada", () => " of the season"],
  ["que empata el (?:partido|juego)", () => " to tie the game"],
  ["que (?:desempata el partido|desempata el juego|rompe el empate)", () => " to break the tie"],
  ["(?:para|con) TEAM", (team) => ` for the ${team}`],
];

const lidomWords = (words) => `(${Object.keys(words).join("|")})`;
const lidomSource = (source) => source
  .replace("TEAM", "(?:al|(?:a )?(?:el|las|los)) (?<team>.+?)").replace("NAME", "(?<name>.+?)")
  .replace(/SIZE/g, "(poderoso|fuerte|enorme|largo|tremendo)").replace("RBI", "( productor| remolcador)")
  .replace("HIT", lidomWords(LIDOM_HITS)).replace("NTH", lidomWords(LIDOM_NTH)).replace("FIELD", lidomWords(LIDOM_FIELDS));
const lidomRule = ([source, english]) => [new RegExp(`^${lidomSource(source)}$`, "i"), english];
const LIDOM_RULES = LIDOM_PHRASES.map(lidomRule);
const LIDOM_ENDING_RULES = LIDOM_ENDINGS.map(([source, english]) => lidomRule([`(?<rest>.+?) ${source}`, english]));

const lidomIsName = (text) => text.split(" ").every((word) => /^\p{Lu}/u.test(word) || /^(de|del|la|los|y)$/.test(word));

function lidomApply([pattern, english], text) {
  const match = pattern.exec(text);
  if (!match) return null;
  const { name, team, rest } = match.groups || {};
  if (![name, team].filter(Boolean).every(lidomIsName)) return null;
  const words = match.slice(1).filter((word) => word !== rest || rest === undefined)
    .map((word) => (word === name || word === team ? word : word?.toLowerCase()));
  return { rest, english: english(...words) };
}

function lidomEnglish(title) {
  let text = title.replace(/[^\p{L}\p{N}.,' -]/gu, "").trim(); // no emoji or exclamation marks
  let ending = "";
  for (let i = LIDOM_ENDING_RULES.length - 1; i >= -1; i--) {
    for (const rule of LIDOM_RULES) {
      const found = lidomApply(rule, text);
      if (found) return found.english + ending;
    }
    const tail = i >= 0 && lidomApply(LIDOM_ENDING_RULES[i], text);
    if (tail) {
      text = tail.rest;
      ending = tail.english + ending;
    }
  }
  return "";
}
