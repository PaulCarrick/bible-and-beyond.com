// Parts of the Bible by book number (1 to 66), offered by the search pages' "Limit the search to" and by the verse
// a day's "Verses from" (VerseADayChoice.tsx).
export const bookGroups = [
  { name: 'Old Testament', bookStart: 1, bookEnd: 39 },
  { name: 'New Testament', bookStart: 40, bookEnd: 66 },
  { name: 'Law (Genesis–Deuteronomy)', bookStart: 1, bookEnd: 5 },
  { name: 'History (Joshua–Esther)', bookStart: 6, bookEnd: 17 },
  { name: 'Poetry (Job–Song of Solomon)', bookStart: 18, bookEnd: 22 },
  { name: 'Prophets (Isaiah–Malachi)', bookStart: 23, bookEnd: 39 },
  { name: 'Gospels and Acts', bookStart: 40, bookEnd: 44 },
  { name: 'Epistles (Romans–Jude)', bookStart: 45, bookEnd: 65 },
  // Paul's thirteen letters; Hebrews (58), whose author is not named, is left out.
  { name: 'Pauline Epistles (Romans–Philemon)', bookStart: 45, bookEnd: 57 },
]
