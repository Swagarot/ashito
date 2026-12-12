// The patch notes shown on the "What's new" page (pages/WhatsNewPage.jsx),
// newest first. Add an entry when tagging a version (vX.Y.Z), written for
// the people using the app, not for developers. In English: the notes
// aren't translated.
export const RELEASES = [
  {
    version: "0.0.11",
    date: "2026-12-12",
    notes: [
      "Works behind a sign-in page in front of the server (like Cloudflare Access): the app now asks the server first when it opens, so that sign-in page shows up, instead of the app opening from its saved copy and then failing to reach the server. Offline, it still opens from the saved copy.",
    ],
  },
  {
    version: "0.0.10",
    date: "2026-12-12",
    notes: [
      "Public transport routes are kept on the server for a week (like walking, cycling and driving routes), so they load at once after an update or on another device, for everyone on the server.",
      "The itinerary says that travel times are estimates, and to check Google Maps on the day.",
    ],
  },
  {
    version: "0.0.9",
    date: "2026-12-12",
    notes: [
      "Map previews and place photos on the trip cards load again when Ashito is opened over https (they stayed blank there).",
    ],
  },
  {
    version: "0.0.8",
    date: "2026-12-12",
    notes: [
      "A new logo: two running shoe prints (Ashito comes from ashiato, 足跡, \"footprints\"), on the login page, in the header, the browser tab and the installed app's icon.",
      "A Colour setting in the menu: teal (as before) or racing red, with any theme.",
    ],
  },
  {
    version: "0.0.7",
    date: "2026-12-12",
    notes: ["In Hebrew, the menu opens on the screen instead of past its left edge."],
  },
  {
    version: "0.0.6",
    date: "2026-12-12",
    notes: [
      "Trip cards with a tall cover photo no longer hide the trip's name and dates.",
      "A trip named \"Trip to …\" in your language no longer repeats its destination on the card.",
    ],
  },
  {
    version: "0.0.5",
    date: "2026-12-12",
    notes: [
      "The app now speaks 9 languages: English, Hebrew, Spanish, French, German, Italian, Japanese, Chinese and Korean. Pick one under Language in the menu (or on the login page). Hebrew reads right to left.",
      "Hebrew place names on the map are drawn the right way round again.",
      "While the AI works, you see how long it has been going, how many days have stops, and a rough guess of the time left.",
      "When the AI has planned days, the itinerary opens next to the chat (on phones, a button in the chat opens it).",
      "Tips point out where the itinerary is and what the search bar does. Turn them off or back on with Show tips in the menu.",
      "Google Maps links open the place itself (with its reviews and hours) instead of a pin at its coordinates.",
      "The PDF and the keepsake file show a real map under your route.",
      "This What's new page.",
    ],
  },
  {
    version: "0.0.4",
    date: "2026-12-07",
    notes: [
      "A Think switch in the AI chat: off makes local AI models answer much faster, on plans more carefully.",
      "Real routes load several days at once.",
      "Public transport rides that didn't load are tried again on your next visit instead of staying missing.",
    ],
  },
  {
    version: "0.0.3",
    date: "2026-12-07",
    notes: ["Routes are kept on the server, so restarts and updates don't use up the daily routing allowance again."],
  },
  {
    version: "0.0.2",
    date: "2026-12-07",
    notes: [
      "The AI fills whole days (morning, lunch, afternoon, evening) instead of one stop per day, and checks its plan for empty or thin days before it finishes.",
      "Pick the AI model in the chat (when the server runs Ollama).",
      "Set how you get around for all days at once, and choose the lines between stops: off, straight (the default, with estimated times) or real routes.",
      "Change your password in the menu; reset a forgotten one by email (when the server has email set up).",
    ],
  },
  {
    version: "0.0.1",
    date: "2026-11-29",
    notes: [
      "First release: plan trips day by day on a map, share them, track expenses, and let the AI plan with you.",
      "The AI keeps going when it gets stuck, and checks that every day it promised actually has stops.",
      "A Follow on map switch for the AI's camera, and the version number in the menu.",
    ],
  },
];

export const LATEST = RELEASES[0].version;
