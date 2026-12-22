// How the verse on a card is written (the owner's request, 2026-12-22): the choices beside the verse in the card maker,
// drawn by the server (ml-service/card_text.py VerseStyle).
export interface CardStyle {
  face: string
  bold: boolean
  italic: boolean
  // The largest the words are drawn; a verse too long for it is drawn smaller.
  size: string
  // As #rrggbb.
  color: string
}

// As every card was written before there was a choice.
export const defaultCardStyle: CardStyle = { face: 'script', bold: true, italic: false, size: 'automatic', color: '#ffffff' }

// The fonts of the "Add my own message" editor (RichTextEditor.tsx).
export const cardFonts: { value: string; label: string }[] = [
  { value: 'script', label: 'Script' },
  { value: 'serif', label: 'Serif' },
  { value: 'sans', label: 'Sans Serif' },
  { value: 'monospace', label: 'Monospace' },
  { value: 'great-vibes', label: 'Great Vibes' },
  { value: 'pacifico', label: 'Pacifico' },
  { value: 'caveat', label: 'Caveat' },
  { value: 'playfair', label: 'Playfair Display' },
  { value: 'lora', label: 'Lora' },
  { value: 'montserrat', label: 'Montserrat' },
  { value: 'cinzel', label: 'Cinzel' },
  { value: 'lobster', label: 'Lobster' },
]

export const cardSizes: { value: string; label: string }[] = [
  { value: 'automatic', label: 'Automatic' },
  { value: 'small', label: 'Small' },
  { value: 'medium', label: 'Medium' },
  { value: 'large', label: 'Large' },
  { value: 'huge', label: 'Huge' },
]

export const cardTypes: { value: string; label: string; bold: boolean; italic: boolean }[] = [
  { value: 'regular', label: 'Regular', bold: false, italic: false },
  { value: 'bold', label: 'Bold', bold: true, italic: false },
  { value: 'italic', label: 'Italic', bold: false, italic: true },
  { value: 'bold-italic', label: 'Bold italic', bold: true, italic: true },
]
